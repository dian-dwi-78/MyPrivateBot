import re
import base64
import asyncio
import traceback
from typing import List, Tuple, Optional, Dict, Any
import psutil
import requests
from bs4 import BeautifulSoup
from google import genai
from google.genai import types
from google.genai.errors import APIError

from core.config import (
    BOT_NAME, OWNER_NAME, GEMINI_API_KEY, GEMINI_MODEL, LANG_EXT, MIN_CODE_LINES
)
from core.security import sanitize

# ==========================================
# 1. TEXT & CODE FORMATTING UTILITIES
# ==========================================
def is_truncated(response) -> bool:
    try:
        return 'MAX_TOKENS' in str(response.candidates[0].finish_reason)
    except Exception:
        return False

def cut_to_sentence(text: str) -> str:
    text = text.rstrip()
    last = max(text.rfind('.'), text.rfind('!'), text.rfind('?'), text.rfind('~'), text.rfind('\n'))
    return text[:last + 1] if last > len(text) * 0.4 else text + "..."

def trim_reply(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    last = max(cut.rfind('.'), cut.rfind('!'), cut.rfind('?'))
    return cut[:last + 1] if last > max_chars * 0.4 else cut.rstrip() + "..."

def strip_mode_tag(text: str) -> str:
    """Removes [MODE: SHORT/DETAILED] tag if echoed by the LLM."""
    return re.sub(r'^\s*\[MODE:\s*(?:SHORT|DETAILED)\]\s*\n?', '', text, flags=re.I).strip()

def extract_code_attachment(text: str) -> Tuple[str, List[Dict[str, str]]]:
    """
    Extracts the largest code block if >= MIN_CODE_LINES or >= 300 chars.
    Returns (display_text, list_of_attachment_dicts).
    """
    pattern = re.compile(r'```(\w*)\n(.*?)```', re.DOTALL)
    blocks = list(pattern.finditer(text))
    if not blocks:
        return text, []

    largest = max(blocks, key=lambda m: len(m.group(2)))
    lang = largest.group(1).lower().strip() or 'txt'
    code = largest.group(2)

    if code.count('\n') < MIN_CODE_LINES and len(code) < 300:
        return text, []

    ext = LANG_EXT.get(lang, 'txt')
    filename = f"output.{ext}"

    replaced = [False]
    def replacer(m):
        if m.start() == largest.start() and not replaced[0]:
            replaced[0] = True
            return f"*(📎 `{filename}` terlampir di bawah)*"
        return m.group(0)

    display = pattern.sub(replacer, text).strip()
    b64_content = base64.b64encode(code.encode('utf-8')).decode('ascii')
    attachments = [{
        "filename": filename,
        "content_type": "text/plain",
        "data_b64": b64_content
    }]
    return display, attachments

# ==========================================
# 2. CONTEXT ENRICHMENT (WEB & HARDWARE)
# ==========================================
def scrape_links(text: str) -> str:
    urls = re.findall(r'(https?://[^\s]+)', text)
    if not urls:
        return ""
    scraped = "\n\n[REFERENSI KONTEN WEB YANG DIKIRIM USER:]"
    for url in urls:
        try:
            headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
            res = requests.get(url, headers=headers, timeout=5)
            soup = BeautifulSoup(res.text, 'html.parser')
            page_text = soup.get_text(separator=' ', strip=True)
            scraped += f"\n- URL {url}: {sanitize(page_text, 1500)}..."
        except Exception as e:
            scraped += f"\n- URL {url}: (Gagal diakses - {str(e)})"
    return scraped

def get_system_metrics() -> Dict[str, Any]:
    cpu = psutil.cpu_percent(interval=0.1)
    ram = psutil.virtual_memory().percent
    temp_val = None
    try:
        if hasattr(psutil, "sensors_temperatures"):
            temps = psutil.sensors_temperatures() or {}
            for entries in temps.values():
                if entries and getattr(entries[0], "current", None) is not None:
                    temp_val = round(float(entries[0].current), 1)
                    break
        if temp_val is None:
            with open("/sys/class/thermal/thermal_zone0/temp", "r") as f:
                temp_val = round(float(f.read()) / 1000.0, 1)
    except Exception:
        pass
    return {
        "cpu_percent": cpu,
        "ram_percent": ram,
        "temp_celsius": temp_val,
    }


def get_server_health_context() -> str:
    try:
        m = get_system_metrics()
        temp_str = f"{m['temp_celsius']}°C" if m["temp_celsius"] is not None else "N/A"
        return f"\n\n[HOST SYSTEM METRICS: CPU {m['cpu_percent']}%, RAM {m['ram_percent']}%, Temp {temp_str}]"
    except Exception:
        return "\n\n[HOST SYSTEM METRICS: Sensors unavailable]"

# ==========================================
# 3. GEMINI LLM PROVIDER ABSTRACTION
# ==========================================
class LLMProvider:
    def __init__(self):
        self._client = None
        self.model_name = GEMINI_MODEL

    @property
    def client(self):
        if self._client is None:
            if not GEMINI_API_KEY:
                raise RuntimeError("CRITICAL: GEMINI_API_KEY tidak ditemukan di .env")
            self._client = genai.Client(
                api_key=GEMINI_API_KEY,
                http_options=types.HttpOptions(
                    timeout=60000,
                ),
            )
        return self._client

    async def generate(
        self,
        system_instruction: str,
        history: List[Tuple[str, str]],
        user_prompt: str,
        max_output_tokens: int,
        temperature: float = 0.7,
        image_attachments: Optional[List[Dict[str, str]]] = None
    ) -> Tuple[str, bool]:
        """
        Calls Gemini API in a worker thread.
        Returns (reply_text, was_truncated).
        Raises APIError on upstream Gemini failures.
        """
        contents: List[types.Content] = []
        for role, text in history:
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))

        current_parts: List[types.Part] = []
        if image_attachments:
            for att in image_attachments:
                mime = att.get("content_type", "image/png")
                b64_data = att.get("data_b64", "")
                if b64_data and mime.startswith("image/"):
                    raw_bytes = base64.b64decode(b64_data)
                    current_parts.append(types.Part.from_bytes(data=raw_bytes, mime_type=mime))

        current_parts.append(types.Part.from_text(text=user_prompt))
        contents.append(types.Content(role="user", parts=current_parts))

        response = await asyncio.to_thread(
            self.client.models.generate_content,
            model=self.model_name,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                max_output_tokens=max_output_tokens,
                temperature=temperature,
            ),
        )

        if not response or not response.text:
            return "", False

        truncated = is_truncated(response)
        return response.text.strip(), truncated

