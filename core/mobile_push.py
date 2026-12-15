"""In-process mobile event bus (SSE subscribers) and optional ntfy/UnifiedPush dispatcher."""

import asyncio
import json
import os
from typing import Any, Dict, Optional, Set

import httpx

from core.config import BOT_NAME

_SUBSCRIBERS: Set[asyncio.Queue] = set()


def subscribe_mobile_events() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=64)
    _SUBSCRIBERS.add(q)
    return q


def unsubscribe_mobile_events(q: asyncio.Queue) -> None:
    _SUBSCRIBERS.discard(q)


def publish_mobile_event(event: Dict[str, Any]) -> None:
    """Broadcasts a JSON-serializable event non-blockingly to connected mobile SSE streams."""
    if not _SUBSCRIBERS:
        return
    for q in list(_SUBSCRIBERS):
        if q.full():
            try:
                q.get_nowait()
            except Exception:
                pass
        try:
            q.put_nowait(event)
        except Exception:
            pass


async def get_push_config() -> Dict[str, Any]:
    import core.database as db

    ntfy_url = (await db.get_state("mobile_ntfy_url", "") or os.getenv("NTFY_PUSH_URL", "")).strip()
    ntfy_token = (await db.get_state("mobile_ntfy_token", "") or os.getenv("NTFY_PUSH_TOKEN", "")).strip()
    enabled_raw = await db.get_state("mobile_ntfy_enabled", "1" if ntfy_url else "0")
    return {
        "ntfy_url": ntfy_url,
        "has_token": bool(ntfy_token),
        "ntfy_enabled": enabled_raw == "1" and bool(ntfy_url),
    }


async def send_ntfy_push(
    title: str,
    body: str,
    priority: str = "default",
    reminder_id: Optional[int] = None,
) -> tuple[bool, str]:
    """Delivers an optional ntfy/UnifiedPush webhook notification without Firebase."""
    import core.database as db

    ntfy_url = (await db.get_state("mobile_ntfy_url", "") or os.getenv("NTFY_PUSH_URL", "")).strip()
    enabled_raw = await db.get_state("mobile_ntfy_enabled", "1" if ntfy_url else "0")
    if enabled_raw != "1" or not ntfy_url:
        return False, "ntfy disabled or unconfigured"

    ntfy_token = (await db.get_state("mobile_ntfy_token", "") or os.getenv("NTFY_PUSH_TOKEN", "")).strip()
    clean_body = (body or "").strip()[:1000]
    if not clean_body:
        return False, "empty body"

    headers = {
        "Title": (title or BOT_NAME)[:120],
        "Priority": priority if priority in ("min", "low", "default", "high", "urgent") else "default",
        "Tags": "bell" if reminder_id else "speech_balloon",
    }
    if ntfy_token:
        headers["Authorization"] = f"Bearer {ntfy_token}"

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.post(ntfy_url, content=clean_body.encode("utf-8"), headers=headers)
            ok = 200 <= resp.status_code < 300
            return ok, f"HTTP {resp.status_code}"
    except Exception as exc:
        return False, str(exc)


async def emit_mobile_push(
    event_type: str,
    title: str,
    body: str,
    reminder_id: Optional[int] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    """Publishes to live SSE stream and dispatches optional ntfy push if configured."""
    payload: Dict[str, Any] = {
        "type": event_type,
        "title": title,
        "body": body,
    }
    if reminder_id is not None:
        payload["reminder_id"] = int(reminder_id)
    if extra:
        payload.update(extra)

    publish_mobile_event(payload)
    try:
        prio = "high" if reminder_id is not None or event_type in ("reminder", "proactive_popup", "approval", "email_urgent") else "default"
        await send_ntfy_push(title=title, body=body, priority=prio, reminder_id=reminder_id)
    except Exception:
        pass
