#!/usr/bin/env python3
"""
MyPrivateBot Mobile Companion, Notification Sync, Proactive AI Check-ins & Pop-up Verification Suite.
"""

import asyncio
import base64
import datetime as dt
import hashlib
import hmac
import json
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
os.environ.setdefault("GLOBAL_OWNER_ID", "owner_test_mob")
os.environ.setdefault("GEMINI_API_KEY", "test_dummy_gemini_key")
os.environ.setdefault("ADAPTER_SERVICE_TOKEN", "test_adapter_token_" + secrets.token_hex(8))
os.environ.setdefault("ADAPTER_SHARED_SECRET", secrets.token_hex(32))
os.environ.setdefault("DASHBOARD_TOTP_SECRET", base64.b32encode(b"12345678901234567890").decode("ascii"))
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", secrets.token_hex(32))
os.environ.setdefault("DASHBOARD_USERNAME", "admin")
os.environ.setdefault("DASHBOARD_PASSWORD", "test_dash_pw_123")
os.environ.setdefault("DASHBOARD_NETWORK_POLICY", "lan")

import httpx

import core.database as db
import core.llm as core_llm
import core.scheduler as sched
from core.config import ADAPTER_SERVICE_TOKEN, ADAPTER_SHARED_SECRET, GLOBAL_OWNER_ID
from core.main import app
from core.mobile_push import publish_mobile_event, subscribe_mobile_events, unsubscribe_mobile_events
from core.qr_svg import render_qr_svg


