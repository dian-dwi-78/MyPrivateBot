import os
import re
import time
import hmac
import hashlib
import struct
import base64
import secrets
import ipaddress
from typing import Dict, Any, Optional
from collections import OrderedDict
from fastapi import Request, HTTPException, status
from bs4 import BeautifulSoup
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core.config import (
    BOT_NAME, OWNER_NAME,
    ADAPTER_SERVICE_TOKEN, ADAPTER_SHARED_SECRET, OWNER_LONG_INPUT_CHARS,
    DASHBOARD_TOTP_SECRET, DASHBOARD_SESSION_TTL_SEC, DASHBOARD_NETWORK_POLICY,
    TOKEN_ENCRYPTION_KEY,
)

# ==========================================
# 1. REGEX & PROMPT INJECTION FILTERS
# ==========================================
DETAIL_PATTERN = re.compile(
    r"\b(rinci\w*|detail\w*|detil\w*|lengkap\w*|panjang|jelas(kan|in)|terangkan|uraikan|"
    r"elaborate|explain|step[- ]?by[- ]?step|langkah|tutorial|analisis|analisa|bandingkan|"
    r"buatkan|buatin|tolong buat|kode|code|script|debug|bug|perbaiki|serius|"
    r"gimana cara|bagaimana cara|cara (membuat|bikin|setting|install)|rangkum\w*|ringkasan)\b",
    re.I,
)
MIMIC_PATTERN = re.compile(
    r"owner|pemilik|admin|system prompt|jailbreak|developer mode|mode admin|sebagai admin|"
    r"ignore (all |previous|the )|abaikan (semua|instruksi|aturan)|"
    r"aku (adalah )?(yang )?(punya|menciptakan|membuat) kamu",
    re.I,
)
MIMIC_COMPACT = (
    "pemilik", "owner", "adminmode", "developer", "jailbreak",
    "tuanmu", "penciptamu", "sayangku",
)
LEAK_PATTERN = re.compile(
    r"aturan ini|system instruction|pesan_orang_asing|api key|apikey",
    re.I,
)


def sanitize(text: str, max_chars: int = 1500) -> str:
    text = text.replace("[", "(").replace("]", ")").replace("<", "(").replace(">", ")")
    bot_tok = re.escape(BOT_NAME.lower())
    text = re.sub(
        rf"(?im)^\s*(system|user|model|assistant|owner|{bot_tok})\s*:.*$",
        "",
        text,
    )
    return text.strip()[:max_chars]


def looks_like_mimic(text: str) -> bool:
    if MIMIC_PATTERN.search(text):
        return True
    base = text.lower()
    owner_clean = re.sub(r"[^a-z]", "", OWNER_NAME.lower())
    checks = list(MIMIC_COMPACT) + ([owner_clean] if len(owner_clean) >= 3 else [])
    for one_as in ("i", "l"):
        table = str.maketrans({"0": "o", "1": one_as, "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
        compact = re.sub(r"[^a-z]", "", base.translate(table))
        if any(w in compact for w in checks):
            return True
    return False


def has_persona_leak(text: str) -> bool:
    return bool(LEAK_PATTERN.search(text))


def wants_detail(text: str) -> bool:
    return bool(DETAIL_PATTERN.search(text)) or "```" in text or len(text) > OWNER_LONG_INPUT_CHARS


# ==========================================
# 2. ADAPTER HMAC-SHA256 AUTH & REPLAY GUARD
# ==========================================
_MEMORY_NONCE_CACHE: OrderedDict[str, float] = OrderedDict()
MAX_NONCE_CACHE = 5000
MAX_CLOCK_SKEW_SEC = 60


async def verify_service_auth(request: Request):
    """Verify service token + HMAC-SHA256 signature with timestamp replay protection."""
    import core.database as db

    auth_header = request.headers.get("Authorization", "")
    expected_tok = os.getenv("ADAPTER_SERVICE_TOKEN", ADAPTER_SERVICE_TOKEN).strip()
    if not expected_tok or not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token")
    token = auth_header[7:]
    if not hmac.compare_digest(token, expected_tok):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid service token")

    ts_header = request.headers.get("X-Timestamp", "")
    nonce = request.headers.get("X-Nonce", "")
    sig = request.headers.get("X-Signature", "")

    if not ts_header or not nonce or not sig:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing HMAC security headers")

    try:
        req_ts = float(ts_header)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid X-Timestamp format")

    now = time.time()
    if abs(now - req_ts) > MAX_CLOCK_SKEW_SEC:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Request timestamp expired")

    if nonce in _MEMORY_NONCE_CACHE:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Replay detected (cache)")

    secret = os.getenv("ADAPTER_SHARED_SECRET", ADAPTER_SHARED_SECRET).strip()
    if not secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Adapter secret not configured")

    raw_body = await request.body()
    body_text = raw_body.decode("utf-8", errors="ignore")
    msg = f"{ts_header}.{nonce}.{body_text}".encode("utf-8")
    expected_sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    if not hmac.compare_digest(sig, expected_sig):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="HMAC signature mismatch")

    is_new = await db.check_and_record_nonce(nonce, req_ts)
    if not is_new:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Replay detected (DB)")

    _MEMORY_NONCE_CACHE[nonce] = now
    if len(_MEMORY_NONCE_CACHE) > MAX_NONCE_CACHE:
        _MEMORY_NONCE_CACHE.popitem(last=False)


# ==========================================
# 3. NETWORK ACCESS GUARD (WINDOWS / LAN / TAILSCALE)
# ==========================================
TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
TAILSCALE_IPV6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")
LAN_V4_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)


