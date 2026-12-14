import json
import re
import asyncio
import datetime
import threading
import traceback
from typing import AsyncIterator, List, Tuple, Dict, Any, Optional
from google.genai import types

import core.database as db
from core.config import GLOBAL_OWNER_ID, AGENT_MAX_STEPS
from core.security import verify_totp_code, sanitize
from core.tools import registry, RiskLevel, ToolSpec
from core.llm import llm_provider

TOOL_DIRECTIVE_PROMPT = """
[MANDATORY AGENTIC TOOL-USE DIRECTIVE]
Kamu memiliki akses LANGSUNG ke sistem nyata milik Owner melalui Function Calling Tools resmi:
- Google Calendar: `calendar_list_events` (R0), `calendar_create_event` (R2/R3), `calendar_delete_event` (R3)
- Gmail: `gmail_search_messages` (R1), `gmail_read_message` (R1), `gmail_create_draft` (R2), `gmail_send_email` (R2 — preview & approval sebelum kirim langsung!), `gmail_revise_pending_email` (R0 — koreksi draf sebelum disetujui)
- Finance: `finance_get_summary` (R1), `finance_budget_status` (R1), `finance_record_transaction` (R2 — catat transaksi/transfer dari obrolan)
- Todo & Project: `todo_list` (R0), `todo_add` (R2), `todo_complete` (R2)
- Reminder & System: `reminders_list` (R0), `reminders_create` (R2), `reminders_delete` (R3), `system_get_status` (R0)
- IoT & MQTT: `iot_read_sensors` (R0), `iot_publish_command` (R2/R3)

ATURAN MUTLAK EKSEKUSI TOOL:
1. JIKA Owner meminta cek jadwal, buat jadwal rapat, cari/baca/kirim/balas email, catat/cek keuangan, kelola todo/reminder, atau cek/kontrol sensor IoT: KAMU WAJIB MEMANGGIL FUNCTION TOOL YANG SESUAI!
2. SAAT Owner menyuruh KIRIM atau BALAS email langsung: panggil `gmail_send_email` (R2), lalu WAJIB tampilkan **Preview Email lengkap** (Kepada, CC jika ada, Subjek, dan Isi Lengkap) di balasanmu dan persilakan Owner mengoreksi (jika dikoreksi, panggil `gmail_revise_pending_email`) atau menekan tombol **Setujui / Approve**!
3. DILARANG KERAS menjawab bahwa kamu "belum terhubung" atau "tidak punya akses" sebelum memanggil tool-nya terlebih dahulu!
4. DILARANG KERAS memberikan contoh skrip Python/REST API/JSON dummy ketika Owner menyuruhmu melakukan aksi. Panggil tool aslinya secara langsung!
"""

# ==========================================
# 1. DETERMINISTIC POLICY ENGINE (FR-P1..P8, SI-2, SI-3)
# ==========================================
class PolicyDecision:
    def __init__(self, allowed: bool, requires_approval: bool, reason: str, risk_level: str):
        self.allowed = allowed
        self.requires_approval = requires_approval
        self.reason = reason
        self.risk_level = risk_level

async def evaluate_tool_policy(
    principal_trust: str,
    tool_name: str,
    validated_args: Optional[Any] = None
) -> PolicyDecision:
    if principal_trust != "owner":
        return PolicyDecision(False, False, "Stranger tidak memiliki izin akses tool apa pun (SI-3).", "R4")

    if await db.is_kill_switch_active(GLOBAL_OWNER_ID):
        return PolicyDecision(False, False, "Kill Switch sedang aktif! Semua eksekusi tool dibekukan.", "R4")

    spec = registry.get(tool_name)
    if not spec:
        return PolicyDecision(False, False, f"Tool '{tool_name}' tidak terdaftar (SI-1).", "R4")

    effective_risk = spec.get_effective_risk(validated_args) if validated_args is not None else spec.risk_level

    if tool_name == "iot_publish_command" and validated_args is not None:
        t_rec = await db.get_mqtt_topic_by_id_or_path(getattr(validated_args, "topic_path", ""))
        if not t_rec or t_rec["direction"] != "publish_actuator":
            return PolicyDecision(False, False, "Topik IoT tidak terdaftar sebagai aktuator (SI-1).", "R4")
        effective_risk = RiskLevel(t_rec["risk_level"])

    if not await db.is_tool_enabled_in_db(tool_name):
        return PolicyDecision(False, False, f"Tool '{tool_name}' sedang dinonaktifkan di konfigurasi.", effective_risk.value)

    if effective_risk in (RiskLevel.R0, RiskLevel.R1):
        return PolicyDecision(True, False, "Diizinkan otomatis (R0/R1).", effective_risk.value)

    if effective_risk in (RiskLevel.R2, RiskLevel.R3):
        return PolicyDecision(
            False, True,
            f"Aksi level {effective_risk.value} membutuhkan persetujuan eksplisit Owner (FR-P1).",
            effective_risk.value
        )

    return PolicyDecision(False, False, "Aksi dilarang oleh Policy Engine.", "R4")

