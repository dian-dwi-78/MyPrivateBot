import os
import json
import datetime
import time
from typing import Dict, Any, Optional, List
from dotenv import dotenv_values
from fastapi import APIRouter, Request, Response, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

import core.database as db
from core.config import (
    BUILD, BOT_NAME, OWNER_NAME, PREFIX, GLOBAL_OWNER_ID, LOCAL_TZ,
    DASHBOARD_SESSION_TTL_SEC, DASHBOARD_NETWORK_POLICY,
    ENV_PATH, upsert_env_keys,
)
from core.security import (
    verify_dashboard_network_access, verify_totp_code,
    create_dashboard_session, destroy_dashboard_session, verify_dashboard_session
)
from core.llm import get_system_metrics, llm_provider
from core.log_buffer import get_logs, get_log_counts, clear_logs
from core.scheduler import busy_state, is_sleeping, set_sleeping
from core.api.routes import chat_endpoint, ChatRequest
from core.mqtt_service import mqtt_manager
from core.adapter_manager import adapter_manager

dashboard_router = APIRouter(prefix="/v1/dashboard", tags=["dashboard"])

class LoginRequest(BaseModel):
    username: Optional[str] = None
    password: Optional[str] = None
    totp_code: Optional[str] = None

class MemoryCreateRequest(BaseModel):
    kind: str = "semantic"
    content: str

class MemoryUpdateRequest(BaseModel):
    content: str

class WebChatRequest(BaseModel):
    text: str
    mode: Optional[str] = None

class SystemActionRequest(BaseModel):
    action: str  # "kill_switch_on", "kill_switch_off", "sleep_on", "sleep_off", "busy_off", "stranger_llm_on", "stranger_llm_off"
    totp_code: Optional[str] = None  # Re-auth for sensitive actions (FR-W5)

class PersonaCreateRequest(BaseModel):
    slug: str
    display_name: str
    avatar_emoji: str = ""
    description: str = ""
    owner_prompt: str
    stranger_canned: List[str] = []
    busy_canned: List[str] = []
    reminder_canned: List[str] = []
    idle_canned: List[str] = []
    fallback_reply: str = "Aku siap membantu."

class PersonaUpdateRequest(BaseModel):
    display_name: str
    avatar_emoji: str = ""
    description: str = ""
    owner_prompt: str
    stranger_canned: List[str] = []
    busy_canned: List[str] = []
    reminder_canned: List[str] = []
    idle_canned: List[str] = []
    fallback_reply: str = "Aku siap membantu."

class LLMModelConfigRequest(BaseModel):
    active_model: Optional[str] = None
    fallback_models: Optional[List[str]] = None
    auto_fallback: Optional[bool] = None

@dashboard_router.get("/meta", dependencies=[Depends(verify_dashboard_network_access)])
async def dashboard_public_meta():
    st = llm_provider.get_status_dict()
    return {
        "bot_name": BOT_NAME,
        "owner_name": OWNER_NAME,
        "command_prefix": PREFIX,
        "build": BUILD,
        "active_model": st["active_model"],
        "available_models": st["available_models"],
        "auto_fallback": st["auto_fallback"],
    }

# ==========================================
# 1. SESSION AUTHENTICATION (TOTP + COOKIE)
# ==========================================
@dashboard_router.post("/login", dependencies=[Depends(verify_dashboard_network_access)])
async def dashboard_login(req: LoginRequest, request: Request, response: Response):
    import os, hmac
    from dotenv import load_dotenv
    load_dotenv(override=True)

    client_ip = request.client.host if request.client else "unknown"
    expected_user = os.getenv("DASHBOARD_USERNAME", "admin").strip().strip('"').strip("'")
    expected_pass = os.getenv("DASHBOARD_PASSWORD", "").strip().strip('"').strip("'")

    auth_ok = False
    # 1. Cek Login via Username & Password (username case-insensitive)
    if req.username and req.password and expected_pass:
        user_match = hmac.compare_digest(req.username.strip().lower(), expected_user.lower())
        pass_match = hmac.compare_digest(req.password.strip(), expected_pass)
        if user_match and pass_match:
            auth_ok = True

    # 2. Fallback: Cek Login via TOTP 6-digit
    if not auth_ok and req.totp_code:
        if verify_totp_code(req.totp_code.strip()):
            auth_ok = True

    if not auth_ok:
        await db.write_audit_log(f"web:{client_ip}", "dashboard_login_failed", None, {})
        raise HTTPException(
            status_code=401,
            detail="Username/Password atau Kode TOTP salah! (Pastikan DASHBOARD_PASSWORD sudah diisi di .env server)"
        )

    tokens = create_dashboard_session(client_ip)
    await db.write_audit_log(f"web:{client_ip}", "dashboard_login_success", None, {})

    response.set_cookie(
        key="mpb_session",
        value=tokens["session_id"],
        httponly=True,
        samesite="strict",
        max_age=DASHBOARD_SESSION_TTL_SEC,
        path="/"
    )
    return {"status": "authenticated", "csrf_token": tokens["csrf_token"]}

@dashboard_router.post("/logout")
async def dashboard_logout(request: Request, response: Response):
    session_id = request.cookies.get("mpb_session")
    destroy_dashboard_session(session_id)
    response.delete_cookie("mpb_session", path="/")
    return {"status": "logged_out"}

@dashboard_router.get("/session")
async def check_session(sess: dict = Depends(verify_dashboard_session)):
    return {"authenticated": True, "csrf_token": sess["csrf_token"]}

# ==========================================
# 2. OVERVIEW, METRICS & SENSITIVE CONTROLS
# ==========================================
@dashboard_router.get("/overview", dependencies=[Depends(verify_dashboard_session)])
async def get_dashboard_overview():
    metrics = get_system_metrics()
    principals = await db.list_owner_principals(GLOBAL_OWNER_ID)
    reminders = await db.get_pending_reminders(GLOBAL_OWNER_ID)
    active_persona = await db.get_active_persona()
    all_personas = await db.list_personas()
    todos = await db.list_todos(include_done=True)
    todos_done = sum(1 for t in todos if t.get("done"))
    todos_pending = len(todos) - todos_done
    schedules_v2 = await db.list_schedules_v2(include_all=False)
    approvals_pending = await db.list_approvals(status="pending")
    memories_active = await db.list_memories(GLOBAL_OWNER_ID)
    candidates_pending = await db.list_memory_candidates(global_owner_id=GLOBAL_OWNER_ID, status="pending", limit=200)
    mqtt_topics = await db.list_mqtt_topics(enabled_only=False)
    google_tok = await db.get_integration_token("google")
    return {
        "build": BUILD,
        "bot_name": BOT_NAME,
        "owner_name": OWNER_NAME,
        "command_prefix": PREFIX,
        "global_owner_id": GLOBAL_OWNER_ID,
        "network_policy": DASHBOARD_NETWORK_POLICY,
        "sleeping": await is_sleeping(),
        "kill_switch": await db.is_kill_switch_active(GLOBAL_OWNER_ID),
        "stranger_llm_enabled": (await db.get_state("stranger_llm_enabled", "0")) == "1",
        "busy": busy_state,
        "hardware": metrics,
        "total_messages": await db.count_total_messages(),
        "rolling_summary": await db.get_state("owner_rolling_summary", ""),
        "principals": principals,
        "reminders": reminders,
        "llm": llm_provider.get_status_dict(),
        "log_counts": get_log_counts(),
        "personas_count": len(all_personas),
        "todos_stats": {"total": len(todos), "pending": todos_pending, "done": todos_done},
        "schedules_count": len(schedules_v2),
        "pending_approvals_count": len(approvals_pending),
        "memories_stats": {"active": len(memories_active), "candidates": len(candidates_pending)},
        "mqtt_summary": {
            "status": mqtt_manager.status,
            "rx": mqtt_manager.rx_count,
            "tx": mqtt_manager.tx_count,
            "topics": len(mqtt_topics),
        },
        "google_connected": google_tok is not None,
        "active_persona": {
            "slug": active_persona.get("slug", "assistant"),
            "display_name": active_persona.get("display_name", BOT_NAME),
            "avatar_emoji": active_persona.get("avatar_emoji", ""),
        },
    }

@dashboard_router.get("/models", dependencies=[Depends(verify_dashboard_session)])
async def web_get_models():
    return llm_provider.get_status_dict()

@dashboard_router.post("/models", dependencies=[Depends(verify_dashboard_session)])
async def web_update_models(req: LLMModelConfigRequest):
    try:
        updated = await llm_provider.update_config(
            active_model=req.active_model,
            fallback_models=req.fallback_models,
            auto_fallback=req.auto_fallback,
        )
        await db.write_audit_log("web_dashboard", "llm_model_config_updated", updated["active_model"], {
            "fallback_models": updated["fallback_models"],
            "auto_fallback": updated["auto_fallback"],
        })
        try:
            from core.mobile_push import publish_mobile_event
            publish_mobile_event({"type": "state_changed", "source": "llm_model_updated", "active_model": updated.get("active_model")})
        except Exception:
            pass
        return updated
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

@dashboard_router.get("/logs", dependencies=[Depends(verify_dashboard_session)])
async def web_get_live_logs(level: str = "all", limit: int = 200, q: str = ""):
    return {
        "counts": get_log_counts(),
        "logs": get_logs(level=level, limit=limit, q=q),
    }

@dashboard_router.post("/logs/clear", dependencies=[Depends(verify_dashboard_session)])
async def web_clear_live_logs():
    clear_logs()
    return {"status": "cleared"}

