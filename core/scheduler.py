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


def _persona_system_copy(
    persona: Optional[Dict[str, Any]],
    event_key: str,
    **kwargs: Any,
) -> str:
    p = persona or {}
    slug = str(p.get("slug") or "assistant").strip().lower() or "assistant"
    name = str(p.get("display_name") or BOT_NAME).strip()
    cmd_pref = kwargs.get("prefix", PREFIX)
    if slug == "coach":
        bank = {
            "missed_tail": f"Jadwal berikutnya sudah kutata ulang, {OWNER_NAME}. Ayo lanjutkan progresmu!",
            "snooze": f"⏰ **Snooze Selesai [`#{kwargs.get('rid', '')}`]:** Waktunya eksekusi **{kwargs.get('msg', '')}** sekarang, {OWNER_NAME}!",
            "nag": f"🔔 **Pengingat ({kwargs.get('cnt', 1)}/{kwargs.get('nag_max', 6)}) [`#{kwargs.get('rid', '')}`]:** **{kwargs.get('msg', '')}** masih menunggu aksimu! *(Ketik `{cmd_pref}done {kwargs.get('rid', '')}` jika tuntas)*",
            "busy_expired": f"Sesi fokus berakhir, {OWNER_NAME}. Notifikasi kembali aktif — yuk cek prioritas berikutnya.",
            "auto_focus": f"📅 **Auto-Focus Sync:** Kalender mencatat **{kwargs.get('title', '')}** hingga {kwargs.get('end_local', '')}. Mode fokus aktif agar progresmu terjaga.",
        }
    elif slug == "engineer":
        bank = {
            "missed_tail": "Next occurrence schedule recalculated.",
            "snooze": f"⏰ **[Snooze Due #{kwargs.get('rid', '')}]** Eksekusi terjadwal: **{kwargs.get('msg', '')}**.",
            "nag": f"🔔 **[Nag {kwargs.get('cnt', 1)}/{kwargs.get('nag_max', 6)} #{kwargs.get('rid', '')}]** **{kwargs.get('msg', '')}** belum dikonfirmasi. *(Ketik `{cmd_pref}done {kwargs.get('rid', '')}`)*",
            "busy_expired": "Busy Mode berakhir. Normal alert delivery resumed.",
            "auto_focus": f"📅 **Auto-Focus Sync:** Event kalender **{kwargs.get('title', '')}** aktif hingga {kwargs.get('end_local', '')}. Busy Mode enabled.",
        }
    else:
        bank = {
            "missed_tail": f"Jadwal berikutnya telah diperbarui oleh {name}.",
            "snooze": f"⏰ **Snooze Selesai [`#{kwargs.get('rid', '')}`]:** {OWNER_NAME}, waktunya **{kwargs.get('msg', '')}** sekarang.",
            "nag": f"🔔 **Pengingat ({kwargs.get('cnt', 1)}/{kwargs.get('nag_max', 6)}) [`#{kwargs.get('rid', '')}`]:** **{kwargs.get('msg', '')}** belum dikonfirmasi. *(Ketik `{cmd_pref}done {kwargs.get('rid', '')}` jika selesai)*",
            "busy_expired": f"Busy Mode selesai. {name} kembali memantau pesan dan pengingat untuk {OWNER_NAME}.",
            "auto_focus": f"📅 **Auto-Focus Sync:** Terdeteksi jadwal **{kwargs.get('title', '')}** sampai {kwargs.get('end_local', '')}. Busy Mode diaktifkan otomatis.",
        }
    return bank.get(event_key, "")


# ==========================================
# PHASE 7a DETERMINISTIC SCHEDULER TICK & CATCH-UP (FR-S7, FR-S9, FR-S11, FR-S12)
# ==========================================
async def _get_any_owner_principal_id() -> Optional[int]:
    conn = await db.get_db()
    try:
        async with conn.execute(
            "SELECT principal_id FROM principals WHERE global_owner_id=? AND revoked_at IS NULL ORDER BY principal_id ASC LIMIT 1",
            (GLOBAL_OWNER_ID,),
        ) as cur:
            row = await cur.fetchone()
            return int(row["principal_id"]) if row else None
    finally:
        await conn.close()


