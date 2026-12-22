import io
import os
import re
import json
import time
import hmac
import base64
import random
import hashlib
import asyncio
import discord
import httpx
from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
CORE_URL = os.getenv("CORE_URL", "http://127.0.0.1:8000")
ADAPTER_SERVICE_TOKEN = os.getenv("ADAPTER_SERVICE_TOKEN", "").strip()
ADAPTER_SHARED_SECRET = os.getenv("ADAPTER_SHARED_SECRET", "").strip()
DISCORD_OWNER_ID = os.getenv("DISCORD_OWNER_ID", "").strip()
PREFIX = os.getenv("COMMAND_PREFIX", "!").strip() or "!"

if not DISCORD_TOKEN or not ADAPTER_SHARED_SECRET or not ADAPTER_SERVICE_TOKEN:
    print("CRITICAL ERROR: DISCORD_TOKEN, ADAPTER_SERVICE_TOKEN, atau ADAPTER_SHARED_SECRET tidak ditemukan di .env.")
    raise SystemExit(1)

# Fallback messages when Core is unreachable
OFFLINE_OWNER_MSG = "Koneksi ke Core AI terputus. Pastikan server utama sedang berjalan."
OFFLINE_STRANGER_MSGS = [
    "Layanan sedang offline. Akses ditolak.",
    "Sedang tidak tersedia. Jangan ganggu.",
]

intents = discord.Intents.default()
intents.message_content = True
bot = discord.Client(intents=intents)
http_client: httpx.AsyncClient | None = None

# ==========================================
# HMAC REQUEST SIGNING (FR-I3)
# ==========================================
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
        "Content-Type": "application/json"
    }

# ==========================================
# UTILS: SENDING MESSAGES & FILES (>2000 CHARS)
# ==========================================
class ApprovalButtonView(discord.ui.View):
    def __init__(self, approval_item: dict):
        super().__init__(timeout=600)
        self.approval_id = approval_item["approval_id"]
        self.payload_hash = approval_item["payload_hash"]
        self.risk_level = approval_item["risk_level"]

    async def _send_decision(self, interaction: discord.Interaction, decision: str):
        if str(interaction.user.id) != str(DISCORD_OWNER_ID):
            await interaction.response.send_message("Akses ditolak! Tombol ini hanya untuk Owner. 🔪", ephemeral=True)
            return

        if self.risk_level == "R3" and decision == "approve":
            await interaction.response.send_message(
                f"Aksi `{self.approval_id}` berlevel **R3 (Destruktif)** dan membutuhkan TOTP 6-digit.\n"
                f"Ketik: `{PREFIX}approve {self.approval_id} {self.payload_hash} <KODE_TOTP>` atau setujui dari Web Dashboard.",
                ephemeral=True
            )
            return

        payload = {
            "decision": decision,
            "payload_hash": self.payload_hash,
            "platform": "discord",
            "decided_by_external_id": str(interaction.user.id)
        }
        body_bytes = json.dumps(payload).encode("utf-8")
        headers = make_headers(body_bytes)
        res = await http_client.post(
            f"{CORE_URL}/v1/approvals/{self.approval_id}/decision",
            content=body_bytes,
            headers=headers
        )
        if res.status_code == 200:
            for child in self.children:
                child.disabled = True
            await interaction.message.edit(view=self)
            await interaction.response.send_message(res.json().get("message", "Selesai!"))
        else:
            detail = res.json().get("detail", res.text)
            await interaction.response.send_message(f"⚠️ Gagal: {detail}", ephemeral=True)

    @discord.ui.button(label="Setujui Aksi", style=discord.ButtonStyle.success, emoji="✅")
    async def approve_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._send_decision(interaction, "approve")

    @discord.ui.button(label="Tolak", style=discord.ButtonStyle.danger, emoji="❌")
    async def reject_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._send_decision(interaction, "reject")