# ==========================================
# 2. APPROVAL EXECUTION & INTEGRITY CHECK (FR-P2..P7)
# ==========================================
async def process_approval_decision(
    approval_id: str,
    decision: str,
    payload_hash: str,
    decided_via: str,
    totp_code: Optional[str] = None
) -> Tuple[bool, str]:
    if await db.is_kill_switch_active(GLOBAL_OWNER_ID):
        return False, "Kill Switch sedang aktif! Tidak dapat mengeksekusi approval."

    rec = await db.get_approval_with_call(approval_id)
    if not rec:
        return False, f"Approval ID `{approval_id}` tidak ditemukan."

    now_str = db.utc_now_str()
    if rec["status"] != "pending":
        return False, f"Approval `{approval_id}` sudah berstatus `{rec['status']}` (Single-Use FR-P5)."

    if rec["expires_at"] < now_str:
        await db.mark_approval_decision(approval_id, "expired", decided_via)
        return False, f"Approval `{approval_id}` sudah kedaluwarsa (melewati batas TTL 10 menit)."

    if payload_hash.strip() != rec["payload_hash"]:
        await db.write_audit_log(
            actor=decided_via,
            event="approval_hash_mismatch",
            ref_id=approval_id,
            details={"expected": rec["payload_hash"], "got": payload_hash}
        )
        await db.mark_approval_decision(approval_id, "rejected", decided_via)
        return False, "Kegagalan Integritas: Payload Hash tidak cocok! Aksi dibatalkan demi keamanan (FR-P2)."

    decision_clean = decision.lower().strip()
    if decision_clean in ("reject", "rejected", "deny", "no"):
        await db.mark_approval_decision(approval_id, "rejected", decided_via)
        await db.update_tool_call_result(rec["call_id"], "rejected", "Ditolak oleh Owner.")
        await db.update_agent_task_status(rec["task_id"], "cancelled")
        await db.write_audit_log(decided_via, "approval_rejected", approval_id, {"tool": rec["tool_name"]})
        return True, f"Aksi `{rec['tool_name']}` ({rec['code_summary']}) telah **DITOLAK**."

    if decision_clean not in ("approve", "approved", "yes", "ok"):
        return False, "Keputusan harus 'approve' atau 'reject'."

    second_factor_ok = False
    if rec["risk_level"] == "R3":
        if not totp_code or not verify_totp_code(totp_code):
            await db.write_audit_log(decided_via, "approval_r3_totp_failed", approval_id, {})
            return False, "Aksi Level R3 (Destruktif) mewajibkan kode TOTP 6-digit yang valid!"
        second_factor_ok = True

    marked = await db.mark_approval_decision(approval_id, "consumed", decided_via, second_factor_ok=second_factor_ok)
    if not marked:
        return False, "Gagal mengunci status approval (mungkin sudah diproses)."

    spec = registry.get(rec["tool_name"])
    if not spec:
        return False, f"Tool `{rec['tool_name']}` tidak lagi terdaftar."

    try:
        raw_args = json.loads(rec["args_json"])
        validated_model, _, _, _ = registry.validate_and_canonicalize(rec["tool_name"], raw_args)
        ctx = {"platform": rec["task_platform"], "external_id": rec["task_target_id"]}
        result_text = await spec.handler(validated_model, ctx)

        await db.update_tool_call_result(rec["call_id"], "executed", result_text)
        await db.update_agent_task_status(rec["task_id"], "done")
        await db.write_audit_log(
            actor=decided_via,
            event="approval_executed",
            ref_id=approval_id,
            details={"tool": rec["tool_name"], "risk": rec["risk_level"], "2fa": second_factor_ok}
        )
        return True, f"✅ **Disetujui & Dieksekusi ({rec['tool_name']}):**\n{result_text}"
    except Exception as e:
        await db.update_tool_call_result(rec["call_id"], "failed", str(e))
        await db.update_agent_task_status(rec["task_id"], "failed")
        return False, f"Eksekusi tool gagal: {e}"

