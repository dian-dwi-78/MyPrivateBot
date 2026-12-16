import json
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
    BOT_NAME, OWNER_NAME, GEMINI_API_KEY, GEMINI_MODEL,
    GEMINI_FALLBACK_MODELS, GEMINI_AUTO_FALLBACK, BUILTIN_GEMINI_MODELS,
    LANG_EXT, MIN_CODE_LINES,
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

_FENCE_SPLIT_RE = re.compile(r'(```[\s\S]*?```)', re.MULTILINE)
_URL_PROTECT_RE = re.compile(r'https?://[^\s<>\])]+')
_DATE_OR_NUM_RANGE_RE = re.compile(
    r'\b(Senin|Selasa|Rabu|Kamis|Jumat|Sabtu|Minggu|\d{1,4}(?::\d{2})?)\s*[—–]+\s*'
    r'(Senin|Selasa|Rabu|Kamis|Jumat|Sabtu|Minggu|\d{1,4}(?::\d{2})?)\b',
    re.IGNORECASE,
)

def _clean_social_prose(seg: str) -> str:
    urls: List[str] = []

    def _stash_url(m: re.Match) -> str:
        urls.append(m.group(0))
        return f"\x00URL{len(urls) - 1}\x00"

    out = _URL_PROTECT_RE.sub(_stash_url, seg)
    out = out.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'").replace("\u2026", "...")

    out = _DATE_OR_NUM_RANGE_RE.sub(r'\1-\2', out)
    out = re.sub(r'([,.!?;:\n])\s*[—–]+\s*', r'\1 ', out)
    out = re.sub(r'(?m)^\s*[—–]+\s*', '', out)
    out = re.sub(r'\s*[—–]+\s*', ', ', out)

    out = re.sub(r'(?m)^\s{0,3}#{1,6}\s+', '', out)
    out = re.sub(r'(?m)^\s*>\s?', '', out)
    out = re.sub(r'(?m)^(\s*)\*\s+', r'\1- ', out)

    out = re.sub(r'\*\*\*(?!\s)([^\n*]+?)(?<!\s)\*\*\*', r'\1', out)
    out = re.sub(r'\*\*(?!\s)([^\n*]+?)(?<!\s)\*\*', r'\1', out)
    out = re.sub(
        r'(?:^|(?<=[\s(\[{"\'.,!?;:\-]))\*(?!\s)([^\n*]+?)(?<!\s)\*(?=$|[\s)\]}"\'.,!?;:\-~])',
        r'\1',
        out,
    )
    out = re.sub(r'__(?!\s)([^\n_]+?)(?<!\s)__', r'\1', out)
    out = re.sub(
        r'(?:^|(?<=[\s(\[{"\'.,!?;:\-]))_(?!\s)([^\n_]+?)(?<!\s)_(?=$|[\s)\]}"\'.,!?;:\-~])',
        r'\1',
        out,
    )
    out = re.sub(r'~~(?!\s)([^\n~]+?)(?<!\s)~~', r'\1', out)

    out = re.sub(r'\n{3,}', '\n\n', out)
    for idx, url in enumerate(urls):
        out = out.replace(f"\x00URL{idx}\x00", url)
    return out.strip()