class MediaFormatButton(discord.ui.Button):
    def __init__(self, media_id: str, opt: dict):
        label = f"{opt['label']} ({opt.get('est_size_label', '')})"[:80]
        style = discord.ButtonStyle.primary if opt.get("kind") == "video" else discord.ButtonStyle.success
        super().__init__(label=label, style=style)
        self.media_id = media_id
        self.option_id = opt["id"]

    async def callback(self, interaction: discord.Interaction):
        view: "MediaFormatButtonView" = self.view
        if str(interaction.user.id) != str(DISCORD_OWNER_ID):
            await interaction.response.send_message("Akses ditolak! Hanya Owner yang boleh mengunduh media.", ephemeral=True)
            return
        await interaction.response.defer(thinking=True)
        for child in view.children:
            child.disabled = True
        try:
            await interaction.message.edit(view=view)
        except Exception:
            pass

        payload = {
            "media_id": self.media_id,
            "option_id": self.option_id,
            "platform": "discord",
            "external_id": str(interaction.user.id),
        }
        body_bytes = json.dumps(payload).encode("utf-8")
        headers = make_headers(body_bytes)
        try:
            res = await http_client.post(
                f"{CORE_URL}/v1/media/download-job",
                content=body_bytes,
                headers=headers,
                timeout=190.0,
            )
            if res.status_code != 200:
                detail = res.json().get("detail", res.text) if res.headers.get("content-type", "").startswith("application/json") else res.text
                await interaction.followup.send(f"⚠️ Gagal unduh: {detail}")
                return
            await _deliver_media_result_discord(interaction.followup.send, res.json())
        except Exception as exc:
            await interaction.followup.send(f"⚠️ Error unduh media: {exc}")


class MediaFormatButtonView(discord.ui.View):
    def __init__(self, card: dict):
        super().__init__(timeout=600)
        media_id = card.get("media_id", "")
        for opt in (card.get("options") or [])[:5]:
            self.add_item(MediaFormatButton(media_id, opt))


async def _deliver_media_result_discord(send_fn, dl: dict):
    dl_path = dl.get("download_path") or ""
    dl_url = dl.get("download_url") or f"{CORE_URL}{dl_path}"
    if dl.get("can_inline_upload") and dl_path:
        try:
            fres = await http_client.get(f"{CORE_URL}{dl_path}", timeout=60.0)
            if fres.status_code == 200 and len(fres.content) <= 8 * 1024 * 1024:
                file_obj = discord.File(io.BytesIO(fres.content), filename=dl.get("filename", "media.mp4"))
                await send_fn(
                    content=f"✅ **{dl.get('title', 'Media')}** ({dl.get('label', '')}, `{dl.get('size_label', '')}`)",
                    file=file_obj,
                )
                return
        except Exception as exc:
            print(f"[DISCORD MEDIA UPLOAD WARNING] {exc}")
    await send_fn(
        content=(
            f"✅ **{dl.get('title', 'Media')}** ({dl.get('label', '')}, `{dl.get('size_label', '')}`) siap!\n"
            f"Ukuran melebihi batas upload Discord (8 MB) — unduh via tautan sementara (TTL 30 menit):\n{dl_url}"
        )
    )

async def send_with_attachments(message_or_user, text: str, attachments_meta: list = None):
    files = []
    if attachments_meta:
        for att in attachments_meta:
            try:
                raw_bytes = base64.b64decode(att["data_b64"])
                files.append(discord.File(io.BytesIO(raw_bytes), filename=att["filename"]))
            except Exception as e:
                print(f"[ADAPTER WARNING] Gagal membuat file lampiran: {e}")

    if len(text) <= 2000:
        if hasattr(message_or_user, "reply"):
            await message_or_user.reply(text, files=files)
        else:
            await message_or_user.send(text, files=files)
        return

    chunks = []
    current = ""
    for paragraph in text.split('\n'):
        candidate = (current + '\n' + paragraph).strip() if current else paragraph
        if len(candidate) > 1900:
            if current:
                chunks.append(current)
            while len(paragraph) > 1900:
                chunks.append(paragraph[:1900])
                paragraph = paragraph[1900:]
            current = paragraph
        else:
            current = candidate
    if current:
        chunks.append(current)

    for i, chunk in enumerate(chunks):
        is_last = (i == len(chunks) - 1)
        header = f"*(lanjutan {i+1}/{len(chunks)})*\n" if i > 0 else ""
        target_files = files if is_last else []
        if hasattr(message_or_user, "reply") and i == 0:
            await message_or_user.reply(header + chunk, files=target_files)
        else:
            await message_or_user.send(header + chunk, files=target_files)

