"""Event-driven automation engine for phone notifications, important emails, and desktop battery."""

import datetime
import json
from typing import Any, Dict, List, Optional

import core.database as db
from core.config import BOT_NAME, DISCORD_OWNER_ID, GLOBAL_OWNER_ID
from core.llm import llm_provider, sanitize_social_chat_text


def _utc_from_str(s: Optional[str]) -> Optional[datetime.datetime]:
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.datetime.strptime(s[:19], fmt).replace(tzinfo=datetime.timezone.utc)
        except Exception:
            pass
    return None


def _is_cooldown_elapsed(rule: Dict[str, Any], now_utc: datetime.datetime) -> bool:
    last_dt = _utc_from_str(rule.get("last_triggered_at"))
    if not last_dt:
        return True
    cd = max(1, int(rule.get("cooldown_min") or 15))
    return (now_utc - last_dt).total_seconds() >= cd * 60


def _csv_tokens(raw: Any) -> List[str]:
    if isinstance(raw, list):
        return [str(x).strip().lower() for x in raw if str(x).strip()]
    return [t.strip().lower() for t in str(raw or "").split(",") if t.strip()]


async def _resolve_social_target(platform: str) -> Optional[str]:
    principals = await db.list_owner_principals(GLOBAL_OWNER_ID)
    for p in principals:
        if (p.get("platform") or "").lower() == platform and not p.get("revoked_at"):
            return str(p["external_id"])
    if platform == "discord" and DISCORD_OWNER_ID:
        return str(DISCORD_OWNER_ID)
    return None


async def _dispatch_automation_alert(
    rule: Dict[str, Any],
    title: str,
    body_text: str,
) -> Dict[str, Any]:
    targets = rule.get("delivery_targets") or ["desktop"]
    clean_body = (body_text or "").strip()[:1500]
    clean_title = (title or rule.get("name") or f"Otomasi {BOT_NAME}").strip()[:100]

    if "desktop" in targets:
        meta_str = json.dumps(
            {
                "popup": True,
                "kind": "automation",
                "title": clean_title,
                "rule_id": rule["rule_id"],
            },
            ensure_ascii=False,
        )
        conn = await db.get_db()
        try:
            await conn.execute(
                """
                INSERT INTO outbox (platform, target_id, content, meta_json, delivered, desktop_delivered, mobile_delivered, created_at)
                VALUES ('desktop', 'owner', ?, ?, 1, 0, 1, ?)
                """,
                (clean_body, meta_str, db.utc_now_str()),
            )
            await conn.commit()
        finally:
            await conn.close()
        try:
            from core.mobile_push import publish_mobile_event
            publish_mobile_event({"type": "automation", "rule_id": rule["rule_id"], "title": clean_title})
        except Exception:
            pass

    if "mobile" in targets:
        try:
            from core.mobile_push import emit_mobile_push
            await emit_mobile_push("automation", clean_title, clean_body)
        except Exception:
            pass

    for social_plat in ("telegram", "discord"):
        if social_plat in targets:
            ext_id = await _resolve_social_target(social_plat)
            if ext_id:
                await db.enqueue_outbox(
                    platform=social_plat,
                    target_id=ext_id,
                    content=sanitize_social_chat_text(clean_body),
                )

    await db.mark_automation_triggered(int(rule["rule_id"]))
    await db.write_audit_log(
        "automation",
        f"automation_{rule['event_type']}_triggered",
        str(rule["rule_id"]),
        {"name": rule["name"], "targets": targets},
    )
    return {"rule_id": rule["rule_id"], "name": rule["name"], "title": clean_title, "body": clean_body}


