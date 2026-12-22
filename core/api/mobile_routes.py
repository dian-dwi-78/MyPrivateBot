import asyncio
import datetime
import hmac
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import core.config as core_cfg
import core.database as db
from core.agent import process_approval_decision
from core.api.routes import ChatRequest, chat_endpoint
from core.config import BOT_NAME, GLOBAL_OWNER_ID, LOCAL_TZ, MOBILE_API_TOKEN, MOBILE_CLIENT_ID
from core.llm import get_system_metrics
from core.scheduler import busy_state, is_sleeping, set_sleeping
from core.security import verify_dashboard_network_access
from core.tools import registry

mobile_router = APIRouter(
    prefix="/v1/mobile",
    tags=["Mobile & Android Widget"],
    dependencies=[Depends(verify_dashboard_network_access)],
)

_SENSITIVE_OTP_RE = re.compile(
    r"\b(?:otp|one[\s-]*time[\s-]*password|kode\s*(?:verifikasi|keamanan|akses|autentikasi|otp)|verification\s*code|auth\s*code|passcode|pin\s*transaksi|cvv|cvc)\b",
    re.I,
)
_NOISE_NOTIF_RE = re.compile(
    r"^(?:checking for new messages|memeriksa pesan baru|\d+\s+(?:new\s+)?messages?(?:\s+from\s+\d+\s+chats?)?|\d+\s+pesan(?:\s+baru)?(?:\s+dari\s+\d+\s+chat)?|whatsapp web is currently active|sedang mengunduh.*|downloading.*)$",
    re.I,
)
_REPLY_MODES = ("auto", "short", "detailed")


def _clean_text_for_speech(text: str) -> Tuple[str, str]:
    from core.ui_sandbox import strip_ui_markers_for_speech

    txt = strip_ui_markers_for_speech(str(text or ""))
    txt = re.sub(r"\*{1,2}\([^()]*\)\*{1,2}|\([^()]*\)", " ", txt)
    txt = re.sub(r"```[\s\S]*?```", " ", txt)
    txt = re.sub(r"`([^`]+)`", r"\1", txt)
    txt = re.sub(r"\*\*([^*]+)\*\*", r"\1", txt)
    txt = re.sub(r"\*([^*]+)\*", r"\1", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt, ""


def _is_noise_notification(title: str, body: str) -> bool:
    t = (title or "").strip()
    b = (body or "").strip()
    if not t and not b:
        return True
    if b and _NOISE_NOTIF_RE.match(b):
        return True
    if t and not b and _NOISE_NOTIF_RE.match(t):
        return True
    return False


def _mask_sensitive_text(text: str) -> str:
    clean = (text or "").strip()
    if not clean:
        return ""
    if _SENSITIVE_OTP_RE.search(clean):
        return "[Disensor otomatis: pesan berisi kode OTP / verifikasi sensitif]"
    return clean


async def verify_mobile_auth(
    authorization: Optional[str] = Header(default=None, alias="Authorization"),
) -> Dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Bearer token.")
    provided = authorization[7:].strip()
    if not provided:
        raise HTTPException(status_code=401, detail="Empty Bearer token.")

    env_tok = os.getenv("MOBILE_API_TOKEN", MOBILE_API_TOKEN).strip()
    if env_tok and len(env_tok) >= 32 and hmac.compare_digest(provided, env_tok):
        default_dev = os.getenv("MOBILE_CLIENT_ID", MOBILE_CLIENT_ID).strip() or "android-mobile"
        return {"authenticated": True, "device_id": default_dev, "device_name": "Primary Android"}

    rec = await db.verify_mobile_bearer_token(provided)
    if rec:
        return {"authenticated": True, "device_id": rec["device_id"], "device_name": rec["device_name"]}

    raise HTTPException(status_code=401, detail="Invalid or revoked mobile Bearer token.")


class MobilePairRequest(BaseModel):
    pairing_code: str
    device_id: Optional[str] = None
    device_name: str = "Android Device"


class MobileModeRequest(BaseModel):
    action: str
    value: Optional[str] = None
    reason: Optional[str] = "Sedang sibuk"


class MobileChatRequest(BaseModel):
    text: str = ""
    mode: Optional[str] = None
    image_b64: Optional[str] = None
    image_mime: Optional[str] = "image/jpeg"
    audio_b64: Optional[str] = None
    audio_mime: Optional[str] = "audio/mp4"


class MobileApprovalDecisionRequest(BaseModel):
    decision: str
    payload_hash: str
    totp_code: Optional[str] = None


class MobileApprovalEditRequest(BaseModel):
    to_email: Optional[str] = None
    cc: Optional[str] = None
    subject: Optional[str] = None
    body_text: Optional[str] = None


class PhoneNotificationItem(BaseModel):
    package_name: str
    app_label: str = ""
    title: str = ""
    body: str = ""
    posted_at_ms: Optional[int] = None


class MobileNotificationsIngestRequest(BaseModel):
    notifications: List[PhoneNotificationItem]


class MobileNotificationsAckRequest(BaseModel):
    notif_ids: List[int]


async def _serialize_schedules(rows: List[Dict[str, Any]], limit: int = 20) -> List[Dict[str, Any]]:
    from core.schedule_engine import ScheduleRule, format_rule_summary_id

    out: List[Dict[str, Any]] = []
    for r in rows[:limit]:
        freq = "once"
        summary = r.get("message", "")
        start_time = ""
        anchor_date = ""
        by_weekday: List[int] = []
        nag_interval_min = int(r.get("nag_interval_min") or 10)
        nag_max = int(r.get("nag_max") or 6)
        raw_rule = r.get("rule_json")
        if raw_rule:
            try:
                rule = ScheduleRule.model_validate_json(raw_rule)
                freq = rule.freq
                summary = format_rule_summary_id(rule)
                start_time = rule.start_time or ""
                anchor_date = rule.anchor_date or ""
                by_weekday = list(rule.by_weekday or [])
                nag_interval_min = int(rule.nag_interval_min or 10)
                nag_max = int(rule.nag_max or 6)
            except Exception:
                pass
        out.append({
            "id": r["id"],
            "message": r.get("message", ""),
            "kind": r.get("kind", "reminder"),
            "status": r.get("status", "active"),
            "freq": freq,
            "next_fire_at": r.get("next_fire_at") or r.get("remind_at") or "",
            "summary": summary,
            "start_time": start_time,
            "anchor_date": anchor_date,
            "by_weekday": by_weekday,
            "nag_interval_min": nag_interval_min,
            "nag_max": nag_max,
        })
    return out


async def _collect_mobile_state() -> Dict[str, Any]:
    from core.llm import llm_provider
    active_persona = await db.get_active_persona()
    personas = await db.list_personas()
    approvals = await db.list_approvals(status="pending")
    important_notifs = await db.list_mobile_notifications(only_important=True, unsurfaced_only=True, limit=5)
    active_todos = await db.list_todos(include_done=False)
    active_scheds = await db.list_schedules_v2(include_all=False)
    serialized_scheds = await _serialize_schedules(active_scheds, limit=6)
    sleep_on = await is_sleeping()
    reply_mode = (await db.get_state("mobile_reply_mode", "auto") or "auto").strip().lower()
    if reply_mode not in _REPLY_MODES:
        reply_mode = "auto"

    return {
        "bot_name": BOT_NAME,
        "sleep_active": sleep_on,
        "busy_active": bool(busy_state.get("active")),
        "busy_message": busy_state.get("message") or "",
        "mobile_reply_mode": reply_mode,
        "active_persona": {
            "slug": active_persona.get("slug", "assistant"),
            "display_name": active_persona.get("display_name", BOT_NAME),
            "avatar_emoji": active_persona.get("avatar_emoji", ""),
        },
        "personas": [
            {"slug": p["slug"], "display_name": p["display_name"], "is_active": bool(p.get("is_active"))}
            for p in personas
        ],
        "pending_approvals_count": len(approvals),
        "pending_approvals": approvals[:5],
        "important_notifications_count": len(important_notifs),
        "important_notifications": important_notifs,
        "todos_active_count": len(active_todos),
        "todos_top": active_todos[:5],
        "upcoming_schedules": serialized_scheds,
        "system_metrics": get_system_metrics(),
        "llm": llm_provider.get_status_dict(),
    }


def _heuristic_triage_item(item: Dict[str, Any]) -> Dict[str, Any]:
    combined = f"{item.get('app_label', '')} {item.get('title', '')} {item.get('body', '')}".lower()
    pkg = (item.get("package_name") or "").lower()
    urgent_kw = ("urgent", "penting", "deadline", "meeting", "rapat", "transfer", "tagihan", "gagal", "error", "warning", "telepon", "missed call", "panggilan tak terjawab", "darurat", "interview")
    promo_kw = ("diskon", "promo", "cashback", "flash sale", "voucher", "gratis ongkir", "iklan")
    is_chat_or_mail = any(k in pkg for k in ("whatsapp", "telegram", "discord", "gmail", "mail", "calendar", "slack", "teams"))

    if any(k in combined for k in promo_kw):
        prio, imp, cat = "low", False, "promo"
    elif any(k in combined for k in urgent_kw):
        prio, imp, cat = "critical", True, "urgent"
    elif is_chat_or_mail:
        prio, imp, cat = "important", True, "message"
    else:
        prio, imp, cat = "normal", False, "general"

    title = item.get("title") or item.get("app_label") or "Notifikasi"
    body = item.get("body") or ""
    snippet = f"{item.get('app_label')}: {title}" + (f" — {body[:120]}" if body else "")
    return {
        "notif_id": item["notif_id"],
        "priority": prio,
        "is_important": imp,
        "category": cat,
        "summary": snippet[:240],
    }


async def _classify_notifications_locally(items: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], str]:
    """Deterministic zero-LLM phone notification classifier and formatter (zero API token cost)."""
    if not items:
        return [], ""

    results: List[Dict[str, Any]] = []
    for it in items[:20]:
        tr = _heuristic_triage_item(it)
        await db.update_mobile_notification_triage(
            notif_id=it["notif_id"],
            priority=tr["priority"],
            is_important=tr["is_important"],
            summary=tr["summary"],
            category=tr["category"],
        )
        results.append({**it, **tr})

    sync_lines = [f"- {r['summary']}" for r in results if r.get("priority") != "low"]
    batch_digest = "\n".join(sync_lines[:6]) if sync_lines else ""
    return results, batch_digest


