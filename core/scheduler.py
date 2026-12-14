import os
import re
import json
import random
import asyncio
import datetime
import traceback
from zoneinfo import ZoneInfo
from typing import Dict, Tuple, Optional, List, Any
from apscheduler.schedulers.asyncio import AsyncIOScheduler

import core.database as db
from core.config import (
    LOCAL_TZ, TZ_LABEL, BOT_NAME, OWNER_NAME, PREFIX,
    GLOBAL_OWNER_ID, DISCORD_OWNER_ID,
    PROACTIVE_MAX_TOKENS, JEALOUSY_THRESHOLD_HOURS
)
from core.persona import DEFAULT_OWNER_PROMPT, REMINDER_CANNED, IDLE_CANNED
from core.llm import llm_provider, cut_to_sentence, strip_mode_tag, get_system_metrics
from core.google_workspace import (
    fetch_today_calendar_events_and_active_focus,
    count_unread_emails,
    fetch_unread_primary_emails,
)
from core.schedule_engine import ScheduleRule, compute_next_occurrences

busy_state: Dict[str, Any] = {
    "active": False,
    "message": "",
    "until": None
}
reminder_tasks: Dict[int, asyncio.Task] = {}
_fired_leads: set = set()
scheduler = AsyncIOScheduler(timezone=LOCAL_TZ)

def format_local(dt_utc: datetime.datetime) -> str:
    return dt_utc.astimezone(LOCAL_TZ).strftime(f"%d/%m/%Y %H:%M {TZ_LABEL}")

def utc_from_str(s: str) -> datetime.datetime:
    return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=datetime.timezone.utc)

def utc_to_str(dt_utc: datetime.datetime) -> str:
    return dt_utc.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

def parse_time_input(text: str) -> Tuple[datetime.datetime, str]:
    now_wib = datetime.datetime.now(LOCAL_TZ)
    text = text.strip()

    rel = re.match(r'^(\d+)\s*(s|detik|m|menit|j|jam|h|hour)s?(?:\s+(.+))?$', text, re.I)
    if rel:
        amount = int(rel.group(1))
        unit = rel.group(2).lower()
        msg = (rel.group(3) or '').strip()
        if unit in ('s', 'detik'):
            delta = datetime.timedelta(seconds=amount)
        elif unit in ('m', 'menit'):
            delta = datetime.timedelta(minutes=amount)
        elif unit in ('j', 'jam', 'h', 'hour'):
            delta = datetime.timedelta(hours=amount)
        else:
            raise ValueError(f"Unit '{unit}' tidak dikenal.")
        return (now_wib + delta).astimezone(datetime.timezone.utc), msg

    besok = re.match(r'^besok\s+(\d{1,2}):(\d{2})(?:\s+(.+))?$', text, re.I)
    if besok:
        h, m = int(besok.group(1)), int(besok.group(2))
        msg = (besok.group(3) or '').strip()
        target = (now_wib + datetime.timedelta(days=1)).replace(hour=h, minute=m, second=0, microsecond=0)
        return target.astimezone(datetime.timezone.utc), msg

    abs_t = re.match(r'^(\d{1,2}):(\d{2})(?:\s+(.+))?$', text)
    if abs_t:
        h, m = int(abs_t.group(1)), int(abs_t.group(2))
        msg = (abs_t.group(3) or '').strip()
        target = now_wib.replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= now_wib:
            target += datetime.timedelta(days=1)
        return target.astimezone(datetime.timezone.utc), msg

    raise ValueError("Format tidak dikenal. Coba: `30m Cek oven`, `2j rapat`, `08:00 sarapan`")

async def is_sleeping() -> bool:
    return (await db.get_state("sleep_active", "0")) == "1"

async def set_sleeping(state: bool):
    await db.set_state("sleep_active", "1" if state else "0")

async def get_owner_active_target() -> Tuple[str, str]:
    platform = await db.get_state("last_active_platform", "discord") or "discord"
    ext_id = await db.get_state("last_active_external_id", str(DISCORD_OWNER_ID)) or str(DISCORD_OWNER_ID) or "web_owner"
    return platform, ext_id