async def _dispatch_scheduled_reminder(
    plat: str,
    target: str,
    title: str,
    content: str,
    persona_slug: str,
    reminder_id: Optional[int] = None,
):
    outbox_id = await db.enqueue_outbox(
        platform=plat,
        target_id=target,
        content=content,
        meta={
            "popup": True,
            "kind": "reminder",
            "title": title,
            "reminder_id": reminder_id,
        },
        publish_sse=False,
    )
    try:
        pid = await _get_any_owner_principal_id()
        if pid is not None:
            await db.save_message(
                principal_id=pid,
                role="model",
                content=content,
                platform="scheduler",
                channel_id="scheduler",
                global_owner_id=GLOBAL_OWNER_ID,
                source_trust="owner",
                persona_slug=persona_slug,
            )
    except Exception:
        pass
    try:
        from core.mobile_push import emit_mobile_push
        await emit_mobile_push(
            event_type="reminder",
            title=title,
            body=content,
            reminder_id=reminder_id,
            extra={"outbox_id": outbox_id},
        )
    except Exception:
        pass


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
                await _dispatch_scheduled_reminder(plat, target, r["message"], lead_msg, p_slug, reminder_id=rid)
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
                    await _dispatch_scheduled_reminder(plat, target, r["message"], base_text, p_slug, reminder_id=rid)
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
                        await _dispatch_scheduled_reminder(plat, target, r["message"], txt, p_slug, reminder_id=rid)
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
        tail_note = _persona_system_copy(active_persona, "missed_tail")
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
                msg_snz = _persona_system_copy(
                    active_persona,
                    "snooze",
                    rid=occ["reminder_id"],
                    msg=occ["message"],
                )
                await _dispatch_scheduled_reminder(plat, target, occ["message"], msg_snz, p_slug, reminder_id=int(occ["reminder_id"]))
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
                nag_text = _persona_system_copy(
                    active_persona,
                    "nag",
                    cnt=new_cnt,
                    nag_max=nag_max,
                    rid=occ["reminder_id"],
                    msg=occ["message"],
                )
                await _dispatch_scheduled_reminder(plat, target, f"Nag: {occ['message']}", nag_text, p_slug, reminder_id=int(occ["reminder_id"]))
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
    msg = _persona_system_copy(active_persona, "busy_expired")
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
        content = _persona_system_copy(
            active_persona,
            "auto_focus",
            title=ev_title,
            end_local=format_local(end_dt_utc),
        )
        await db.enqueue_outbox(platform=platform, target_id=target_id, content=content)

async def _build_executive_briefing_card() -> str:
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
    return "\n\n".join(brief_lines)


def _render_proactive_context(template: str, gap_hours: Optional[float]) -> str:
    hours_val = str(max(1, int(round(gap_hours)))) if gap_hours is not None else "beberapa"
    res = (template or "").strip()
    if "{hours}" in res:
        res = res.replace("{hours}", hours_val)
    return res