# ==========================================
# 3. BOUNDED AGENT ORCHESTRATOR (FR-A1..A5)
# ==========================================
def _build_gemini_tools() -> types.Tool:
    declarations = []
    for spec in registry.all_specs():
        schema_dict = spec.args_schema.model_json_schema()
        props = schema_dict.get("properties", {})
        req_fields = schema_dict.get("required", [])

        gemini_props = {}
        for k, v in props.items():
            t_str = v.get("type", "string")
            if isinstance(t_str, list):
                t_str = next((x for x in t_str if x != "null"), "string")
            elif "anyOf" in v:
                t_str = next((x.get("type", "string") for x in v["anyOf"] if x.get("type") != "null"), "string")
            t_upper = str(t_str).upper()
            if t_upper not in ("STRING", "NUMBER", "INTEGER", "BOOLEAN"):
                t_upper = "STRING"
            gemini_props[k] = types.Schema(
                type=getattr(types.Type, t_upper, types.Type.STRING),
                description=v.get("description", "")
            )

        if gemini_props:
            param_schema = types.Schema(
                type=types.Type.OBJECT,
                properties=gemini_props,
                required=req_fields if req_fields else None
            )
        else:
            param_schema = None

        declarations.append(
            types.FunctionDeclaration(
                name=spec.name,
                description=f"[{spec.risk_level.value}] {spec.description}",
                parameters=param_schema
            )
        )
    return types.Tool(function_declarations=declarations)

_MIME_NORMALIZE = {
    "audio/x-wav": "audio/wav",
    "audio/wave": "audio/wav",
    "audio/x-m4a": "audio/mp4",
    "audio/m4a": "audio/mp4",
    "audio/mp3": "audio/mpeg",
    "audio/x-flac": "audio/flac",
    "audio/opus": "audio/ogg",
    "image/jpg": "image/jpeg",
}


def _build_initial_contents(
    history: List[Tuple[str, str]],
    user_prompt: str,
    image_attachments: Optional[List[Dict[str, Any]]] = None
) -> List[types.Content]:
    import base64
    contents: List[types.Content] = []
    for role, text in history:
        if text and str(text).strip():
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=str(text))]))

    prompt_text = user_prompt if (user_prompt and str(user_prompt).strip()) else "Tolong analisis lampiran ini."
    user_parts: List[types.Part] = [types.Part.from_text(text=prompt_text)]
    if image_attachments:
        for att in image_attachments:
            raw_bytes = base64.b64decode(att["data_b64"])
            raw_mime = str(att.get("content_type") or "application/octet-stream").strip().lower()
            norm_mime = _MIME_NORMALIZE.get(raw_mime, raw_mime)
            user_parts.append(types.Part.from_bytes(data=raw_bytes, mime_type=norm_mime))
    contents.append(types.Content(role="user", parts=user_parts))
    return contents