@mobile_router.post("/pair")
async def pair_mobile_device(req: MobilePairRequest):
    code = (req.pairing_code or "").strip()
    if not code:
        raise HTTPException(status_code=422, detail="pairing_code wajib diisi.")
    dev_id = (req.device_id or "").strip() or (os.getenv("MOBILE_CLIENT_ID", MOBILE_CLIENT_ID).strip() or "android-mobile")
    ok, msg = await db.redeem_pairing_code(code, "mobile", dev_id)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    token = await db.issue_mobile_device_token(dev_id, req.device_name, GLOBAL_OWNER_ID)
    state = await _collect_mobile_state()
    return {
        "status": "paired",
        "token": token,
        "device_id": dev_id,
        "device_name": req.device_name,
        "state": state,
    }


@mobile_router.get("/state")
async def get_mobile_state(auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    state = await _collect_mobile_state()
    state["device"] = {"device_id": auth["device_id"], "device_name": auth["device_name"]}
    return state


@mobile_router.get("/history")
async def get_mobile_chat_history(
    limit: int = 40,
    before_id: Optional[int] = None,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    lim = max(1, min(int(limit), 100))
    active = await db.get_active_persona()
    p_slug = active.get("slug", "assistant")
    win = await db.load_owner_history_window(
        GLOBAL_OWNER_ID,
        limit=lim,
        persona_slug=p_slug,
        before_id=before_id,
    )
    return {
        "persona_slug": p_slug,
        "active_persona": {
            "slug": p_slug,
            "display_name": active.get("display_name", BOT_NAME),
        },
        "has_older": win["has_older"],
        "oldest_msg_id": win["oldest_msg_id"],
        "latest_msg_id": win["latest_msg_id"],
        "messages": win["messages"],
    }


@mobile_router.get("/ui/{widget_id}/document")
async def get_mobile_ui_widget_document(
    widget_id: str,
    theme: str = "dark",
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.ui_sandbox import build_sandbox_shell_html, create_android_bridge_token

    w = await db.get_ui_widget(widget_id, GLOBAL_OWNER_ID)
    if not w:
        raise HTTPException(status_code=404, detail="Widget UI tidak ditemukan")
    feats = await db.get_feature_settings()
    default_theme = feats.get("ui_sandbox_default_theme", "auto")
    if default_theme in ("dark", "light"):
        clean_theme = default_theme
    else:
        clean_theme = "light" if (theme or "").strip().lower() == "light" else "dark"
    allow_send = bool(feats.get("ui_sandbox_allow_send", True))
    bridge_token = create_android_bridge_token()
    srcdoc = build_sandbox_shell_html(
        widget_id=w["widget_id"],
        raw_html=w["html_content"],
        initial_height=int(w.get("height") or 360),
        theme=clean_theme,
        android_bridge_token=bridge_token,
        allow_send=allow_send,
    )
    return {
        "widget_id": w["widget_id"],
        "title": w["title"],
        "height": int(w.get("height") or 360),
        "allow_send": allow_send,
        "srcdoc": srcdoc,
        "bridge_token": bridge_token,
    }


@mobile_router.post("/mode")
async def update_mobile_mode(req: MobileModeRequest, auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    act = (req.action or "").strip().lower()
    if act == "toggle_sleep":
        cur = await is_sleeping()
        await set_sleeping(not cur)
        await db.write_audit_log(f"mobile:{auth['device_id']}", "mobile_toggle_sleep", None, {"sleep": not cur})
    elif act == "toggle_busy":
        new_val = not bool(busy_state.get("active"))
        busy_state["active"] = new_val
        if new_val and req.reason:
            busy_state["message"] = req.reason[:120]
        await db.set_state("busy_active", "1" if new_val else "0")
        await db.write_audit_log(f"mobile:{auth['device_id']}", "mobile_toggle_busy", None, {"busy": new_val})
    elif act == "cycle_reply_mode":
        cur = (await db.get_state("mobile_reply_mode", "auto") or "auto").strip().lower()
        idx = _REPLY_MODES.index(cur) if cur in _REPLY_MODES else 0
        nxt = _REPLY_MODES[(idx + 1) % len(_REPLY_MODES)]
        await db.set_state("mobile_reply_mode", nxt)
    elif act == "set_reply_mode":
        val = (req.value or "auto").strip().lower()
        if val not in _REPLY_MODES:
            raise HTTPException(status_code=400, detail="Mode harus auto, short, atau detailed.")
        await db.set_state("mobile_reply_mode", val)
    elif act == "activate_persona":
        slug = (req.value or "").strip().lower()
        ok = await db.set_active_persona(slug, actor=f"mobile:{auth['device_id']}")
        if not ok:
            raise HTTPException(status_code=404, detail=f"Persona '{slug}' tidak ditemukan.")
    else:
        raise HTTPException(status_code=400, detail=f"Action mode tidak dikenal: {act}")

    state = await _collect_mobile_state()
    return {"status": "ok", "state": state}


@mobile_router.post("/chat")
async def mobile_chat_endpoint(req: MobileChatRequest, auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    attachments: List[Dict[str, str]] = []
    if req.image_b64:
        attachments.append({
            "filename": "mobile_image.jpg",
            "content_type": req.image_mime or "image/jpeg",
            "data_b64": req.image_b64,
        })
    if req.audio_b64:
        attachments.append({
            "filename": "mobile_voice.m4a",
            "content_type": req.audio_mime or "audio/mp4",
            "data_b64": req.audio_b64,
        })

    text = (req.text or "").strip()
    if not text and req.audio_b64:
        text = "Dengarkan pesan suara ini lalu jawab langsung maksud dan permintaanku."
    elif not text and req.image_b64:
        text = "Tolong lihat dan jelaskan gambar ini."
    if not text and not attachments:
        raise HTTPException(status_code=400, detail="Pesan teks atau lampiran audio/gambar wajib diisi.")

    mode = req.mode
    if not mode:
        pref = (await db.get_state("mobile_reply_mode", "auto") or "auto").strip().lower()
        if pref in ("short", "detailed"):
            mode = pref.upper()

    import time as _t
    res = await chat_endpoint(
        ChatRequest(
            platform="mobile",
            external_id=auth["device_id"],
            channel_id=auth["device_id"],
            message_id=f"mob_{int(_t.time() * 1000)}",
            text=text,
            is_dm=True,
            is_mentioned=True,
            mode=mode,
            image_attachments=attachments or None,
        )
    )
    active = await db.get_active_persona()
    tts_prose, _ = _clean_text_for_speech(res.text or "")
    return {
        "reply": res.text,
        "tts_text": tts_prose,
        "mode": res.mode,
        "persona": {"slug": active.get("slug", "assistant"), "display_name": active.get("display_name", BOT_NAME)},
        "approval_requests": res.approval_requests or [],
        "attachments": res.attachments or [],
        "ui_widgets": res.ui_widgets or [],
        "media_card": res.media_card,
        "task_id": res.task_id,
    }


class MobileVoiceRequest(BaseModel):
    audio_b64: str
    audio_mime: str = "audio/mp4"
    caption: str = ""
    mode: Optional[str] = None


@mobile_router.post("/voice")
async def mobile_voice_upload(
    req: MobileVoiceRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    b64 = (req.audio_b64 or "").strip()
    if "," in b64 and b64.startswith("data:"):
        b64 = b64.split(",", 1)[1]
    if not b64:
        raise HTTPException(status_code=400, detail="Data audio kosong.")
    if len(b64) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Ukuran audio melebihi batas.")

    ctype = (req.audio_mime or "audio/mp4").split(";", 1)[0].strip().lower()
    if not ctype.startswith("audio/"):
        ctype = "audio/mp4"
    return await mobile_chat_endpoint(
        MobileChatRequest(
            text=(req.caption or "").strip(),
            mode=req.mode,
            audio_b64=b64,
            audio_mime=ctype,
        ),
        auth=auth,
    )


@mobile_router.get("/approvals")
async def mobile_list_approvals(
    status: str = "pending",
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    return {"approvals": await db.list_approvals(status=status)}


@mobile_router.patch("/approvals/{approval_id}")
async def mobile_edit_approval(
    approval_id: str,
    req: MobileApprovalEditRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    rec = await db.get_approval_with_call(approval_id)
    if not rec or rec.get("status") != "pending":
        raise HTTPException(status_code=404, detail="Approval pending tidak ditemukan.")
    cur_args = json.loads(rec.get("args_json") or "{}")
    if req.to_email is not None and req.to_email.strip():
        cur_args["to_email"] = req.to_email.strip()
    if req.cc is not None:
        cur_args["cc"] = req.cc.strip() or None
    if req.subject is not None and req.subject.strip():
        cur_args["subject"] = req.subject.strip()
    if req.body_text is not None and req.body_text.strip():
        cur_args["body_text"] = req.body_text.strip()
    _, c_dict, new_hash, new_sum = registry.validate_and_canonicalize(rec["tool_name"], cur_args)
    ok = await db.update_pending_approval_args(approval_id, c_dict, new_hash, new_sum)
    if not ok:
        raise HTTPException(status_code=400, detail="Gagal memperbarui draf approval.")
    await db.write_audit_log(f"mobile:{auth['device_id']}", "approval_draft_edited", approval_id, {"tool": rec["tool_name"]})
    return {"status": "updated", "approval_id": approval_id, "payload_hash": new_hash, "summary": new_sum, "args": c_dict}


@mobile_router.post("/approvals/{approval_id}/decision")
async def mobile_decide_approval(
    approval_id: str,
    req: MobileApprovalDecisionRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    ok, msg = await process_approval_decision(
        approval_id=approval_id,
        decision=req.decision,
        payload_hash=req.payload_hash,
        decided_via=f"mobile:{auth['device_id']}",
        totp_code=req.totp_code,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "ok", "message": msg}


@mobile_router.post("/notifications/ingest")
async def ingest_phone_notifications(
    req: MobileNotificationsIngestRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    sanitized_items: List[Dict[str, Any]] = []
    for n in req.notifications[:30]:
        clean_title = _mask_sensitive_text(n.title)
        clean_body = _mask_sensitive_text(n.body)
        if _is_noise_notification(clean_title, clean_body):
            continue
        sanitized_items.append({
            "package_name": n.package_name,
            "app_label": n.app_label or n.package_name,
            "title": clean_title,
            "body": clean_body,
            "posted_at_ms": n.posted_at_ms,
        })

    inserted = await db.store_mobile_notifications(auth["device_id"], sanitized_items)
    classified, digest = await _classify_notifications_locally(inserted)
    try:
        from core.automations import evaluate_phone_notif_triggers
        await evaluate_phone_notif_triggers(classified)
    except Exception as auto_n_err:
        print(f"[AUTOMATION NOTIF WARN] {auto_n_err}")
    desktop_sync_items = [r for r in classified if r.get("priority") != "low"]
    important_alerts = [
        {
            "notif_id": r["notif_id"],
            "app_label": r["app_label"],
            "title": r["title"],
            "priority": r["priority"],
            "category": r["category"],
            "summary": r["summary"],
        }
        for r in classified
        if r.get("is_important")
    ]

    if desktop_sync_items:
        desktop_msg = "[Notifikasi HP]\n" + (digest or "\n".join(f"- {a['summary']}" for a in desktop_sync_items[:6]))
        conn = await db.get_db()
        try:
            await conn.execute(
                """
                INSERT INTO outbox (platform, target_id, content, meta_json, delivered, desktop_delivered, mobile_delivered, created_at)
                VALUES ('desktop', 'owner', ?, '{}', 1, 0, 1, ?)
                """,
                (desktop_msg, db.utc_now_str()),
            )
            await conn.commit()
        finally:
            await conn.close()

    return {
        "status": "ok",
        "ingested_count": len(inserted),
        "important_alerts": important_alerts,
        "batch_summary": digest,
    }


@mobile_router.get("/notifications/summary")
async def get_phone_notifications_summary(
    only_important: bool = False,
    include_read: bool = False,
    limit: int = 25,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    rows = await db.list_mobile_notifications(
        only_important=only_important,
        unsurfaced_only=not include_read,
        limit=limit,
    )
    unread_imp = [r for r in rows if r.get("is_important") and not r.get("surfaced_to_user")]
    return {
        "status": "ok",
        "unread_important_count": len(unread_imp),
        "notifications": rows,
    }


@mobile_router.post("/notifications/ack")
async def ack_phone_notifications(
    req: MobileNotificationsAckRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    updated = await db.mark_mobile_notifications_surfaced(req.notif_ids)
    return {"status": "ok", "acked": updated}


@mobile_router.post("/outbox/poll")
async def mobile_poll_outbox(
    limit: int = 10,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    rows = await db.fetch_and_mark_mobile_outbox(limit=limit)
    items = []
    for row in rows:
        meta = row.get("meta") or {}
        items.append({
            "id": row["id"],
            "platform": row.get("platform") or "discord",
            "target_id": row.get("target_id") or "",
            "content": row.get("content") or "",
            "created_at": row.get("created_at") or "",
            "popup": bool(meta.get("popup", False)),
            "title": str(meta.get("title") or BOT_NAME),
            "kind": str(meta.get("kind") or "outbox"),
            "reminder_id": meta.get("reminder_id"),
            "rule_id": meta.get("rule_id"),
        })
    return {"items": items, "messages": items}


class MobileFinanceTxnRequest(BaseModel):
    kind: str
    amount_raw: str
    account_id: int
    to_account_id: Optional[int] = None
    category_id: Optional[int] = None
    note: str = ""


class MobileAgendaSnoozeRequest(BaseModel):
    duration: str = "15m"


@mobile_router.get("/finance/summary")
async def mobile_finance_summary(
    period: str = "ini",
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    if not getattr(core_cfg, "FEATURE_FINANCE", True):
        raise HTTPException(status_code=403, detail="Fitur keuangan dinonaktifkan.")
    from core.finance_engine import (
        compute_account_balances,
        compute_monthly_report,
        format_idr,
        get_recent_transactions,
        list_categories,
    )

    accounts, total_idr = await compute_account_balances(include_archived=False)
    for a in accounts:
        a["balance_formatted"] = format_idr(int(a["balance_idr"]))
    categories = await list_categories(include_archived=False)
    report = await compute_monthly_report(period)
    report["total_income_formatted"] = format_idr(report["total_income_idr"])
    report["total_expense_formatted"] = format_idr(report["total_expense_idr"])
    report["net_formatted"] = format_idr(report["net_idr"])
    recent = await get_recent_transactions(limit=12)
    for r in recent:
        r["amount_formatted"] = format_idr(int(r["amount_idr"]))
    return {
        "status": "ok",
        "total_balance_idr": total_idr,
        "total_balance_formatted": format_idr(total_idr),
        "accounts": accounts,
        "categories": categories,
        "report": report,
        "recent_transactions": recent,
    }


@mobile_router.post("/finance/transactions")
async def mobile_finance_record_txn(
    body: MobileFinanceTxnRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.finance_engine import format_idr, parse_strict_amount, record_transaction
    import secrets as _sec
    import time as _t

    try:
        amt = parse_strict_amount(str(body.amount_raw))
        if body.kind not in ("income", "expense", "transfer"):
            raise ValueError("Jenis transaksi harus income, expense, atau transfer.")
        if body.kind == "transfer" and (not body.to_account_id or int(body.to_account_id) == int(body.account_id)):
            raise ValueError("Akun tujuan transfer harus berbeda.")
        if body.kind in ("income", "expense") and not body.category_id:
            raise ValueError("Kategori wajib dipilih.")
        ref = f"mob_{int(_t.time() * 1000)}_{_sec.token_hex(3)}"
        row, created = await record_transaction(
            kind=body.kind,
            amount_idr=amt,
            account_id=int(body.account_id),
            to_account_id=int(body.to_account_id) if body.to_account_id else None,
            category_id=int(body.category_id) if body.category_id else None,
            note=body.note,
            source="web",
            source_ref=ref,
        )
        row["amount_formatted"] = format_idr(int(row["amount_idr"]))
        return {"status": "ok", "transaction": row, "created": created}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@mobile_router.get("/agenda")
async def mobile_get_agenda(
    range_spec: str = "hari ini",
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.api.routes import render_local_agenda_text
    agenda_text = await render_local_agenda_text(range_spec)
    schedules = await db.list_schedules_v2(include_all=False)
    serialized = await _serialize_schedules(schedules, limit=25)
    return {"agenda_text": agenda_text, "schedules": serialized}


class MobileTodoCreateRequest(BaseModel):
    title: str
    priority: str = "MEDIUM"
    project: str = "General"


class MobileScheduleCreateRequest(BaseModel):
    title: str
    mode: str = "single"
    kind: str = "reminder"
    freq: str = "once"
    start_time: str = "07:00"
    end_time: Optional[str] = None
    anchor_date: Optional[str] = None
    by_weekday: Optional[List[int]] = None
    by_monthday: Optional[List[int]] = None
    interval: int = 1
    lead_minutes: Optional[int] = None
    nag_interval_min: int = 10
    nag_max: int = 6


class MobileScheduleStatusRequest(BaseModel):
    status: str


class MobilePushConfigRequest(BaseModel):
    ntfy_url: Optional[str] = None
    ntfy_token: Optional[str] = None
    ntfy_enabled: Optional[bool] = None
    test_push: bool = False


@mobile_router.get("/todos")
async def mobile_list_todos(
    include_done: bool = True,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    todos = await db.list_todos(include_done=include_done)
    return {"status": "ok", "todos": todos}


@mobile_router.post("/todos")
async def mobile_create_todo(
    req: MobileTodoCreateRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    clean_title = (req.title or "").strip()[:200]
    if not clean_title:
        raise HTTPException(status_code=422, detail="Judul To-Do tidak boleh kosong.")
    tid = await db.add_todo(title=clean_title, project=req.project, priority=req.priority)
    from core.mobile_push import publish_mobile_event
    publish_mobile_event({"type": "state_changed", "source": "todo_created", "todo_id": tid})
    return {"status": "created", "todo_id": tid}


@mobile_router.api_route("/todos/{todo_id}/toggle", methods=["PATCH", "POST"])
async def mobile_toggle_todo(
    todo_id: int,
    done: bool = True,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    ok = await db.set_todo_done(todo_id, done)
    if not ok:
        raise HTTPException(status_code=404, detail="To-Do tidak ditemukan.")
    from core.mobile_push import publish_mobile_event
    publish_mobile_event({"type": "state_changed", "source": "todo_toggled", "todo_id": todo_id, "done": done})
    return {"status": "ok", "todo_id": todo_id, "done": done}


@mobile_router.delete("/todos/{todo_id}")
async def mobile_delete_todo(
    todo_id: int,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    ok = await db.delete_todo(todo_id)
    if not ok:
        raise HTTPException(status_code=404, detail="To-Do tidak ditemukan.")
    from core.mobile_push import publish_mobile_event
    publish_mobile_event({"type": "state_changed", "source": "todo_deleted", "todo_id": todo_id})
    return {"status": "deleted", "todo_id": todo_id}


@mobile_router.post("/schedules")
async def mobile_create_schedule(
    req: MobileScheduleCreateRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.schedule_engine import ScheduleRule, compute_next_occurrences, format_rule_summary_id

    now_local = datetime.datetime.now(LOCAL_TZ)
    today_str = now_local.date().isoformat()
    freq = (req.freq or ("once" if req.mode == "single" else "daily")).strip().lower()
    if req.mode == "single":
        freq = "once"

    anchor = (req.anchor_date or "").strip() or today_str
    by_wd = req.by_weekday
    if freq == "weekly" and not by_wd:
        by_wd = [0, 1, 2, 3, 4]

    try:
        rule = ScheduleRule(
            kind=(req.kind or "reminder").strip().lower(),
            title=req.title,
            freq=freq,
            interval=max(1, min(int(req.interval), 365)),
            by_weekday=by_wd if freq == "weekly" else None,
            by_monthday=req.by_monthday if freq == "monthly" else None,
            start_time=(req.start_time or "07:00").strip(),
            end_time=(req.end_time or "").strip() or None,
            lead_minutes=req.lead_minutes,
            nag_interval_min=max(1, min(int(req.nag_interval_min), 240)),
            nag_max=max(1, min(int(req.nag_max), 30)),
            anchor_date=anchor,
        )
    except Exception as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    next_list = compute_next_occurrences(rule, now_utc, limit=1, include_equal=True)
    if not next_list:
        raise HTTPException(status_code=400, detail="Waktu jadwal yang dipilih sudah lewat.")
    next_utc_str = next_list[0].strftime("%Y-%m-%d %H:%M:%S")

    rid = await db.create_schedule_v2(
        user_id=auth["device_id"],
        rule_dict=rule.model_dump(),
        next_fire_utc_str=next_utc_str,
        delivery_platform="mobile",
        global_owner_id=GLOBAL_OWNER_ID,
    )
    from core.mobile_push import publish_mobile_event
    publish_mobile_event({"type": "state_changed", "source": "schedule_created", "reminder_id": rid})
    return {
        "status": "created",
        "reminder_id": rid,
        "next_fire_at": next_utc_str,
        "summary": format_rule_summary_id(rule),
    }


class MobileScheduleUpdateRequest(BaseModel):
    title: Optional[str] = None
    kind: Optional[str] = None
    freq: Optional[str] = None
    start_time: Optional[str] = None
    anchor_date: Optional[str] = None
    by_weekday: Optional[List[int]] = None
    nag_interval_min: Optional[int] = None
    nag_max: Optional[int] = None


@mobile_router.api_route("/schedules/{reminder_id}", methods=["PATCH", "PUT"])
async def mobile_update_schedule(
    reminder_id: int,
    req: MobileScheduleUpdateRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    rec = await db.get_schedule_by_id(reminder_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    from core.scheduler import _load_rule_from_row
    from core.schedule_engine import ScheduleRule, compute_next_occurrences, format_rule_summary_id

    cur_rule = _load_rule_from_row(rec)
    data = cur_rule.model_dump()
    if req.title is not None:
        clean_title = req.title.strip()[:200]
        if not clean_title:
            raise HTTPException(status_code=422, detail="Judul jadwal tidak boleh kosong.")
        data["title"] = clean_title
    if req.kind is not None:
        data["kind"] = req.kind.strip().lower()
    if req.freq is not None:
        data["freq"] = req.freq.strip().lower()
    if req.start_time is not None:
        data["start_time"] = req.start_time.strip()
    if req.anchor_date is not None:
        data["anchor_date"] = req.anchor_date.strip() or None
    if req.by_weekday is not None:
        data["by_weekday"] = req.by_weekday if data.get("freq") == "weekly" else None
    elif data.get("freq") != "weekly":
        data["by_weekday"] = None
    if req.nag_interval_min is not None:
        data["nag_interval_min"] = max(1, min(int(req.nag_interval_min), 240))
    if req.nag_max is not None:
        data["nag_max"] = max(1, min(int(req.nag_max), 30))

    try:
        rule = ScheduleRule.model_validate(data)
    except Exception as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    next_list = compute_next_occurrences(rule, now_utc, limit=1, include_equal=True)
    if not next_list:
        raise HTTPException(status_code=400, detail="Waktu jadwal yang dipilih sudah lewat.")
    next_utc_str = next_list[0].strftime("%Y-%m-%d %H:%M:%S")
    ok = await db.update_schedule_v2(reminder_id, rule.model_dump(), next_utc_str)
    if not ok:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    from core.mobile_push import publish_mobile_event
    publish_mobile_event({"type": "state_changed", "source": "schedule_updated", "reminder_id": reminder_id})
    return {
        "status": "updated",
        "reminder_id": reminder_id,
        "next_fire_at": next_utc_str,
        "summary": format_rule_summary_id(rule),
    }


@mobile_router.api_route("/schedules/{reminder_id}/status", methods=["PATCH", "POST"])
async def mobile_set_schedule_status(
    reminder_id: int,
    req: MobileScheduleStatusRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    st = (req.status or "").strip().lower()
    if st not in ("active", "paused"):
        raise HTTPException(status_code=400, detail="Status harus active atau paused.")
    ok = await db.set_schedule_status(reminder_id, st)
    if not ok:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    from core.mobile_push import publish_mobile_event
    publish_mobile_event({"type": "state_changed", "source": "schedule_status", "reminder_id": reminder_id, "status": st})
    return {"status": st, "reminder_id": reminder_id}


@mobile_router.delete("/schedules/{reminder_id}")
async def mobile_delete_schedule(
    reminder_id: int,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    ok = await db.set_schedule_status(reminder_id, "deleted")
    if not ok:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    from core.mobile_push import publish_mobile_event
    publish_mobile_event({"type": "state_changed", "source": "schedule_deleted", "reminder_id": reminder_id})
    return {"status": "deleted", "reminder_id": reminder_id}


@mobile_router.get("/push/config")
async def mobile_get_push_config(auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    from core.mobile_push import get_push_config
    cfg = await get_push_config()
    return {"status": "ok", **cfg}


@mobile_router.post("/push/config")
async def mobile_save_push_config(
    req: MobilePushConfigRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.mobile_push import get_push_config, send_ntfy_push

    if req.ntfy_url is not None:
        clean_url = req.ntfy_url.strip()
        if clean_url and not (clean_url.startswith("http://") or clean_url.startswith("https://")):
            raise HTTPException(status_code=400, detail="ntfy URL harus diawali http:// atau https://")
        await db.set_state("mobile_ntfy_url", clean_url)
    if req.ntfy_token is not None:
        await db.set_state("mobile_ntfy_token", req.ntfy_token.strip())
    if req.ntfy_enabled is not None:
        await db.set_state("mobile_ntfy_enabled", "1" if req.ntfy_enabled else "0")

    cfg = await get_push_config()
    test_result = None
    if req.test_push:
        ok, detail = await send_ntfy_push(
            title=f"{BOT_NAME} • Test Push",
            body=f"Push instan ntfy berhasil tersambung ke server {BOT_NAME}.",
            priority="default",
        )
        test_result = {"ok": ok, "detail": detail}
    return {"status": "ok", **cfg, "test_result": test_result}


@mobile_router.get("/events/stream")
async def mobile_events_stream(
    request: Request,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.mobile_push import subscribe_mobile_events, unsubscribe_mobile_events

    q = subscribe_mobile_events()

    async def event_generator():
        try:
            yield f"event: ready\ndata: {json.dumps({'status': 'connected', 'device_id': auth['device_id']})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=25.0)
                    yield f"event: message\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            unsubscribe_mobile_events(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@mobile_router.post("/agenda/{reminder_id}/done")
async def mobile_done_agenda(
    reminder_id: int,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    occs = await db.get_active_occurrences_for_snooze_or_done(reminder_id)
    if occs:
        await db.ack_occurrence_done(occs[0]["occurrence_id"])
    else:
        ok = await db.set_schedule_status(reminder_id, "completed")
        if not ok:
            raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    return {"status": "done", "reminder_id": reminder_id}


@mobile_router.post("/agenda/{reminder_id}/snooze")
async def mobile_snooze_agenda(
    reminder_id: int,
    req: MobileAgendaSnoozeRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.scheduler import parse_time_input, utc_to_str
    snz_utc, _ = parse_time_input(f"{req.duration} snooze")
    occs = await db.get_active_occurrences_for_snooze_or_done(reminder_id)
    if not occs:
        raise HTTPException(status_code=400, detail="Tidak ada kemunculan aktif untuk di-snooze.")
    await db.snooze_occurrence(occs[0]["occurrence_id"], utc_to_str(snz_utc))
    return {"status": "snoozed", "reminder_id": reminder_id}


class MobileProactiveRuleCreateRequest(BaseModel):
    name: str
    trigger_type: str = "schedule"
    time_hhmm: Optional[str] = None
    weekdays: List[int] = []
    idle_hours: Optional[float] = None
    context_prompt: str
    include_briefing_card: bool = False
    enabled: bool = True
    popup_title: str = ""


class MobileProactiveRuleToggleRequest(BaseModel):
    enabled: Optional[bool] = None


@mobile_router.get("/proactive-rules")
async def mobile_list_proactive_rules(auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    return {
        "rules": await db.list_proactive_rules(),
        "settings": await db.get_proactive_settings(),
    }


class MobileProactiveSettingsRequest(BaseModel):
    quiet_enabled: Optional[bool] = None
    quiet_start: Optional[str] = None
    quiet_end: Optional[str] = None
    respect_sleep_mode: Optional[bool] = None


@mobile_router.get("/proactive-settings")
async def mobile_get_proactive_settings(auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    return {"status": "ok", **(await db.get_proactive_settings())}


@mobile_router.post("/proactive-settings")
async def mobile_update_proactive_settings(
    req: MobileProactiveSettingsRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    try:
        cfg = await db.update_proactive_settings(
            quiet_enabled=req.quiet_enabled,
            quiet_start=req.quiet_start,
            quiet_end=req.quiet_end,
            respect_sleep_mode=req.respect_sleep_mode,
        )
        return {"status": "ok", **cfg}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


class MobileClearWatermarkRequest(BaseModel):
    persona_slug: str = "assistant"
    clear_before_id: int = 0


@mobile_router.get("/chat/clear-watermark")
async def mobile_get_chat_clear_watermark(auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    return {"status": "ok", "watermarks": await db.get_chat_clear_watermarks()}


@mobile_router.post("/chat/clear-watermark")
async def mobile_set_chat_clear_watermark(
    req: MobileClearWatermarkRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    wms = await db.set_chat_clear_watermark(req.persona_slug, req.clear_before_id)
    return {"status": "ok", "watermarks": wms}


class MobileProactiveRuleUpdateRequest(BaseModel):
    name: Optional[str] = None
    trigger_type: Optional[str] = None
    time_hhmm: Optional[str] = None
    weekdays: Optional[List[int]] = None
    idle_hours: Optional[float] = None
    context_prompt: Optional[str] = None
    include_briefing_card: Optional[bool] = None
    enabled: Optional[bool] = None
    popup_title: Optional[str] = None


class MobileLLMModelConfigRequest(BaseModel):
    active_model: Optional[str] = None
    fallback_models: Optional[List[str]] = None
    auto_fallback: Optional[bool] = None


@mobile_router.post("/proactive-rules")
async def mobile_create_proactive_rule(
    req: MobileProactiveRuleCreateRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    try:
        rule = await db.create_proactive_rule(
            name=req.name,
            trigger_type=req.trigger_type,
            context_prompt=req.context_prompt,
            time_hhmm=req.time_hhmm,
            weekdays=req.weekdays,
            idle_hours=req.idle_hours,
            include_briefing_card=req.include_briefing_card,
            enabled=req.enabled,
            popup_title=req.popup_title,
        )
        from core.mobile_push import publish_mobile_event
        publish_mobile_event({"type": "state_changed", "source": "proactive_created", "rule_id": rule.get("rule_id")})
        return {"status": "ok", "rule": rule}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@mobile_router.api_route("/proactive-rules/{rule_id}", methods=["PATCH", "PUT"])
async def mobile_update_proactive_rule(
    rule_id: int,
    req: MobileProactiveRuleUpdateRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    try:
        fields = req.model_dump(exclude_unset=True)
        rule = await db.update_proactive_rule(rule_id, **fields)
        if not rule:
            raise HTTPException(status_code=404, detail="Aturan proaktif tidak ditemukan.")
        from core.mobile_push import publish_mobile_event
        publish_mobile_event({"type": "state_changed", "source": "proactive_updated", "rule_id": rule_id})
        return {"status": "ok", "rule": rule}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@mobile_router.post("/proactive-rules/{rule_id}/toggle")
async def mobile_toggle_proactive_rule(
    rule_id: int,
    req: Optional[MobileProactiveRuleToggleRequest] = None,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    rule = await db.toggle_proactive_rule(rule_id, enabled=(req.enabled if req else None))
    if not rule:
        raise HTTPException(status_code=404, detail="Aturan proaktif tidak ditemukan.")
    from core.mobile_push import publish_mobile_event
    publish_mobile_event({"type": "state_changed", "source": "proactive_toggled", "rule_id": rule_id})
    return {"status": "ok", "rule": rule}


@mobile_router.post("/proactive-rules/{rule_id}/test")
async def mobile_test_proactive_rule(
    rule_id: int,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.scheduler import execute_proactive_rule_by_id
    res = await execute_proactive_rule_by_id(rule_id, force_test=True)
    if res is None:
        raise HTTPException(status_code=404, detail="Aturan proaktif tidak ditemukan.")
    return res


@mobile_router.get("/models")
async def mobile_get_models(auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    from core.llm import llm_provider
    return llm_provider.get_status_dict()


@mobile_router.post("/models")
async def mobile_update_models(
    req: MobileLLMModelConfigRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.llm import llm_provider
    status = await llm_provider.update_config(
        active_model=req.active_model,
        fallback_models=req.fallback_models,
        auto_fallback=req.auto_fallback,
    )
    await db.write_audit_log(f"mobile:{auth['device_id']}", "llm_model_updated", None, status)
    from core.mobile_push import publish_mobile_event
    publish_mobile_event({"type": "state_changed", "source": "llm_model_updated", "active_model": status.get("active_model")})
    return status


@mobile_router.delete("/proactive-rules/{rule_id}")
async def mobile_delete_proactive_rule(
    rule_id: int,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    try:
        ok = await db.delete_proactive_rule(rule_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Aturan proaktif tidak ditemukan.")
        from core.mobile_push import publish_mobile_event
        publish_mobile_event({"type": "state_changed", "source": "proactive_deleted", "rule_id": rule_id})
        return {"status": "deleted", "rule_id": rule_id}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


class MobileMediaDownloadRequest(BaseModel):
    media_id: str
    option_id: str


@mobile_router.post("/media/download-job")
async def mobile_media_download_job(
    req: MobileMediaDownloadRequest,
    request: Request,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.media_downloader import download_media, build_public_download_url
    try:
        res = await download_media(req.media_id, req.option_id, platform="mobile")
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=422, detail=str(re_err))
    res["download_url"] = build_public_download_url(res["download_path"], str(request.base_url))
    return res


# ==========================================
# PUBLIC FEATURES: SETTINGS, CLIPBOARD, AUTOMATIONS
# ==========================================
class MobileFeatureSettingsPatch(BaseModel):
    clipboard_sync_enabled: Optional[bool] = None
    clipboard_history_limit: Optional[int] = None
    automations_enabled: Optional[bool] = None
    ui_sandbox_enabled: Optional[bool] = None
    ui_sandbox_default_theme: Optional[str] = None
    ui_sandbox_allow_send: Optional[bool] = None


class MobileClipboardPushRequest(BaseModel):
    content: str = Field(..., max_length=12000)
    source_device: Optional[str] = "android"


class MobileAutomationUpsertRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    event_type: str = Field(..., pattern=r"^(phone_notif|email_important|desktop_battery)$")
    condition: Dict[str, Any] = {}
    action_mode: str = Field(default="notify")
    delivery_targets: List[str] = ["desktop", "mobile"]
    cooldown_min: int = Field(default=15, ge=1, le=1440)


class MobileBatteryTriggerRequest(BaseModel):
    battery_pct: int = Field(..., ge=0, le=100)
    on_battery: Optional[bool] = None


@mobile_router.get("/features")
async def mobile_get_features(auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    feats = await db.get_feature_settings()
    return {"status": "ok", **feats}


@mobile_router.post("/features")
async def mobile_update_features(
    req: MobileFeatureSettingsPatch,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    try:
        patch = req.model_dump(exclude_unset=True)
        feats = await db.update_feature_settings(patch)
        return {"status": "ok", **feats}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@mobile_router.get("/clipboard")
async def mobile_get_clipboard(limit: int = 20, auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    feats = await db.get_feature_settings()
    enabled = bool(feats.get("clipboard_sync_enabled", True))
    hist_limit = int(feats.get("clipboard_history_limit", 50))
    items = await db.list_clipboard_items(limit=limit) if enabled else []
    return {"status": "ok", "enabled": enabled, "limit": hist_limit, "items": items}


@mobile_router.post("/clipboard")
async def mobile_push_clipboard(
    req: MobileClipboardPushRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    feats = await db.get_feature_settings()
    if not feats.get("clipboard_sync_enabled", True):
        raise HTTPException(status_code=403, detail="Fitur Universal Clipboard sedang dinonaktifkan.")
    try:
        item = await db.save_clipboard_item(content=req.content, source_device=req.source_device or "android")
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    if not item.get("deduplicated"):
        from core.mobile_push import publish_mobile_event
        publish_mobile_event({
            "type": "clipboard_updated",
            "item_id": item["item_id"],
            "source_device": item["source_device"],
            "content_hash": item["content_hash"],
        })
    return {"status": "ok", "item": item}


@mobile_router.delete("/clipboard")
async def mobile_clear_clipboard(auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    deleted = await db.clear_clipboard_items(GLOBAL_OWNER_ID)
    return {"status": "ok", "deleted": deleted}


@mobile_router.get("/automations")
async def mobile_list_automations(auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    feats = await db.get_feature_settings()
    return {
        "status": "ok",
        "enabled": bool(feats.get("automations_enabled", True)),
        "rules": await db.list_automation_rules(),
    }


@mobile_router.post("/automations")
async def mobile_create_automation(
    req: MobileAutomationUpsertRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    try:
        rule = await db.create_automation_rule(
            name=req.name,
            event_type=req.event_type,
            condition=req.condition,
            action_mode=req.action_mode,
            delivery_targets=req.delivery_targets,
            cooldown_min=req.cooldown_min,
        )
        return {"status": "ok", "rule": rule}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@mobile_router.post("/automations/{rule_id}/toggle")
async def mobile_toggle_automation(rule_id: int, auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    cur = next((r for r in await db.list_automation_rules() if r["rule_id"] == rule_id), None)
    if not cur:
        raise HTTPException(status_code=404, detail="Aturan automasi tidak ditemukan.")
    updated = await db.toggle_automation_rule(rule_id, not cur["enabled"])
    return {"status": "ok", "rule": updated}


@mobile_router.delete("/automations/{rule_id}")
async def mobile_delete_automation(rule_id: int, auth: Dict[str, Any] = Depends(verify_mobile_auth)):
    if not await db.delete_automation_rule(rule_id):
        raise HTTPException(status_code=404, detail="Aturan automasi tidak ditemukan.")
    return {"status": "deleted", "rule_id": rule_id}


@mobile_router.post("/automations/battery")
async def mobile_evaluate_battery_automation(
    req: MobileBatteryTriggerRequest,
    auth: Dict[str, Any] = Depends(verify_mobile_auth),
):
    from core.automations import evaluate_desktop_battery_triggers

    feats = await db.get_feature_settings()
    fired = await evaluate_desktop_battery_triggers(req.battery_pct, req.on_battery)
    return {"status": "ok", "enabled": bool(feats.get("automations_enabled", True)), "fired": fired}
