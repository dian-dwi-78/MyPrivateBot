import datetime
import time
from typing import Dict, Any, Optional, List
from fastapi import APIRouter, Request, Response, Depends, HTTPException
from pydantic import BaseModel

import core.database as db
from core.config import (
    BUILD, BOT_NAME, OWNER_NAME, PREFIX, GLOBAL_OWNER_ID,
    DASHBOARD_SESSION_TTL_SEC, DASHBOARD_NETWORK_POLICY,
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
async def web_chat_history(limit: int = 30):
    lim = max(1, min(int(limit), 100))
    active = await db.get_active_persona()
    p_slug = active.get("slug", "assistant")
    rows = await db.load_owner_history(GLOBAL_OWNER_ID, limit=lim, persona_slug=p_slug)
    return {
        "bot_name": BOT_NAME,
        "active_persona": {
            "slug": p_slug,
            "display_name": active.get("display_name", BOT_NAME),
        },
        "messages": [{"role": r, "content": c} for r, c in rows],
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

class ToolToggleRequest(BaseModel):
    enabled: bool
    totp_code: str  # Re-auth required (FR-W5)

@dashboard_router.get("/approvals", dependencies=[Depends(verify_dashboard_session)])
async def web_list_approvals(status: Optional[str] = "pending"):
    return {"approvals": await db.list_approvals(status=status)}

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
    generate_google_oauth_url, exchange_google_oauth_code, revoke_google_integration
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

@schedule_api_router.delete("/reminders/{reminder_id}", dependencies=[Depends(verify_dashboard_session)])
async def api_delete_reminder(reminder_id: int):
    ok = await db.delete_reminder(reminder_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
    return {"status": "deleted"}

@schedule_api_router.post("/reminders/{reminder_id}/pause", dependencies=[Depends(verify_dashboard_session)])
async def api_pause_reminder(reminder_id: int):
    ok = await db.set_schedule_status(reminder_id, "paused")
    if not ok:
        raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan.")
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

@schedule_api_router.get("/agenda", dependencies=[Depends(verify_dashboard_session)])
async def api_get_agenda(range_spec: str = "hari ini"):
    from core.api.routes import render_local_agenda_text
    return {"agenda_text": await render_local_agenda_text(range_spec)}