# Legacy shims kept for backward compatibility with v1.0 calls
def schedule_reminder(rid: int, target_id: str, platform: str, remind_at_utc: datetime.datetime, message: str):
    return None

def cancel_scheduled_reminder(rid: int):
    reminder_tasks.pop(rid, None)

def _load_rule_from_row(r: Dict[str, Any]) -> ScheduleRule:
    if r.get("rule_json"):
        try:
            data = json.loads(r["rule_json"])
            return ScheduleRule.model_validate(data)
        except Exception:
            pass
    dt_utc = utc_from_str(r["remind_at"])
    dt_wib = dt_utc.astimezone(LOCAL_TZ)
    return ScheduleRule(
        kind=r.get("kind") or "reminder",
        title=r["message"],
        freq="once",
        interval=1,
        start_time=dt_wib.strftime("%H:%M"),
        anchor_date=dt_wib.strftime("%Y-%m-%d"),
        tz=r.get("tz") or "Asia/Jakarta"
    )

def _format_canned_choice(
    pool: Optional[List[str]],
    fallback_pool: List[str],
    **kwargs: Any,
) -> str:
    choices = pool if (pool and len(pool) > 0) else fallback_pool
    tpl = random.choice(choices)
    try:
        return tpl.format(**kwargs)
    except Exception:
        res = tpl
        for k, v in kwargs.items():
            res = res.replace("{" + k + "}", str(v))
        return res