async def _execute_function_calls(
    f_calls: List[Any],
    task_id: Optional[str],
    platform: str,
    external_id: str,
    user_prompt: str,
    approval_requests: List[Dict[str, Any]],
    ctx: Dict[str, Any]
) -> Tuple[str, List[types.Part]]:
    if task_id is None:
        task_id = await db.create_agent_task(
            goal=sanitize(user_prompt, 200),
            platform=platform,
            target_id=external_id,
            status="running"
        )

    tool_response_parts: List[types.Part] = []

    for fc in f_calls:
        t_name = fc.name
        raw_args = dict(fc.args) if fc.args else {}

        try:
            validated_model, canonical_dict, p_hash, code_summary = registry.validate_and_canonicalize(t_name, raw_args)
        except Exception as val_err:
            tool_response_parts.append(
                types.Part.from_function_response(
                    name=t_name,
                    response={"error": f"Validasi skema argumen gagal: {val_err}"}
                )
            )
            continue

        policy = await evaluate_tool_policy("owner", t_name, validated_args=validated_model)
        if not policy.allowed and not policy.requires_approval:
            tool_response_parts.append(
                types.Part.from_function_response(
                    name=t_name,
                    response={"error": policy.reason}
                )
            )
            continue

        if policy.requires_approval:
            call_id, apr_id = await db.create_tool_call_and_approval(
                task_id=task_id,
                tool_name=t_name,
                risk_level=policy.risk_level,
                args_dict=canonical_dict,
                payload_hash=p_hash,
                code_summary=code_summary,
                requested_via=platform,
                requires_approval=True
            )
            await db.update_agent_task_status(task_id, "awaiting_approval")
            approval_requests.append({
                "approval_id": apr_id,
                "call_id": call_id,
                "task_id": task_id,
                "tool_name": t_name,
                "risk_level": policy.risk_level,
                "code_summary": code_summary,
                "payload_hash": p_hash,
                "args": canonical_dict,
            })
            tool_response_parts.append(
                types.Part.from_function_response(
                    name=t_name,
                    response={
                        "status": "AWAITING_OWNER_APPROVAL",
                        "approval_id": apr_id,
                        "summary": code_summary,
                        "instruction": "Beri tahu Owner secara sopan bahwa aksi ini membutuhkan klik persetujuan (Approve) terlebih dahulu."
                    }
                )
            )
        else:
            spec = registry.get(t_name)
            call_id, _ = await db.create_tool_call_and_approval(
                task_id=task_id,
                tool_name=t_name,
                risk_level=policy.risk_level,
                args_dict=canonical_dict,
                payload_hash=p_hash,
                code_summary=code_summary,
                requested_via=platform,
                requires_approval=False
            )
            try:
                res_str = await spec.handler(validated_model, ctx)
                await db.update_tool_call_result(call_id, "executed", res_str)
                if policy.risk_level == "R1":
                    await db.write_audit_log("agent_r1", "tool_r1_executed", call_id, {"tool": t_name})
                tool_response_parts.append(
                    types.Part.from_function_response(name=t_name, response={"result": res_str})
                )
            except Exception as ex:
                await db.update_tool_call_result(call_id, "failed", str(ex))
                tool_response_parts.append(
                    types.Part.from_function_response(name=t_name, response={"error": str(ex)})
                )

    return task_id, tool_response_parts


