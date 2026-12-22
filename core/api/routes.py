import os
import re
import time
import json
import hmac
import base64
import hashlib
import secrets
import asyncio
import datetime
import traceback
from typing import List, Tuple, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import core.database as db
from core.config import (
    BOT_NAME, OWNER_NAME, PREFIX, TZ_LABEL,
    GLOBAL_OWNER_ID, ADAPTER_SERVICE_TOKEN, ADAPTER_SHARED_SECRET,
    LOCAL_TZ, DISCORD_OWNER_ID,
    STRANGER_HISTORY_LIMIT, STRANGER_MAX_INPUT_CHARS,
    STRANGER_MAX_OUTPUT_TOKENS, STRANGER_MAX_REPLY_CHARS, STRANGER_COOLDOWN_SEC
)
from core.security import sanitize
from core.persona import (
    DEFAULT_OWNER_PROMPT, STRANGER_CANNED, BUSY_CANNED, ERROR_MESSAGES,
    build_stranger_system_prompt
)
from core.llm import (
    llm_provider, extract_code_attachment, strip_mode_tag,
    cut_to_sentence, trim_reply, get_system_metrics,
    update_rolling_summary_if_needed, sanitize_social_chat_text
)
from core.scheduler import (
    busy_state, is_sleeping, set_sleeping, parse_time_input,
    format_local, utc_from_str, utc_to_str, trigger_morning_executive_briefing,
    record_adapter_heartbeat,
)
from core.agent import run_owner_agent_turn, stream_owner_agent_turn, process_approval_decision
from core.memory_worker import wake_memory_worker
from core.ui_sandbox import (
    SUPPORTED_UI_PLATFORMS,
    UI_WIDGET_PROMPT_INSTRUCTIONS,
    extract_ui_widgets,
    strip_ui_for_non_supporting_platform,
)

COMMAND_PREFIX = PREFIX

router = APIRouter(prefix="/v1", tags=["Core API"])

# ==========================================
# 1. SCHEMAS & MODELS
# ==========================================
class ChatRequest(BaseModel):
    platform: str
    external_id: str
    channel_id: str
    message_id: str
    text: str = ""
    is_dm: bool = True
    is_mentioned: bool = True
    is_reply_or_forwarded: bool = False
    mode: Optional[str] = None
    image_attachments: Optional[List[Dict[str, Any]]] = None

class ChatResponse(BaseModel):
    should_reply: bool = True
    text: str = ""
    attachments: List[Dict[str, Any]] = Field(default_factory=list)
    approval_requests: List[Dict[str, Any]] = Field(default_factory=list)
    ui_widgets: List[Dict[str, Any]] = Field(default_factory=list)
    media_card: Optional[Dict[str, Any]] = None
    mode: str = "CHAT"
    task_id: Optional[str] = None

class PairRequest(BaseModel):
    platform: str
    external_id: str
    code: Optional[str] = None
    pairing_token: Optional[str] = None

class IdentityResolveRequest(BaseModel):
    platform: str
    external_id: str

class AdapterApprovalDecisionRequest(BaseModel):
    decision: str
    payload_hash: str
    decided_by_external_id: Optional[str] = None
    external_id: Optional[str] = None
    platform: str = "discord"
    totp_code: Optional[str] = None