# ==========================================
# PHASE 7a DETERMINISTIC SCHEDULER TICK & CATCH-UP (FR-S7, FR-S9, FR-S11, FR-S12)
# ==========================================
async def evaluate_schedules_tick(now_utc: Optional[datetime.datetime] = None) -> Dict[str, int]:
    """
    Evaluates all active schedules, lead reminders, snoozed occurrences, and active nags.
    Handles Catch-Up Policy (FR-S9):
      - Overdue <= 60 minutes: delivered immediately (with [Terlambat] label if > 2 min late).
      - Overdue > 60 minutes: marked 'missed' and summarized in a single consolidated message.
    """
    now_utc = now_utc or datetime.datetime.now(datetime.timezone.utc)
    now_str = utc_to_str(now_utc)
    stats = {"fired": 0, "missed": 0, "nagged": 0, "snooze_fired": 0, "lead_fired": 0}

    default_plat, default_target = await get_owner_active_target()
    active_persona = await db.get_active_persona()
    p_slug = (active_persona.get("slug") or "assistant").strip().lower() or "assistant"
    p_name = active_persona.get("display_name") or BOT_NAME
    reminder_pool = active_persona.get("reminder_canned") or REMINDER_CANNED

    active_rows = await db.list_schedules_v2(include_all=False)
    missed_summaries: List[str] = []

    for r in active_rows:
        if r.get("status") != "active" or r.get("done") == 1:
            continue

        rid = r["id"]
        fire_str = r.get("next_fire_at") or r.get("remind_at")
        if not fire_str:
            continue

        fire_dt = utc_from_str(fire_str)
        rule = _load_rule_from_row(r)
        plat = r.get("delivery_platform") or default_plat
        target = r.get("user_id") if (r.get("user_id") and r.get("user_id") != "owner") else default_target

        # 1. Check Lead Reminder for Agenda (FR-S12)
        lead_min = r.get("lead_minutes") or rule.lead_minutes
        if lead_min and lead_min > 0:
            lead_dt = fire_dt - datetime.timedelta(minutes=int(lead_min))
            lead_key = (rid, fire_str)
            if lead_dt <= now_utc < fire_dt and lead_key not in _fired_leads:
                _fired_leads.add(lead_key)
                lead_msg = f"**Pengingat Awal Agenda ({lead_min} menit lagi — {p_name}):** Jadwal **{r['message']}** dimulai pada {format_local(fire_dt)}."
                await db.enqueue_outbox(platform=plat, target_id=target, content=lead_msg)
                stats["lead_fired"] += 1

        # 2. Check if Due or Overdue
        if fire_dt <= now_utc:
            lateness_sec = (now_utc - fire_dt).total_seconds()

            if lateness_sec <= 3600:
                # Overdue <= 60 min -> Fire idempotently
                occ_id, inserted = await db.upsert_occurrence(rid, fire_str, status="fired", fired_at=now_str)
                if inserted:
                    base_text = _format_canned_choice(reminder_pool, REMINDER_CANNED, msg=r["message"])
                    if lateness_sec > 120:
                        mins_late = int(lateness_sec // 60)
                        base_text = f"⚠️ *[Terlambat {mins_late} menit karena sistem baru aktif]*\n{base_text}"
                    if rule.kind == "nag":
                        base_text += f"\n*(Ketik `{PREFIX}done {rid}` jika sudah selesai atau `{PREFIX}snooze 10m` untuk menunda)*"
                    await db.enqueue_outbox(platform=plat, target_id=target, content=base_text)
                    stats["fired"] += 1
            else:
                # Overdue > 60 min -> Mark all missed occurrences up to now_utc (FR-S9)
                cur_missed_dt = fire_dt
                missed_count_for_rule = 0
                while cur_missed_dt <= now_utc and (now_utc - cur_missed_dt).total_seconds() > 3600:
                    m_str = utc_to_str(cur_missed_dt)
                    _, ins = await db.upsert_occurrence(rid, m_str, status="missed", fired_at=now_str)
                    if ins:
                        missed_count_for_rule += 1
                        stats["missed"] += 1
                    if rule.freq == "once":
                        break
                    nxt_list = compute_next_occurrences(rule, cur_missed_dt, limit=1)
                    if not nxt_list:
                        break
                    cur_missed_dt = nxt_list[0]

                if missed_count_for_rule > 0:
                    missed_summaries.append(
                        f"- `[{rid}]` **{r['message']}** ({missed_count_for_rule}x terlewat, jadwal awal {format_local(fire_dt)})"
                    )
                # If the latest occurrence after catching up is within <= 60m of now_utc, fire it!
                if cur_missed_dt <= now_utc and (now_utc - cur_missed_dt).total_seconds() <= 3600:
                    m_str = utc_to_str(cur_missed_dt)
                    _, ins = await db.upsert_occurrence(rid, m_str, status="fired", fired_at=now_str)
                    if ins:
                        mins_late = int((now_utc - cur_missed_dt).total_seconds() // 60)
                        txt = _format_canned_choice(reminder_pool, REMINDER_CANNED, msg=r["message"])
                        if mins_late > 2:
                            txt = f"⚠️ *[Terlambat {mins_late} menit]*\n{txt}"
                        await db.enqueue_outbox(platform=plat, target_id=target, content=txt)
                        stats["fired"] += 1
                    fire_dt = cur_missed_dt
                else:
                    fire_dt = now_utc

            # Advance schedule to next occurrence or mark completed if 'once'
            if rule.freq == "once":
                await db.set_schedule_status(rid, "completed")
            else:
                next_list = compute_next_occurrences(rule, max(fire_dt, now_utc), limit=1)
                if next_list:
                    await db.set_schedule_status(rid, "active", next_fire_at=utc_to_str(next_list[0]))
                else:
                    await db.set_schedule_status(rid, "completed")

    # Send consolidated missed summary if any (FR-S9)
    if missed_summaries:
        tail_note = f"Jadwal berikutnya telah diperbarui oleh {p_name}."
        summary_msg = (
            "📋 **Ringkasan Jadwal Terlewat (Saat Sistem Mati > 60 Menit):**\n"
            + "\n".join(missed_summaries)
            + f"\n\n{tail_note}"
        )
        await db.enqueue_outbox(platform=default_plat, target_id=default_target, content=summary_msg)

    # 3. Evaluate Active Snoozed & Nag Occurrences (FR-S10, FR-S11)
    active_occs = await db.get_active_occurrences_for_snooze_or_done()
    for occ in active_occs:
        plat = occ.get("delivery_platform") or default_plat
        target = occ.get("user_id") if (occ.get("user_id") and occ.get("user_id") != "owner") else default_target

        # 3a. Snoozed item due
        if occ["status"] == "snoozed" and occ.get("snooze_until"):
            snz_dt = utc_from_str(occ["snooze_until"])
            if snz_dt <= now_utc:
                conn = await db.get_db()
                try:
                    await conn.execute(
                        "UPDATE reminder_occurrences SET status='fired', snooze_until=NULL, last_nag_at=? WHERE occurrence_id=?",
                        (now_str, occ["occurrence_id"])
                    )
                    await conn.commit()
                finally:
                    await conn.close()
                msg_snz = f"**Snooze Selesai [`#{occ['reminder_id']}`] ({p_name}):** Waktunya **{occ['message']}** sekarang."
                await db.enqueue_outbox(platform=plat, target_id=target, content=msg_snz)
                stats["snooze_fired"] += 1
            continue

        # 3b. Nag item repeating
        if occ["status"] == "fired" and occ.get("kind") == "nag":
            nag_cnt = int(occ.get("nag_count") or 0)
            nag_max = int(occ.get("nag_max") or 6)
            if nag_cnt >= nag_max:
                await db.ack_occurrence_done(occ["occurrence_id"])
                continue

            base_interval_min = int(occ.get("nag_interval_min") or 10)
            # Stretch nag interval 2x during Busy Mode (PRD Section 12 decision)
            effective_interval_min = base_interval_min * 2 if busy_state["active"] else base_interval_min
            last_nag_str = occ.get("last_nag_at") or occ.get("fired_at") or occ["scheduled_at"]
            last_nag_dt = utc_from_str(last_nag_str)

            if (now_utc - last_nag_dt).total_seconds() >= effective_interval_min * 60:
                new_cnt = nag_cnt + 1
                max_reached = new_cnt >= nag_max
                await db.increment_occurrence_nag(occ["occurrence_id"], now_str, max_reached=max_reached)
                nag_text = (
                    f"**Nag Pengingat ({new_cnt}/{nag_max}) [`#{occ['reminder_id']}`] ({p_name}):** "
                    f"**{occ['message']}** belum dikonfirmasi. "
                    f"*(Ketik `{PREFIX}done {occ['reminder_id']}` jika sudah selesai)*"
                )
                await db.enqueue_outbox(platform=plat, target_id=target, content=nag_text)
                stats["nagged"] += 1

    return stats

async def load_pending_reminders():
    await evaluate_schedules_tick()

# ==========================================
# BUSY MODE, CALENDAR AUTO-SYNC & JEALOUSY
# ==========================================
async def load_busy_state():
    if await db.get_state("busy_active", "0") != "1":
        return
    until_str = await db.get_state("busy_until")
    if until_str:
        until_utc = utc_from_str(until_str)
        if until_utc <= datetime.datetime.now(datetime.timezone.utc):
            await db.set_state("busy_active", "0")
            return
        busy_state["until"] = until_utc
    busy_state["active"] = True
    busy_state["message"] = await db.get_state("busy_message", "sibuk") or "sibuk"

async def expire_busy_mode():
    busy_state.update({"active": False, "message": "", "until": None})
    await db.set_state("busy_active", "0")
    platform, target_id = await get_owner_active_target()
    active_persona = await db.get_active_persona()
    p_slug = (active_persona.get("slug") or "assistant").strip().lower() or "assistant"
    p_name = active_persona.get("display_name") or BOT_NAME
    msg = f"[{p_name}] Busy Mode selesai. Notifikasi normal kembali aktif."
    await db.enqueue_outbox(platform=platform, target_id=target_id, content=msg)

async def sync_calendar_focus_to_busy_mode():
    if busy_state["active"] or await is_sleeping():
        return
    _, active_focus = await fetch_today_calendar_events_and_active_focus()
    if active_focus:
        ev_title, end_dt_utc = active_focus
        busy_msg = f"fokus ({ev_title})"
        busy_state.update({"active": True, "message": busy_msg, "until": end_dt_utc})
        await db.set_state("busy_active", "1")
        await db.set_state("busy_message", busy_msg)
        await db.set_state("busy_until", end_dt_utc.strftime("%Y-%m-%d %H:%M:%S"))
        platform, target_id = await get_owner_active_target()
        active_persona = await db.get_active_persona()
        p_slug = (active_persona.get("slug") or "assistant").strip().lower() or "assistant"
        p_name = active_persona.get("display_name") or BOT_NAME
        content = f"**Auto-Focus Sync ({p_name}):** Agenda kalender **{ev_title}** terdeteksi sampai {format_local(end_dt_utc)}. Busy Mode diaktifkan otomatis."
        await db.enqueue_outbox(platform=platform, target_id=target_id, content=content)

async def check_jealousy():
    if await is_sleeping():
        return
    last_seen_str = await db.get_state("owner_last_seen")
    if not last_seen_str:
        return
    try:
        last_seen = utc_from_str(last_seen_str)
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        gap_hours = (now_utc - last_seen).total_seconds() / 3600
        if gap_hours < JEALOUSY_THRESHOLD_HOURS:
            return
        sent_str = await db.get_state("jealousy_sent_at")
        if sent_str:
            sent_at = utc_from_str(sent_str)
            if (now_utc - sent_at).total_seconds() < JEALOUSY_THRESHOLD_HOURS * 3600:
                return
        active_persona = await db.get_active_persona()
        p_slug = (active_persona.get("slug") or "assistant").strip().lower() or "assistant"
        idle_pool = active_persona.get("idle_canned") or []
        if not idle_pool:
            return
        text = _format_canned_choice(idle_pool, IDLE_CANNED, hours=str(int(gap_hours)))
        platform, target_id = await get_owner_active_target()
        await db.enqueue_outbox(platform=platform, target_id=target_id, content=text)
        await db.set_state("jealousy_sent_at", now_utc.strftime("%Y-%m-%d %H:%M:%S"))
    except Exception:
        traceback.print_exc()

# ==========================================
# MORNING EXECUTIVE BRIEFING & PROACTIVE ROUTINE
# ==========================================
async def trigger_morning_executive_briefing():
    if await is_sleeping():
        return
    try:
        active_persona = await db.get_active_persona()
        p_slug = (active_persona.get("slug") or "assistant").strip().lower() or "assistant"
        p_prompt = active_persona.get("owner_prompt") or DEFAULT_OWNER_PROMPT
        p_fallback = active_persona.get("fallback_reply") or "Selamat pagi. Jangan lupa sarapan dan cek jadwal hari ini."

        agenda_lines, _ = await fetch_today_calendar_events_and_active_focus()
        unread_cnt = await count_unread_emails()
        todos = await db.list_todos(include_done=False)
        schedules = await db.list_schedules_v2(include_all=False)
        hw = get_system_metrics()

        brief_lines = ["**RINGKASAN EKSEKUTIF PAGI**"]
        if agenda_lines:
            brief_lines.append("**Agenda Google Calendar Hari Ini:**\n" + "\n".join(agenda_lines[:5]))
        else:
            brief_lines.append("**Agenda Google Calendar:** Kosong / bebas hari ini.")

        if schedules:
            rem_lines = []
            for r in schedules[:4]:
                nf = r.get("next_fire_at") or r.get("remind_at")
                rem_lines.append(f"- `[{r['id']}]` ({r.get('kind','reminder')}) {format_local(utc_from_str(nf))}: {r['message']}")
            brief_lines.append("**Jadwal & Pengingat Aktif:**\n" + "\n".join(rem_lines))

        if todos:
            top_todos = [f"- [{t['priority']}] {t['title']} ({t['project']})" for t in todos[:4]]
            brief_lines.append("**Fokus Todo Prioritas:**\n" + "\n".join(top_todos))

        if unread_cnt > 0:
            brief_lines.append(f"**Gmail:** Ada **{unread_cnt} email baru** yang belum dibaca.")

        temp_str = f"{hw['temp_celsius']}°C" if hw["temp_celsius"] else "N/A"
        brief_lines.append(f"**Kondisi Host Server:** CPU {hw['cpu_percent']}%, RAM {hw['ram_percent']}%, Suhu {temp_str}.")

        structured_card = "\n\n".join(brief_lines)
        prompt = (
            "[INSTRUKSI SISTEM UNTUK PROAKTIF MESSAGE: Saat ini jam 7 pagi. Sapa Owner singkat 1-2 kalimat "
            "sesuai kepribadian dan gaya bicaramu, ingatkan sarapan, serta beri pengantar ringkas sebelum daftar agenda.] [MODE: SHORT]"
        )
        reply, truncated = await llm_provider.generate(
            system_instruction=p_prompt,
            history=[],
            user_prompt=prompt,
            max_output_tokens=PROACTIVE_MAX_TOKENS
        )
        greeting = strip_mode_tag(cut_to_sentence(reply) if (reply and truncated) else (reply or p_fallback))
        full_msg = f"{greeting}\n\n{structured_card}"

        platform, target_id = await get_owner_active_target()
        owner_principal = await db.resolve_principal(platform, target_id)
        await db.save_message(
            principal_id=owner_principal["principal_id"],
            role="model",
            content=full_msg,
            platform=platform,
            channel_id="dm",
            global_owner_id=GLOBAL_OWNER_ID,
            source_trust="owner",
            persona_slug=p_slug,
        )
        await db.enqueue_outbox(platform=platform, target_id=target_id, content=full_msg)
    except Exception:
        traceback.print_exc()

async def trigger_proactive(instruction: str):
    if await is_sleeping():
        return
    try:
        active_persona = await db.get_active_persona()
        p_slug = (active_persona.get("slug") or "assistant").strip().lower() or "assistant"
        p_prompt = active_persona.get("owner_prompt") or DEFAULT_OWNER_PROMPT

        prompt = f"[INSTRUKSI SISTEM UNTUK PROAKTIF MESSAGE: {instruction}] [MODE: SHORT]"
        reply, truncated = await llm_provider.generate(
            system_instruction=p_prompt,
            history=[],
            user_prompt=prompt,
            max_output_tokens=PROACTIVE_MAX_TOKENS
        )
        if reply:
            text = strip_mode_tag(cut_to_sentence(reply) if truncated else reply)
            platform, target_id = await get_owner_active_target()
            owner_principal = await db.resolve_principal(platform, target_id)
            await db.save_message(
                principal_id=owner_principal["principal_id"],
                role="model",
                content=text,
                platform=platform,
                channel_id="dm",
                global_owner_id=GLOBAL_OWNER_ID,
                source_trust="owner",
                persona_slug=p_slug,
            )
            await db.enqueue_outbox(platform=platform, target_id=target_id, content=text)
    except Exception:
        traceback.print_exc()

_last_minute_ran: Optional[str] = None

async def proactive_tick():
    global _last_minute_ran
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    now_wib = now_utc.astimezone(LOCAL_TZ)

    # 1. Always evaluate Phase 7a Schedules & Nags every 30s tick (FR-S7)
    if not await is_sleeping():
        await evaluate_schedules_tick(now_utc)

    if busy_state["active"] and busy_state["until"]:
        if now_utc >= busy_state["until"]:
            await expire_busy_mode()

    # 2. Once-per-minute routines
    cur_min_key = now_wib.strftime("%Y-%m-%d %H:%M")
    if _last_minute_ran == cur_min_key:
        return
    _last_minute_ran = cur_min_key

    if now_wib.hour == 0 and now_wib.minute == 5:
        try:
            from scripts.backup_db import create_encrypted_backup
            out_path = await asyncio.to_thread(create_encrypted_backup, 7)
            await db.write_audit_log("scheduler", "daily_db_backup", os.path.basename(out_path), {})
        except Exception as e:
            print(f"[AUTO-BACKUP ERROR] {e}")

    if now_wib.hour == 7 and now_wib.minute == 0:
        await trigger_morning_executive_briefing()
    elif now_wib.hour == 23 and now_wib.minute == 0:
        await trigger_proactive(
            f"Saat ini jam 11 malam. Ingatkan {OWNER_NAME} untuk segera beristirahat dengan nada yang sesuai kepribadianmu. Singkat, 1-2 kalimat."
        )

    if now_wib.minute % 5 == 0:
        await sync_calendar_focus_to_busy_mode()

    if now_wib.minute % 30 == 0:
        await check_jealousy()
        await check_unread_important_emails()
        await check_finance_recurring_and_budgets()


async def check_unread_important_emails():
    """Notifies Owner once per unread primary email that asks for action or looks important."""
    if await is_sleeping():
        return
    try:
        emails = await fetch_unread_primary_emails(max_results=5)
        if not emails:
            return
        raw_seen = await db.get_state("seen_triage_email_ids", "[]")
        try:
            seen_ids = json.loads(raw_seen or "[]")
            if not isinstance(seen_ids, list):
                seen_ids = []
        except Exception:
            seen_ids = []

        new_alerts = []
        urgent_kw = ("urgent", "penting", "tagihan", "invoice", "deadline", "batas", "payment", "peringatan", "error")
        for em in emails:
            eid = em.get("id")
            if not eid or eid in seen_ids:
                continue
            seen_ids.append(eid)
            subj_low = (em.get("subject") or "").lower()
            sum_low = (em.get("summary") or "").lower()
            if em.get("ada_permintaan_aksi") or any(k in subj_low or k in sum_low for k in urgent_kw):
                new_alerts.append(em)

        await db.set_state("seen_triage_email_ids", json.dumps(seen_ids[-60:]))
        if not new_alerts:
            return

        platform, target_id = await get_owner_active_target()
        lines = ["**📬 Email Penting Masuk (Triage):**"]
        for em in new_alerts[:3]:
            inj = " *(⚠️ terdeteksi teks mencurigakan)*" if em.get("indikasi_injeksi") else ""
            lines.append(f"• **{em['subject']}** *(dari {em['from']})*{inj}\n  {em['summary']}")
        lines.append("\nBalas di chat jika ingin saya buatkan preview balasan untuk dikirim.")
        await db.enqueue_outbox(platform=platform, target_id=target_id, content="\n".join(lines))
    except Exception:
        traceback.print_exc()


async def check_finance_recurring_and_budgets():
    """Processes due monthly recurring transactions and alerts if budgets cross warning threshold."""
    try:
        from core.config import FEATURE_FINANCE
        if not FEATURE_FINANCE:
            return
        import core.finance_engine as fin
        processed = await fin.run_due_recurring_bills()
        if processed:
            platform, target_id = await get_owner_active_target()
            lines = ["**💳 Tagihan / Transaksi Berulang Jatuh Tempo:**"]
            for item in processed:
                rec = item["rec"]
                status_txt = "Otomatis dicatat ke ledger" if item.get("auto_posted") else "Menunggu pencatatan manual"
                lines.append(f"• **{rec['title']}** ({fin.format_idr(int(rec['amount_idr']))}) — {status_txt}")
            await db.enqueue_outbox(platform=platform, target_id=target_id, content="\n".join(lines))

        now_local = datetime.datetime.now(LOCAL_TZ)
        today_key = now_local.strftime("%Y-%m-%d")
        budgets = await fin.list_budgets_with_usage("ini")
        alerts = [b for b in budgets if b["status"] in ("warn", "over")]
        if alerts and await db.get_state("fin_budget_alert_day", "") != today_key:
            await db.set_state("fin_budget_alert_day", today_key)
            platform, target_id = await get_owner_active_target()
            lines = ["**⚠️ Peringatan Budget Keuangan Bulan Ini:**"]
            for b in alerts[:5]:
                tag = "MELEBIHI BATAS" if b["status"] == "over" else f"Mencapai {b['used_pct']}%"
                lines.append(f"• **{b['category_name']}**: {b['spent_formatted']} / {b['limit_formatted']} (*{tag}*)")
            await db.enqueue_outbox(platform=platform, target_id=target_id, content="\n".join(lines))
    except Exception:
        traceback.print_exc()

async def start_scheduler():
    await load_busy_state()
    await load_pending_reminders()
    scheduler.add_job(proactive_tick, "interval", seconds=30, id="mpb_proactive_tick", replace_existing=True)
    scheduler.start()
    print("-> APScheduler Fase 7a (30s Tick, Recurrence Engine, Catch-Up & Nag) Berjalan.")

def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown(wait=False)