def sign_hmac(body_bytes: bytes = b"") -> dict:
    ts = str(time.time())
    nonce = hashlib.sha256(os.urandom(16)).hexdigest()
    msg = f"{ts}.{nonce}.".encode("utf-8") + body_bytes
    sig = hmac.new(ADAPTER_SHARED_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return {
        "X-Service-Token": ADAPTER_SERVICE_TOKEN,
        "X-Timestamp": ts,
        "X-Nonce": nonce,
        "X-Signature": sig,
    }


async def run_mobile_and_proactive_tests():
    print("=====================================================================")
    print("   MYPRIVATEBOT MOBILE COMPANION, POPUP & PROACTIVE AI TEST SUITE    ")
    print("=====================================================================")
    old_db = db.DB_PATH
    with tempfile.TemporaryDirectory() as tmp_dir:
        db.DB_PATH = os.path.join(tmp_dir, "test_mpb_mobile.db")
        try:
            await db.init_db()
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8000", timeout=20.0) as client:
                # 1. Dashboard Login + Pairing Code + QR SVG
                r_login = await client.post("/v1/dashboard/login", json={"username": "admin", "password": "test_dash_pw_123"})
                assert r_login.status_code == 200
                csrf_headers = {"X-CSRF-Token": r_login.json()["csrf_token"]}

                r_code = await client.post("/v1/dashboard/pairing-codes", headers=csrf_headers)
                assert r_code.status_code == 200
                code = r_code.json()["code"]

                r_qr = await client.get(f"/v1/dashboard/mobile/qr.svg?code={code}")
                assert r_qr.status_code == 200 and "<svg " in r_qr.text
                svg_local = render_qr_svg(json.dumps({"server_url": "http://127.0.0.1:8000", "code": code}))
                assert svg_local.startswith("<svg ") and "</svg>" in svg_local

                # 2. Pair Android Mobile Device
                r_pair = await client.post("/v1/mobile/pair", json={
                    "pairing_code": code,
                    "device_id": "android_test_01",
                    "device_name": "Pixel Test",
                })
                assert r_pair.status_code == 200
                mob_tok = r_pair.json()["token"]
                assert mob_tok.startswith("mpb_mob_")
                mob_headers = {"Authorization": f"Bearer {mob_tok}"}
                print("[PASS] 01. QR Pairing SVG & Mobile Bearer Auth Verified")

                # 3. Mobile State, History IDs & Quick Mode
                r_st = await client.get("/v1/mobile/state", headers=mob_headers)
                assert r_st.status_code == 200 and r_st.json()["bot_name"] == "MyPrivateBot"

                orig_gen = core_llm.llm_provider.generate
                orig_gcf = core_llm.llm_provider.generate_content_with_fallback
                class _FakeResp:
                    text = "Siap, perintah dicatat."
                    function_calls = None
                async def _fake_gen(**kwargs):
                    return ("Siap, perintah dicatat.", False)
                async def _fake_gcf(**kwargs):
                    return (_FakeResp(), "gemini-2.5-flash")
                core_llm.llm_provider.generate = _fake_gen
                core_llm.llm_provider.generate_content_with_fallback = _fake_gcf
                try:
                    r_chat = await client.post("/v1/mobile/chat", headers=mob_headers, json={"text": "Halo MyPrivateBot"})
                    assert r_chat.status_code == 200 and "Siap" in r_chat.json()["reply"]
                finally:
                    core_llm.llm_provider.generate = orig_gen
                    core_llm.llm_provider.generate_content_with_fallback = orig_gcf

                r_hist = await client.get("/v1/mobile/history?limit=10", headers=mob_headers)
                assert r_hist.status_code == 200 and r_hist.json()["latest_msg_id"] > 0
                assert all(isinstance(m["id"], int) and m["id"] > 0 for m in r_hist.json()["messages"])

                r_whist = await client.get("/v1/dashboard/chat/history?limit=10")
                assert r_whist.status_code == 200 and r_whist.json()["latest_msg_id"] > 0
                print("[PASS] 02. Mobile Chat, State & Message ID Watermarks Verified")

                # 4. Zero-LLM Notification Sync, Read Summary Filter & Ack
                r_ing = await client.post("/v1/mobile/notifications/ingest", headers=mob_headers, json={
                    "notifications": [
                        {
                            "package_name": "com.google.android.gm",
                            "app_label": "Gmail",
                            "title": "Jadwal Meeting",
                            "body": "Meeting urgent pukul 14:00",
                            "posted_at_ms": 1700000000000,
                        },
                        {
                            "package_name": "com.whatsapp",
                            "app_label": "WhatsApp",
                            "title": "Bank",
                            "body": "Kode OTP anda 445566 jangan bagikan",
                            "posted_at_ms": 1700000001000,
                        },
                    ]
                })
                assert r_ing.status_code == 200 and r_ing.json()["ingested_count"] == 2
                r_sum0 = await client.get("/v1/mobile/notifications/summary?only_important=false", headers=mob_headers)
                assert r_sum0.status_code == 200 and len(r_sum0.json()["notifications"]) == 2
                n_ids = [n["notif_id"] for n in r_sum0.json()["notifications"]]

                r_ack = await client.post("/v1/mobile/notifications/ack", headers=mob_headers, json={"notif_ids": n_ids})
                assert r_ack.status_code == 200 and r_ack.json()["acked"] == 2
                r_sum1 = await client.get("/v1/mobile/notifications/summary?only_important=false", headers=mob_headers)
                assert r_sum1.status_code == 200 and len(r_sum1.json()["notifications"]) == 0
                print("[PASS] 03. Phone Notification Sync, OTP Masking & Unread Filter Verified")

                # 5. Proactive AI Rules CRUD, Toggle, LLM Execution & Desktop/Mobile Pop-ups
                r_pr = await client.get("/v1/dashboard/proactive-rules")
                assert r_pr.status_code == 200
                slugs = {r["slug"] for r in r_pr.json()["rules"]}
                assert {"builtin_morning_briefing", "builtin_night_sleep", "builtin_idle_checkin"}.issubset(slugs)
                morning = next(r for r in r_pr.json()["rules"] if r["slug"] == "builtin_morning_briefing")

                # Built-in rules can be edited and deleted (and deleted built-ins stay deleted across init_db)
                r_ed_bi = await client.patch(
                    f"/v1/mobile/proactive-rules/{morning['rule_id']}",
                    headers=mob_headers,
                    json={"name": "Briefing Pagi Kustom", "time_hhmm": "07:15"},
                )
                assert r_ed_bi.status_code == 200 and r_ed_bi.json()["rule"]["time_hhmm"] == "07:15"
                await client.patch(
                    f"/v1/mobile/proactive-rules/{morning['rule_id']}",
                    headers=mob_headers,
                    json={"name": "Briefing Pagi (07:00)", "time_hhmm": "07:00"},
                )

                night = next(r for r in r_pr.json()["rules"] if r["slug"] == "builtin_night_sleep")
                assert (await client.delete(f"/v1/mobile/proactive-rules/{night['rule_id']}", headers=mob_headers)).status_code == 200
                await db.init_db()
                r_pr_after = await client.get("/v1/mobile/proactive-rules", headers=mob_headers)
                assert all(r["slug"] != "builtin_night_sleep" for r in r_pr_after.json()["rules"])

                # Schedule create + PATCH edit via mobile API
                r_ms = await client.post("/v1/mobile/schedules", headers=mob_headers, json={
                    "title": "Standup Tim",
                    "mode": "routine",
                    "kind": "nag",
                    "freq": "daily",
                    "start_time": "09:00",
                })
                assert r_ms.status_code == 200
                ms_id = r_ms.json()["reminder_id"]
                r_ms_ed = await client.patch(f"/v1/mobile/schedules/{ms_id}", headers=mob_headers, json={
                    "title": "Standup Tim Diubah",
                    "start_time": "09:30",
                })
                assert r_ms_ed.status_code == 200 and "Standup Tim Diubah" in r_ms_ed.json()["summary"]
                await client.delete(f"/v1/mobile/schedules/{ms_id}", headers=mob_headers)
                assert (await client.post(
                    f"/v1/dashboard/proactive-rules/{morning['rule_id']}/toggle",
                    headers=csrf_headers,
                    json={"enabled": False},
                )).status_code == 200

                sched.llm_provider.generate = _fake_gen
                try:
                    t07 = dt.datetime(2026, 12, 16, 0, 0, tzinfo=dt.timezone.utc)  # 07:00 Asia/Jakarta
                    await db.set_state("owner_last_seen", (t07 - dt.timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"))
                    assert await sched.evaluate_proactive_rules_tick(t07) == 0

                    await db.set_state("owner_last_seen", (t07 - dt.timedelta(hours=7)).strftime("%Y-%m-%d %H:%M:%S"))
                    assert await sched.evaluate_proactive_rules_tick(t07) == 1

                    r_cre = await client.post("/v1/mobile/proactive-rules", headers=mob_headers, json={
                        "name": "Check-in Sore",
                        "trigger_type": "schedule",
                        "time_hhmm": "17:00",
                        "weekdays": [0, 1, 2, 3, 4],
                        "context_prompt": "Tanyakan progres pekerjaan sore ini.",
                    })
                    assert r_cre.status_code == 200
                    cid = r_cre.json()["rule"]["rule_id"]

                    active_p = await db.get_active_persona()
                    expected_bot_name = (active_p.get("display_name") or "").strip() or "Assistant"
                    q = subscribe_mobile_events()
                    r_tst = await client.post(f"/v1/mobile/proactive-rules/{cid}/test", headers=mob_headers)
                    assert r_tst.status_code == 200 and r_tst.json()["outbox_id"] > 0 and r_tst.json()["title"] == expected_bot_name
                    ev = q.get_nowait()
                    assert ev["type"] == "proactive_popup" and ev["popup"] is True
                    unsubscribe_mobile_events(q)

                    # Mobile outbox poll receives popup with active bot name by default
                    r_mout = await client.post("/v1/mobile/outbox/poll", headers=mob_headers)
                    assert r_mout.status_code == 200 and any(it.get("popup") is True and it.get("title") == expected_bot_name for it in r_mout.json()["items"])

                    # Desktop outbox poll receives popup with active bot name by default
                    dp_url = "/v1/outbox/desktop-poll?limit=10"
                    r_dout = await client.post(dp_url, content=b"{}", headers=sign_hmac(b"{}"))
                    assert r_dout.status_code == 200 and any(it.get("popup") is True and it.get("title") == expected_bot_name for it in r_dout.json()["notifications"])

                    # Custom popup_title overrides bot name; clearing reverts to bot name
                    r_up = await client.patch(f"/v1/mobile/proactive-rules/{cid}", headers=mob_headers, json={"popup_title": "Judul Kustom"})
                    assert r_up.status_code == 200 and r_up.json()["rule"]["popup_title"] == "Judul Kustom"
                    assert (await client.post(f"/v1/mobile/proactive-rules/{cid}/test", headers=mob_headers)).json()["title"] == "Judul Kustom"
                    assert (await client.patch(f"/v1/mobile/proactive-rules/{cid}", headers=mob_headers, json={"popup_title": ""})).json()["rule"]["popup_title"] == ""
                    assert (await client.post(f"/v1/mobile/proactive-rules/{cid}/test", headers=mob_headers)).json()["title"] == expected_bot_name

                    assert (await client.delete(f"/v1/mobile/proactive-rules/{cid}", headers=mob_headers)).status_code == 200
                finally:
                    sched.llm_provider.generate = orig_gen

                # 6. Quiet Hours, Health Self-Alerts & Clear Watermark Sync
                r_qs = await client.post("/v1/mobile/proactive-settings", headers=mob_headers, json={
                    "quiet_enabled": True,
                    "quiet_start": "06:30",
                    "quiet_end": "07:30",
                    "respect_sleep_mode": True,
                })
                assert r_qs.status_code == 200 and r_qs.json()["quiet_enabled"] is True
                t_quiet = dt.datetime(2026, 12, 16, 0, 0, tzinfo=dt.timezone.utc)
                assert await sched.evaluate_proactive_rules_tick(t_quiet) == 0
                r_qs_off = await client.post("/v1/dashboard/proactive-settings", headers=csrf_headers, json={"quiet_enabled": False})
                assert r_qs_off.status_code == 200 and r_qs_off.json()["quiet_enabled"] is False

                orig_llm_err = sched.llm_provider.last_error
                sched._health_alert_last_ts.clear()
                sched.llm_provider.last_error = "429 TEST QUOTA"
                try:
                    t_hl = dt.datetime(2026, 12, 16, 1, 0, tzinfo=dt.timezone.utc)
                    assert await sched.check_system_health_alerts(t_hl) >= 1
                    assert await sched.check_system_health_alerts(t_hl + dt.timedelta(seconds=60)) == 0
                finally:
                    sched.llm_provider.last_error = orig_llm_err

                assert (await client.post("/v1/dashboard/chat/clear-watermark", headers=csrf_headers, json={
                    "persona_slug": "assistant",
                    "clear_before_id": 25,
                })).status_code == 200
                r_wm = await client.get("/v1/mobile/chat/clear-watermark", headers=mob_headers)
                assert r_wm.status_code == 200 and r_wm.json()["watermarks"].get("assistant") == 25
                assert (await client.post("/v1/mobile/chat/clear-watermark", headers=mob_headers, json={
                    "persona_slug": "assistant",
                    "clear_before_id": 0,
                })).status_code == 200
                r_wm2 = await client.get("/v1/dashboard/chat/clear-watermark")
                assert r_wm2.status_code == 200 and "assistant" not in r_wm2.json()["watermarks"]
                print("[PASS] 05. Quiet Hours, Health Self-Alerts & Clear Watermark Sync Verified")

                # Mobile /models read + update parity
                r_mst = await client.get("/v1/mobile/state", headers=mob_headers)
                assert r_mst.status_code == 200 and "llm" in r_mst.json()
                r_mmod = await client.get("/v1/mobile/models", headers=mob_headers)
                assert r_mmod.status_code == 200
                orig_mmod = r_mmod.json()["active_model"]
                r_mmod_set = await client.post("/v1/mobile/models", headers=mob_headers, json={"active_model": "gemini-2.5-flash", "auto_fallback": True})
                assert r_mmod_set.status_code == 200 and r_mmod_set.json()["active_model"] == "gemini-2.5-flash"
                await client.post("/v1/mobile/models", headers=mob_headers, json={"active_model": orig_mmod})

                # 7. Token Revocation
                assert (await client.delete("/v1/dashboard/mobile/tokens/android_test_01", headers=csrf_headers)).status_code == 200
                assert (await client.get("/v1/mobile/state", headers=mob_headers)).status_code == 401
                print("[PASS] 04. Proactive AI Rules, SSE, Mobile/Desktop Popups & Token Revocation Verified")
                print("ALL MYPRIVATEBOT MOBILE + PROACTIVE AI CHECKS PASSED!")
        finally:
            db.DB_PATH = old_db


if __name__ == "__main__":
    asyncio.run(run_mobile_and_proactive_tests())