async def run_owner_agent_turn(
    system_instruction: str,
    history: List[Tuple[str, str]],
    user_prompt: str,
    max_output_tokens: int,
    platform: str,
    external_id: str,
    image_attachments: Optional[List[Dict[str, Any]]] = None
) -> Tuple[str, bool, List[Dict[str, Any]], Optional[str]]:
    contents = _build_initial_contents(history, user_prompt, image_attachments)

    ks_active = await db.is_kill_switch_active(GLOBAL_OWNER_ID)
    gemini_tools = None if ks_active else [_build_gemini_tools()]
    full_sys_prompt = system_instruction + "\n" + TOOL_DIRECTIVE_PROMPT

    task_id: Optional[str] = None
    approval_requests: List[Dict[str, Any]] = []
    ctx = {"platform": platform, "external_id": external_id}

    for step in range(AGENT_MAX_STEPS):
        config = types.GenerateContentConfig(
            system_instruction=full_sys_prompt,
            max_output_tokens=max_output_tokens,
            temperature=0.7,
            tools=gemini_tools
        )
        try:
            response, _used_model = await llm_provider.generate_content_with_fallback(
                contents=contents,
                config=config,
            )
        except Exception as tool_err:
            print(f"[AGENT TOOL CALL WARN] Fallback to tool-less generation: {tool_err}")
            traceback.print_exc()
            config_fallback = types.GenerateContentConfig(
                system_instruction=system_instruction,
                max_output_tokens=max_output_tokens,
                temperature=0.7
            )
            response, _used_model = await llm_provider.generate_content_with_fallback(
                contents=contents,
                config=config_fallback,
            )

        f_calls = getattr(response, "function_calls", None)
        if not f_calls:
            text_out = ""
            try:
                if response.text:
                    text_out = response.text.strip()
            except Exception:
                pass
            truncated = False
            try:
                if response.candidates:
                    reason = str(response.candidates[0].finish_reason)
                    if "MAX_TOKENS" in reason:
                        truncated = True
            except Exception:
                pass
            if task_id and not approval_requests:
                await db.update_agent_task_status(task_id, "done")
            return text_out, truncated, approval_requests, task_id

        model_content = response.candidates[0].content
        contents.append(model_content)
        task_id, tool_response_parts = await _execute_function_calls(
            f_calls=f_calls,
            task_id=task_id,
            platform=platform,
            external_id=external_id,
            user_prompt=user_prompt,
            approval_requests=approval_requests,
            ctx=ctx,
        )

        contents.append(types.Content(role="user", parts=tool_response_parts))
        if approval_requests:
            gemini_tools = None

    return "Langkah agen selesai.", False, approval_requests, task_id