async def evaluate_phone_notif_triggers(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not (await db.get_feature_settings())["automations_enabled"]:
        return []
    if not items:
        return []
    if await db.get_state("is_sleeping", "0") == "1":
        return []
    rules = await db.list_automation_rules(event_type="phone_notif", enabled_only=True)
    if not rules:
        return []

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    fired: List[Dict[str, Any]] = []
    for rule in rules:
        if not _is_cooldown_elapsed(rule, now_utc):
            continue
        cond = rule.get("condition") or {}
        kw_tokens = _csv_tokens(cond.get("keywords"))
        app_tokens = _csv_tokens(cond.get("apps"))

        matched = []
        for it in items:
            hay = " ".join([
                str(it.get("title") or ""),
                str(it.get("body") or ""),
                str(it.get("summary") or ""),
            ]).lower()
            app_hay = " ".join([
                str(it.get("app_label") or ""),
                str(it.get("package_name") or ""),
            ]).lower()
            if app_tokens and not any(a in app_hay for a in app_tokens):
                continue
            if kw_tokens and not any(k in hay for k in kw_tokens):
                continue
            if not kw_tokens and not app_tokens and not it.get("is_important"):
                continue
            matched.append(it)

        if not matched:
            continue

        raw_lines = [
            f"[{m.get('app_label') or 'HP'}] {m.get('summary') or (m.get('title', '') + ': ' + m.get('body', ''))}"
            for m in matched[:4]
        ]
        summary_text = "\n".join(f"- {ln}" for ln in raw_lines)
        if rule.get("action_mode") == "ai_summarize":
            try:
                persona = await db.get_active_persona()
                p_name = (persona or {}).get("display_name") or BOT_NAME
                gen_txt, _ = await llm_provider.generate(
                    system_instruction=(
                        f"Kamu adalah {p_name}. Rangkum notifikasi HP penting berikut untuk pemilikmu dalam 1-2 kalimat singkat yang jelas dan natural, tanpa markdown bold/italic."
                    ),
                    history=[],
                    user_prompt=summary_text,
                    max_output_tokens=160,
                    temperature=0.3,
                )
                if gen_txt and gen_txt.strip():
                    summary_text = sanitize_social_chat_text(gen_txt)
            except Exception:
                pass

        fired.append(await _dispatch_automation_alert(rule, rule["name"], summary_text))
    return fired


async def evaluate_desktop_battery_triggers(
    battery_pct: Optional[int],
    on_battery: Optional[bool],
) -> List[Dict[str, Any]]:
    if not (await db.get_feature_settings())["automations_enabled"]:
        return []
    if battery_pct is None or await db.get_state("is_sleeping", "0") == "1":
        return []
    rules = await db.list_automation_rules(event_type="desktop_battery", enabled_only=True)
    if not rules:
        return []

    pct = int(battery_pct)
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    fired: List[Dict[str, Any]] = []
    for rule in rules:
        if not _is_cooldown_elapsed(rule, now_utc):
            continue
        cond = rule.get("condition") or {}
        max_pct = int(cond.get("max_pct", 20))
        discharging_only = bool(cond.get("discharging_only", True))
        if discharging_only and on_battery is False:
            continue
        if pct > max_pct:
            continue

        msg = f"Baterai perangkat desktop tinggal {pct}% dan sedang tidak tercolok charger. Segera sambungkan daya."
        fired.append(await _dispatch_automation_alert(rule, f"Baterai Rendah ({pct}%)", msg))
    return fired


async def evaluate_email_triggers(emails: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not (await db.get_feature_settings())["automations_enabled"]:
        return []
    if not emails or await db.get_state("is_sleeping", "0") == "1":
        return []
    rules = await db.list_automation_rules(event_type="email_important", enabled_only=True)
    if not rules:
        return []

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    fired: List[Dict[str, Any]] = []
    for rule in rules:
        if not _is_cooldown_elapsed(rule, now_utc):
            continue
        cond = rule.get("condition") or {}
        kw_tokens = _csv_tokens(cond.get("keywords"))
        sender_tokens = _csv_tokens(cond.get("senders"))

        matched = []
        for em in emails:
            sender = str(em.get("from") or "").lower()
            hay = " ".join([str(em.get("subject") or ""), str(em.get("summary") or "")]).lower()
            if sender_tokens and not any(s in sender for s in sender_tokens):
                continue
            if kw_tokens and not any(k in hay for k in kw_tokens):
                continue
            if not kw_tokens and not sender_tokens and not em.get("ada_permintaan_aksi"):
                continue
            matched.append(em)

        if not matched:
            continue
        lines = [
            f"- {em.get('subject', '(Tanpa Subjek)')} (dari {em.get('from', '-')})\n  {em.get('summary', '')}"
            for em in matched[:3]
        ]
        fired.append(await _dispatch_automation_alert(rule, rule["name"], "\n".join(lines)))
    return fired