async def execute_proactive_rule_dict(
    rule: Dict[str, Any],
    gap_hours: Optional[float] = None,
    force_test: bool = False,
) -> Dict[str, Any]:
    if not force_test and await is_sleeping():
        return {"status": "skipped", "reason": "sleep_mode"}

    active_persona = await db.get_active_persona()
    p_slug = (active_persona.get("slug") or "assistant").strip().lower() or "assistant"
    p_prompt = active_persona.get("owner_prompt") or DEFAULT_OWNER_PROMPT
    p_fallback = active_persona.get("fallback_reply") or "Selamat beraktivitas. Jangan lupa jaga kesehatan."

    eff_gap = gap_hours
    if eff_gap is None and rule.get("trigger_type") == "idle":
        eff_gap = float(rule.get("idle_hours") or JEALOUSY_THRESHOLD_HOURS)

    card = ""
    if rule.get("include_briefing_card"):
        try:
            card = await _build_executive_briefing_card()
        except Exception:
            traceback.print_exc()

    rendered_ctx = _render_proactive_context(rule.get("context_prompt") or "", eff_gap)
    if card:
        prompt = (
            f"[INSTRUKSI SISTEM UNTUK PROAKTIF MESSAGE ({OWNER_NAME}): {rendered_ctx}]\n"
            f"[ATURAN KETAT ANTI-HALUSINASI: Sapa {OWNER_NAME} singkat 1-3 kalimat sesuai kepribadianmu dan HANYA rujuk fakta yang benar-benar ada di dalam <data_asli_hari_ini> di bawah. "
            f"DILARANG KERAS mengarang jadwal, pertemuan, email, tugas, atau kejadian fiktif yang tidak tertulis di data. "
            f"Jika kalender, jadwal, dan todo kosong, katakan hari ini senggang/kosong.]\n"
            f"<data_asli_hari_ini>\n{card}\n</data_asli_hari_ini>\n[MODE: SHORT]"
        )
    else:
        prompt = (
            f"[INSTRUKSI SISTEM UNTUK PROAKTIF MESSAGE ({OWNER_NAME}): {rendered_ctx}] "
            f"(Catatan fakta: JANGAN mengarang jadwal kalender, pertemuan, tugas, atau email palsu. Fokus hanya pada konteks di atas.) [MODE: SHORT]"
        )

    reply_text = ""
    try:
        reply, truncated = await llm_provider.generate(
            system_instruction=p_prompt,
            history=[],
            user_prompt=prompt,
            max_output_tokens=PROACTIVE_MAX_TOKENS,
        )
        if reply:
            reply_text = strip_mode_tag(cut_to_sentence(reply) if truncated else reply).strip()
    except Exception:
        traceback.print_exc()

    if not reply_text:
        if rule.get("trigger_type") == "idle":
            idle_pool = active_persona.get("idle_canned") or IDLE_CANNED
            reply_text = _format_canned_choice(
                idle_pool,
                IDLE_CANNED,
                hours=str(max(1, int(round(eff_gap or 6)))),
            )
        else:
            reply_text = p_fallback

    full_msg = f"{reply_text}\n\n{card}" if card else reply_text
    push_body = full_msg if card else reply_text
    bot_display_name = str(active_persona.get("display_name") or "").strip() or BOT_NAME
    effective_title = str(rule.get("popup_title") or "").strip() or bot_display_name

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
    outbox_id = await db.enqueue_outbox(
        platform=platform,
        target_id=target_id,
        content=full_msg,
        meta={
            "popup": True,
            "kind": "proactive_ai",
            "title": effective_title,
            "rule_id": rule.get("rule_id"),
        },
        publish_sse=False,
    )
    try:
        from core.mobile_push import emit_mobile_push
        await emit_mobile_push(
            event_type="proactive_popup",
            title=effective_title,
            body=push_body,
            extra={
                "outbox_id": outbox_id,
                "popup": True,
                "kind": "proactive_ai",
                "rule_id": rule.get("rule_id"),
            },
        )
    except Exception:
        pass

    if not force_test and rule.get("rule_id") is not None:
        await db.mark_proactive_rule_fired(int(rule["rule_id"]))

    return {
        "status": "sent",
        "rule_id": rule.get("rule_id"),
        "outbox_id": outbox_id,
        "title": effective_title,
        "message": full_msg,
    }


async def execute_proactive_rule_by_id(rule_id: int, force_test: bool = True) -> Optional[Dict[str, Any]]:
    rule = await db.get_proactive_rule(int(rule_id))
    if not rule:
        return None
    return await execute_proactive_rule_dict(rule, force_test=force_test)


def _is_in_quiet_window(now_local: datetime.datetime, settings: Dict[str, Any]) -> bool:
    if not settings.get("quiet_enabled"):
        return False
    start = str(settings.get("quiet_start") or "23:00")
    end = str(settings.get("quiet_end") or "06:00")
    if start == end:
        return False
    cur = now_local.strftime("%H:%M")
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


async def evaluate_proactive_rules_tick(now_utc: Optional[datetime.datetime] = None) -> int:
    now_utc = now_utc or datetime.datetime.now(datetime.timezone.utc)
    now_local = now_utc.astimezone(LOCAL_TZ)
    settings = await db.get_proactive_settings()
    if settings.get("respect_sleep_mode", True) and await is_sleeping():
        return 0
    if _is_in_quiet_window(now_local, settings):
        return 0
    cur_hhmm = now_local.strftime("%H:%M")
    cur_date_min = now_local.strftime("%Y-%m-%d %H:%M")
    cur_weekday = now_local.weekday()

    rules = await db.list_proactive_rules()
    last_seen_str = await db.get_state("owner_last_seen")
    last_seen_dt: Optional[datetime.datetime] = None
    if last_seen_str:
        try:
            last_seen_dt = utc_from_str(last_seen_str)
        except Exception:
            last_seen_dt = None

    fired_count = 0
    for rule in rules:
        if not rule.get("enabled"):
            continue
        try:
            if rule.get("trigger_type") == "schedule":
                if (rule.get("time_hhmm") or "") != cur_hhmm:
                    continue
                wds = rule.get("weekdays") or []
                if wds and cur_weekday not in wds:
                    continue
                lf = rule.get("last_fired_at")
                if lf:
                    try:
                        if utc_from_str(lf).astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M") == cur_date_min:
                            continue
                    except Exception:
                        pass
                await execute_proactive_rule_dict(rule, force_test=False)
                fired_count += 1

            elif rule.get("trigger_type") == "idle":
                if not last_seen_dt:
                    continue
                threshold_h = float(rule.get("idle_hours") or JEALOUSY_THRESHOLD_HOURS)
                gap_hours = (now_utc - last_seen_dt).total_seconds() / 3600.0
                if gap_hours < threshold_h:
                    continue
                lf = rule.get("last_fired_at")
                if lf:
                    try:
                        lf_dt = utc_from_str(lf)
                        if (now_utc - lf_dt).total_seconds() < threshold_h * 3600.0:
                            continue
                    except Exception:
                        pass
                await execute_proactive_rule_dict(rule, gap_hours=gap_hours, force_test=False)
                fired_count += 1
        except Exception:
            traceback.print_exc()

    return fired_count