@dashboard_router.post("/control", dependencies=[Depends(verify_dashboard_session)])
async def execute_dashboard_control(req: SystemActionRequest):
    if req.action == "kill_switch_on":
        await db.set_kill_switch(True, actor="web_dashboard", global_owner_id=GLOBAL_OWNER_ID)
    elif req.action == "kill_switch_off":
        # Re-auth required to disable Kill Switch (FR-W5)
        if not req.totp_code or not verify_totp_code(req.totp_code):
            raise HTTPException(status_code=403, detail="Re-autentikasi TOTP diperlukan untuk mematikan Kill Switch.")
        await db.set_kill_switch(False, actor="web_dashboard", global_owner_id=GLOBAL_OWNER_ID)
    elif req.action == "sleep_on":
        await set_sleeping(True)
    elif req.action == "sleep_off":
        await set_sleeping(False)
    elif req.action == "busy_off":
        busy_state.update({"active": False, "message": "", "until": None})
        await db.set_state("busy_active", "0")
    elif req.action == "stranger_llm_on":
        await db.set_state("stranger_llm_enabled", "1")
        await db.write_audit_log("web_dashboard", "stranger_llm_mode_changed", None, {"enabled": True})
    elif req.action == "stranger_llm_off":
        await db.set_state("stranger_llm_enabled", "0")
        await db.write_audit_log("web_dashboard", "stranger_llm_mode_changed", None, {"enabled": False})
    else:
        raise HTTPException(status_code=400, detail="Unknown control action")
    return {"status": "ok", "action": req.action}

@dashboard_router.post("/pairing-codes", dependencies=[Depends(verify_dashboard_session)])
async def web_create_pairing_code():
    code, expires_at = await db.create_pairing_code(GLOBAL_OWNER_ID, ttl_minutes=5)
    return {"code": code, "expires_at": expires_at}

@dashboard_router.post("/desktop/test-popup", dependencies=[Depends(verify_dashboard_session)])
async def web_test_desktop_popup():
    active_persona = await db.get_active_persona()
    p_name = active_persona.get("display_name") or BOT_NAME
    title = f"{p_name} — Tes Pop-up Desktop"
    body = "Jalur notifikasi & pop-up desktop aktif dan berjalan normal."
    outbox_id = await db.enqueue_outbox(
        platform="desktop",
        target_id="owner",
        content=body,
        meta={"popup": True, "kind": "proactive_ai", "title": title},
        publish_sse=False,
    )
    try:
        from core.mobile_push import emit_mobile_push
        await emit_mobile_push(
            event_type="proactive_popup",
            title=title,
            body=body,
            extra={"outbox_id": outbox_id, "popup": True, "kind": "proactive_ai"},
        )
    except Exception:
        pass
    await db.write_audit_log("web_dashboard", "desktop_test_popup", str(outbox_id), {"title": title})
    return {"status": "queued", "outbox_id": outbox_id, "title": title}


@dashboard_router.get("/mobile/qr.svg", dependencies=[Depends(verify_dashboard_session)])
async def web_mobile_pairing_qr(request: Request, code: str, server_url: Optional[str] = None):
    from fastapi.responses import Response
    from core.qr_svg import render_qr_svg
    base = (server_url or "").strip().rstrip("/") or str(request.base_url).rstrip("/")
    payload = json.dumps({"server_url": base, "code": code.strip(), "bot_name": BOT_NAME}, separators=(",", ":"))
    svg = render_qr_svg(payload, box_px=240, quiet=2)
    return Response(content=svg, media_type="image/svg+xml")

@dashboard_router.get("/mobile/notifications", dependencies=[Depends(verify_dashboard_session)])
async def web_list_mobile_notifications(only_important: bool = False, include_read: bool = False, limit: int = 30):
    notifs = await db.list_mobile_notifications(
        only_important=only_important,
        unsurfaced_only=not include_read,
        limit=limit,
    )
    devices = await db.list_mobile_devices()
    return {"notifications": notifs, "devices": devices}

class WebMobileNotifsAckRequest(BaseModel):
    notif_ids: List[int]

@dashboard_router.post("/mobile/notifications/ack", dependencies=[Depends(verify_dashboard_session)])
async def web_ack_mobile_notifications(req: WebMobileNotifsAckRequest):
    acked = await db.mark_mobile_notifications_surfaced(req.notif_ids)
    return {"status": "ok", "acked": acked}