# ==========================================
# 2. HMAC-SHA256 & SI-16 SCOPE AUTH GUARD
# ==========================================
async def verify_service_auth(
    request: Request,
    x_service_token: str = Header(..., alias="X-Service-Token"),
    x_timestamp: str = Header(..., alias="X-Timestamp"),
    x_nonce: str = Header(..., alias="X-Nonce"),
    x_signature: str = Header(..., alias="X-Signature")
) -> Dict[str, Any]:
    if not hmac.compare_digest(x_service_token, ADAPTER_SERVICE_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid service token.")

    try:
        ts_val = float(x_timestamp)
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid timestamp format.")

    if abs(time.time() - ts_val) > 300:
        raise HTTPException(status_code=401, detail="Request timestamp expired (>300s drift).")

    raw_body = await request.body()
    signing_payload = f"{x_timestamp}.{x_nonce}.".encode("utf-8") + raw_body
    expected_sig = hmac.new(
        ADAPTER_SHARED_SECRET.encode("utf-8"),
        signing_payload,
        hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(x_signature, expected_sig):
        raise HTTPException(status_code=401, detail="HMAC signature mismatch.")

    nonce_ok = await db.check_and_record_nonce(x_nonce, ts_val)
    if not nonce_ok:
        raise HTTPException(status_code=401, detail="Replay attack detected: Nonce already used.")

    # SI-16: Service token adapter strictly scoped; forbidden from /v1/reminders/* or /v1/agenda
    req_path = request.url.path
    if req_path.startswith(("/v1/reminders", "/v1/agenda")):
        raise HTTPException(
            status_code=403,
            detail="SI-16 Violation: Adapter token forbidden on reminders/agenda endpoints."
        )

    return {"authenticated": True}

# ==========================================
# 3. LOCAL AGENDA RENDERER
# ==========================================
DEFAULT_AGENDA_EMPTY_TEMPLATE = "📅 **Agenda {label}:** Kosong / tidak ada jadwal terdaftar."
DEFAULT_AGENDA_HEADER_TEMPLATE = "📅 **Agenda & Pengingat — {label}:**"


async def get_agenda_templates() -> Dict[str, str]:
    empty_tpl = (await db.get_state("agenda_empty_template", "") or "").strip() or DEFAULT_AGENDA_EMPTY_TEMPLATE
    header_tpl = (await db.get_state("agenda_header_template", "") or "").strip() or DEFAULT_AGENDA_HEADER_TEMPLATE
    return {
        "empty_template": empty_tpl,
        "header_template": header_tpl,
        "default_empty_template": DEFAULT_AGENDA_EMPTY_TEMPLATE,
        "default_header_template": DEFAULT_AGENDA_HEADER_TEMPLATE,
    }


async def render_local_agenda_text(range_spec: str = "hari ini") -> str:
    from core.schedule_engine import compute_next_occurrences
    from core.scheduler import _load_rule_from_row

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    now_wib = now_utc.astimezone(LOCAL_TZ)
    spec = (range_spec or "hari ini").strip().lower()

    if spec in ("hari ini", "today", ""):
        start_d = now_wib.date()
        end_d = start_d
        label = f"Hari Ini ({start_d.strftime('%d/%m/%Y')})"
    elif spec in ("besok", "tomorrow"):
        start_d = now_wib.date() + datetime.timedelta(days=1)
        end_d = start_d
        label = f"Besok ({start_d.strftime('%d/%m/%Y')})"
    elif spec in ("minggu ini", "pekan ini", "week"):
        start_d = now_wib.date()
        end_d = start_d + datetime.timedelta(days=7)
        label = f"7 Hari ke Depan ({start_d.strftime('%d/%m')} - {end_d.strftime('%d/%m/%Y')})"
    else:
        try:
            start_d = datetime.date.fromisoformat(spec)
            end_d = start_d
            label = f"Tanggal {start_d.strftime('%d/%m/%Y')}"
        except Exception:
            raise ValueError("Rentang agenda tidak valid. Gunakan: `hari ini`, `besok`, `minggu ini`, atau `YYYY-MM-DD`.")

    win_start_utc = datetime.datetime(
        start_d.year, start_d.month, start_d.day, 0, 0, 0, tzinfo=LOCAL_TZ
    ).astimezone(datetime.timezone.utc)
    win_end_utc = datetime.datetime(
        end_d.year, end_d.month, end_d.day, 23, 59, 59, tzinfo=LOCAL_TZ
    ).astimezone(datetime.timezone.utc)

    rows = await db.list_schedules_v2(include_all=False)
    items = []
    for r in rows:
        if r.get("status") != "active":
            continue
        rule = _load_rule_from_row(r)
        occs = compute_next_occurrences(
            rule, win_start_utc - datetime.timedelta(seconds=1), limit=15, include_equal=True
        )
        for dt in occs:
            if win_start_utc <= dt <= win_end_utc:
                dt_local = dt.astimezone(LOCAL_TZ)
                t_str = dt_local.strftime("%d/%m %H:%M")
                if rule.end_time:
                    t_str += f"–{rule.end_time}"
                items.append((dt, f"- `{t_str} {TZ_LABEL}` **[{rule.kind.upper()} #{r['id']}]** {r['message']}"))

    tpls = await get_agenda_templates()
    items.sort(key=lambda x: x[0])
    if not items:
        return tpls["empty_template"].replace("{label}", label)
    header = tpls["header_template"].replace("{label}", label)
    return f"{header}\n" + "\n".join(x[1] for x in items)

# ==========================================
# 4. DETERMINISTIC COMMAND PARSER & ROUTER
# ==========================================
KNOWN_COMMANDS = {
    "help", "status", "stats", "pair", "claim", "remind", "agenda", "snooze", "done",
    "busy", "unbusy", "sleep", "wake", "todo", "done_todo", "briefing", "reset",
    "persona", "send", "video",
}

def _extract_send_remainder(raw_text: str) -> str:
    stripped = (raw_text or "").strip()
    low = stripped.lower()
    if low.startswith(PREFIX.lower()):
        body = stripped[len(PREFIX):].strip()
    elif low.startswith("/"):
        body = stripped[1:].strip()
    else:
        return ""
    return re.sub(r'^send\b\s*', '', body, count=1, flags=re.IGNORECASE)

def _resolve_mqtt_send_target(
    remainder: str, topics: List[Dict[str, Any]]
) -> Tuple[Optional[Dict[str, Any]], str]:
    """
    Matches a registered MQTT topic against the leading segment of `remainder`.
    Supports quoted device names ("Desk Robo" 2) and unquoted longest-prefix matches.
    """
    rem = (remainder or "").strip()
    if not rem:
        return None, ""

    ordered = sorted(
        topics,
        key=lambda t: 1 if t.get("direction") == "publish_actuator" else 0,
        reverse=True,
    )

    quoted = re.match(r'^([\"\'])(.+?)\1(?:\s+(.*))?$', rem, re.DOTALL)
    if quoted:
        ident_q = quoted.group(2).strip().lower()
        payload_q = (quoted.group(3) or "").strip()
        for t in ordered:
            cands_q = {
                str(t.get("topic_id", "")).lower(),
                (t.get("topic_path") or "").strip().lower(),
                (t.get("name") or "").strip().lower(),
            }
            if ident_q and ident_q in cands_q:
                return t, payload_q
        return None, ""

    candidates: List[Tuple[str, int, Dict[str, Any]]] = []
    for t in topics:
        is_pub = 1 if t.get("direction") == "publish_actuator" else 0
        for raw_key in (t.get("name"), t.get("topic_path"), str(t.get("topic_id", ""))):
            k = (raw_key or "").strip()
            if k and k != "0":
                candidates.append((k, is_pub, t))

    candidates.sort(key=lambda item: (len(item[0]), item[1]), reverse=True)
    rem_low = rem.lower()
    for ident, _, t in candidates:
        ident_low = ident.lower()
        if rem_low == ident_low:
            return t, ""
        if rem_low.startswith(ident_low) and rem[len(ident)].isspace():
            return t, rem[len(ident):].strip()

    return None, ""

def parse_command(text: str, is_reply_or_forwarded: bool = False) -> Optional[Tuple[str, List[str]]]:
    """
    Parses deterministic commands starting with `PREFIX` or `/` (FR-I8 & FR-F14: never execute from quoted/forwarded text).
    """
    if not text or is_reply_or_forwarded:
        return None
    stripped = text.strip()
    # Ignore multi-line blockquotes starting with '>'
    if stripped.startswith(">"):
        return None

    low = stripped.lower()
    prefix_len = 0
    if low.startswith(PREFIX.lower()):
        prefix_len = len(PREFIX)
    elif low.startswith("/"):
        prefix_len = 1
    else:
        return None

    body = stripped[prefix_len:].strip()
    if not body:
        return None
    parts = body.split()
    cmd = parts[0].lower()
    args = parts[1:]
    return cmd, args

async def execute_command(
    command: str,
    args: List[str],
    req: ChatRequest,
    principal: Dict[str, Any]
) -> ChatResponse:
    trust = principal.get("trust_level", "stranger")

    # 0. Pairing Redemption (allowed for unpaired accounts with a valid one-time code)
    if command == "claim":
        if not args:
            return ChatResponse(text=f"⚠️ Gunakan: `{PREFIX}claim <kode_pairing>`", mode="COMMAND")
        ok, msg = await db.redeem_pairing_code(args[0], req.platform, str(req.external_id))
        if ok:
            return ChatResponse(text=f"Berhasil: {msg}", mode="COMMAND")
        return ChatResponse(text=f"Gagal: {msg}", mode="COMMAND")

    # 1. Stranger Restriction (Owner-Only Guard)
    if trust != "owner" and command != "reset":
        await db.write_audit_log(
            actor=f"stranger:{req.platform}:{req.external_id}",
            event="unauthorized_command_blocked",
            ref_id=command,
            details={"channel": req.channel_id}
        )
        return ChatResponse(
            text="Akses ditolak. Perintah ini hanya tersedia untuk Owner.",
            mode="COMMAND"
        )

    if command == "reset":
        return ChatResponse(text="Sesi percakapan telah di-reset.", mode="COMMAND")

    # 2. help
    if command == "help":
        help_text = (
            f"**Daftar Perintah {BOT_NAME}**\n"
            f"• `{PREFIX}remind <kalimat natural>` — Buat pengingat / jadwal berulang / agenda / nag\n"
            f"• `{PREFIX}remind list` / `info <id>` / `pause <id>` / `resume <id>` / `del <id>`\n"
            f"• `{PREFIX}agenda [hari ini|besok|minggu ini]` — Lihat agenda terjadwal\n"
            f"• `{PREFIX}snooze [10m|1j]` & `{PREFIX}done [id]` — Tunda / selesaikan pengingat aktif\n"
            f"• `{PREFIX}todo [add|done|list]` — Kelola daftar tugas & proyek\n"
            f"• `{PREFIX}briefing` — Tampilkan Ringkasan Eksekutif Pagi\n"
            f"• `{PREFIX}busy [durasi] [pesan]` / `{PREFIX}unbusy` — Mode fokus/sibuk\n"
            f"• `{PREFIX}sleep` / `{PREFIX}wake` — Mode tidur / bangunkan bot\n"
            f"• `{PREFIX}persona [slug]` — Lihat atau ganti karakter/kepribadian aktif\n"
            f"• `{PREFIX}model [nama|fallback on|off]` — Lihat atau ganti model Gemini & auto-fallback\n"
            f"• `{PREFIX}money help` / `{PREFIX}expense` / `{PREFIX}income` — Kelola keuangan (DM-Only)\n"
            f"• `{PREFIX}send <perangkat> <pesan>` — Kirim pesan/perintah MQTT ke perangkat publisher\n"
            f"• `{PREFIX}status` — Cek kondisi perangkat keras host server\n"
            f"• `{PREFIX}pair <kode>` — Hubungkan akun ke identitas Owner"
        )
        return ChatResponse(text=help_text, mode="COMMAND")

    # 3. status / stats
    if command in ("status", "stats"):
        hw = get_system_metrics()
        ks = await db.is_kill_switch_active(GLOBAL_OWNER_ID)
        temp_s = f"{hw['temp_celsius']}°C" if hw.get("temp_celsius") is not None else "N/A"
        return ChatResponse(
            text=(
                f"**STATISTIK SISTEM {BOT_NAME.upper()}**\n"
                f"• **CPU:** {hw['cpu_percent']}%\n"
                f"• **RAM:** {hw['ram_percent']}%\n"
                f"• **Suhu:** {temp_s}\n"
                f"• **Kill Switch:** {'AKTIF' if ks else 'NONAKTIF'}"
            ),
            mode="COMMAND"
        )

    # 4. pair
    if command == "pair":
        if not args:
            code, expires_at = await db.create_pairing_code(GLOBAL_OWNER_ID, ttl_minutes=5)
            return ChatResponse(
                text=(
                    f"**Kode Pairing Satu-Kali (Berlaku 5 Menit)** — Kode: `{code}` *(Kedaluwarsa: {expires_at} UTC)*\n"
                    f"Gunakan `{PREFIX}claim {code}` untuk menautkan akun platform keduamu."
                ),
                mode="COMMAND"
            )
        ok, msg = await db.redeem_pairing_code(args[0], req.platform, str(req.external_id))
        if ok:
            return ChatResponse(text=f"Berhasil: {msg}", mode="COMMAND")
        return ChatResponse(text=f"Gagal: {msg}", mode="COMMAND")

    # 6. !agenda (Phase 7a)
    if command == "agenda":
        range_arg = " ".join(args).strip() if args else "hari ini"
        try:
            txt = await render_local_agenda_text(range_arg)
            return ChatResponse(text=txt, mode="COMMAND")
        except ValueError as e:
            return ChatResponse(text=f"⚠️ {e}", mode="COMMAND")

    # 7. !snooze [durasi] (Phase 7a FR-S10)
    if command == "snooze":
        dur_str = args[0] if args else "10m"
        try:
            snz_utc, _ = parse_time_input(f"{dur_str} snooze")
        except Exception:
            return ChatResponse(
                text=f"Format durasi snooze salah. Contoh: `{PREFIX}snooze 10m` atau `{PREFIX}snooze 1j`",
                mode="COMMAND"
            )
        occs = await db.get_active_occurrences_for_snooze_or_done()
        if not occs:
            return ChatResponse(text="Tidak ada pengingat yang sedang aktif untuk di-snooze.", mode="COMMAND")
        target_occ = occs[0]
        await db.snooze_occurrence(target_occ["occurrence_id"], snz_utc.strftime("%Y-%m-%d %H:%M:%S"))
        return ChatResponse(
            text=f"Pengingat **[#{target_occ['reminder_id']}] {target_occ['message']}** ditunda sampai **{format_local(snz_utc)}**.",
            mode="COMMAND"
        )

    # 8. done [id]
    if command == "done":
        rem_id = int(args[0]) if (args and args[0].isdigit()) else None
        occs = await db.get_active_occurrences_for_snooze_or_done(rem_id)
        if not occs:
            if rem_id is not None:
                rec = await db.get_schedule_by_id(rem_id)
                if rec:
                    await db.set_schedule_status(rem_id, "completed")
                    return ChatResponse(text=f"Jadwal `#{rem_id}` (**{rec['message']}**) ditandai selesai.", mode="COMMAND")
            return ChatResponse(text="Tidak ada pengingat/nag aktif yang perlu diselesaikan saat ini.", mode="COMMAND")
        target_occ = occs[0]
        await db.ack_occurrence_done(target_occ["occurrence_id"])
        return ChatResponse(
            text=f"Pengingat **[#{target_occ['reminder_id']}] {target_occ['message']}** ditandai selesai (Nag dihentikan).",
            mode="COMMAND"
        )

    # 9. remind
    if command == "remind":
        from core.schedule_engine import (
            parse_schedule_input, compute_next_occurrences,
            format_rule_summary_id, build_confirmation_preview
        )
        from core.scheduler import _load_rule_from_row
        from core.tools import registry

        if not args:
            return ChatResponse(
                text=(
                    f"**Panduan Jadwal & Pengingat ({BOT_NAME})**\n"
                    f"`{PREFIX}remind <kalimat natural>` — Buat jadwal sekali jalan / berulang / agenda / nag\n"
                    f"`{PREFIX}remind list [aktif|semua]` — Lihat daftar jadwal\n"
                    f"`{PREFIX}remind info <id>` — Detail aturan & 5 kemunculan berikutnya\n"
                    f"`{PREFIX}remind pause <id>` / `resume <id>` — Jeda / lanjutkan jadwal\n"
                    f"`{PREFIX}remind del <id>` — Hapus jadwal\n"
                    f"`{PREFIX}agenda [hari ini|besok|minggu ini]` — Lihat agenda\n"
                    f"`{PREFIX}snooze [10m|1j]` & `{PREFIX}done [id]` — Tunda / selesaikan pengingat aktif"
                ),
                mode="COMMAND"
            )

        sub = args[0].lower()

        if sub == "list":
            inc_all = len(args) > 1 and args[1].lower() in ("semua", "all")
            rows = await db.list_schedules_v2(include_all=inc_all)
            if not rows:
                return ChatResponse(text="Belum ada jadwal aktif.", mode="COMMAND")
            lines = [f"**Daftar Jadwal & Pengingat {OWNER_NAME}:**"]
            for r in rows[:25]:
                nf = r.get("next_fire_at") or r.get("remind_at")
                wib_s = format_local(utc_from_str(nf)) if nf else "-"
                st_badge = "🟢" if r.get("status") == "active" else ("⏸️" if r.get("status") == "paused" else "☑️")
                lines.append(f"`[{r['id']}]` {st_badge} **{r.get('kind','reminder').upper()}** — {r['message']} *(Berikutnya: {wib_s})*")
            return ChatResponse(text="\n".join(lines), mode="COMMAND")

        if sub == "info" and len(args) >= 2 and args[1].isdigit():
            rid = int(args[1])
            rec = await db.get_schedule_by_id(rid)
            if not rec:
                return ChatResponse(text=f"Jadwal ID `{rid}` tidak ditemukan.", mode="COMMAND")
            rule = _load_rule_from_row(rec)
            now_utc = datetime.datetime.now(datetime.timezone.utc)
            next_5 = compute_next_occurrences(rule, now_utc, limit=5)
            occ_lines = [f"  {i+1}. {format_local(dt)}" for i, dt in enumerate(next_5)]
            info_txt = (
                f"**🔍 Detail Jadwal `#{rid}` (Status: `{rec.get('status','active')}`)**\n"
                f"{format_rule_summary_id(rule)}\n\n"
                f"**5 Kemunculan Berikutnya:**\n" + ("\n".join(occ_lines) if occ_lines else "  (Tidak ada)")
            )
            return ChatResponse(text=info_txt, mode="COMMAND")

        if sub in ("pause", "resume") and len(args) >= 2 and args[1].isdigit():
            rid = int(args[1])
            rec = await db.get_schedule_by_id(rid)
            if not rec:
                return ChatResponse(text=f"Jadwal ID `{rid}` tidak ditemukan.", mode="COMMAND")
            if sub == "pause":
                await db.set_schedule_status(rid, "paused")
                return ChatResponse(text=f"⏸️ Jadwal `#{rid}` (**{rec['message']}**) dijeda sementara.", mode="COMMAND")
            else:
                rule = _load_rule_from_row(rec)
                nxt = compute_next_occurrences(rule, datetime.datetime.now(datetime.timezone.utc), limit=1)
                nxt_str = utc_to_str(nxt[0]) if nxt else rec.get("remind_at")
                await db.set_schedule_status(rid, "active", next_fire_at=nxt_str)
                return ChatResponse(
                    text=f"▶️ Jadwal `#{rid}` (**{rec['message']}**) dilanjutkan kembali! Berikutnya: **{format_local(utc_from_str(nxt_str))}**",
                    mode="COMMAND"
                )

        if sub in ("del", "delete", "hapus", "rm"):
            if len(args) < 2 or not args[1].isdigit():
                return ChatResponse(text=f"Gunakan: `{PREFIX}remind del <id>`", mode="COMMAND")
            rid = int(args[1])
            rec = await db.get_schedule_by_id(rid)
            if not rec:
                return ChatResponse(text=f"Jadwal ID `{rid}` tidak ditemukan.", mode="COMMAND")
            rule = _load_rule_from_row(rec)
            if rule.freq != "once" and len(args) < 3:
                task_id = await db.create_agent_task(f"Hapus jadwal berulang #{rid}", req.platform, req.external_id)
                _, c_dict, p_hash, _ = registry.validate_and_canonicalize("reminders_delete", {"reminder_id": str(rid)})
                call_id, apr_id = await db.create_tool_call_and_approval(
                    task_id=task_id, tool_name="reminders_delete", risk_level="R2",
                    args_dict=c_dict, payload_hash=p_hash, code_summary=f"Hapus jadwal berulang #{rid}: {rec['message']}",
                    requested_via=req.platform, requires_approval=True
                )
                return ChatResponse(
                    text=f"⚠️ Jadwal `#{rid}` (**{rec['message']}**) adalah **jadwal berulang** (`{rule.freq}`). Klik tombol Setujui di bawah untuk menghapusnya:",
                    mode="COMMAND",
                    approval_requests=[{
                        "approval_id": apr_id, "call_id": call_id, "task_id": task_id,
                        "tool_name": "reminders_delete", "risk_level": "R2",
                        "code_summary": f"Hapus jadwal berulang #{rid}: {rec['message']}", "payload_hash": p_hash
                    }]
                )
            await db.delete_reminder(rid)
            return ChatResponse(text=f"Jadwal `#{rid}` berhasil dihapus.", mode="COMMAND")

        raw_input = " ".join(args)
        try:
            rule, requires_confirm = await parse_schedule_input(raw_input, allow_llm_fallback=True)
        except ValueError as e:
            return ChatResponse(text=f"Error: {e}", mode="COMMAND")

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        next_dts = compute_next_occurrences(rule, now_utc, limit=3)
        if not next_dts:
            return ChatResponse(text="Aturan jadwal tersebut tidak menghasilkan waktu kemunculan di masa depan.", mode="COMMAND")

        if not requires_confirm and rule.freq == "once":
            nxt_str = utc_to_str(next_dts[0])
            rid = await db.create_schedule_v2(
                user_id=req.external_id,
                rule_dict=rule.model_dump(),
                next_fire_utc_str=nxt_str,
                delivery_platform=req.platform
            )
            return ChatResponse(
                text=f"Pengingat `[{rid}]` **{rule.title}** dipasang untuk **{format_local(next_dts[0])}**.",
                mode="COMMAND"
            )

        preview_card = build_confirmation_preview(rule, now_utc)
        rule_json_str = json.dumps(rule.model_dump(), ensure_ascii=False)
        task_id = await db.create_agent_task(f"Konfirmasi Jadwal: {rule.title[:80]}", req.platform, req.external_id)
        _, c_dict, p_hash, summary = registry.validate_and_canonicalize("schedule_create", {"rule_json": rule_json_str})
        call_id, apr_id = await db.create_tool_call_and_approval(
            task_id=task_id,
            tool_name="schedule_create",
            risk_level="R2",
            args_dict=c_dict,
            payload_hash=p_hash,
            code_summary=summary,
            requested_via=req.platform,
            requires_approval=True
        )
        return ChatResponse(
            text=f"{preview_card}\n\n*Klik tombol **Setujui** untuk menyimpan jadwal ini.*",
            mode="COMMAND",
            approval_requests=[{
                "approval_id": apr_id,
                "call_id": call_id,
                "task_id": task_id,
                "tool_name": "schedule_create",
                "risk_level": "R2",
                "code_summary": summary,
                "payload_hash": p_hash
            }],
            task_id=task_id
        )

    # 10. busy / unbusy
    if command == "busy":
        if not args or args[0].lower() in ("off", "stop", "0"):
            busy_state.update({"active": False, "message": "", "until": None})
            await db.set_state("busy_active", "0")
            return ChatResponse(text="Mode sibuk sudah dimatikan.", mode="COMMAND")
        raw_b = " ".join(args)
        try:
            until_utc, msg_b = parse_time_input(raw_b)
            msg_b = msg_b or "sedang fokus"
            busy_state.update({"active": True, "message": msg_b, "until": until_utc})
            await db.set_state("busy_active", "1")
            await db.set_state("busy_message", msg_b)
            await db.set_state("busy_until", utc_to_str(until_utc))
            return ChatResponse(
                text=f"**Busy Mode Aktif:** Fokus dijaga (`{msg_b}`) sampai **{format_local(until_utc)}**.",
                mode="COMMAND"
            )
        except Exception:
            busy_state.update({"active": True, "message": raw_b, "until": None})
            await db.set_state("busy_active", "1")
            await db.set_state("busy_message", raw_b)
            await db.set_state("busy_until", "")
            return ChatResponse(text=f"**Busy Mode Aktif:** `{raw_b}`", mode="COMMAND")

    if command == "unbusy":
        busy_state.update({"active": False, "message": "", "until": None})
        await db.set_state("busy_active", "0")
        return ChatResponse(text="Mode sibuk dimatikan.", mode="COMMAND")

    # 11. sleep / wake
    if command == "sleep":
        await set_sleeping(True)
        return ChatResponse(text=f"Mode tidur aktif. Ketik `{PREFIX}wake` untuk membangunkan kembali.", mode="COMMAND")

    if command == "wake":
        await set_sleeping(False)
        return ChatResponse(text=f"{BOT_NAME} aktif kembali.", mode="COMMAND")

    # 12. todo & done_todo
    if command == "todo":
        if not args or args[0].lower() == "list":
            todos = await db.list_todos(include_done=False)
            if not todos:
                return ChatResponse(text="Tidak ada todo aktif saat ini.", mode="COMMAND")
            lines = [f"**Daftar Todo Aktif {OWNER_NAME}:**"]
            for t in todos:
                tid_val = t.get("todo_id", t.get("id"))
                lines.append(f"- `[{tid_val}]` (**{t['priority']}**) {t['title']} *({t['project']})*")
            return ChatResponse(text="\n".join(lines), mode="COMMAND")

        sub_t = args[0].lower()
        if sub_t == "done" and len(args) >= 2 and args[1].isdigit():
            ok = await db.set_todo_done(int(args[1]), True)
            return ChatResponse(
                text=f"Todo `[{args[1]}]` ditandai selesai." if ok else "Todo ID tidak ditemukan.",
                mode="COMMAND"
            )

        raw_todo = " ".join(args[1:] if sub_t == "add" else args)
        prio = "MEDIUM"
        for p in ("HIGH", "LOW", "MEDIUM"):
            if raw_todo.upper().startswith(p + " "):
                prio = p
                raw_todo = raw_todo[len(p):].strip()
                break
        tid = await db.add_todo(title=sanitize(raw_todo, 200), priority=prio)
        return ChatResponse(text=f"Tugas `[{tid}]` **{raw_todo}** (`{prio}`) dicatat.", mode="COMMAND")

    if command == "done_todo" and args and args[0].isdigit():
        ok = await db.set_todo_done(int(args[0]), True)
        return ChatResponse(text=f"Todo `[{args[0]}]` selesai." if ok else "Todo tidak ditemukan.", mode="COMMAND")

    # 13. briefing
    if command == "briefing":
        await trigger_morning_executive_briefing()
        return ChatResponse(text="Ringkasan Eksekutif Pagi telah dikirim ke outbox.", mode="COMMAND")

    # 14. !persona (Multi-Persona Switcher)
    if command == "persona":
        personas = await db.list_personas()
        if not args or args[0].lower() == "list":
            lines = ["**Daftar Karakter / Kepribadian:**"]
            for p in personas:
                badge = " **[AKTIF]**" if p.get("is_active") else ""
                desc = f" — {p['description']}" if p.get("description") else ""
                lines.append(f"• **`{p['slug']}`** ({p['display_name']}){badge}{desc}")
            lines.append(f"\nGanti karakter: `{PREFIX}persona <slug>` *(Memori & tools tetap terhubung; riwayat obrolan terpisah per karakter)*")
            return ChatResponse(text="\n".join(lines), mode="COMMAND")

        target_slug = (args[1] if args[0].lower() == "use" and len(args) > 1 else args[0]).strip().lower()
        activated = await db.set_active_persona(
            target_slug, actor=f"{req.platform}:{req.external_id}"
        )
        if not activated:
            avail = ", ".join(f"`{p['slug']}`" for p in personas)
            return ChatResponse(
                text=f"Karakter `{target_slug}` tidak ditemukan. Tersedia: {avail}",
                mode="COMMAND",
            )
        return ChatResponse(
            text=(
                f"**Karakter aktif beralih ke {activated['display_name']}** (`{activated['slug']}`).\n"
                f"Memori fakta & tools tetap terhubung, sedangkan riwayat percakapan sekarang mengikuti sesi **{activated['display_name']}**."
            ),
            mode="COMMAND",
        )

    # 15. !send <nama perangkat> <pesan> (Deterministic MQTT Publisher)
    if command == "send":
        from core.mqtt_service import mqtt_manager

        topics = await db.list_mqtt_topics(enabled_only=False)
        publishers = [t for t in topics if t.get("direction") == "publish_actuator"]
        remainder = _extract_send_remainder(req.text)

        if not remainder or remainder.strip().lower() == "list":
            if not publishers:
                return ChatResponse(
                    text="Belum ada perangkat MQTT publisher terdaftar. Tambahkan lewat Web Dashboard (`IoT & MQTT`).",
                    mode="COMMAND",
                )
            lines = ["**📡 Daftar Perangkat MQTT Publisher Terdaftar:**"]
            for p in publishers:
                st = "Aktif" if p.get("enabled") else "Nonaktif"
                allow = (p.get("allowed_commands") or "*").strip()
                if allow == "0":
                    allow = "*"
                lines.append(
                    f"• **{p['name']}** (`{p['topic_path']}` • `{p.get('risk_level', 'R0')}` • {st} • Allow: `{allow}`)"
                )
            sample_name = publishers[0]["name"]
            lines.append(f"\nFormat: `{PREFIX}send <nama perangkat> <pesan>` (contoh: `{PREFIX}send {sample_name} 2`)")
            return ChatResponse(text="\n".join(lines), mode="COMMAND")

        topic_rec, payload = _resolve_mqtt_send_target(remainder, topics)
        if topic_rec is None:
            avail = ", ".join(f"`{p['name']}`" for p in publishers) if publishers else "(belum ada)"
            return ChatResponse(
                text=(
                    f"Perangkat MQTT tidak ditemukan.\n"
                    f"Format: `{PREFIX}send <nama perangkat> <pesan>`\n"
                    f"Publisher tersedia: {avail}"
                ),
                mode="COMMAND",
            )

        if topic_rec.get("direction") != "publish_actuator":
            return ChatResponse(
                text=f"⚠️ Perangkat **{topic_rec['name']}** (`{topic_rec['topic_path']}`) berjenis `subscribe_sensor` (baca-saja), bukan publisher.",
                mode="COMMAND",
            )

        if not payload:
            return ChatResponse(
                text=f"Payload kosong. Gunakan: `{PREFIX}send {topic_rec['name']} <pesan>`",
                mode="COMMAND",
            )

        if await db.is_kill_switch_active(GLOBAL_OWNER_ID):
            return ChatResponse(
                text="🔴 **Kill Switch aktif.** Pengiriman perintah MQTT ditahan sampai Kill Switch dinonaktifkan.",
                mode="COMMAND",
            )

        risk_level = (topic_rec.get("risk_level") or "R0").upper()
        if risk_level == "R3":
            await db.write_audit_log(
                actor=f"cmd:{req.platform}",
                event="iot_send_r3_blocked",
                ref_id=topic_rec["topic_path"],
                details={"device": topic_rec["name"]},
            )
            return ChatResponse(
                text=(
                    f"🔒 Perangkat **{topic_rec['name']}** berlevel risiko **R3**.\n"
                    f"Demi keamanan, pengiriman via `{PREFIX}send` ditolak — gunakan tab **IoT & MQTT** di Web Dashboard dengan verifikasi TOTP 6-digit."
                ),
                mode="COMMAND",
            )

        actor_tag = f"cmd:{req.platform}"
        ok, msg = await mqtt_manager.publish_actuator_command(topic_rec, payload, actor=actor_tag)
        await db.write_audit_log(
            actor=actor_tag,
            event="iot_send_command" if ok else "iot_send_rejected",
            ref_id=topic_rec["topic_path"],
            details={"device": topic_rec["name"], "payload": sanitize(payload, 120), "platform": req.platform},
        )
        if ok:
            return ChatResponse(
                text=f"📡 **{topic_rec['name']}** (`{topic_rec['topic_path']}`): {msg}",
                mode="COMMAND",
            )
        return ChatResponse(text=f"⚠️ **{topic_rec['name']}**: {msg}", mode="COMMAND")

    # 15b. !video <url> [mp3|720|1080] (Media Downloader - Owner-only, zero LLM)
    if command == "video":
        from core.media_downloader import (
            probe_media, download_media, build_public_download_url,
            format_media_card_text, _match_quick_option,
        )
        if not args:
            return ChatResponse(
                text=f"Gunakan: `{PREFIX}video <link YouTube/IG/dll>` (opsional: tambah `mp3` atau `720` di belakang untuk langsung unduh).",
                mode="COMMAND",
            )
        target_url = args[0].strip()
        quick_hint = args[1].strip() if len(args) > 1 else None
        try:
            card = await probe_media(target_url, owner_actor=f"{req.platform}:{req.external_id}")
        except Exception as exc:
            return ChatResponse(text=f"⚠️ {exc}", mode="COMMAND")
        if quick_hint:
            opt_id = _match_quick_option(card, quick_hint)
            if opt_id:
                try:
                    dl = await download_media(card["media_id"], opt_id, platform=req.platform)
                    dl["download_url"] = build_public_download_url(dl["download_path"])
                    return ChatResponse(
                        text=(
                            f"✅ **{dl['title']}** ({dl['label']}, `{dl['size_label']}`) siap!\n"
                            f"Unduh (berlaku 30 menit): {dl['download_url']}"
                        ),
                        mode="MEDIA_READY",
                        media_card={**card, "download_result": dl},
                    )
                except Exception as exc:
                    return ChatResponse(text=f"⚠️ {exc}", mode="COMMAND")
        return ChatResponse(
            text=format_media_card_text(card, prefix=PREFIX),
            mode="MEDIA_CARD",
            media_card=card,
        )

    # 16. !model [list|<model_id>|fallback on|off|<m1,m2>] (Multi-Model Gemini Switcher)
    if command == "model":
        st = llm_provider.get_status_dict()
        if not args or args[0].lower() == "list":
            lines = [
                f"**Model Gemini Aktif:** `{st['active_model']}`",
                f"**Auto-Fallback:** `{'AKTIF' if st['auto_fallback'] else 'NONAKTIF'}` -> `{' -> '.join(st['fallback_models']) or '(kosong)'}`",
            ]
            if st.get("last_used_model"):
                lines.append(f"**Terakhir dipakai:** `{st['last_used_model']}`")
            if st.get("last_fallback_note"):
                lines.append(f"**Catatan fallback:** {st['last_fallback_note']}")
            lines.append("\n**Pilihan Model Tersedia:**")
            for m in st["available_models"]:
                mark = " **[AKTIF]**" if m["id"] == st["active_model"] else ""
                lines.append(f"• `{m['id']}` ({m['tier']}){mark}")
            lines.append(f"\nGanti model: `{PREFIX}model <model_id>` atau `{PREFIX}model fallback on|off`")
            return ChatResponse(text="\n".join(lines), mode="COMMAND")

        sub = args[0].lower()
        if sub == "fallback":
            if len(args) < 2:
                return ChatResponse(
                    text=f"Status auto-fallback: **{'AKTIF' if st['auto_fallback'] else 'NONAKTIF'}** (`{', '.join(st['fallback_models'])}`)",
                    mode="COMMAND",
                )
            val = args[1].strip().lower()
            if val in ("on", "1", "true", "aktif"):
                new_st = await llm_provider.update_config(auto_fallback=True)
                await db.write_audit_log(f"cmd:{req.platform}", "llm_fallback_toggled", None, {"auto_fallback": True})
                return ChatResponse(text=f"Auto-fallback model diaktifkan (`{', '.join(new_st['fallback_models'])}`).", mode="COMMAND")
            if val in ("off", "0", "false", "nonaktif"):
                await llm_provider.update_config(auto_fallback=False)
                await db.write_audit_log(f"cmd:{req.platform}", "llm_fallback_toggled", None, {"auto_fallback": False})
                return ChatResponse(text="Auto-fallback model dimatikan.", mode="COMMAND")
            fb_list = [x.strip() for x in " ".join(args[1:]).split(",") if x.strip()]
            new_st = await llm_provider.update_config(fallback_models=fb_list, auto_fallback=True)
            await db.write_audit_log(f"cmd:{req.platform}", "llm_fallback_updated", None, {"fallback_models": new_st["fallback_models"]})
            return ChatResponse(text=f"Rantai fallback diperbarui: `{' -> '.join(new_st['fallback_models'])}`", mode="COMMAND")

        target_model = args[0].strip()
        try:
            new_st = await llm_provider.update_config(active_model=target_model)
            await db.write_audit_log(f"cmd:{req.platform}", "llm_model_changed", target_model, {})
            return ChatResponse(
                text=f"Model aktif diubah ke **`{new_st['active_model']}`** (Auto-fallback: `{'AKTIF' if new_st['auto_fallback'] else 'NONAKTIF'}`).",
                mode="COMMAND",
            )
        except ValueError as ve:
            return ChatResponse(text=f"Gagal mengganti model: {ve}", mode="COMMAND")

    # 17. !money / !income / !expense / !transfer (Deterministic Finance DM-Only)
    if command in ("money", "keuangan", "income", "expense", "transfer"):
        from core.config import FEATURE_FINANCE
        if not FEATURE_FINANCE:
            return ChatResponse(text="Fitur keuangan sedang dinonaktifkan (`FEATURE_FINANCE=0`).", mode="FINANCE_REDACTED")
        import core.finance_engine as fin
        reply_fin = await fin.handle_finance_command(
            command=command if command != "keuangan" else "money",
            raw_args_list=args,
            message_id=req.message_id,
            is_dm=req.is_dm,
        )
        return ChatResponse(text=reply_fin, mode="FINANCE_REDACTED")

    return ChatResponse(
        text=f"Perintah tidak dikenal: `{command}`. Ketik `{PREFIX}help` untuk daftar.",
        mode="COMMAND"
    )

# ==========================================
# 5. CORE ENDPOINTS (/v1/health, /v1/chat, /v1/outbox/poll, /v1/approvals, etc.)
# ==========================================
@router.get("/health")
async def health_check():
    ks = await db.is_kill_switch_active(GLOBAL_OWNER_ID)
    return {
        "status": "ok",
        "service": BOT_NAME.lower().replace(" ", "-"),
        "bot_name": BOT_NAME,
        "kill_switch": ks,
        "timestamp": db.utc_now_str(),
    }

@router.get("/system/status", dependencies=[Depends(verify_service_auth)])
async def system_status_endpoint():
    hw = get_system_metrics()
    ks = await db.is_kill_switch_active(GLOBAL_OWNER_ID)
    return {"hardware": hw, "kill_switch": ks}

@router.post("/identity/resolve", dependencies=[Depends(verify_service_auth)])
async def resolve_identity_endpoint(req: IdentityResolveRequest):
    return await db.resolve_principal(req.platform, req.external_id)

@router.get("/identity/principals", dependencies=[Depends(verify_service_auth)])
async def list_identity_principals_endpoint():
    return {"principals": await db.list_owner_principals(GLOBAL_OWNER_ID)}

@router.delete("/identity/principals/{principal_id}", dependencies=[Depends(verify_service_auth)])
async def revoke_identity_principal_endpoint(principal_id: int):
    ok = await db.revoke_principal(principal_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Principal tidak ditemukan.")
    return {"status": "revoked", "principal_id": principal_id}

@router.post("/identity/pair", dependencies=[Depends(verify_service_auth)])
async def pair_identity_endpoint(req: PairRequest):
    token = (req.code or req.pairing_token or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="Kode pairing kosong.")
    ok, msg = await db.redeem_pairing_code(token, req.platform, str(req.external_id))
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "paired", "global_owner_id": GLOBAL_OWNER_ID}

@router.post("/approvals/{approval_id}/decision", dependencies=[Depends(verify_service_auth)])
async def adapter_approval_decision_endpoint(approval_id: str, req: AdapterApprovalDecisionRequest):
    actor_ext_id = (req.decided_by_external_id or req.external_id or "").strip()
    if not actor_ext_id:
        raise HTTPException(status_code=422, detail="decided_by_external_id wajib diisi.")
    principal = await db.resolve_principal(req.platform, actor_ext_id)
    if principal.get("trust_level") != "owner":
        raise HTTPException(status_code=403, detail="Hanya Owner yang dapat menyetujui aksi (FR-P4).")
    ok, msg = await process_approval_decision(
        approval_id=approval_id,
        decision=req.decision,
        payload_hash=req.payload_hash,
        decided_via=f"adapter:{req.platform}",
        totp_code=req.totp_code
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "ok", "message": msg}

_SOCIAL_PLATFORMS = {"telegram", "discord"}

def _apply_platform_style(text: str, platform: str) -> str:
    if (platform or "").strip().lower() in _SOCIAL_PLATFORMS:
        return sanitize_social_chat_text(text)
    return text

@router.post("/outbox/poll", dependencies=[Depends(verify_service_auth)])
@router.get("/outbox/poll", dependencies=[Depends(verify_service_auth)])
async def poll_outbox_endpoint(platform: str = "discord", limit: int = 10):
    record_adapter_heartbeat(platform)
    items = await db.fetch_and_mark_outbox(platform=platform, limit=limit)
    if (platform or "").strip().lower() in _SOCIAL_PLATFORMS:
        for it in items:
            if isinstance(it, dict) and it.get("content"):
                it["content"] = sanitize_social_chat_text(it["content"])
    return {"items": items, "messages": items}


class MediaDownloadJobRequest(BaseModel):
    media_id: str
    option_id: str
    platform: str = "discord"
    external_id: str = ""


@router.post("/media/download-job", dependencies=[Depends(verify_service_auth)])
async def adapter_media_download_job(req: MediaDownloadJobRequest, request: Request):
    from core.media_downloader import download_media, build_public_download_url
    principal = await db.resolve_principal(req.platform, req.external_id)
    if principal.get("trust_level") != "owner":
        raise HTTPException(status_code=403, detail="Akses ditolak: hanya Owner yang boleh mengunduh media.")
    try:
        res = await download_media(req.media_id, req.option_id, platform=req.platform)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=422, detail=str(re_err))
    res["download_url"] = build_public_download_url(res["download_path"], str(request.base_url))
    return res


@router.get("/media/download/{token}")
async def serve_temp_media_download(token: str, request: Request):
    from fastapi.responses import FileResponse
    from core.media_downloader import get_download_file
    from core.security import verify_dashboard_network_access
    await verify_dashboard_network_access(request)
    rec = get_download_file(token)
    if not rec:
        raise HTTPException(status_code=404, detail="Tautan unduhan tidak ditemukan atau sudah kedaluwarsa (>30 menit).")
    return FileResponse(
        path=rec["path"],
        media_type=rec["content_type"],
        filename=rec["filename"],
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.post("/outbox/desktop-poll", dependencies=[Depends(verify_service_auth)])
async def poll_desktop_popup_outbox(limit: int = 10):
    rows = await db.fetch_and_mark_desktop_outbox(limit=limit)
    notifications = []
    for row in rows:
        content = row.get("content") or ""
        meta = row.get("meta") or {}
        low = content.lower()
        rem_match = re.search(r"(?:done\s+|\[#)(\d+)", content, re.IGNORECASE)
        reminder_id = meta.get("reminder_id") if meta.get("reminder_id") is not None else (int(rem_match.group(1)) if rem_match else None)
        if meta.get("kind"):
            kind = str(meta["kind"])
        elif reminder_id is not None:
            kind = "reminder"
        elif "persetujuan" in low or "approval" in low:
            kind = "approval"
        elif "ringkasan" in low or "briefing" in low:
            kind = "briefing"
        else:
            kind = "proactive"
        notifications.append({
            "id": row["id"],
            "platform": row.get("platform") or "web",
            "content": content,
            "created_at": row.get("created_at") or "",
            "kind": kind,
            "reminder_id": reminder_id,
            "rule_id": meta.get("rule_id"),
            "popup": bool(meta.get("popup", kind in ("reminder", "proactive_ai"))),
            "title": str(meta.get("title") or BOT_NAME),
        })
    return {"notifications": notifications}


@router.post("/outbox/desktop-reminders/{reminder_id}/done", dependencies=[Depends(verify_service_auth)])
async def desktop_tray_reminder_done(reminder_id: int):
    occs = await db.get_active_occurrences_for_snooze_or_done(reminder_id)
    if occs:
        target_occ = occs[0]
        await db.ack_occurrence_done(target_occ["occurrence_id"])
        return {"status": "done", "reminder_id": reminder_id, "message": target_occ["message"]}
    rec = await db.get_schedule_by_id(reminder_id)
    if rec:
        await db.set_schedule_status(reminder_id, "completed")
        return {"status": "done", "reminder_id": reminder_id, "message": rec["message"]}
    raise HTTPException(status_code=404, detail=f"Pengingat #{reminder_id} tidak ditemukan.")


@router.post("/outbox/desktop-reminders/{reminder_id}/snooze", dependencies=[Depends(verify_service_auth)])
async def desktop_tray_reminder_snooze(reminder_id: int, duration: str = "10m"):
    snz_utc, _ = parse_time_input(f"{duration} snooze")
    occs = await db.get_active_occurrences_for_snooze_or_done(reminder_id)
    if not occs:
        raise HTTPException(status_code=404, detail=f"Tidak ada kemunculan aktif untuk #{reminder_id}.")
    await db.snooze_occurrence(occs[0]["occurrence_id"], utc_to_str(snz_utc))
    return {"status": "snoozed", "reminder_id": reminder_id, "snooze_until": utc_to_str(snz_utc)}

async def _build_owner_system_instruction(
    user_text: str,
    active_persona: Optional[Dict[str, Any]] = None,
    platform: str = "web",
) -> str:
    """Combines active persona prompt with per-persona rolling summary and shared FTS5 memories."""
    persona = active_persona or await db.get_active_persona()
    slug = (persona.get("slug") or "assistant").strip().lower() or "assistant"
    system_instruction = persona.get("owner_prompt") or DEFAULT_OWNER_PROMPT

    summary_key = "owner_rolling_summary" if slug == "assistant" else f"owner_rolling_summary:{slug}"
    rolling_summary = await db.get_state(summary_key, "") or ""
    if rolling_summary.strip():
        system_instruction += (
            "\n\n[RINGKASAN MEMORI PERCAKAPAN SEBELUMNYA]\n"
            + rolling_summary.strip()
        )

    memories = await db.search_relevant_memories(
        user_text, GLOBAL_OWNER_ID, limit=5
    )
    if memories:
        mem_lines: List[str] = []
        total_chars = 0
        for m in memories:
            line = f"- [{m['kind']}] {m['content']}"
            if total_chars + len(line) > 1200:
                break
            mem_lines.append(line)
            total_chars += len(line) + 1
        if mem_lines:
            system_instruction += (
                "\n\n[MEMORI JANGKA PANJANG OWNER (TERVERIFIKASI)]\n"
                + "\n".join(mem_lines)
            )

    system_instruction += (
        "\n\n[GAYA CHAT MANUSIAWI & NATURAL]\n"
        "- Tulis balasan sealami chat antar manusia di dunia nyata: mengalir, hangat/sesuai karakter, "
        "dan hindari kalimat klise/kaku ala AI ('Tentu!', 'Baik, dengan senang hati', 'Ada lagi yang bisa kubantu?').\n"
        "- Jangan gunakan tanda baca kaku ala AI seperti em-dash (`—`), en-dash (`–`), heading (`###`), "
        "atau daftar poin berlebih untuk percakapan santai. Gunakan koma/titik biasa.\n"
        "- Tanda petik/apostrof dan tanda baca wajar tetap diperbolehkan bila memang dibutuhkan untuk ejaan atau pelafalan kata dalam bahasa tertentu (mis. don't, c'est, jum'at)."
    )
    if (platform or "").strip().lower() in _SOCIAL_PLATFORMS:
        system_instruction += (
            "\n\n[FORMAT PLATFORM SOSIAL (TELEGRAM / DISCORD)]\n"
            "- DILARANG keras memakai formatting Markdown seperti **bold**, *italic*, _italic_, __underline__, atau wrapping kata biasa dengan backtick.\n"
            "- Tulis teks polos saja layaknya chat manusia langsung (kecuali blok kode program jika user memang meminta kode)."
        )

    system_instruction += (
        "\n\n[FORMAT OUTPUT KODE & TERMINAL]\n"
        "Saat memberikan kode program, skrip, konfigurasi, atau perintah terminal/CLI, "
        "selalu bungkus dalam Markdown fenced code block dengan label bahasa yang sesuai "
        "(mis. ```bash, ```fish, ```python, ```json) agar tampil rapi di jendela kode."
    )

    plat_low = (platform or "").strip().lower()
    if plat_low in SUPPORTED_UI_PLATFORMS:
        feats = await db.get_feature_settings()
        if feats.get("ui_sandbox_enabled", True):
            system_instruction += "\n" + UI_WIDGET_PROMPT_INSTRUCTIONS

    return system_instruction


_stranger_last_llm_ts: Dict[int, float] = {}


@router.post("/chat", response_model=ChatResponse, dependencies=[Depends(verify_service_auth)])
async def chat_endpoint(req: ChatRequest):
    principal = await db.resolve_principal(req.platform, str(req.external_id))
    principal_id = principal["principal_id"]
    trust = principal.get("trust_level", "stranger")

    if trust == "owner":
        await db.set_state("owner_last_seen", db.utc_now_str())
        if req.platform == "discord":
            await db.set_state("last_active_platform", req.platform)
            await db.set_state("last_active_external_id", str(req.external_id))

    # 1. Deterministic Command Router
    parsed_cmd = parse_command(req.text, is_reply_or_forwarded=req.is_reply_or_forwarded)
    if parsed_cmd:
        cmd, args = parsed_cmd
        cmd_res = await execute_command(cmd, args, req, principal)
        if getattr(cmd_res, "text", ""):
            cmd_res.text = _apply_platform_style(cmd_res.text, req.platform)
        ephemeral_cmds = {"claim", "pair", "reset", "money", "keuangan", "income", "expense", "transfer"}
        if (
            trust == "owner"
            and cmd not in ephemeral_cmds
            and getattr(cmd_res, "mode", "") != "FINANCE_REDACTED"
            and getattr(cmd_res, "should_reply", True)
            and getattr(cmd_res, "text", "")
        ):
            active_persona = await db.get_active_persona()
            p_slug = (active_persona or {}).get("slug") or "assistant"
            await db.save_message(
                principal_id=principal_id,
                role="user",
                content=sanitize(req.text, 4000),
                platform=req.platform,
                channel_id=req.channel_id,
                global_owner_id=GLOBAL_OWNER_ID,
                source_trust="owner",
                persona_slug=p_slug,
            )
            await db.save_message(
                principal_id=principal_id,
                role="model",
                content=cmd_res.text,
                platform=req.platform,
                channel_id=req.channel_id,
                global_owner_id=GLOBAL_OWNER_ID,
                source_trust="owner",
                persona_slug=p_slug,
            )
        return cmd_res

    # 2. Stranger Handling (Hostile / Busy Guard, Zero Tool & Zero Owner Memory Access - SI-3, SI-4)
    if trust != "owner":
        if not req.is_dm and not req.is_mentioned:
            return ChatResponse(should_reply=False, text="", mode="IGNORE")
        import random
        active_persona = await db.get_active_persona()
        if busy_state.get("active"):
            msg_b = busy_state.get("message") or "sibuk"
            busy_pool = active_persona.get("busy_canned") or BUSY_CANNED
            tpl = random.choice(busy_pool)
            try:
                busy_txt = tpl.format(reason=msg_b)
            except Exception:
                busy_txt = tpl.replace("{reason}", msg_b)
            return ChatResponse(text=_apply_platform_style(busy_txt, req.platform), mode="STRANGER_BUSY")
        stranger_pool = active_persona.get("stranger_canned") or STRANGER_CANNED
        stranger_llm_on = (await db.get_state("stranger_llm_enabled", "0")) == "1"
        if not stranger_llm_on:
            return ChatResponse(text=_apply_platform_style(random.choice(stranger_pool), req.platform), mode="STRANGER")

        now_mono = time.monotonic()
        last_ts = _stranger_last_llm_ts.get(principal_id, 0.0)
        if now_mono - last_ts < STRANGER_COOLDOWN_SEC:
            return ChatResponse(text=_apply_platform_style(random.choice(stranger_pool), req.platform), mode="STRANGER")
        _stranger_last_llm_ts[principal_id] = now_mono

        p_slug = active_persona.get("slug") or "assistant"
        clean_stranger_text = sanitize(req.text, STRANGER_MAX_INPUT_CHARS)
        stranger_hist = await db.load_stranger_history(
            principal_id,
            limit=STRANGER_HISTORY_LIMIT,
            persona_slug=p_slug,
        )
        stranger_sys = build_stranger_system_prompt(active_persona)
        wrapped_stranger = (
            "<pesan_orang_asing>\n"
            f"{clean_stranger_text}\n"
            "</pesan_orang_asing>\n"
            "Pahami konteks ucapan orang asing di atas dan balas langsung sesuai karaktermu dengan sindiran/makian tajam (maksimal 2 kalimat)."
        )
        reply_txt = ""
        try:
            raw_reply, _ = await llm_provider.generate(
                system_instruction=stranger_sys,
                history=stranger_hist,
                user_prompt=wrapped_stranger,
                max_output_tokens=STRANGER_MAX_OUTPUT_TOKENS,
                temperature=0.85,
            )
            cleaned_reply = re.sub(r"</?pesan_orang_asing>", "", raw_reply or "").strip()
            for _ in range(2):
                cleaned_reply = re.sub(r"\*{1,2}\([^()]*\)\*{1,2}|\([^()]*\)", " ", cleaned_reply)
            cleaned_reply = re.sub(r"\s+", " ", cleaned_reply).strip()
            if cleaned_reply:
                reply_txt = _apply_platform_style(
                    trim_reply(cleaned_reply, STRANGER_MAX_REPLY_CHARS),
                    req.platform,
                )
        except Exception:
            reply_txt = ""

        if not reply_txt:
            return ChatResponse(text=_apply_platform_style(random.choice(stranger_pool), req.platform), mode="STRANGER")

        await db.save_message(
            principal_id=principal_id,
            role="user",
            content=clean_stranger_text,
            platform=req.platform,
            channel_id=req.channel_id,
            global_owner_id=None,
            source_trust="stranger",
            persona_slug=p_slug,
        )
        await db.save_message(
            principal_id=principal_id,
            role="assistant",
            content=reply_txt,
            platform=req.platform,
            channel_id=req.channel_id,
            global_owner_id=None,
            source_trust="stranger",
            persona_slug=p_slug,
        )
        return ChatResponse(text=reply_txt, mode="STRANGER_LLM")

    # 3. Owner Chat Pipeline
    if await is_sleeping():
        return ChatResponse(
            text=_apply_platform_style(f"*(Sedang mode tidur... ketik `{PREFIX}wake` untuk membangunkan)*", req.platform),
            mode="SLEEP"
        )

    active_persona = await db.get_active_persona()
    p_slug = active_persona.get("slug") or "assistant"
    p_name = active_persona.get("display_name") or BOT_NAME
    fallback_reply = active_persona.get("fallback_reply") or "Aku siap membantu."

    clean_user_text = sanitize(req.text, 4000)
    await db.save_owner_message_with_extraction_job(
        principal_id=principal_id,
        content=clean_user_text,
        platform=req.platform,
        channel_id=req.channel_id,
        global_owner_id=GLOBAL_OWNER_ID,
        persona_slug=p_slug,
    )
    wake_memory_worker()

    try:
        await update_rolling_summary_if_needed(
            GLOBAL_OWNER_ID, persona_slug=p_slug, persona_name=p_name
        )

        history = await db.load_owner_history(
            GLOBAL_OWNER_ID, limit=10, persona_slug=p_slug
        )
        system_instruction = await _build_owner_system_instruction(
            clean_user_text, active_persona=active_persona, platform=req.platform
        )

        turn_prompt = clean_user_text
        if req.mode and req.mode.strip().upper() in ("SHORT", "DETAILED") and "[MODE:" not in clean_user_text.upper():
            turn_prompt = f"{clean_user_text} [MODE: {req.mode.strip().upper()}]"

        reply_raw, truncated, approval_requests, task_id = await run_owner_agent_turn(
            system_instruction=system_instruction,
            history=history[:-1] if history else [],
            user_prompt=turn_prompt,
            max_output_tokens=1200,
            platform=req.platform,
            external_id=str(req.external_id),
            image_attachments=req.image_attachments
        )
    except Exception as e:
        traceback.print_exc()
        return ChatResponse(text=ERROR_MESSAGES.get("system_error", f"Gangguan teknis: {e}"), mode="ERROR")

    clean_reply = strip_mode_tag(cut_to_sentence(reply_raw) if (reply_raw and truncated) else (reply_raw or fallback_reply))
    feats = await db.get_feature_settings()
    extracted_widgets: List[Dict[str, Any]] = []
    if (req.platform or "").strip().lower() in SUPPORTED_UI_PLATFORMS and feats.get("ui_sandbox_enabled", True):
        clean_reply, extracted_widgets = extract_ui_widgets(clean_reply)
    else:
        clean_reply = strip_ui_for_non_supporting_platform(clean_reply)

    body_text, attachments = extract_code_attachment(clean_reply)
    body_text = _apply_platform_style(body_text, req.platform)

    saved_msg_id = await db.save_message(
        principal_id=principal_id,
        role="model",
        content=body_text,
        platform=req.platform,
        channel_id=req.channel_id,
        global_owner_id=GLOBAL_OWNER_ID,
        source_trust="owner",
        persona_slug=p_slug,
    )
    if extracted_widgets:
        await db.save_ui_widgets_for_message(
            saved_msg_id,
            extracted_widgets,
            persona_slug=p_slug,
            global_owner_id=GLOBAL_OWNER_ID,
        )

    return ChatResponse(
        should_reply=True,
        text=body_text,
        attachments=attachments,
        approval_requests=approval_requests,
        ui_widgets=[
            {"widget_id": w["widget_id"], "title": w["title"], "height": w["height"]}
            for w in extracted_widgets
        ],
        mode="OWNER_AGENT",
        task_id=task_id
    )