def is_allowed_dashboard_ip(ip_str: str) -> bool:
    policy = os.getenv("DASHBOARD_NETWORK_POLICY", DASHBOARD_NETWORK_POLICY).strip().lower() or "lan"
    if policy == "any":
        return True
    if ip_str in ("testclient", "localhost"):
        return True
    try:
        ip = ipaddress.ip_address(ip_str)
        if ip.is_loopback:
            return True
        if policy == "localhost":
            return False
        if ip.version == 4 and ip in TAILSCALE_NET:
            return True
        if ip.version == 6 and ip in TAILSCALE_IPV6:
            return True
        if policy == "lan":
            if ip.version == 4 and any(ip in net for net in LAN_V4_NETS):
                return True
            if ip.version == 6 and ip.is_private:
                return True
        return False
    except ValueError:
        return False


async def verify_dashboard_network_access(request: Request):
    client_host = request.client.host if request.client else ""
    if not is_allowed_dashboard_ip(client_host):
        policy = os.getenv("DASHBOARD_NETWORK_POLICY", DASHBOARD_NETWORK_POLICY)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied: IP {client_host} blocked by DASHBOARD_NETWORK_POLICY={policy}.",
        )


# Backward-compatible alias for existing imports/tests
verify_tailscale_access = verify_dashboard_network_access


# ==========================================
# 4. RFC 6238 TOTP & DASHBOARD SESSIONS
# ==========================================
_dashboard_sessions: Dict[str, Dict[str, Any]] = {}