async def _iter_gemini_stream(
    contents: List[types.Content],
    config: types.GenerateContentConfig
) -> AsyncIterator[Any]:
    """Bridges synchronous google-genai generate_content_stream into an async generator."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    stop_flag = threading.Event()

    def _worker():
        candidates = llm_provider.get_candidate_models()
        last_exc = None
        for idx, model_id in enumerate(candidates):
            emitted_any = False
            try:
                stream = llm_provider.client.models.generate_content_stream(
                    model=model_id,
                    contents=contents,
                    config=config,
                )
                for chunk in stream:
                    if stop_flag.is_set():
                        break
                    if not emitted_any:
                        emitted_any = True
                        llm_provider.last_used_model = model_id
                        llm_provider.last_error = ""
                        if idx > 0:
                            llm_provider.last_fallback_note = f"Fallback aktif: {candidates[0]} -> {model_id}"
                            print(f"[LLM STREAM FALLBACK] Beralih otomatis ke {model_id}")
                        else:
                            llm_provider.last_fallback_note = ""
                    loop.call_soon_threadsafe(queue.put_nowait, ("chunk", chunk))
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                has_next = idx < len(candidates) - 1
                if not emitted_any and has_next and llm_provider.is_fallback_retryable(exc):
                    print(f"[LLM STREAM WARN] Model '{model_id}' gagal ({type(exc).__name__}): {str(exc)[:180]}")
                    continue
                llm_provider.last_error = str(exc)[:300]
                loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))
                break
        if last_exc is not None and stop_flag.is_set():
            pass
        loop.call_soon_threadsafe(queue.put_nowait, ("end", None))

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    try:
        while True:
            kind, payload = await queue.get()
            if kind == "chunk":
                yield payload
            elif kind == "error":
                raise payload
            else:
                break
    finally:
        stop_flag.set()


async def stream_owner_agent_turn(
    system_instruction: str,
    history: List[Tuple[str, str]],
    user_prompt: str,
    max_output_tokens: int,
    platform: str,
    external_id: str,
    image_attachments: Optional[List[Dict[str, Any]]] = None
) -> AsyncIterator[Dict[str, Any]]:
    """
    Streams owner agent tokens incrementally while preserving tool calling,
    policy checks, and R2/R3 approval gates.
    Yields {"type": "delta", "text": str} and final {"type": "done", ...}.
    """
    contents = _build_initial_contents(history, user_prompt, image_attachments)
    ks_active = await db.is_kill_switch_active(GLOBAL_OWNER_ID)
    gemini_tools = None if ks_active else [_build_gemini_tools()]
    full_sys_prompt = system_instruction + "\n" + TOOL_DIRECTIVE_PROMPT

    task_id: Optional[str] = None
    approval_requests: List[Dict[str, Any]] = []
    ctx = {"platform": platform, "external_id": external_id}

    for _step in range(AGENT_MAX_STEPS):
        config = types.GenerateContentConfig(
            system_instruction=full_sys_prompt,
            max_output_tokens=max_output_tokens,
            temperature=0.7,
            tools=gemini_tools,
        )

        collected_calls: List[Any] = []
        collected_parts: List[Any] = []
        raw_parts: List[str] = []
        prefix_buf = ""
        prefix_flushed = False
        truncated = False

        configs_to_try = [
            config,
            types.GenerateContentConfig(
                system_instruction=system_instruction,
                max_output_tokens=max_output_tokens,
                temperature=0.7,
            ),
        ]

        for attempt_idx, active_cfg in enumerate(configs_to_try):
            try:
                async for chunk in _iter_gemini_stream(contents, active_cfg):
                    cands = getattr(chunk, "candidates", None) or []
                    if cands:
                        cand0 = cands[0]
                        reason = str(getattr(cand0, "finish_reason", "") or "")
                        if "MAX_TOKENS" in reason:
                            truncated = True
                        cand_content = getattr(cand0, "content", None)
                        if cand_content and getattr(cand_content, "parts", None):
                            collected_parts.extend(cand_content.parts)

                    f_calls = getattr(chunk, "function_calls", None)
                    if f_calls:
                        collected_calls.extend(f_calls)

                    piece = ""
                    try:
                        if chunk.text:
                            piece = chunk.text
                    except Exception:
                        piece = ""

                    if piece and not collected_calls:
                        raw_parts.append(piece)
                        if not prefix_flushed:
                            prefix_buf += piece
                            if len(prefix_buf) < 24 and prefix_buf.lstrip().startswith("["):
                                continue
                            cleaned = re.sub(
                                r"^\s*\[MODE:\s*(?:SHORT|DETAILED)\]\s*\n?",
                                "",
                                prefix_buf,
                                flags=re.I,
                            )
                            prefix_flushed = True
                            prefix_buf = ""
                            if cleaned:
                                yield {"type": "delta", "text": cleaned}
                        else:
                            yield {"type": "delta", "text": piece}
                break
            except Exception as tool_err:
                if attempt_idx == 0 and not raw_parts and not collected_calls:
                    print(f"[AGENT STREAM WARN] Fallback to tool-less stream: {tool_err}")
                    traceback.print_exc()
                    continue
                raise

        if collected_calls:
            if collected_parts:
                contents.append(types.Content(role="model", parts=collected_parts))
            else:
                contents.append(
                    types.Content(
                        role="model",
                        parts=[types.Part(function_call=fc) for fc in collected_calls],
                    )
                )
            task_id, tool_response_parts = await _execute_function_calls(
                f_calls=collected_calls,
                task_id=task_id,
                platform=platform,
                external_id=external_id,
                user_prompt=user_prompt,
                approval_requests=approval_requests,
                ctx=ctx,
            )
            contents.append(types.Content(role="user", parts=tool_response_parts))
            if approval_requests:
                gemini_tools = None
            continue

        if not prefix_flushed and prefix_buf:
            cleaned = re.sub(
                r"^\s*\[MODE:\s*(?:SHORT|DETAILED)\]\s*\n?",
                "",
                prefix_buf,
                flags=re.I,
            )
            if cleaned:
                yield {"type": "delta", "text": cleaned}

        full_text = re.sub(
            r"^\s*\[MODE:\s*(?:SHORT|DETAILED)\]\s*\n?",
            "",
            "".join(raw_parts).strip(),
            flags=re.I,
        ).strip()
        if task_id and not approval_requests:
            await db.update_agent_task_status(task_id, "done")
        yield {
            "type": "done",
            "text": full_text,
            "truncated": truncated,
            "approval_requests": approval_requests,
            "task_id": task_id,
        }
        return

    fallback_msg = "Langkah agen selesai."
    yield {"type": "delta", "text": fallback_msg}
    yield {
        "type": "done",
        "text": fallback_msg,
        "truncated": False,
        "approval_requests": approval_requests,
        "task_id": task_id,
    }