llm_provider = LLMProvider()

async def update_rolling_summary_if_needed(
    global_owner_id: str,
    keep_recent: int = 10,
    persona_slug: str = "assistant",
    persona_name: Optional[str] = None,
):
    """
    Checks if there are >= 6 unsummarized messages older than the recent window.
    Compresses them into a concise factual summary stored in bot_state per persona.
    """
    import core.database as db
    try:
        clean_slug = (persona_slug or "assistant").strip().lower() or "assistant"
        summary_key = "owner_rolling_summary" if clean_slug == "assistant" else f"owner_rolling_summary:{clean_slug}"
        last_id_key = "owner_summary_last_msg_id" if clean_slug == "assistant" else f"owner_summary_last_msg_id:{clean_slug}"

        last_id_str = await db.get_state(last_id_key, "0")
        last_id = int(last_id_str or "0")
        older_msgs = await db.fetch_unsummarized_owner_messages(
            global_owner_id=global_owner_id,
            last_summarized_id=last_id,
            keep_recent=keep_recent,
            persona_slug=clean_slug,
        )
        if len(older_msgs) < 6:
            return

        prev_summary = await db.get_state(summary_key, "") or "Belum ada ringkasan sebelumnya."
        transcript_lines = [
            f"[{m['platform'].upper()}] {m['role']}: {m['content'][:300]}"
            for m in older_msgs
        ]
        transcript_text = "\n".join(transcript_lines)

        clean_name = (persona_name or BOT_NAME).strip() or BOT_NAME
        summarizer_system = (
            f"You are an internal memory compressor for {clean_name}. Summarize the key facts, tasks, "
            f"topics, and personal context between {OWNER_NAME} (user) and {clean_name} (assistant) into concise "
            "bullet points (maximum 120 words). Keep concrete facts and ongoing projects."
        )
        prompt = (
            f"[RINGKASAN SEBELUMNYA]:\n{prev_summary}\n\n"
            f"[PERCAKAPAN BARU UNTUK DIGABUNGKAN]:\n{transcript_text}\n\n"
            "Perbarui ringkasan di atas secara padat:"
        )

        new_summary, _ = await llm_provider.generate(
            system_instruction=summarizer_system,
            history=[],
            user_prompt=prompt,
            max_output_tokens=220,
            temperature=0.3
        )
        if new_summary:
            newest_summarized_id = older_msgs[-1]["id"]
            await db.set_state(summary_key, new_summary.strip())
            await db.set_state(last_id_key, str(newest_summarized_id))
    except Exception as e:
        print(f"[ROLLING SUMMARY WARNING] Gagal memperbarui ringkasan: {e}")
