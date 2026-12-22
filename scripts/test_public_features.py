#!/usr/bin/env python3
"""
Isolated verification suite for Batches 1-3 public features:
- Feature settings (defaults, partial updates, clamping, validation)
- Chat history window pagination (before_id / has_older / clear watermark)
- Universal clipboard sync (guards, sensitive filter, limit, clear, SSE, tools)
- Automations engine (global disable guard, CRUD, phone_notif, desktop_battery, email)
- Interactive UI sandbox (<ui-widget> & <yuno-ui>, security checks, stripping, themes, allow_send)
"""

import asyncio
import base64
import hashlib
import hmac
import os
import secrets
import sys
import tempfile
import time

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

os.environ.setdefault("BOT_NAME", "MyPrivateBot")
os.environ.setdefault("OWNER_NAME", "TestOwner")
os.environ.setdefault("COMMAND_PREFIX", "!")
os.environ.setdefault("GLOBAL_OWNER_ID", "owner_test_pub")
os.environ.setdefault("GEMINI_API_KEY", "test_dummy_gemini_key")
os.environ.setdefault("ADAPTER_SERVICE_TOKEN", "test_adapter_token_" + secrets.token_hex(8))
os.environ.setdefault("ADAPTER_SHARED_SECRET", secrets.token_hex(32))
os.environ.setdefault("DASHBOARD_TOTP_SECRET", base64.b32encode(b"12345678901234567890").decode("ascii"))
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", secrets.token_hex(32))
os.environ.setdefault("DASHBOARD_USERNAME", "admin")
os.environ.setdefault("DASHBOARD_PASSWORD", "test_dash_pw_123")
os.environ.setdefault("DASHBOARD_NETWORK_POLICY", "lan")

import httpx

import core.automations as automations
import core.database as db
import core.mobile_push as mobile_push
import core.security as sec
import core.tools as core_tools
import core.ui_sandbox as ui_sandbox
from core.api import routes as core_routes
from core.config import GLOBAL_OWNER_ID
from core.main import app