async def check_jealousy():
    if await is_sleeping():
        return
    active_persona = await db.get_active_persona()
    if not (active_persona.get("idle_canned") or []):
        return
    rules = await db.list_proactive_rules()
    for r in rules:
        if r.get("slug") == "builtin_idle_checkin" and r.get("enabled"):
            await execute_proactive_rule_dict(r, force_test=False)
            return


# ==========================================
# MORNING EXECUTIVE BRIEFING & PROACTIVE ROUTINE
# ==========================================
async def trigger_morning_executive_briefing():
    if await is_sleeping():
        return
    rules = await db.list_proactive_rules()
    for r in rules:
        if r.get("slug") == "builtin_morning_briefing":
            await execute_proactive_rule_dict(r, force_test=False)
            return


async def trigger_proactive(instruction: str):
    if await is_sleeping():
        return
    await execute_proactive_rule_dict(
        {
            "rule_id": None,
            "name": f"{BOT_NAME} Check-in",
            "trigger_type": "schedule",
            "context_prompt": instruction,
            "include_briefing_card": False,
        },
        force_test=True,
    )

_last_minute_ran: Optional[str] = None
_adapter_last_poll_ts: Dict[str, float] = {}
_health_alert_last_ts: Dict[str, float] = {}
HEALTH_ALERT_COOLDOWN_SEC = 3600


def record_adapter_heartbeat(platform: str) -> None:
    plat = (platform or "").strip().lower()
    if plat in ("discord", "telegram"):
        _adapter_last_poll_ts[plat] = datetime.datetime.now(datetime.timezone.utc).timestamp()


async def check_system_health_alerts(now_utc: Optional[datetime.datetime] = None) -> int:
    """Detects MQTT, adapter heartbeat, or LLM errors and emits rate-limited self-alerts."""
    if await is_sleeping():
        return 0
    now_utc = now_utc or datetime.datetime.now(datetime.timezone.utc)
    now_ts = now_utc.timestamp()
    issues: List[Tuple[str, str]] = []

    try:
        from core.mqtt_service import mqtt_service
        st = mqtt_service.get_runtime_status()
        if st.get("last_error") and st.get("status") != "connected":
            issues.append(("mqtt_error", f"MQTT broker terputus: {str(st['last_error'])[:160]}"))
    except Exception:
        pass

    if getattr(llm_provider, "last_error", ""):
        issues.append(("llm_error", f"LLM terakhir bermasalah: {str(llm_provider.last_error)[:160]}"))

    now_real_ts = datetime.datetime.now(datetime.timezone.utc).timestamp()
    for plat, last_ts in list(_adapter_last_poll_ts.items()):
        gap = now_real_ts - last_ts
        if gap > 180:
            issues.append((f"adapter_{plat}_stale", f"Adapter {plat.capitalize()} tidak melakukan polling selama {int(gap)} detik."))

    sent = 0
    for key, msg in issues:
        prev = _health_alert_last_ts.get(key, 0.0)
        if (now_ts - prev) < HEALTH_ALERT_COOLDOWN_SEC:
            continue
        _health_alert_last_ts[key] = now_ts
        await db.enqueue_outbox(
            platform="all",
            target_id=DISCORD_OWNER_ID,
            content=f"[Kesehatan Sistem {BOT_NAME}] {msg}",
            meta={
                "kind": "system_health",
                "title": f"{BOT_NAME} • Peringatan Sistem",
                "popup": True,
                "issue_key": key,
            },
        )
        sent += 1
    return sent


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

    await evaluate_proactive_rules_tick(now_utc)

    if now_wib.minute % 5 == 0:
        await sync_calendar_focus_to_busy_mode()
        await check_system_health_alerts(now_utc)

    if now_wib.minute % 30 == 0:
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
        try:
            from core.automations import evaluate_email_triggers
            await evaluate_email_triggers(emails)
        except Exception as auto_em_err:
            print(f"[AUTOMATION EMAIL WARN] {auto_em_err}")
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