def sanitize_social_chat_text(text: str) -> str:
    """Strips Markdown emphasis and rigid AI punctuation for natural plain-text social chat (Telegram/Discord)."""
    if not text:
        return ""
    parts = _FENCE_SPLIT_RE.split(text)
    if len(parts) == 1:
        return _clean_social_prose(text)
    cleaned = [part if i % 2 == 1 else _clean_social_prose(part) for i, part in enumerate(parts)]
    return "\n\n".join(p for p in cleaned if p).strip()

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
        self._api_key = GEMINI_API_KEY
        self.model_name = GEMINI_MODEL
        self.fallback_models: List[str] = list(GEMINI_FALLBACK_MODELS)
        self.auto_fallback: bool = GEMINI_AUTO_FALLBACK
        self.last_used_model: str = GEMINI_MODEL
        self.last_fallback_note: str = ""
        self.last_error: str = ""

    def reload_api_key(self, api_key: str) -> None:
        self._api_key = (api_key or "").strip()
        self._client = None

    @property
    def client(self):
        if self._client is None:
            import os
            key = (self._api_key or os.getenv("GEMINI_API_KEY", "") or GEMINI_API_KEY).strip()
            if not key:
                raise RuntimeError("CRITICAL: GEMINI_API_KEY tidak ditemukan di .env")
            self._client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(
                    timeout=60000,
                ),
            )
        return self._client

    def get_candidate_models(self, model_override: Optional[str] = None) -> List[str]:
        primary = (model_override or self.model_name or GEMINI_MODEL).strip() or GEMINI_MODEL
        candidates: List[str] = [primary]
        if self.auto_fallback:
            for m in self.fallback_models:
                clean = (m or "").strip()
                if clean and clean not in candidates:
                    candidates.append(clean)
        return candidates

    @staticmethod
    def is_fallback_retryable(err: Exception) -> bool:
        msg = str(err or "").lower()
        # Do not loop fallback models if the API key itself is invalid or malformed.
        if "api_key_invalid" in msg or "api key not valid" in msg:
            return False
        retry_markers = (
            "404", "not_found", "not found", "is not found for api version",
            "429", "resource_exhausted", "quota", "rate limit",
            "503", "unavailable", "overloaded", "500", "internal",
            "403", "permission_denied", "free tier",
        )
        return isinstance(err, APIError) and any(k in msg for k in retry_markers)

    async def sync_from_db(self) -> None:
        import core.database as db
        try:
            saved_model = (await db.get_state("active_llm_model", "") or "").strip()
            if saved_model:
                self.model_name = saved_model
            raw_fb = await db.get_state("llm_fallback_models", "")
            if raw_fb:
                try:
                    parsed = json.loads(raw_fb)
                    if isinstance(parsed, list):
                        self.fallback_models = [str(m).strip() for m in parsed if str(m).strip()]
                except Exception:
                    self.fallback_models = [m.strip() for m in raw_fb.split(",") if m.strip()]
            raw_auto = await db.get_state("llm_auto_fallback", "")
            if raw_auto in ("0", "1"):
                self.auto_fallback = raw_auto == "1"
        except Exception as e:
            print(f"[LLM CONFIG WARN] Failed loading model config from DB: {e}")

    async def update_config(
        self,
        active_model: Optional[str] = None,
        fallback_models: Optional[List[str]] = None,
        auto_fallback: Optional[bool] = None,
    ) -> Dict[str, Any]:
        import core.database as db
        if active_model is not None:
            clean_m = active_model.strip()
            if not clean_m or len(clean_m) > 80:
                raise ValueError("Nama model tidak valid.")
            self.model_name = clean_m
            await db.set_state("active_llm_model", clean_m)
        if fallback_models is not None:
            cleaned_fb: List[str] = []
            for m in fallback_models:
                s = str(m or "").strip()
                if s and s not in cleaned_fb and s != self.model_name:
                    cleaned_fb.append(s)
            self.fallback_models = cleaned_fb
            await db.set_state("llm_fallback_models", json.dumps(cleaned_fb))
        if auto_fallback is not None:
            self.auto_fallback = bool(auto_fallback)
            await db.set_state("llm_auto_fallback", "1" if self.auto_fallback else "0")
        return self.get_status_dict()

    def get_status_dict(self) -> Dict[str, Any]:
        known_ids = {m["id"] for m in BUILTIN_GEMINI_MODELS}
        models_catalog = list(BUILTIN_GEMINI_MODELS)
        for extra in [self.model_name, *self.fallback_models]:
            if extra and extra not in known_ids:
                known_ids.add(extra)
                models_catalog.append({
                    "id": extra,
                    "label": extra,
                    "tier": "Custom",
                    "description": "Model Gemini kustom.",
                })
        return {
            "active_model": self.model_name,
            "fallback_models": list(self.fallback_models),
            "auto_fallback": self.auto_fallback,
            "last_used_model": self.last_used_model,
            "last_fallback_note": self.last_fallback_note,
            "last_error": self.last_error,
            "available_models": models_catalog,
        }

    async def generate_content_with_fallback(
        self,
        *,
        contents: Any,
        config: types.GenerateContentConfig,
        model_override: Optional[str] = None,
    ) -> Tuple[Any, str]:
        candidates = self.get_candidate_models(model_override=model_override)
        last_exc: Optional[Exception] = None
        for idx, model_id in enumerate(candidates):
            try:
                response = await asyncio.to_thread(
                    self.client.models.generate_content,
                    model=model_id,
                    contents=contents,
                    config=config,
                )
                self.last_used_model = model_id
                self.last_error = ""
                if idx > 0:
                    self.last_fallback_note = f"Fallback aktif: {candidates[0]} -> {model_id}"
                    print(f"[LLM FALLBACK] {candidates[0]} gagal; beralih otomatis ke {model_id}")
                else:
                    self.last_fallback_note = ""
                return response, model_id
            except Exception as exc:
                last_exc = exc
                has_next = idx < len(candidates) - 1
                if has_next and self.is_fallback_retryable(exc):
                    print(f"[LLM FALLBACK WARN] Model '{model_id}' gagal ({type(exc).__name__}): {str(exc)[:180]}")
                    continue
                self.last_error = str(exc)[:300]
                raise
        if last_exc:
            self.last_error = str(last_exc)[:300]
            raise last_exc
        raise RuntimeError("Tidak ada model Gemini yang tersedia.")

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
        Calls Gemini API in a worker thread with automatic fallback across candidate models.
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

        response, _used_model = await self.generate_content_with_fallback(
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