# ==========================================
# OUTBOX POLLING BACKGROUND TASK
# ==========================================
async def poll_outbox_loop():
    await bot.wait_until_ready()
    print("-> Discord Adapter: Outbox Polling Loop Berjalan.")
    while not bot.is_closed():
        try:
            if http_client:
                headers = make_headers(b"")
                resp = await http_client.get(
                    f"{CORE_URL}/v1/outbox/poll",
                    params={"platform": "discord"},
                    headers=headers,
                    timeout=5.0
                )
                if resp.status_code == 200:
                    for msg_item in resp.json().get("messages", []):
                        user = await bot.fetch_user(int(msg_item["target_id"]))
                        if user:
                            await user.send(msg_item["content"])
        except Exception:
            pass
        await asyncio.sleep(3.0)

# ==========================================
# DISCORD EVENT LISTENERS
# ==========================================
@bot.event
async def on_ready():
    global http_client
    if http_client is None:
        http_client = httpx.AsyncClient(timeout=35.0)
    print(f"\n=== DISCORD ADAPTER ONLINE : {bot.user.name} ===")
    bot.loop.create_task(poll_outbox_loop())

@bot.event
async def on_message(message: discord.Message):
    if message.author == bot.user:
        return

    user_id = str(message.author.id)
    is_dm = isinstance(message.channel, discord.DMChannel)
    is_mentioned = bot.user in message.mentions
    clean_text = re.sub(r'<@!?&?\d+>', '', message.content).strip()

    # Early filter to save local HTTP calls if message shouldn't trigger bot
    if not clean_text.lower().startswith(PREFIX.lower()) and not (is_dm or is_mentioned):
        return

    attachments_payload = []
    for att in message.attachments:
        if att.content_type and att.content_type.startswith("image/"):
            try:
                img_bytes = await att.read()
                b64_data = base64.b64encode(img_bytes).decode("ascii")
                attachments_payload.append({
                    "filename": att.filename,
                    "content_type": att.content_type,
                    "data_b64": b64_data
                })
            except Exception as e:
                print(f"[ADAPTER WARNING] Gagal membaca gambar: {e}")

    reply_ctx = None
    if message.reference and message.reference.resolved and hasattr(message.reference.resolved, "content"):
        reply_ctx = message.reference.resolved.content

    payload = {
        "platform": "discord",
        "external_id": user_id,
        "channel_id": str(message.channel.id),
        "message_id": str(message.id),
        "text": clean_text,
        "image_attachments": attachments_payload,
        "is_dm": is_dm,
        "is_mentioned": is_mentioned,
        "is_reply_or_forwarded": bool(message.reference),
        "reply_context": reply_ctx
    }

    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = make_headers(body_bytes)

    try:
        async with message.channel.typing():
            res = await http_client.post(f"{CORE_URL}/v1/chat", content=body_bytes, headers=headers)
            if res.status_code == 200:
                data = res.json()
                if data.get("should_reply", True) and data.get("text"):
                    media_card = data.get("media_card")
                    if media_card and not media_card.get("download_result"):
                        await message.reply(data["text"][:1900], view=MediaFormatButtonView(media_card))
                    elif media_card and media_card.get("download_result"):
                        await _deliver_media_result_discord(message.reply, media_card["download_result"])
                    else:
                        await send_with_attachments(message, data["text"], data.get("attachments", []))
                    for apr in data.get("approval_requests", []):
                        view = ApprovalButtonView(apr)
                        await message.channel.send(
                            f"🛡️ Kartu Konfirmasi {apr['approval_id']} ({apr['risk_level']}): {apr['code_summary']}",
                            view=view
                        )
            else:
                print(f"[ADAPTER ERROR] Core HTTP {res.status_code}: {res.text}")
    except Exception as e:
        print(f"[ADAPTER EXCEPTION] Core tidak terjangkau: {e}")
        # Graceful fallback without LLM call (FR-D3)
        fallback = OFFLINE_OWNER_MSG if user_id == DISCORD_OWNER_ID else random.choice(OFFLINE_STRANGER_MSGS)
        await message.reply(fallback)

if __name__ == "__main__":
    bot.run(DISCORD_TOKEN)