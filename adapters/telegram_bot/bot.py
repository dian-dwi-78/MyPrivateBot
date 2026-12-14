import io
import os
import asyncio
import json
import time
import hmac
import base64
import hashlib
import httpx
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, MessageHandler, CommandHandler, ContextTypes, filters

BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(os.path.join(BASE_DIR, ".env"), override=True)

BOT_NAME = os.getenv("BOT_NAME", "MyPrivateBot").strip() or "MyPrivateBot"
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CORE_URL = os.getenv("CORE_URL", f"http://127.0.0.1:{os.getenv('CORE_PORT', '8000')}").strip()
ADAPTER_SERVICE_TOKEN = os.getenv("ADAPTER_SERVICE_TOKEN", "").strip()
ADAPTER_SHARED_SECRET = os.getenv("ADAPTER_SHARED_SECRET", "").strip()
PREFIX = os.getenv("COMMAND_PREFIX", "!").strip() or "!"

if not TELEGRAM_BOT_TOKEN or not ADAPTER_SHARED_SECRET or not ADAPTER_SERVICE_TOKEN:
    print("CRITICAL ERROR: TELEGRAM_BOT_TOKEN, ADAPTER_SERVICE_TOKEN, atau ADAPTER_SHARED_SECRET belum diisi di .env.")
    raise SystemExit(1)

OFFLINE_FALLBACK = f"Layanan inti {BOT_NAME} sedang tidak terjangkau. Coba beberapa saat lagi."
http_client = httpx.AsyncClient(timeout=35.0)


def make_headers(body_bytes: bytes) -> dict:
    timestamp = str(time.time())
    nonce = hashlib.sha256(os.urandom(16)).hexdigest()
    msg = f"{timestamp}.{nonce}.".encode("utf-8") + body_bytes
    signature = hmac.new(ADAPTER_SHARED_SECRET.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return {
        "X-Service-Token": ADAPTER_SERVICE_TOKEN,
        "X-Timestamp": timestamp,
        "X-Nonce": nonce,
        "X-Signature": signature,
        "Content-Type": "application/json",
    }


async def send_telegram_reply(update: Update, text: str, attachments_meta: list = None):
    message = update.effective_message
    if not message:
        return

    chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)] or [""]
    for ch in chunks:
        if ch:
            await message.reply_text(ch)

    if attachments_meta:
        for att in attachments_meta:
            try:
                raw_bytes = base64.b64decode(att["data_b64"])
                doc_io = io.BytesIO(raw_bytes)
                doc_io.name = att["filename"]
                await message.reply_document(document=doc_io, filename=att["filename"])
            except Exception as e:
                print(f"[TELEGRAM ADAPTER WARNING] Gagal mengirim file: {e}")


async def poll_outbox_job(context: ContextTypes.DEFAULT_TYPE):
    try:
        headers = make_headers(b"")
        resp = await http_client.get(
            f"{CORE_URL}/v1/outbox/poll",
            params={"platform": "telegram"},
            headers=headers,
            timeout=5.0,
        )
        if resp.status_code == 200:
            for item in resp.json().get("messages", []):
                chat_id = int(item["target_id"])
                await context.bot.send_message(chat_id=chat_id, text=item["content"])
    except Exception:
        pass


async def handle_incoming(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    user = update.effective_user
    chat = update.effective_chat
    if not msg or not user or user.is_bot:
        return

    user_id = str(user.id)
    is_dm = (chat.type == "private")
    raw_text = (msg.text or msg.caption or "").strip()

    bot_username = context.bot.username or ""
    is_mentioned = (f"@{bot_username}".lower() in raw_text.lower()) if bot_username else False
    if msg.reply_to_message and msg.reply_to_message.from_user and msg.reply_to_message.from_user.id == context.bot.id:
        is_mentioned = True

    if bot_username:
        raw_text = raw_text.replace(f"@{bot_username}", "").strip()

    if not is_dm and not is_mentioned and not raw_text.lower().startswith(PREFIX.lower()) and not raw_text.startswith("/"):
        return

    attachments_payload = []
    if msg.photo:
        try:
            largest_photo = msg.photo[-1]
            tg_file = await largest_photo.get_file()
            img_bytes = await tg_file.download_as_bytearray()
            b64_data = base64.b64encode(bytes(img_bytes)).decode("ascii")
            attachments_payload.append({
                "filename": "telegram_photo.jpg",
                "content_type": "image/jpeg",
                "data_b64": b64_data,
            })
        except Exception as e:
            print(f"[TELEGRAM ADAPTER WARNING] Gagal mengunduh foto: {e}")

    reply_ctx = None
    if msg.reply_to_message:
        reply_ctx = msg.reply_to_message.text or msg.reply_to_message.caption

    payload = {
        "platform": "telegram",
        "external_id": user_id,
        "channel_id": str(chat.id),
        "message_id": str(msg.message_id),
        "text": raw_text,
        "image_attachments": attachments_payload,
        "is_dm": is_dm,
        "is_mentioned": is_mentioned,
        "is_reply_or_forwarded": bool(msg.reply_to_message or getattr(msg, "forward_origin", None)),
        "reply_context": reply_ctx,
    }

    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = make_headers(body_bytes)

    try:
        await chat.send_action(action="typing")
        res = await http_client.post(f"{CORE_URL}/v1/chat", content=body_bytes, headers=headers)
        if res.status_code == 200:
            data = res.json()
            if data.get("should_reply", True) and data.get("text"):
                await send_telegram_reply(update, data["text"], data.get("attachments", []))
        else:
            print(f"[TELEGRAM ADAPTER ERROR] Core HTTP {res.status_code}: {res.text}")
    except Exception as e:
        print(f"[TELEGRAM ADAPTER EXCEPTION] Core tidak terjangkau: {e}")
        await msg.reply_text(OFFLINE_FALLBACK)


def main():
    print(f"\n=== {BOT_NAME.upper()} TELEGRAM ADAPTER ONLINE ===")
    asyncio.set_event_loop(asyncio.new_event_loop())

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    if app.job_queue:
        app.job_queue.run_repeating(poll_outbox_job, interval=3.0, first=2.0)

    app.add_handler(CommandHandler(["start", "claim", "help"], handle_incoming))
    app.add_handler(MessageHandler(filters.TEXT | filters.PHOTO, handle_incoming))
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