@dashboard_router.delete("/mobile/tokens/{device_id}", dependencies=[Depends(verify_dashboard_session)])
async def web_revoke_mobile_token(device_id: str):
    ok = await db.revoke_mobile_device_token(device_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Perangkat mobile tidak ditemukan.")
    return {"status": "revoked", "device_id": device_id}

@dashboard_router.delete("/principals/{principal_id}", dependencies=[Depends(verify_dashboard_session)])
async def web_revoke_principal(principal_id: int):
    ok = await db.revoke_principal(principal_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Principal tidak ditemukan")
    return {"status": "revoked"}

# ==========================================
# 3. WEB CHAT (UNIFIED MEMORY)
# ==========================================
@dashboard_router.get("/chat/history", dependencies=[Depends(verify_dashboard_session)])
async def web_chat_history(limit: int = 35, before_id: Optional[int] = None):
    lim = max(1, min(int(limit), 100))
    active = await db.get_active_persona()
    p_slug = active.get("slug", "assistant")
    win = await db.load_owner_history_window(
        GLOBAL_OWNER_ID,
        limit=lim,
        persona_slug=p_slug,
        before_id=before_id,
    )
    approvals = await db.list_approvals(status="pending")
    return {
        "bot_name": BOT_NAME,
        "persona_slug": p_slug,
        "active_persona": {
            "slug": p_slug,
            "display_name": active.get("display_name", BOT_NAME),
        },
        "sleep_active": await is_sleeping(),
        "pending_approvals_count": len(approvals),
        "has_older": win["has_older"],
        "oldest_msg_id": win["oldest_msg_id"],
        "latest_msg_id": win["latest_msg_id"],
        "messages": win["messages"],
    }


@dashboard_router.get("/ui/{widget_id}/document", dependencies=[Depends(verify_dashboard_session)])
async def web_ui_widget_document(widget_id: str, theme: str = "dark"):
    from core.ui_sandbox import build_sandbox_shell_html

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
    srcdoc = build_sandbox_shell_html(
        widget_id=w["widget_id"],
        raw_html=w["html_content"],
        initial_height=int(w.get("height") or 360),
        theme=clean_theme,
        allow_send=allow_send,
    )
    return {
        "widget_id": w["widget_id"],
        "title": w["title"],
        "height": int(w.get("height") or 360),
        "allow_send": allow_send,
        "srcdoc": srcdoc,
    }

@dashboard_router.post("/chat", dependencies=[Depends(verify_dashboard_session)])
async def web_chat(req: WebChatRequest):
    # Ensure 'web:owner_dashboard' is registered as verified Owner principal
    conn = await db.get_db()
    try:
        await conn.execute('''
            INSERT OR IGNORE INTO principals (platform, external_id, global_owner_id, trust_level, verified_at)
            VALUES ('web', 'owner_dashboard', ?, 'owner', datetime('now'))
        ''', (GLOBAL_OWNER_ID,))
        await conn.commit()
    finally:
        await conn.close()

    internal_req = ChatRequest(
        platform="web",
        external_id="owner_dashboard",
        channel_id="web_console",
        message_id=f"web_{time.time()}",
        text=req.text,
        is_dm=True,
        is_mentioned=True,
        mode=req.mode
    )
    res = await chat_endpoint(internal_req)
    return res

# ==========================================
# 4. MEMORY VIEWER & EDITOR (FR-M6)
# ==========================================
@dashboard_router.get("/memories", dependencies=[Depends(verify_dashboard_session)])
async def web_list_memories(kind: Optional[str] = None):
    memories = await db.list_memories(GLOBAL_OWNER_ID, kind=kind)
    recent_msgs = await db.list_recent_messages_for_dashboard(limit=40)
    return {"memories": memories, "recent_messages": recent_msgs}

@dashboard_router.post("/memories", dependencies=[Depends(verify_dashboard_session)])
async def web_add_memory(req: MemoryCreateRequest):
    if req.kind not in ("semantic", "episodic", "procedural"):
        raise HTTPException(status_code=400, detail="Invalid memory kind")
    mid = await db.add_memory(req.content, kind=req.kind, provenance="owner_verified")
    return {"status": "created", "memory_id": mid}

@dashboard_router.patch("/memories/{memory_id}", dependencies=[Depends(verify_dashboard_session)])
async def web_update_memory(memory_id: int, req: MemoryUpdateRequest):
    ok = await db.update_memory(memory_id, req.content)
    if not ok:
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"status": "updated"}

@dashboard_router.delete("/memories/{memory_id}", dependencies=[Depends(verify_dashboard_session)])
async def web_delete_memory(memory_id: int):
    ok = await db.delete_memory(memory_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Memory not found")
    return {"status": "deleted"}

# ==========================================
# 5. MEMORY CANDIDATE APPROVAL
# ==========================================
@dashboard_router.get(
    "/memory-candidates",
    dependencies=[Depends(verify_dashboard_session)]
)
async def web_list_memory_candidates(
    status: Optional[str] = "pending",
    limit: int = 50,
):
    try:
        candidates = await db.list_memory_candidates(
            global_owner_id=GLOBAL_OWNER_ID,
            status=status,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return {"candidates": candidates}


@dashboard_router.post(
    "/memory-candidates/{candidate_id}/approve",
    dependencies=[Depends(verify_dashboard_session)]
)
async def web_approve_memory_candidate(candidate_id: int):
    memory_id = await db.approve_memory_candidate(
        candidate_id=candidate_id,
        global_owner_id=GLOBAL_OWNER_ID,
    )

    if memory_id is None:
        raise HTTPException(
            status_code=404,
            detail="Pending memory candidate not found.",
        )

    return {
        "status": "approved",
        "candidate_id": candidate_id,
        "memory_id": memory_id,
    }


@dashboard_router.post(
    "/memory-candidates/{candidate_id}/reject",
    dependencies=[Depends(verify_dashboard_session)]
)
async def web_reject_memory_candidate(candidate_id: int):
    rejected = await db.reject_memory_candidate(
        candidate_id=candidate_id,
        global_owner_id=GLOBAL_OWNER_ID,
    )

    if not rejected:
        raise HTTPException(
            status_code=404,
            detail="Pending memory candidate not found.",
        )

    return {
        "status": "rejected",
        "candidate_id": candidate_id,
    }


# ==========================================
# 5b. MULTI-PERSONA MANAGEMENT (CRUD + SWITCH)
# ==========================================
@dashboard_router.get("/personas", dependencies=[Depends(verify_dashboard_session)])
async def web_list_personas():
    personas = await db.list_personas()
    active = await db.get_active_persona()
    return {"personas": personas, "active_slug": active.get("slug", "assistant")}


@dashboard_router.post("/personas", dependencies=[Depends(verify_dashboard_session)])
async def web_create_persona(req: PersonaCreateRequest):
    try:
        persona = await db.create_persona(
            slug=req.slug,
            display_name=req.display_name,
            owner_prompt=req.owner_prompt,
            avatar_emoji=req.avatar_emoji,
            description=req.description,
            stranger_canned=req.stranger_canned,
            busy_canned=req.busy_canned,
            reminder_canned=req.reminder_canned,
            idle_canned=req.idle_canned,
            fallback_reply=req.fallback_reply,
            actor="web_dashboard",
        )
        return {"status": "created", "persona": persona}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@dashboard_router.put("/personas/{slug}", dependencies=[Depends(verify_dashboard_session)])
async def web_update_persona(slug: str, req: PersonaUpdateRequest):
    try:
        updated = await db.update_persona(
            slug,
            display_name=req.display_name,
            owner_prompt=req.owner_prompt,
            avatar_emoji=req.avatar_emoji,
            description=req.description,
            stranger_canned=req.stranger_canned,
            busy_canned=req.busy_canned,
            reminder_canned=req.reminder_canned,
            idle_canned=req.idle_canned,
            fallback_reply=req.fallback_reply,
            actor="web_dashboard",
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    if not updated:
        raise HTTPException(status_code=404, detail="Karakter tidak ditemukan.")
    return {"status": "updated", "persona": updated}


@dashboard_router.post("/personas/{slug}/activate", dependencies=[Depends(verify_dashboard_session)])
async def web_activate_persona(slug: str):
    activated = await db.set_active_persona(slug, actor="web_dashboard")
    if not activated:
        raise HTTPException(status_code=404, detail="Karakter tidak ditemukan.")
    return {"status": "activated", "persona": activated}


@dashboard_router.post("/personas/{slug}/reset", dependencies=[Depends(verify_dashboard_session)])
async def web_reset_persona(slug: str):
    reset_p = await db.reset_builtin_persona(slug, actor="web_dashboard")
    if not reset_p:
        raise HTTPException(
            status_code=404,
            detail="Karakter tidak ditemukan atau bukan preset bawaan.",
        )
    return {"status": "reset", "persona": reset_p}


@dashboard_router.delete("/personas/{slug}", dependencies=[Depends(verify_dashboard_session)])
async def web_delete_persona(slug: str):
    try:
        deleted, msg = await db.delete_persona(slug, actor="web_dashboard")
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    if not deleted:
        raise HTTPException(status_code=404, detail=msg)
    return {"status": "deleted", "message": msg}


# ==========================================
# 6. AUDIT LOG VIEWER
# ==========================================
@dashboard_router.get("/audit", dependencies=[Depends(verify_dashboard_session)])
async def web_list_audit(limit: int = 50):
    logs = await db.get_recent_audit_logs(limit=limit)
    return {"logs": logs}

from core.agent import process_approval_decision
from core.tools import registry

class WebApprovalDecision(BaseModel):
    decision: str
    payload_hash: str
    totp_code: Optional[str] = None

class WebApprovalEditRequest(BaseModel):
    to_email: Optional[str] = None
    cc: Optional[str] = None
    subject: Optional[str] = None
    body_text: Optional[str] = None

class ToolToggleRequest(BaseModel):
    enabled: bool
    totp_code: str  # Re-auth required (FR-W5)

@dashboard_router.get("/approvals", dependencies=[Depends(verify_dashboard_session)])
async def web_list_approvals(status: Optional[str] = "pending"):
    return {"approvals": await db.list_approvals(status=status)}

@dashboard_router.post("/approvals/{approval_id}/edit", dependencies=[Depends(verify_dashboard_session)])
async def web_edit_pending_approval(approval_id: str, req: WebApprovalEditRequest):
    import json
    rec = await db.get_approval_with_call(approval_id)
    if not rec or rec.get("status") != "pending":
        raise HTTPException(status_code=404, detail="Antrean approval pending tidak ditemukan.")
    cur_args = json.loads(rec.get("args_json") or "{}")
    if req.to_email is not None and req.to_email.strip():
        cur_args["to_email"] = req.to_email.strip()
    if req.cc is not None:
        cur_args["cc"] = req.cc.strip() or None
    if req.subject is not None and req.subject.strip():
        cur_args["subject"] = req.subject.strip()
    if req.body_text is not None and req.body_text.strip():
        cur_args["body_text"] = req.body_text.strip()
    _, canonical_dict, new_hash, new_summary = registry.validate_and_canonicalize(rec["tool_name"], cur_args)
    ok = await db.update_pending_approval_args(approval_id, canonical_dict, new_hash, new_summary)
    if not ok:
        raise HTTPException(status_code=400, detail="Gagal memperbarui draf approval.")
    await db.write_audit_log("owner:web", "approval_draft_edited", approval_id, {"tool": rec["tool_name"]})
    return {"status": "updated", "approval_id": approval_id, "payload_hash": new_hash, "summary": new_summary, "args": canonical_dict}

@dashboard_router.post("/approvals/{approval_id}/decision", dependencies=[Depends(verify_dashboard_session)])
async def web_decide_approval(approval_id: str, req: WebApprovalDecision):
    ok, msg = await process_approval_decision(
        approval_id=approval_id,
        decision=req.decision,
        payload_hash=req.payload_hash,
        decided_via="web_dashboard",
        totp_code=req.totp_code
    )
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "ok", "message": msg}

@dashboard_router.get("/tools", dependencies=[Depends(verify_dashboard_session)])
async def web_list_tools():
    tools_list = []
    for s in registry.all_specs():
        tools_list.append({
            "name": s.name,
            "risk_level": s.risk_level.value,
            "description": s.description,
            "reversible": s.reversible,
            "enabled": await db.is_tool_enabled_in_db(s.name)
        })
    return {"tools": tools_list, "tasks": await db.list_tasks(limit=15)}

@dashboard_router.patch("/tools/{tool_name}", dependencies=[Depends(verify_dashboard_session)])
async def web_toggle_tool(tool_name: str, req: ToolToggleRequest):
    if not verify_totp_code(req.totp_code):
        raise HTTPException(status_code=403, detail="Kode TOTP salah. Re-autentikasi wajib untuk mengubah status tool.")
    if not registry.get(tool_name):
        raise HTTPException(status_code=404, detail="Tool tidak ditemukan")
    await db.set_tool_enabled_in_db(tool_name, req.enabled)
    return {"status": "updated", "tool_name": tool_name, "enabled": req.enabled}

from core.google_workspace import (
    generate_google_oauth_url, exchange_google_oauth_code, revoke_google_integration,
    create_gmail_draft, send_gmail_message, fetch_unread_primary_emails,
)

from core.mqtt_service import mqtt_manager

class MQTTConfigUpdateRequest(BaseModel):
    broker_host: str = "0"
    broker_port: int = 0
    username: str = "0"
    password: Optional[str] = None
    client_id: str = "0"
    keepalive: int = 0
    use_tls: bool = False
    enabled: bool = False

class MQTTTopicUpsertRequest(BaseModel):
    name: str = "0"
    topic_path: str = "0"
    direction: str = "subscribe_sensor"
    risk_level: str = "R0"
    qos: int = 0
    unit: str = "0"
    allowed_commands: str = "0"
    min_val: Optional[float] = 0.0
    max_val: Optional[float] = 0.0
    failsafe_timeout: int = 0
    failsafe_payload: str = "0"
    enabled: bool = False

class MQTTTestPublishRequest(BaseModel):
    topic_id: int
    payload: str
    totp_code: Optional[str] = None

@dashboard_router.get("/mqtt", dependencies=[Depends(verify_dashboard_session)])
async def web_get_mqtt_dashboard():
    config = await db.get_mqtt_config(include_decrypted_password=False)
    topics = await db.list_mqtt_topics(enabled_only=False)
    telemetry = await db.list_recent_telemetry(limit=25)
    runtime = mqtt_manager.get_runtime_status()
    return {
        "config": config,
        "runtime": runtime,
        "topics": topics,
        "telemetry": telemetry
    }

@dashboard_router.put("/mqtt/config", dependencies=[Depends(verify_dashboard_session)])
async def web_update_mqtt_config(req: MQTTConfigUpdateRequest):
    await db.update_mqtt_config(
        broker_host=req.broker_host,
        broker_port=req.broker_port,
        username=req.username,
        password=req.password,
        client_id=req.client_id,
        keepalive=req.keepalive,
        use_tls=req.use_tls,
        enabled=req.enabled
    )
    await mqtt_manager.trigger_reload()
    return {"status": "updated_and_reloading"}

@dashboard_router.post("/mqtt/reconnect", dependencies=[Depends(verify_dashboard_session)])
async def web_reconnect_mqtt():
    await mqtt_manager.trigger_reload()
    return {"status": "reconnecting"}

@dashboard_router.post("/mqtt/topics", dependencies=[Depends(verify_dashboard_session)])
async def web_create_mqtt_topic(req: MQTTTopicUpsertRequest):
    if req.direction not in ("subscribe_sensor", "publish_actuator"):
        raise HTTPException(status_code=400, detail="Direction harus 'subscribe_sensor' atau 'publish_actuator'")
    if req.risk_level not in ("R0", "R1", "R2", "R3"):
        raise HTTPException(status_code=400, detail="Risk level harus R0, R1, R2, atau R3")
    try:
        tid = await db.create_mqtt_topic(req.model_dump())
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Gagal menambah topik: {e}")
    await mqtt_manager.trigger_reload()
    return {"status": "created", "topic_id": tid}

@dashboard_router.put("/mqtt/topics/{topic_id}", dependencies=[Depends(verify_dashboard_session)])
async def web_update_mqtt_topic(topic_id: int, req: MQTTTopicUpsertRequest):
    if req.direction not in ("subscribe_sensor", "publish_actuator"):
        raise HTTPException(status_code=400, detail="Direction tidak valid")
    if req.risk_level not in ("R0", "R1", "R2", "R3"):
        raise HTTPException(status_code=400, detail="Risk level tidak valid")
    ok = await db.update_mqtt_topic(topic_id, req.model_dump())
    if not ok:
        raise HTTPException(status_code=404, detail="Topik tidak ditemukan")
    await mqtt_manager.trigger_reload()
    return {"status": "updated"}

@dashboard_router.delete("/mqtt/topics/{topic_id}", dependencies=[Depends(verify_dashboard_session)])
async def web_delete_mqtt_topic(topic_id: int):
    ok = await db.delete_mqtt_topic(topic_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Topik tidak ditemukan")
    await mqtt_manager.trigger_reload()
    return {"status": "deleted"}

@dashboard_router.post("/mqtt/publish", dependencies=[Depends(verify_dashboard_session)])
async def web_publish_mqtt_command(req: MQTTTestPublishRequest):
    t_rec = await db.get_mqtt_topic_by_id_or_path(str(req.topic_id))
    if not t_rec:
        raise HTTPException(status_code=404, detail="Topik tidak ditemukan")
    if t_rec["risk_level"] == "R3":
        if not req.totp_code or not verify_totp_code(req.totp_code):
            raise HTTPException(status_code=403, detail="Aktuator berlevel R3 mewajibkan kode TOTP 6-digit!")
    ok, msg = await mqtt_manager.publish_actuator_command(t_rec, req.payload, actor="web_dashboard")
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "published", "message": msg}

# ==========================================
# 6. GOOGLE WORKSPACE OAUTH & TODO TRACKER
# ==========================================
class GoogleClientConfigRequest(BaseModel):
    client_id: str
    client_secret: str = ""
    redirect_uri: str = "http://localhost:8000/v1/dashboard/integrations/google/callback"

class GoogleManualCodeRequest(BaseModel):
    code_or_url: str
    state: str = ""

class TodoCreateRequest(BaseModel):
    title: str
    project: str = "General"
    priority: str = "MEDIUM"

@dashboard_router.get("/integrations/google/status", dependencies=[Depends(verify_dashboard_session)])
async def web_google_status():
    integ = await db.get_integration_token("google")
    creds = await db.get_google_client_credentials()
    return {
        "connected": bool(integ),
        "scopes": integ["scopes"] if integ else [],
        "connected_at": integ["connected_at"] if integ else None,
        "client_id": creds["client_id"],
        "has_secret": creds["has_secret"],
        "redirect_uri": creds["redirect_uri"]
    }

@dashboard_router.put("/integrations/google/config", dependencies=[Depends(verify_dashboard_session)])
async def web_save_google_config(req: GoogleClientConfigRequest):
    await db.save_google_client_credentials(req.client_id, req.client_secret, req.redirect_uri)
    return {"status": "saved"}

@dashboard_router.post("/integrations/google/authorize", dependencies=[Depends(verify_dashboard_session)])
async def web_google_authorize():
    try:
        import inspect
        res = generate_google_oauth_url()
        if inspect.isawaitable(res):
            url, state = await res
        else:
            url, state = res
        return {"authorize_url": url, "state": state}
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=400, detail=f"Error OAuth Generator: {str(e)}")

@dashboard_router.post("/integrations/google/exchange", dependencies=[Depends(verify_dashboard_session)])
async def web_google_manual_exchange(req: GoogleManualCodeRequest):
    try:
        return await exchange_google_oauth_code(state=req.state, code=req.code_or_url)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@dashboard_router.get("/integrations/google/callback", dependencies=[Depends(verify_dashboard_network_access)])
async def web_google_callback(state: str, code: str):
    await exchange_google_oauth_code(state=state, code=code)
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/")

@dashboard_router.delete("/integrations/google", dependencies=[Depends(verify_dashboard_session)])
async def web_google_revoke(request: Request, totp_code: Optional[str] = None):
    code_val = (request.headers.get("X-TOTP-Code") or totp_code or "").strip()
    if not code_val or not verify_totp_code(code_val):
        await db.write_audit_log("owner:web", "google_revoke_totp_failed", None, {})
        raise HTTPException(
            status_code=403,
            detail="Re-autentikasi TOTP diperlukan untuk mencabut integrasi Google."
        )
    await revoke_google_integration()
    await db.write_audit_log("owner:web", "google_integration_revoked", None, {})
    return {"status": "revoked"}

class WebEmailComposeRequest(BaseModel):
    to_email: str
    cc: Optional[str] = None
    subject: str
    body_text: str
    action: str = "send"  # "send" | "draft" | "queue_approval"
    reply_to_message_id: Optional[str] = None
    thread_id: Optional[str] = None

@dashboard_router.get("/integrations/google/triage", dependencies=[Depends(verify_dashboard_session)])
async def web_google_email_triage():
    try:
        emails = await fetch_unread_primary_emails(max_results=6)
        return {"emails": emails}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@dashboard_router.post("/integrations/google/compose", dependencies=[Depends(verify_dashboard_session)])
async def web_google_email_compose(req: WebEmailComposeRequest):
    try:
        if req.action == "draft":
            msg = await create_gmail_draft(req.to_email, req.subject, req.body_text)
            await db.write_audit_log("owner:web", "gmail_draft_created", req.to_email, {})
            return {"status": "drafted", "message": msg}
        if req.action == "queue_approval":
            task_id = await db.create_agent_task(
                f"Kirim email ke {req.to_email}", "web", "owner_dashboard", status="awaiting_approval"
            )
            args_in = {
                "to_email": req.to_email,
                "subject": req.subject,
                "body_text": req.body_text,
                "cc": req.cc or None,
                "reply_to_message_id": req.reply_to_message_id or None,
                "thread_id": req.thread_id or None,
            }
            _, c_dict, p_hash, c_sum = registry.validate_and_canonicalize("gmail_send_email", args_in)
            _, apr_id = await db.create_tool_call_and_approval(
                task_id=task_id, tool_name="gmail_send_email", risk_level="R2",
                args_dict=c_dict, payload_hash=p_hash, code_summary=c_sum,
                requested_via="web_dashboard", requires_approval=True
            )
            return {"status": "queued", "approval_id": apr_id, "message": f"Draf masuk antrean persetujuan ({apr_id})."}
        msg = await send_gmail_message(
            to_email=req.to_email,
            subject=req.subject,
            body_text=req.body_text,
            cc=req.cc,
            reply_to_message_id=req.reply_to_message_id,
            thread_id=req.thread_id,
        )
        await db.write_audit_log("owner:web", "gmail_sent_direct", req.to_email, {"subject": req.subject[:80]})
        return {"status": "sent", "message": msg}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# ==========================================
# 6b. WEB BOT TOKENS & ADAPTER SETTINGS (TOTP STEP-UP)
# ==========================================
def _mask_secret(val: str) -> str:
    clean = (val or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "*" * len(clean)
    return f"{clean[:4]}...{clean[-4:]}"


def _read_env_merged() -> Dict[str, str]:
    merged = dict(os.environ)
    if os.path.isfile(ENV_PATH):
        for k, v in dotenv_values(ENV_PATH).items():
            if v is not None:
                merged[k] = str(v)
    return merged


class BotSettingsUpdateRequest(BaseModel):
    totp_code: str
    discord_token: Optional[str] = None
    discord_owner_id: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    telegram_owner_id: Optional[str] = None
    gemini_api_key: Optional[str] = None
    bot_name: Optional[str] = None
    owner_name: Optional[str] = None
    prefix: Optional[str] = None
    local_tz: Optional[str] = None
    clear_discord_token: bool = False
    clear_telegram_token: bool = False
    restart_adapters: bool = True


@dashboard_router.get("/settings/bots", dependencies=[Depends(verify_dashboard_session)])
async def web_get_bot_settings():
    env = _read_env_merged()
    dc_tok = env.get("DISCORD_TOKEN", "").strip()
    tg_tok = env.get("TELEGRAM_BOT_TOKEN", "").strip()
    gem_key = env.get("GEMINI_API_KEY", "").strip()
    return {
        "bot_name": env.get("BOT_NAME", BOT_NAME).strip() or BOT_NAME,
        "owner_name": env.get("OWNER_NAME", OWNER_NAME).strip() or OWNER_NAME,
        "prefix": (env.get("COMMAND_PREFIX") or env.get("PREFIX") or PREFIX).strip() or PREFIX,
        "local_tz": (env.get("BOT_TIMEZONE") or env.get("LOCAL_TZ") or str(LOCAL_TZ)).strip() or str(LOCAL_TZ),
        "discord_owner_id": env.get("DISCORD_OWNER_ID", "").strip(),
        "telegram_owner_id": env.get("TELEGRAM_OWNER_ID", "").strip(),
        "has_discord_token": bool(dc_tok and "your_discord" not in dc_tok.lower()),
        "discord_token_masked": _mask_secret(dc_tok) if (dc_tok and "your_discord" not in dc_tok.lower()) else "",
        "has_telegram_token": bool(tg_tok and "your_telegram" not in tg_tok.lower()),
        "telegram_token_masked": _mask_secret(tg_tok) if (tg_tok and "your_telegram" not in tg_tok.lower()) else "",
        "has_gemini_key": bool(gem_key and "your_gemini" not in gem_key.lower()),
        "gemini_key_masked": _mask_secret(gem_key) if (gem_key and "your_gemini" not in gem_key.lower()) else "",
        "runtime": adapter_manager.status(),
    }


@dashboard_router.post("/settings/bots", dependencies=[Depends(verify_dashboard_session)])
async def web_update_bot_settings(req: BotSettingsUpdateRequest):
    if not verify_totp_code((req.totp_code or "").strip()):
        await db.write_audit_log("owner:web", "bot_settings_totp_failed", None, {})
        raise HTTPException(status_code=403, detail="Kode TOTP 6-digit wajib valid untuk menyimpan token dan konfigurasi bot.")

    updates: Dict[str, str] = {}
    if req.clear_discord_token:
        updates["DISCORD_TOKEN"] = ""
    elif req.discord_token is not None and req.discord_token.strip():
        updates["DISCORD_TOKEN"] = req.discord_token.strip()

    if req.discord_owner_id is not None:
        updates["DISCORD_OWNER_ID"] = req.discord_owner_id.strip()

    if req.clear_telegram_token:
        updates["TELEGRAM_BOT_TOKEN"] = ""
    elif req.telegram_bot_token is not None and req.telegram_bot_token.strip():
        updates["TELEGRAM_BOT_TOKEN"] = req.telegram_bot_token.strip()

    if req.telegram_owner_id is not None:
        updates["TELEGRAM_OWNER_ID"] = req.telegram_owner_id.strip()

    if req.gemini_api_key is not None and req.gemini_api_key.strip():
        updates["GEMINI_API_KEY"] = req.gemini_api_key.strip()

    if req.bot_name is not None and req.bot_name.strip():
        updates["BOT_NAME"] = req.bot_name.strip()
    if req.owner_name is not None and req.owner_name.strip():
        updates["OWNER_NAME"] = req.owner_name.strip()
    if req.prefix is not None and req.prefix.strip():
        updates["COMMAND_PREFIX"] = req.prefix.strip()
    if req.local_tz is not None and req.local_tz.strip():
        updates["BOT_TIMEZONE"] = req.local_tz.strip()

    if updates:
        upsert_env_keys(updates, ENV_PATH)

    if "GEMINI_API_KEY" in updates:
        llm_provider.reload_api_key(updates["GEMINI_API_KEY"])

    conn = await db.get_db()
    try:
        for plat, ext_key in (("discord", "DISCORD_OWNER_ID"), ("telegram", "TELEGRAM_OWNER_ID")):
            ext_id = updates.get(ext_key, "").strip()
            if ext_id:
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO principals (platform, external_id, global_owner_id, trust_level, verified_at)
                    VALUES (?, ?, ?, 'owner', datetime('now'))
                    """,
                    (plat, ext_id, GLOBAL_OWNER_ID),
                )
        await conn.commit()
    finally:
        await conn.close()

    if req.restart_adapters and adapter_manager.is_managed():
        adapter_manager.sync_from_env()

    changed_keys = sorted(updates.keys())
    await db.write_audit_log("owner:web", "bot_settings_updated", ",".join(changed_keys), {"restart_adapters": req.restart_adapters})
    return {
        "status": "saved",
        "changed_keys": changed_keys,
        "runtime": adapter_manager.status(),
    }


@dashboard_router.post("/settings/bots/{platform}/{action}", dependencies=[Depends(verify_dashboard_session)])
async def web_control_bot_adapter(platform: str, action: str):
    plat = platform.strip().lower()
    act = action.strip().lower()
    if plat not in ("discord", "telegram"):
        raise HTTPException(status_code=400, detail="Platform harus 'discord' atau 'telegram'.")
    if act not in ("start", "stop", "restart"):
        raise HTTPException(status_code=400, detail="Action harus 'start', 'stop', atau 'restart'.")
    res = getattr(adapter_manager, act)(plat)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error", "Gagal mengendalikan adapter."))
    await db.write_audit_log("owner:web", f"adapter_{act}", plat, res)
    return {"status": "ok", "action": act, "platform": plat, "result": res, "runtime": adapter_manager.status()}

@dashboard_router.get("/todos", dependencies=[Depends(verify_dashboard_session)])
async def web_list_todos():
    return {"todos": await db.list_todos(include_done=True)}

@dashboard_router.post("/todos", dependencies=[Depends(verify_dashboard_session)])
async def web_create_todo(req: TodoCreateRequest):
    tid = await db.add_todo(req.title, req.project, req.priority)
    return {"status": "created", "todo_id": tid}

@dashboard_router.patch("/todos/{todo_id}/toggle", dependencies=[Depends(verify_dashboard_session)])
async def web_toggle_todo(todo_id: int, done: bool = True):
    ok = await db.set_todo_done(todo_id, done)
    if not ok:
        raise HTTPException(status_code=404, detail="Todo tidak ditemukan")
    return {"status": "updated"}

@dashboard_router.delete("/todos/{todo_id}", dependencies=[Depends(verify_dashboard_session)])
async def web_delete_todo(todo_id: int):
    ok = await db.delete_todo(todo_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Todo tidak ditemukan")
    return {"status": "deleted"}



# ==========================================
# PHASE 7a API CONTRACT 8.1 (/v1/reminders & /v1/agenda)
# ==========================================
schedule_api_router = APIRouter(prefix="/v1", tags=["Schedule V2 (Phase 7a)"])

class ScheduleParseRequest(BaseModel):
    text: str

class ScheduleCreateWebRequest(BaseModel):
    rule: Dict[str, Any]
    confirmed: bool = False
    delivery_platform: Optional[str] = None

class ScheduleUpdateWebRequest(BaseModel):
    message: Optional[str] = None
    kind: Optional[str] = None
    freq: Optional[str] = None
    start_time: Optional[str] = None
    anchor_date: Optional[str] = None
    by_weekday: Optional[List[int]] = None
    nag_interval_min: Optional[int] = None
    nag_max: Optional[int] = None

class ScheduleSnoozeWebRequest(BaseModel):
    duration: str = "10m"

@schedule_api_router.post("/reminders/parse", dependencies=[Depends(verify_dashboard_session)])
async def api_parse_reminder(req: ScheduleParseRequest):
    from core.schedule_engine import parse_schedule_input, compute_next_occurrences, format_rule_summary_id
    from core.scheduler import format_local
    try:
        rule, req_conf = await parse_schedule_input(req.text, allow_llm_fallback=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    occ_dts = compute_next_occurrences(rule, now_utc, limit=3)
    next_3 = [dt.strftime("%Y-%m-%d %H:%M:%S") for dt in occ_dts]
    next_3_local = [format_local(dt) for dt in occ_dts]
    return {
        "rule": rule.model_dump(),
        "summary": format_rule_summary_id(rule),
        "requires_confirmation": req_conf,
        "next_occurrences_utc": next_3,
        "next_occurrences_local": next_3_local,
    }

@schedule_api_router.get("/reminders", dependencies=[Depends(verify_dashboard_session)])
async def api_list_reminders(status: str = "active"):
    rows = await db.list_schedules_v2(include_all=(status == "all"))
    if status not in ("all", "active"):
        rows = [r for r in rows if r.get("status") == status]
    return {"reminders": rows}

@schedule_api_router.post("/reminders", dependencies=[Depends(verify_dashboard_session)])
async def api_create_reminder(req: ScheduleCreateWebRequest):
    from core.schedule_engine import ScheduleRule, compute_next_occurrences
    from core.scheduler import utc_to_str
    rule = ScheduleRule.model_validate(req.rule)
    if rule.freq != "once" and not req.confirmed:
        raise HTTPException(status_code=400, detail="Jadwal berulang wajib menyertakan confirmed=true (FR-S6).")
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    nxt = compute_next_occurrences(rule, now_utc, limit=1)
    if not nxt:
        raise HTTPException(status_code=400, detail="Aturan tidak memiliki kemunculan mendatang.")
    target_plat = (req.delivery_platform or "").strip().lower() or (await db.get_state("last_active_platform", "discord") or "discord")
    rid = await db.create_schedule_v2("owner", rule.model_dump(), utc_to_str(nxt[0]), target_plat)
    return {"status": "created", "reminder_id": rid, "delivery_platform": target_plat}

@schedule_api_router.get("/reminders/{reminder_id}", dependencies=[Depends(verify_dashboard_session)])
async def api_get_reminder(reminder_id: int):
    rec = await db.get_schedule_by_id(reminder_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    from core.scheduler import _load_rule_from_row
    from core.schedule_engine import compute_next_occurrences, format_rule_summary_id
    rule = _load_rule_from_row(rec)
    next_5 = [dt.strftime("%Y-%m-%d %H:%M:%S") for dt in compute_next_occurrences(rule, datetime.datetime.now(datetime.timezone.utc), limit=5)]
    return {"reminder": rec, "summary": format_rule_summary_id(rule), "next_occurrences_utc": next_5}

@schedule_api_router.api_route("/reminders/{reminder_id}", methods=["PATCH", "PUT"], dependencies=[Depends(verify_dashboard_session)])
async def api_update_reminder(reminder_id: int, req: ScheduleUpdateWebRequest):
    rec = await db.get_schedule_by_id(reminder_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    from core.scheduler import _load_rule_from_row, utc_to_str
    from core.schedule_engine import ScheduleRule, compute_next_occurrences, format_rule_summary_id
    cur_rule = _load_rule_from_row(rec)
    data = cur_rule.model_dump()
    if req.message is not None:
        clean_title = req.message.strip()[:200]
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
    nxt = compute_next_occurrences(rule, now_utc, limit=1, include_equal=True)
    if not nxt:
        raise HTTPException(status_code=400, detail="Waktu jadwal yang dipilih sudah lewat.")
    next_utc_str = utc_to_str(nxt[0])
    ok = await db.update_schedule_v2(reminder_id, rule.model_dump(), next_utc_str)
    if not ok:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    try:
        from core.mobile_push import publish_mobile_event
        publish_mobile_event({"type": "state_changed", "source": "schedule_updated", "reminder_id": reminder_id})
    except Exception:
        pass
    return {"status": "updated", "reminder_id": reminder_id, "next_fire_at": next_utc_str, "summary": format_rule_summary_id(rule)}

@schedule_api_router.delete("/reminders/{reminder_id}", dependencies=[Depends(verify_dashboard_session)])
async def api_delete_reminder(reminder_id: int):
    ok = await db.delete_reminder(reminder_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    try:
        from core.mobile_push import publish_mobile_event
        publish_mobile_event({"type": "state_changed", "source": "schedule_deleted", "reminder_id": reminder_id})
    except Exception:
        pass
    return {"status": "deleted"}

@schedule_api_router.post("/reminders/{reminder_id}/pause", dependencies=[Depends(verify_dashboard_session)])
async def api_pause_reminder(reminder_id: int):
    ok = await db.set_schedule_status(reminder_id, "paused")
    if not ok:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    try:
        from core.mobile_push import publish_mobile_event
        publish_mobile_event({"type": "state_changed", "source": "schedule_paused", "reminder_id": reminder_id})
    except Exception:
        pass
    return {"status": "paused"}

@schedule_api_router.post("/reminders/{reminder_id}/resume", dependencies=[Depends(verify_dashboard_session)])
async def api_resume_reminder(reminder_id: int):
    rec = await db.get_schedule_by_id(reminder_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    from core.scheduler import _load_rule_from_row, utc_to_str
    from core.schedule_engine import compute_next_occurrences
    rule = _load_rule_from_row(rec)
    nxt = compute_next_occurrences(rule, datetime.datetime.now(datetime.timezone.utc), limit=1)
    nxt_str = utc_to_str(nxt[0]) if nxt else rec.get("remind_at")
    await db.set_schedule_status(reminder_id, "active", next_fire_at=nxt_str)
    try:
        from core.mobile_push import publish_mobile_event
        publish_mobile_event({"type": "state_changed", "source": "schedule_resumed", "reminder_id": reminder_id})
    except Exception:
        pass
    return {"status": "active", "next_fire_at": nxt_str}

@schedule_api_router.get("/reminders/{reminder_id}/occurrences", dependencies=[Depends(verify_dashboard_session)])
async def api_reminder_occurrences(reminder_id: int, limit: int = 10):
    occs = await db.list_occurrences_for_reminder(reminder_id, limit=limit)
    return {"occurrences": occs}

@schedule_api_router.post("/reminders/{reminder_id}/done", dependencies=[Depends(verify_dashboard_session)])
async def api_done_reminder(reminder_id: int):
    occs = await db.get_active_occurrences_for_snooze_or_done(reminder_id)
    if occs:
        await db.ack_occurrence_done(occs[0]["occurrence_id"])
    else:
        await db.set_schedule_status(reminder_id, "completed")
    return {"status": "acked"}

@schedule_api_router.post("/reminders/{reminder_id}/snooze", dependencies=[Depends(verify_dashboard_session)])
async def api_snooze_reminder(reminder_id: int, req: ScheduleSnoozeWebRequest):
    from core.scheduler import parse_time_input, utc_to_str
    snz_utc, _ = parse_time_input(f"{req.duration} snooze")
    occs = await db.get_active_occurrences_for_snooze_or_done(reminder_id)
    if not occs:
        raise HTTPException(status_code=400, detail="Tidak ada kemunculan aktif untuk di-snooze.")
    await db.snooze_occurrence(occs[0]["occurrence_id"], utc_to_str(snz_utc))
    return {"status": "snoozed", "snooze_until": utc_to_str(snz_utc)}

class AgendaTemplateUpdateRequest(BaseModel):
    empty_template: Optional[str] = None
    header_template: Optional[str] = None
    reset_default: bool = False


@schedule_api_router.get("/agenda", dependencies=[Depends(verify_dashboard_session)])
async def api_get_agenda(range_spec: str = "hari ini"):
    from core.api.routes import get_agenda_templates, render_local_agenda_text
    tpls = await get_agenda_templates()
    return {"agenda_text": await render_local_agenda_text(range_spec), **tpls}


@schedule_api_router.get("/agenda/template", dependencies=[Depends(verify_dashboard_session)])
async def api_get_agenda_template():
    from core.api.routes import get_agenda_templates
    return await get_agenda_templates()


@schedule_api_router.api_route("/agenda/template", methods=["POST", "PUT"], dependencies=[Depends(verify_dashboard_session)])
async def api_update_agenda_template(req: AgendaTemplateUpdateRequest):
    from core.api.routes import get_agenda_templates
    if req.reset_default:
        await db.delete_state("agenda_empty_template")
        await db.delete_state("agenda_header_template")
    else:
        if req.empty_template is not None:
            clean_empty = req.empty_template.strip()[:400]
            if not clean_empty:
                raise HTTPException(status_code=422, detail="Teks agenda kosong tidak boleh kosong.")
            await db.set_state("agenda_empty_template", clean_empty)
        if req.header_template is not None:
            clean_hdr = req.header_template.strip()[:300]
            if not clean_hdr:
                raise HTTPException(status_code=422, detail="Header agenda tidak boleh kosong.")
            await db.set_state("agenda_header_template", clean_hdr)
    await db.write_audit_log("web_dashboard", "agenda_template_updated", None, req.model_dump())
    return await get_agenda_templates()


class ProactiveRuleCreateWebRequest(BaseModel):
    name: str
    trigger_type: str = "schedule"
    time_hhmm: Optional[str] = None
    weekdays: List[int] = []
    idle_hours: Optional[float] = None
    context_prompt: str
    include_briefing_card: bool = False
    enabled: bool = True
    popup_title: str = ""


class ProactiveRuleToggleWebRequest(BaseModel):
    enabled: Optional[bool] = None


@dashboard_router.get("/proactive-rules", dependencies=[Depends(verify_dashboard_session)])
async def api_list_proactive_rules():
    return {
        "rules": await db.list_proactive_rules(),
        "settings": await db.get_proactive_settings(),
    }


class ProactiveSettingsWebRequest(BaseModel):
    quiet_enabled: Optional[bool] = None
    quiet_start: Optional[str] = None
    quiet_end: Optional[str] = None
    respect_sleep_mode: Optional[bool] = None


@dashboard_router.get("/proactive-settings", dependencies=[Depends(verify_dashboard_session)])
async def api_get_proactive_settings():
    return {"status": "ok", **(await db.get_proactive_settings())}


@dashboard_router.post("/proactive-settings", dependencies=[Depends(verify_dashboard_session)])
async def api_update_proactive_settings(req: ProactiveSettingsWebRequest):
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


class ChatClearWatermarkWebRequest(BaseModel):
    persona_slug: str = "assistant"
    clear_before_id: int = 0


@dashboard_router.get("/chat/clear-watermark", dependencies=[Depends(verify_dashboard_session)])
async def api_get_chat_clear_watermark():
    return {"status": "ok", "watermarks": await db.get_chat_clear_watermarks()}


@dashboard_router.post("/chat/clear-watermark", dependencies=[Depends(verify_dashboard_session)])
async def api_set_chat_clear_watermark(req: ChatClearWatermarkWebRequest):
    wms = await db.set_chat_clear_watermark(req.persona_slug, req.clear_before_id)
    return {"status": "ok", "watermarks": wms}


class ProactiveRuleUpdateWebRequest(BaseModel):
    name: Optional[str] = None
    trigger_type: Optional[str] = None
    time_hhmm: Optional[str] = None
    weekdays: Optional[List[int]] = None
    idle_hours: Optional[float] = None
    context_prompt: Optional[str] = None
    include_briefing_card: Optional[bool] = None
    enabled: Optional[bool] = None
    popup_title: Optional[str] = None


@dashboard_router.post("/proactive-rules", dependencies=[Depends(verify_dashboard_session)])
async def api_create_proactive_rule(req: ProactiveRuleCreateWebRequest):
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
        try:
            from core.mobile_push import publish_mobile_event
            publish_mobile_event({"type": "state_changed", "source": "proactive_created", "rule_id": rule.get("rule_id")})
        except Exception:
            pass
        return {"status": "ok", "rule": rule}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@dashboard_router.api_route("/proactive-rules/{rule_id}", methods=["PATCH", "PUT"], dependencies=[Depends(verify_dashboard_session)])
async def api_update_proactive_rule(rule_id: int, req: ProactiveRuleUpdateWebRequest):
    try:
        fields = req.model_dump(exclude_unset=True)
        rule = await db.update_proactive_rule(rule_id, **fields)
        if not rule:
            raise HTTPException(status_code=404, detail="Aturan proaktif tidak ditemukan.")
        try:
            from core.mobile_push import publish_mobile_event
            publish_mobile_event({"type": "state_changed", "source": "proactive_updated", "rule_id": rule_id})
        except Exception:
            pass
        return {"status": "ok", "rule": rule}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@dashboard_router.post("/proactive-rules/{rule_id}/toggle", dependencies=[Depends(verify_dashboard_session)])
async def api_toggle_proactive_rule(rule_id: int, req: Optional[ProactiveRuleToggleWebRequest] = None):
    rule = await db.toggle_proactive_rule(rule_id, enabled=(req.enabled if req else None))
    if not rule:
        raise HTTPException(status_code=404, detail="Aturan proaktif tidak ditemukan.")
    try:
        from core.mobile_push import publish_mobile_event
        publish_mobile_event({"type": "state_changed", "source": "proactive_toggled", "rule_id": rule_id})
    except Exception:
        pass
    return {"status": "ok", "rule": rule}


@dashboard_router.post("/proactive-rules/{rule_id}/test", dependencies=[Depends(verify_dashboard_session)])
async def api_test_proactive_rule(rule_id: int):
    from core.scheduler import execute_proactive_rule_by_id
    res = await execute_proactive_rule_by_id(rule_id, force_test=True)
    if res is None:
        raise HTTPException(status_code=404, detail="Aturan proaktif tidak ditemukan.")
    return res


@dashboard_router.delete("/proactive-rules/{rule_id}", dependencies=[Depends(verify_dashboard_session)])
async def api_delete_proactive_rule(rule_id: int):
    try:
        ok = await db.delete_proactive_rule(rule_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Aturan proaktif tidak ditemukan.")
        try:
            from core.mobile_push import publish_mobile_event
            publish_mobile_event({"type": "state_changed", "source": "proactive_deleted", "rule_id": rule_id})
        except Exception:
            pass
        return {"status": "deleted", "rule_id": rule_id}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


class DashboardMediaDownloadRequest(BaseModel):
    media_id: str
    option_id: str


@dashboard_router.post("/media/download-job", dependencies=[Depends(verify_dashboard_session)])
async def web_media_download_job(req: DashboardMediaDownloadRequest, request: Request):
    from core.media_downloader import download_media, build_public_download_url
    try:
        res = await download_media(req.media_id, req.option_id, platform="web")
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=422, detail=str(re_err))
    res["download_url"] = build_public_download_url(res["download_path"], str(request.base_url))
    return res


# ==========================================
# PRO FINANCE DASHBOARD API (/v1/finance/*)
# ==========================================
import core.finance_engine as fin_eng
from core.finance_engine import (
    parse_strict_amount, compute_account_balances, compute_monthly_report,
    get_recent_transactions, list_accounts, list_categories,
    record_transaction, reverse_transaction,
    create_or_update_account, set_account_archive_or_default,
    create_or_update_category, archive_or_merge_category,
    export_transactions_csv, format_idr,
)

finance_api_router = APIRouter(prefix="/v1/finance", tags=["Finance Web API"])


def _reject_adapter_token_si16(request: Request):
    if request.headers.get("X-Service-Token") or request.headers.get("X-Signature"):
        raise HTTPException(
            status_code=403,
            detail="SI-16 Violation: Adapter service token is strictly forbidden on /v1/finance/*.",
        )


class FinanceTxnWebRequest(BaseModel):
    kind: str
    amount_raw: str
    account_id: int
    to_account_id: Optional[int] = None
    category_id: Optional[int] = None
    note: str = ""


class FinanceUndoWebRequest(BaseModel):
    txn_id: Optional[int] = None


class FinanceAccountWebRequest(BaseModel):
    action: str = "save"  # save | set_default | archive | unarchive
    account_id: Optional[int] = None
    name: str = ""
    type: str = "cash"
    opening_balance_raw: str = "0"
    is_default: bool = False
    low_balance_warn_raw: Optional[str] = None


class FinanceCategoryWebRequest(BaseModel):
    action: str = "save"  # save | archive | unarchive | merge
    category_id: Optional[int] = None
    name: str = ""
    kind: str = "expense"
    sort_order: int = 50
    merge_into_id: Optional[int] = None


class FinanceBudgetWebRequest(BaseModel):
    category_id: int
    monthly_limit_raw: str
    warn_pct: int = 80


class FinanceRecurringWebRequest(BaseModel):
    title: str
    kind: str = "expense"
    amount_raw: str
    account_id: int
    to_account_id: Optional[int] = None
    category_id: Optional[int] = None
    day_of_month: int = 1
    auto_post: bool = True
    note: str = ""


class FinanceGoalWebRequest(BaseModel):
    name: str
    target_raw: str
    current_raw: str = "0"
    account_id: Optional[int] = None
    deadline: str = ""


class FinanceGoalContributeRequest(BaseModel):
    amount_raw: str


@finance_api_router.get("/summary")
async def get_finance_dashboard_summary(
    request: Request,
    period: str = "ini",
    limit: int = 25,
    include_archived: bool = False,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    from core.config import FEATURE_FINANCE
    if not FEATURE_FINANCE:
        raise HTTPException(status_code=403, detail="Fitur keuangan sedang dinonaktifkan.")

    accounts, total_idr = await compute_account_balances(include_archived=include_archived)
    for a in accounts:
        a["balance_formatted"] = format_idr(int(a["balance_idr"]))
        a["opening_formatted"] = format_idr(int(a["opening_balance_idr"]))

    categories = await list_categories(include_archived=include_archived)
    report = await compute_monthly_report(period)
    report["total_income_formatted"] = format_idr(report["total_income_idr"])
    report["total_expense_formatted"] = format_idr(report["total_expense_idr"])
    report["net_formatted"] = format_idr(report["net_idr"])
    report["top_categories_formatted"] = [
        {"name": cname, "amount_idr": camt, "formatted": format_idr(camt)}
        for cname, camt in report["top_categories"]
    ]

    recent = await get_recent_transactions(limit=limit)
    for r in recent:
        r["amount_formatted"] = format_idr(int(r["amount_idr"]))

    analytics = await fin_eng.compute_pro_analytics(period)
    await db.write_audit_log("owner:web", "fin_dashboard_viewed", report["period"], {})
    return {
        "status": "ok",
        "total_balance_idr": total_idr,
        "total_balance_formatted": format_idr(total_idr),
        "accounts": accounts,
        "categories": categories,
        "report": report,
        "analytics": analytics,
        "recent_transactions": recent,
    }


@finance_api_router.get("/transactions")
async def get_finance_transactions_filtered(
    request: Request,
    period: Optional[str] = "all",
    kind: Optional[str] = None,
    account_id: Optional[int] = None,
    category_id: Optional[int] = None,
    q: Optional[str] = None,
    limit: int = 60,
    offset: int = 0,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    try:
        rows = await fin_eng.search_transactions(
            period_spec=period,
            kind=kind,
            account_id=account_id,
            category_id=category_id,
            q_text=q,
            limit=limit,
            offset=offset,
        )
        return {"status": "ok", "transactions": rows}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@finance_api_router.post("/budgets")
async def post_finance_budget(
    request: Request,
    body: FinanceBudgetWebRequest,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    try:
        lim = parse_strict_amount(str(body.monthly_limit_raw))
        rec = await fin_eng.upsert_budget(body.category_id, lim, body.warn_pct)
        return {"status": "ok", "budget": rec}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@finance_api_router.delete("/budgets/{budget_id}")
async def delete_finance_budget_web(
    request: Request,
    budget_id: int,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    ok = await fin_eng.delete_budget(budget_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Budget tidak ditemukan.")
    return {"status": "deleted"}


@finance_api_router.post("/recurring")
async def post_finance_recurring(
    request: Request,
    body: FinanceRecurringWebRequest,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    try:
        amt = parse_strict_amount(str(body.amount_raw))
        rec = await fin_eng.create_recurring_bill(
            title=body.title, kind=body.kind, amount_idr=amt,
            account_id=body.account_id, category_id=body.category_id,
            to_account_id=body.to_account_id, day_of_month=body.day_of_month,
            auto_post=body.auto_post, note=body.note,
        )
        return {"status": "ok", "recurring": rec}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@finance_api_router.post("/recurring/{rec_id}/toggle")
async def toggle_finance_recurring_web(
    request: Request,
    rec_id: int,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    rec = await fin_eng.toggle_recurring_bill(rec_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Recurring bill tidak ditemukan.")
    return {"status": "ok", "recurring": rec}


@finance_api_router.delete("/recurring/{rec_id}")
async def delete_finance_recurring_web(
    request: Request,
    rec_id: int,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    ok = await fin_eng.delete_recurring_bill(rec_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Recurring bill tidak ditemukan.")
    return {"status": "deleted"}


@finance_api_router.post("/recurring/run")
async def run_finance_recurring_now(
    request: Request,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    processed = await fin_eng.run_due_recurring_bills()
    return {"status": "ok", "processed_count": len(processed)}


@finance_api_router.post("/goals")
async def post_finance_goal(
    request: Request,
    body: FinanceGoalWebRequest,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    try:
        tgt = parse_strict_amount(str(body.target_raw))
        raw_cur = str(body.current_raw or "0").strip()
        cur = 0 if raw_cur in ("", "0") else parse_strict_amount(raw_cur)
        goal = await fin_eng.create_savings_goal(
            name=body.name, target_idr=tgt, current_idr=cur,
            account_id=body.account_id, deadline=body.deadline,
        )
        return {"status": "ok", "goal": goal}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@finance_api_router.post("/goals/{goal_id}/contribute")
async def contribute_finance_goal_web(
    request: Request,
    goal_id: int,
    body: FinanceGoalContributeRequest,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    try:
        delta = parse_strict_amount(str(body.amount_raw))
        goal = await fin_eng.contribute_savings_goal(goal_id, delta)
        return {"status": "ok", "goal": goal}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@finance_api_router.delete("/goals/{goal_id}")
async def delete_finance_goal_web(
    request: Request,
    goal_id: int,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    ok = await fin_eng.delete_savings_goal(goal_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Target tabungan tidak ditemukan.")
    return {"status": "deleted"}


@finance_api_router.post("/transactions")
async def post_finance_transaction_web(
    request: Request,
    body: FinanceTxnWebRequest,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    try:
        amt = parse_strict_amount(str(body.amount_raw))
        if body.kind not in ("income", "expense", "transfer", "adjustment"):
            raise ValueError("Jenis transaksi tidak valid.")
        if body.kind == "transfer":
            if not body.to_account_id or int(body.to_account_id) == int(body.account_id):
                raise ValueError("Pilih akun tujuan transfer yang berbeda dari akun asal.")
        elif body.kind in ("income", "expense") and not body.category_id:
            raise ValueError("Kategori wajib dipilih untuk pemasukan/pengeluaran.")

        import secrets
        ref = f"web_{int(time.time()*1000)}_{secrets.token_hex(3)}"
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
        return {"status": "ok", "transaction": row, "created": created}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@finance_api_router.post("/transactions/undo")
async def undo_finance_transaction_web(
    request: Request,
    body: FinanceUndoWebRequest,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    try:
        import secrets
        res = await reverse_transaction(
            target_txn_id=body.txn_id,
            source="web",
            source_ref=f"web_undo_{int(time.time()*1000)}_{secrets.token_hex(3)}",
        )
        return {"status": "ok", "result": res}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@finance_api_router.post("/accounts")
async def manage_finance_account_web(
    request: Request,
    body: FinanceAccountWebRequest,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    try:
        if body.action == "save":
            raw_open = str(body.opening_balance_raw or "0").strip()
            open_idr = 0 if raw_open == "0" else parse_strict_amount(raw_open)
            warn_idr = None
            if body.low_balance_warn_raw and str(body.low_balance_warn_raw).strip() not in ("", "0"):
                warn_idr = parse_strict_amount(str(body.low_balance_warn_raw))
            acc = await create_or_update_account(
                name=body.name,
                acc_type=body.type,
                opening_balance_idr=open_idr,
                is_default=body.is_default,
                low_balance_warn_idr=warn_idr,
            )
            return {"status": "ok", "account": acc}
        else:
            if not body.account_id:
                raise ValueError("account_id wajib diisi.")
            acc = await set_account_archive_or_default(int(body.account_id), body.action)
            return {"status": "ok", "account": acc}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@finance_api_router.post("/categories")
async def manage_finance_category_web(
    request: Request,
    body: FinanceCategoryWebRequest,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    try:
        if body.action == "save":
            cat = await create_or_update_category(name=body.name, kind=body.kind, sort_order=body.sort_order)
            return {"status": "ok", "category": cat}
        else:
            if not body.category_id:
                raise ValueError("category_id wajib diisi.")
            cat = await archive_or_merge_category(
                category_id=int(body.category_id),
                action=body.action,
                merge_into_id=body.merge_into_id,
            )
            return {"status": "ok", "category": cat}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


# ==========================================
# PUBLIC FEATURES: SETTINGS, CLIPBOARD, AUTOMATIONS
# ==========================================
class WebFeatureSettingsPatch(BaseModel):
    clipboard_sync_enabled: Optional[bool] = None
    clipboard_history_limit: Optional[int] = None
    automations_enabled: Optional[bool] = None
    ui_sandbox_enabled: Optional[bool] = None
    ui_sandbox_default_theme: Optional[str] = None
    ui_sandbox_allow_send: Optional[bool] = None


class WebClipboardRequest(BaseModel):
    content: str = Field(..., max_length=12000)
    source_device: Optional[str] = "web"


class WebAutomationCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    event_type: str = Field(..., pattern=r"^(phone_notif|email_important|desktop_battery)$")
    condition: Dict[str, Any] = {}
    action_mode: str = Field(default="notify")
    delivery_targets: List[str] = ["desktop", "mobile"]
    cooldown_min: int = Field(default=15, ge=1, le=1440)


class WebBatteryTriggerRequest(BaseModel):
    battery_pct: int = Field(..., ge=0, le=100)
    on_battery: Optional[bool] = None


@dashboard_router.get("/features", dependencies=[Depends(verify_dashboard_session)])
async def web_get_features():
    feats = await db.get_feature_settings()
    return {"status": "ok", **feats}


@dashboard_router.post("/features", dependencies=[Depends(verify_dashboard_session)])
async def web_update_features(req: WebFeatureSettingsPatch):
    try:
        patch = req.model_dump(exclude_unset=True)
        feats = await db.update_feature_settings(patch)
        return {"status": "ok", **feats}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))


@dashboard_router.get("/clipboard", dependencies=[Depends(verify_dashboard_session)])
async def web_list_clipboard(limit: int = 20):
    feats = await db.get_feature_settings()
    enabled = bool(feats.get("clipboard_sync_enabled", True))
    hist_limit = int(feats.get("clipboard_history_limit", 50))
    items = await db.list_clipboard_items(limit=limit) if enabled else []
    return {"status": "ok", "enabled": enabled, "limit": hist_limit, "items": items}


@dashboard_router.post("/clipboard", dependencies=[Depends(verify_dashboard_session)])
async def web_push_clipboard(req: WebClipboardRequest):
    feats = await db.get_feature_settings()
    if not feats.get("clipboard_sync_enabled", True):
        raise HTTPException(status_code=403, detail="Fitur Universal Clipboard sedang dinonaktifkan.")
    try:
        item = await db.save_clipboard_item(content=req.content, source_device=req.source_device or "web")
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


@dashboard_router.delete("/clipboard", dependencies=[Depends(verify_dashboard_session)])
async def web_clear_clipboard():
    deleted = await db.clear_clipboard_items(GLOBAL_OWNER_ID)
    return {"status": "ok", "deleted": deleted}


@dashboard_router.get("/automations", dependencies=[Depends(verify_dashboard_session)])
async def web_list_automations():
    feats = await db.get_feature_settings()
    return {
        "status": "ok",
        "enabled": bool(feats.get("automations_enabled", True)),
        "rules": await db.list_automation_rules(),
    }


@dashboard_router.post("/automations", dependencies=[Depends(verify_dashboard_session)])
async def web_create_automation(req: WebAutomationCreateRequest):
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


@dashboard_router.post("/automations/{rule_id}/toggle", dependencies=[Depends(verify_dashboard_session)])
async def web_toggle_automation(rule_id: int):
    cur = next((r for r in await db.list_automation_rules() if r["rule_id"] == rule_id), None)
    if not cur:
        raise HTTPException(status_code=404, detail="Aturan automasi tidak ditemukan.")
    updated = await db.toggle_automation_rule(rule_id, not cur["enabled"])
    return {"status": "ok", "rule": updated}


@dashboard_router.delete("/automations/{rule_id}", dependencies=[Depends(verify_dashboard_session)])
async def web_delete_automation(rule_id: int):
    if not await db.delete_automation_rule(rule_id):
        raise HTTPException(status_code=404, detail="Aturan automasi tidak ditemukan.")
    return {"status": "deleted", "rule_id": rule_id}


@dashboard_router.post("/automations/battery", dependencies=[Depends(verify_dashboard_session)])
async def web_evaluate_battery_automation(req: WebBatteryTriggerRequest):
    from core.automations import evaluate_desktop_battery_triggers

    feats = await db.get_feature_settings()
    fired = await evaluate_desktop_battery_triggers(req.battery_pct, req.on_battery)
    return {"status": "ok", "enabled": bool(feats.get("automations_enabled", True)), "fired": fired}


@finance_api_router.get("/export.csv")
async def export_finance_csv_endpoint(
    request: Request,
    period: Optional[str] = None,
    totp_code: Optional[str] = None,
    session: Dict[str, Any] = Depends(verify_dashboard_session),
):
    _reject_adapter_token_si16(request)
    code_val = (request.headers.get("X-TOTP-Code") or totp_code or "").strip()
    if not code_val or not verify_totp_code(code_val):
        await db.write_audit_log("owner:web", "fin_csv_export_totp_failed", period, {})
        raise HTTPException(
            status_code=403,
            detail="Kode TOTP 6-digit wajib dan harus valid untuk mengekspor CSV keuangan (Step-Up Auth).",
        )

    csv_text = await export_transactions_csv(period_spec=period)
    await db.write_audit_log("owner:web", "fin_csv_exported", period or "all", {"bytes": len(csv_text)})
    filename = f"myprivatebot_finance_{period or 'all'}.csv"
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