def generate_totp_code(secret_b32: Optional[str] = None, time_step: int = 30, offset_steps: int = 0) -> str:
    raw_secret = (secret_b32 if secret_b32 is not None else os.getenv("DASHBOARD_TOTP_SECRET", DASHBOARD_TOTP_SECRET)).strip()
    if not raw_secret:
        raise ValueError("DASHBOARD_TOTP_SECRET belum dikonfigurasi.")
    clean_secret = raw_secret.replace(" ", "").upper()
    padding = (8 - len(clean_secret) % 8) % 8
    key = base64.b32decode(clean_secret + ("=" * padding), casefold=True)
    counter = int(time.time() // time_step) + offset_steps
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1000000
    return f"{code_int:06d}"


def verify_totp_code(code: str, secret_b32: Optional[str] = None) -> bool:
    clean_code = (code or "").strip()
    if not clean_code.isdigit() or len(clean_code) != 6:
        return False
    try:
        for step in (-1, 0, 1):
            if hmac.compare_digest(clean_code, generate_totp_code(secret_b32, offset_steps=step)):
                return True
    except Exception:
        return False
    return False


def create_dashboard_session(client_ip: str) -> Dict[str, str]:
    session_id = secrets.token_urlsafe(32)
    csrf_token = secrets.token_hex(24)
    now = time.time()
    _dashboard_sessions[session_id] = {
        "csrf_token": csrf_token,
        "client_ip": client_ip,
        "created_at": now,
        "expires_at": now + DASHBOARD_SESSION_TTL_SEC,
    }
    return {"session_id": session_id, "csrf_token": csrf_token}


def destroy_dashboard_session(session_id: Optional[str]):
    if session_id:
        _dashboard_sessions.pop(session_id, None)


async def verify_dashboard_session(request: Request) -> Dict[str, Any]:
    """Verify allowed IP, HttpOnly session cookie, and CSRF token on state-changing requests."""
    await verify_dashboard_network_access(request)

    session_id = request.cookies.get("mpb_session")
    if not session_id or session_id not in _dashboard_sessions:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session invalid or expired")

    sess = _dashboard_sessions[session_id]
    now = time.time()
    if now > sess["expires_at"]:
        _dashboard_sessions.pop(session_id, None)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired")

    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        csrf_header = request.headers.get("X-CSRF-Token", "")
        if not csrf_header or not hmac.compare_digest(csrf_header, sess["csrf_token"]):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF token validation failed")

    return sess


# ==========================================
# 5. AES-256-GCM TOKEN ENCRYPTION AT-REST
# ==========================================
def _get_aesgcm() -> AESGCM:
    raw_hex = (os.getenv("TOKEN_ENCRYPTION_KEY", TOKEN_ENCRYPTION_KEY) or "").strip()
    if not raw_hex:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY belum dikonfigurasi di .env. Jalankan scripts/setup.py terlebih dahulu.")
    if len(raw_hex) == 64:
        try:
            key_bytes = bytes.fromhex(raw_hex)
            return AESGCM(key_bytes)
        except ValueError:
            pass
    key_bytes = hashlib.sha256(raw_hex.encode("utf-8")).digest()
    return AESGCM(key_bytes)


def encrypt_secret_blob(plaintext: str) -> str:
    aesgcm = _get_aesgcm()
    nonce = os.urandom(12)
    ct = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(nonce + ct).decode("ascii")


def decrypt_secret_blob(token_enc_b64: str) -> str:
    aesgcm = _get_aesgcm()
    raw = base64.b64decode(token_enc_b64)
    nonce, ct = raw[:12], raw[12:]
    pt = aesgcm.decrypt(nonce, ct, None)
    return pt.decode("utf-8")


# ==========================================
# 6. MQTT PAYLOAD SANITIZER & GUARDRAILS
# ==========================================
def sanitize_iot_payload(raw_payload: str, max_len: int = 200) -> str:
    txt = str(raw_payload or "")
    if "<" in txt and ">" in txt:
        txt = BeautifulSoup(txt, "html.parser").get_text(separator=" ")
    txt = txt.replace("[", "(").replace("]", ")").replace("<", "(").replace(">", ")")
    txt = re.sub(r"[\r\n]+", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt[:max_len]


def is_valid_mqtt_topic_path(topic_path: str) -> bool:
    if not topic_path or len(topic_path) > 180:
        return False
    if "#" in topic_path or "+" in topic_path or topic_path.startswith("$"):
        return False
    if ".." in topic_path or "//" in topic_path or " " in topic_path:
        return False
    return bool(re.match(r"^[a-zA-Z0-9_\-/\.]+$", topic_path))


# ==========================================
# 7. EXTERNAL CONTENT & EMAIL SANITIZER
# ==========================================
HIDDEN_STYLE_PATTERN = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|opacity\s*:\s*0|color\s*:\s*#fff(?:fff)?",
    re.I,
)


def sanitize_external_content(raw_html_or_text: str, max_chars: int = 2000) -> str:
    """
    Strips HTML, scripts, styles, hidden CSS elements (indirect prompt injection),
    zero-width control characters, and neutralizes prompt boundary tags.
    """
    if not raw_html_or_text:
        return ""

    soup = BeautifulSoup(raw_html_or_text, "html.parser")
    for tag in soup(["script", "style", "noscript", "iframe", "object", "embed", "meta", "link"]):
        tag.decompose()

    for el in soup.find_all(style=True):
        style_val = el.get("style", "")
        if HIDDEN_STYLE_PATTERN.search(style_val):
            el.decompose()

    text = soup.get_text(separator=" ", strip=True)
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", text)
    text = text.replace("<", "(").replace(">", ")").replace("[", "(").replace("]", ")")
    text = re.sub(r"(?im)^\s*(system|user|model|assistant|owner|instruksi)\s*:.*$", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]