def _assert(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


async def run_tests() -> None:
    old_db = db.DB_PATH
    with tempfile.TemporaryDirectory() as tmp_dir:
        db.DB_PATH = os.path.join(tmp_dir, "test_public_features.db")
        try:
            await db.init_db()

            # Register verified owner principal
            conn = await db.get_db()
            try:
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO principals (platform, external_id, global_owner_id, trust_level, verified_at)
                    VALUES ('web', 'owner_dashboard', ?, 'owner', datetime('now'))
                    """,
                    (GLOBAL_OWNER_ID,),
                )
                cur = await conn.execute(
                    "SELECT principal_id FROM principals WHERE platform='web' AND external_id='owner_dashboard'"
                )
                principal_id = int((await cur.fetchone())["principal_id"])
                await conn.commit()
            finally:
                await conn.close()

            # Create dashboard session cookie + CSRF header & mobile device token
            dash_sess = sec.create_dashboard_session("127.0.0.1")
            dash_cookies = {"mpb_session": dash_sess["session_id"]}
            dash_headers = {"X-CSRF-Token": dash_sess["csrf_token"]}
            mob_token = await db.issue_mobile_device_token("dev_test_1", "Test Phone", GLOBAL_OWNER_ID)
            mob_headers = {"Authorization": f"Bearer {mob_token}"}

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://127.0.0.1:8000",
            ) as client:
                # =========================================================
                # 1. FEATURE SETTINGS (GET/POST partial updates & clamping)
                # =========================================================
                r = await client.get("/v1/dashboard/features", cookies=dash_cookies)
                _assert(r.status_code == 200, f"GET dashboard features failed: {r.status_code} {r.text}")
                d = r.json()
                _assert(d["status"] == "ok", "dashboard features status != ok")
                _assert(d["clipboard_sync_enabled"] is True, "default clipboard_sync_enabled != True")
                _assert(d["clipboard_history_limit"] == 50, "default clipboard_history_limit != 50")
                _assert(d["automations_enabled"] is True, "default automations_enabled != True")
                _assert(d["ui_sandbox_enabled"] is True, "default ui_sandbox_enabled != True")
                _assert(d["ui_sandbox_default_theme"] == "auto", "default ui_sandbox_default_theme != auto")
                _assert(d["ui_sandbox_allow_send"] is True, "default ui_sandbox_allow_send != True")

                # Partial update + clamping high
                r = await client.post(
                    "/v1/dashboard/features",
                    cookies=dash_cookies,
                    headers=dash_headers,
                    json={"clipboard_history_limit": 250, "ui_sandbox_default_theme": "light"},
                )
                _assert(r.status_code == 200, f"POST dashboard features failed: {r.text}")
                d = r.json()
                _assert(d["clipboard_history_limit"] == 100, f"expected clamp 100, got {d['clipboard_history_limit']}")
                _assert(d["ui_sandbox_default_theme"] == "light", "theme not updated to light")
                _assert(d["clipboard_sync_enabled"] is True, "partial update mutated unrelated key")

                # Partial update on mobile + clamping low
                r = await client.post(
                    "/v1/mobile/features",
                    headers=mob_headers,
                    json={"clipboard_history_limit": 3, "ui_sandbox_allow_send": False},
                )
                _assert(r.status_code == 200, f"POST mobile features failed: {r.text}")
                d = r.json()
                _assert(d["clipboard_history_limit"] == 10, f"expected clamp 10, got {d['clipboard_history_limit']}")
                _assert(d["ui_sandbox_allow_send"] is False, "allow_send not updated")
                _assert(d["ui_sandbox_default_theme"] == "light", "mobile partial update lost light theme")

                # Invalid theme rejected
                r = await client.post(
                    "/v1/mobile/features",
                    headers=mob_headers,
                    json={"ui_sandbox_default_theme": "neon"},
                )
                _assert(r.status_code == 400, f"expected 400 for invalid theme, got {r.status_code}")

                # Reset defaults for later tests
                await db.update_feature_settings({
                    "clipboard_sync_enabled": True,
                    "clipboard_history_limit": 12,
                    "automations_enabled": True,
                    "ui_sandbox_enabled": True,
                    "ui_sandbox_default_theme": "auto",
                    "ui_sandbox_allow_send": True,
                })
                print("[PASS] 1. Feature settings GET/POST partial updates & clamping")

                # =========================================================
                # 2. CHAT HISTORY PAGINATION (before_id / has_older)
                # =========================================================
                msg_ids = []
                for i in range(1, 10):
                    mid = await db.save_message(
                        principal_id=principal_id,
                        role="user" if i % 2 == 1 else "model",
                        content=f"msg #{i}",
                        platform="web",
                        channel_id="web_console",
                        global_owner_id=GLOBAL_OWNER_ID,
                        source_trust="owner",
                        persona_slug="assistant",
                    )
                    msg_ids.append(mid)

                w1 = await db.load_owner_history_window(GLOBAL_OWNER_ID, limit=4, persona_slug="assistant")
                _assert(w1["has_older"] is True, "expected has_older=True on page 1")
                _assert([m["content"] for m in w1["messages"]] == ["msg #6", "msg #7", "msg #8", "msg #9"], f"bad page 1: {w1['messages']}")
                _assert(w1["oldest_msg_id"] == msg_ids[5] and w1["latest_msg_id"] == msg_ids[8], "bad page 1 ids")
                sample = w1["messages"][0]
                for key in ("id", "role", "content", "source_trust", "created_at", "has_full_payload", "full_chars"):
                    _assert(key in sample, f"missing key {key} in window message")
                _assert(sample["has_full_payload"] is False and sample["full_chars"] == 0, "unexpected payload flags")

                w2 = await db.load_owner_history_window(
                    GLOBAL_OWNER_ID, limit=4, persona_slug="assistant", before_id=w1["oldest_msg_id"]
                )
                _assert(w2["has_older"] is True, "expected has_older=True on page 2")
                _assert([m["content"] for m in w2["messages"]] == ["msg #2", "msg #3", "msg #4", "msg #5"], f"bad page 2: {w2['messages']}")

                w3 = await db.load_owner_history_window(
                    GLOBAL_OWNER_ID, limit=4, persona_slug="assistant", before_id=w2["oldest_msg_id"]
                )
                _assert(w3["has_older"] is False, "expected has_older=False on page 3")
                _assert([m["content"] for m in w3["messages"]] == ["msg #1"], f"bad page 3: {w3['messages']}")

                # Dashboard & mobile endpoints
                r_dh = await client.get("/v1/dashboard/chat/history?limit=3", cookies=dash_cookies)
                _assert(r_dh.status_code == 200, f"dashboard history failed: {r_dh.text}")
                dh = r_dh.json()
                _assert(dh["has_older"] is True and len(dh["messages"]) == 3 and dh["persona_slug"] == "assistant", f"bad dh: {dh}")

                r_mh = await client.get(f"/v1/mobile/history?limit=3&before_id={dh['oldest_msg_id']}", headers=mob_headers)
                _assert(r_mh.status_code == 200, f"mobile history failed: {r_mh.text}")
                mh = r_mh.json()
                _assert(mh["has_older"] is True and [m["content"] for m in mh["messages"]] == ["msg #4", "msg #5", "msg #6"], f"bad mh: {mh}")

                # Clear watermark filtering
                await db.set_chat_clear_watermark("assistant", msg_ids[4])
                wm_win = await db.load_owner_history_window(GLOBAL_OWNER_ID, limit=10, persona_slug="assistant")
                _assert(wm_win["has_older"] is False and len(wm_win["messages"]) == 4, f"watermark failed: {wm_win}")
                await db.set_chat_clear_watermark("assistant", 0)
                print("[PASS] 2. Chat history window pagination & clear watermark")

                # =========================================================
                # 3. CLIPBOARD SYNC
                # =========================================================
                sse_q = mobile_push.subscribe_mobile_events()
                try:
                    # Save + SSE event
                    r_c = await client.post(
                        "/v1/dashboard/clipboard",
                        cookies=dash_cookies,
                        headers=dash_headers,
                        json={"content": "hello world clipboard", "source_device": "laptop"},
                    )
                    _assert(r_c.status_code == 200 and r_c.json()["status"] == "ok", f"clipboard post failed: {r_c.text}")
                    ev = sse_q.get_nowait()
                    _assert(ev["type"] == "clipboard_updated", f"expected clipboard_updated event, got {ev}")

                    # Empty & sensitive rejected with 400 on both surfaces
                    for url, kwargs in (
                        ("/v1/dashboard/clipboard", {"cookies": dash_cookies, "headers": dash_headers}),
                        ("/v1/mobile/clipboard", {"headers": mob_headers}),
                    ):
                        r_emp = await client.post(url, json={"content": "   "}, **kwargs)
                        _assert(r_emp.status_code == 400, f"expected 400 empty on {url}, got {r_emp.status_code}")
                        r_otp = await client.post(url, json={"content": "123456"}, **kwargs)
                        _assert(r_otp.status_code == 400, f"expected 400 OTP on {url}, got {r_otp.status_code}")
                        r_pw = await client.post(url, json={"content": "password: supersecretvalue"}, **kwargs)
                        _assert(r_pw.status_code == 400, f"expected 400 password on {url}, got {r_pw.status_code}")

                    # Limit enforcement (limit is 12)
                    for i in range(15):
                        await db.save_clipboard_item(f"clip item number {i} safe", source_device="web")
                    r_cl = await client.get("/v1/mobile/clipboard?limit=50", headers=mob_headers)
                    _assert(r_cl.status_code == 200, f"GET mobile clipboard failed: {r_cl.text}")
                    cl_body = r_cl.json()
                    _assert(cl_body["status"] == "ok" and cl_body["enabled"] is True and cl_body["limit"] == 12, f"bad cl_body: {cl_body}")
                    _assert(len(cl_body["items"]) == 12, f"expected 12 capped items, got {len(cl_body['items'])}")

                    # Tools read/send when enabled
                    t_read = await core_tools._handle_clipboard_read(core_tools.EmptyArgs(), {"platform": "web"})
                    _assert("clip item number 14" in t_read, f"tool read missing latest: {t_read}")
                    t_send = await core_tools._handle_clipboard_send(
                        core_tools.ClipboardSendArgs(content="from tool call"), {"platform": "mobile"}
                    )
                    _assert("berhasil dikirim" in t_send, f"tool send unexpected: {t_send}")

                    # Disabled guard (HTTP 403 + tool disabled msg)
                    await db.update_feature_settings({"clipboard_sync_enabled": False})
                    r_dis_d = await client.post("/v1/dashboard/clipboard", cookies=dash_cookies, headers=dash_headers, json={"content": "should fail"})
                    r_dis_m = await client.post("/v1/mobile/clipboard", headers=mob_headers, json={"content": "should fail"})
                    _assert(r_dis_d.status_code == 403 and r_dis_m.status_code == 403, "expected 403 when clipboard disabled")
                    r_dis_get = await client.get("/v1/dashboard/clipboard", cookies=dash_cookies)
                    _assert(r_dis_get.json()["enabled"] is False and r_dis_get.json()["items"] == [], "GET clipboard when disabled wrong")
                    t_dis_r = await core_tools._handle_clipboard_read(core_tools.EmptyArgs(), {"platform": "web"})
                    t_dis_s = await core_tools._handle_clipboard_send(
                        core_tools.ClipboardSendArgs(content="nope"), {"platform": "web"}
                    )
                    _assert("dinonaktifkan" in t_dis_r and "dinonaktifkan" in t_dis_s, "tools did not respect disabled clipboard")

                    # Clear clipboard
                    await db.update_feature_settings({"clipboard_sync_enabled": True})
                    r_del = await client.delete("/v1/dashboard/clipboard", cookies=dash_cookies, headers=dash_headers)
                    _assert(r_del.status_code == 200 and r_del.json()["deleted"] == 12, f"unexpected clear result: {r_del.text}")
                    r_after = await client.get("/v1/dashboard/clipboard", cookies=dash_cookies)
                    _assert(r_after.json()["items"] == [], "clipboard not empty after clear")
                finally:
                    mobile_push.unsubscribe_mobile_events(sse_q)
                print("[PASS] 3. Clipboard sync guards, sensitive filter, limit, clear, SSE & tools")

                # =========================================================
                # 4. AUTOMATIONS ENGINE
                # =========================================================
                r_au = await client.get("/v1/dashboard/automations", cookies=dash_cookies)
                _assert(r_au.status_code == 200, f"GET automations failed: {r_au.text}")
                au = r_au.json()
                _assert(au["status"] == "ok" and au["enabled"] is True and len(au["rules"]) == 3, f"expected 3 seeded rules: {au}")
                for rule in au["rules"]:
                    _assert("yuno" not in rule["name"].lower() and "arle" not in rule["name"].lower(), f"non-neutral rule: {rule}")

                # CRUD via API
                r_cr = await client.post(
                    "/v1/mobile/automations",
                    headers=mob_headers,
                    json={
                        "name": "Deploy Alert Rule",
                        "event_type": "phone_notif",
                        "condition": {"keywords": "deploy_fail", "apps": ""},
                        "action_mode": "notify",
                        "delivery_targets": ["desktop"],
                        "cooldown_min": 5,
                    },
                )
                _assert(r_cr.status_code == 200, f"POST automation failed: {r_cr.text}")
                new_rid = r_cr.json()["rule"]["rule_id"]

                r_tg = await client.post(f"/v1/dashboard/automations/{new_rid}/toggle", cookies=dash_cookies, headers=dash_headers)
                _assert(r_tg.status_code == 200 and r_tg.json()["rule"]["enabled"] is False, "toggle off failed")
                r_tg2 = await client.post(f"/v1/mobile/automations/{new_rid}/toggle", headers=mob_headers)
                _assert(r_tg2.status_code == 200 and r_tg2.json()["rule"]["enabled"] is True, "toggle on failed")

                # Global disabled guard
                await db.update_feature_settings({"automations_enabled": False})
                _assert(await automations.evaluate_phone_notif_triggers([{"title": "deploy_fail", "body": "boom", "is_important": True}]) == [], "phone_notif fired while disabled")
                _assert(await automations.evaluate_desktop_battery_triggers(10, True) == [], "battery fired while disabled")
                _assert(await automations.evaluate_email_triggers([{"subject": "urgent invoice", "from": "hr@x.com", "ada_permintaan_aksi": True}]) == [], "email fired while disabled")

                # Enable and evaluate phone_notif + desktop_battery (via endpoint) + email
                await db.update_feature_settings({"automations_enabled": True})
                fired_n = await automations.evaluate_phone_notif_triggers([
                    {"app_label": "Chat", "package_name": "com.chat", "title": "CI", "body": "deploy_fail on prod", "is_important": True}
                ])
                _assert(any(f["rule_id"] == new_rid for f in fired_n), f"expected custom phone_notif rule to fire: {fired_n}")

                r_bat = await client.post(
                    "/v1/dashboard/automations/battery",
                    cookies=dash_cookies,
                    headers=dash_headers,
                    json={"battery_pct": 12, "on_battery": True},
                )
                _assert(r_bat.status_code == 200 and len(r_bat.json()["fired"]) >= 1, f"expected battery alert: {r_bat.text}")

                fired_e = await automations.evaluate_email_triggers([
                    {"subject": "Urgent invoice #42", "from": "billing@example.com", "summary": "Pay soon", "ada_permintaan_aksi": True}
                ])
                _assert(len(fired_e) >= 1, f"expected email alert: {fired_e}")

                r_dl = await client.delete(f"/v1/dashboard/automations/{new_rid}", cookies=dash_cookies, headers=dash_headers)
                _assert(r_dl.status_code == 200 and r_dl.json()["status"] == "deleted", "delete automation failed")
                print("[PASS] 4. Automations global disable guard, CRUD, phone_notif, desktop_battery & email")

                # =========================================================
                # 5. INTERACTIVE UI SANDBOX (<ui-widget> & <yuno-ui>)
                # =========================================================
                raw_both = (
                    'Intro text\n'
                    '<ui-widget title="Calc" height="300"><div><b>Hi</b><script>1+1</script></div></ui-widget>\n'
                    '<yuno-ui title="Legacy" height="240"><div>Old</div></yuno-ui>\n'
                    '<ui-widget title="Evil" height="200"><script src="https://evil.test/x.js"></script></ui-widget>\n'
                    '<ui-widget title="Frame" height="200"><iframe src="about:blank"></iframe></ui-widget>'
                )
                cleaned, widgets = ui_sandbox.extract_ui_widgets(raw_both)
                _assert(len(widgets) == 2, f"expected 2 valid widgets, got {len(widgets)}: {cleaned}")
                _assert("[[UI_WIDGET:" in cleaned, "missing UI_WIDGET marker")
                _assert("diblokir" in cleaned, "external resource / iframe not blocked")
                _assert(widgets[0]["title"] == "Calc" and widgets[1]["title"] == "Legacy", "titles mismatch")

                # Oversized rejection
                huge = '<ui-widget title="Huge"><div>' + ("A" * (ui_sandbox.UI_MAX_BYTES + 100)) + "</div></ui-widget>"
                huge_out, huge_w = ui_sandbox.extract_ui_widgets(huge)
                _assert(huge_w == [] and "ditolak" in huge_out, "oversized widget not rejected")

                # LLM history & speech & non-supporting strip for BOTH formats
                mixed = (
                    "Hello [[UI_WIDGET:ui_abc123|Chart|300]] and [[YUNO_UI:ui_def456|Old|220]] "
                    "<ui-widget title=\"T1\"><div>x</div></ui-widget> "
                    "<yuno-ui title=\"T2\"><div>y</div></yuno-ui> end"
                )
                llm_txt = ui_sandbox.replace_ui_markers_for_llm_history(mixed)
                _assert("UI_WIDGET" not in llm_txt and "YUNO_UI" not in llm_txt and "<ui-widget" not in llm_txt and "<yuno-ui" not in llm_txt, f"llm strip leak: {llm_txt}")
                nonsup = ui_sandbox.strip_ui_for_non_supporting_platform(mixed)
                _assert("[[UI_WIDGET" not in nonsup and "[[YUNO_UI" not in nonsup and "<ui-widget" not in nonsup and "<yuno-ui" not in nonsup, f"nonsup strip leak: {nonsup}")

                from core.api.mobile_routes import _clean_text_for_speech
                speech, _ = _clean_text_for_speech(mixed)
                _assert("[[UI_WIDGET" not in speech and "[[YUNO_UI" not in speech and "<ui-widget" not in speech and "<yuno-ui" not in speech, f"speech strip leak: {speech}")

                # Save widget & check document endpoints (theme override, allow_send, cyan theme, no rose hexes)
                await db.save_ui_widgets_for_message(msg_ids[-1], [widgets[0]], persona_slug="assistant", global_owner_id=GLOBAL_OWNER_ID)
                wid = widgets[0]["widget_id"]

                await db.update_feature_settings({"ui_sandbox_default_theme": "auto", "ui_sandbox_allow_send": True})
                r_doc_d = await client.get(f"/v1/dashboard/ui/{wid}/document?theme=light", cookies=dash_cookies)
                _assert(r_doc_d.status_code == 200, f"dashboard ui doc failed: {r_doc_d.text}")
                dd = r_doc_d.json()
                _assert(set(dd.keys()) == {"widget_id", "title", "height", "allow_send", "srcdoc"}, f"bad dash doc keys: {dd.keys()}")
                _assert(dd["allow_send"] is True and "#06b6d4" in dd["srcdoc"], "expected cyan light theme & allow_send=True")
                _assert("#b91c3b" not in dd["srcdoc"] and "#e5989b" not in dd["srcdoc"], "rose hex leaked")
                _assert("window" in dd["srcdoc"] and "assistant" in dd["srcdoc"] and "yuno" in dd["srcdoc"], "missing bridge aliases")

                # Override theme to dark and disable allow_send
                await db.update_feature_settings({"ui_sandbox_default_theme": "dark", "ui_sandbox_allow_send": False})
                r_doc_m = await client.get(f"/v1/mobile/ui/{wid}/document?theme=light", headers=mob_headers)
                _assert(r_doc_m.status_code == 200, f"mobile ui doc failed: {r_doc_m.text}")
                dm = r_doc_m.json()
                _assert(set(dm.keys()) == {"widget_id", "title", "height", "allow_send", "srcdoc", "bridge_token"}, f"bad mob doc keys: {dm.keys()}")
                _assert(dm["allow_send"] is False and len(dm["bridge_token"]) == 32, "bad allow_send or bridge_token")
                _assert("#22d3ee" in dm["srcdoc"] and "ALLOW_SEND = false" in dm["srcdoc"], "dark override or ALLOW_SEND=false missing")
                _assert('sandbox="allow-scripts"' in dm["srcdoc"] and "allow-same-origin" not in dm["srcdoc"], "double iframe sandbox broken")

                # Prompt instruction gating
                await db.update_feature_settings({"ui_sandbox_enabled": True})
                sys_web_on = await core_routes._build_owner_system_instruction("hi", platform="web")
                sys_tg_on = await core_routes._build_owner_system_instruction("hi", platform="telegram")
                _assert("<ui-widget" in sys_web_on and "<ui-widget" not in sys_tg_on, "prompt gating by platform broken")
                await db.update_feature_settings({"ui_sandbox_enabled": False})
                sys_web_off = await core_routes._build_owner_system_instruction("hi", platform="web")
                _assert("<ui-widget" not in sys_web_off, "prompt gating when disabled broken")

                # load_owner_history strips UI markers
                await db.save_message(
                    principal_id=principal_id,
                    role="model",
                    content=cleaned,
                    platform="web",
                    channel_id="web_console",
                    global_owner_id=GLOBAL_OWNER_ID,
                    source_trust="owner",
                    persona_slug="assistant",
                )
                hist = await db.load_owner_history(GLOBAL_OWNER_ID, limit=5, persona_slug="assistant")
                _assert("[[UI_WIDGET:" not in hist[-1][1] and "telah ditampilkan ke pengguna" in hist[-1][1], f"load_owner_history did not strip marker: {hist[-1][1]}")

                # Verify mobile chat endpoint returns ui_widgets (mock agent turn)
                await db.update_feature_settings({"ui_sandbox_enabled": True})
                orig_turn = core_routes.run_owner_agent_turn
                async def _fake_turn(**kwargs):
                    return (
                        'Here is a widget:\n<ui-widget title="Demo" height="220"><div>OK</div></ui-widget>',
                        False,
                        [],
                        "task_test_1",
                    )
                core_routes.run_owner_agent_turn = _fake_turn
                try:
                    r_mchat = await client.post("/v1/mobile/chat", headers=mob_headers, json={"text": "show widget"})
                    _assert(r_mchat.status_code == 200, f"mobile chat failed: {r_mchat.text}")
                    mc = r_mchat.json()
                    _assert(len(mc.get("ui_widgets", [])) == 1 and mc["ui_widgets"][0]["title"] == "Demo", f"mobile chat missing ui_widgets: {mc}")
                    _assert("[[UI_WIDGET:" not in mc["tts_text"] and "<ui-widget" not in mc["tts_text"], f"mobile chat tts leaked marker: {mc['tts_text']}")

                    # When disabled, stripping occurs and ui_widgets is empty
                    await db.update_feature_settings({"ui_sandbox_enabled": False})
                    r_mchat_off = await client.post("/v1/mobile/chat", headers=mob_headers, json={"text": "show widget"})
                    _assert(r_mchat_off.status_code == 200, f"mobile chat off failed: {r_mchat_off.text}")
                    mco = r_mchat_off.json()
                    _assert(mco.get("ui_widgets") == [] and "<ui-widget" not in mco["reply"], f"disabled sandbox did not strip: {mco}")
                finally:
                    core_routes.run_owner_agent_turn = orig_turn

                print("[PASS] 5. UI sandbox extraction, security, stripping, themes, allow_send & chat integration")

            print("ALL PUBLIC FEATURES TESTS PASSED!")
        finally:
            db.DB_PATH = old_db


if __name__ == "__main__":
    asyncio.run(run_tests())
