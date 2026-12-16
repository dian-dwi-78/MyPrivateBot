import os
import datetime
import re
import subprocess
from typing import Dict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, ".env")
load_dotenv(ENV_PATH)


def upsert_env_keys(updates: Dict[str, str], env_path: str = ENV_PATH) -> None:
    """Updates or appends KEY=VALUE pairs in .env while preserving comments and unrelated keys."""
    clean_updates: Dict[str, str] = {}
    for k, v in updates.items():
        key = re.sub(r"[^A-Za-z0-9_]", "", str(k).strip())
        if not key:
            continue
        val = str(v if v is not None else "").replace("\r", " ").replace("\n", " ").strip()
        clean_updates[key] = val

    existing_lines: list[str] = []
    if os.path.isfile(env_path):
        with open(env_path, "r", encoding="utf-8", errors="replace") as f:
            existing_lines = f.read().splitlines()

    seen = set()
    out_lines: list[str] = []
    for line in existing_lines:
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if m and m.group(1) in clean_updates:
            key = m.group(1)
            out_lines.append(f"{key}={clean_updates[key]}")
            seen.add(key)
        else:
            out_lines.append(line)

    for key, val in clean_updates.items():
        if key not in seen:
            out_lines.append(f"{key}={val}")

    with open(env_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out_lines) + "\n")

    for key, val in clean_updates.items():
        os.environ[key] = val


def get_build() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=BASE_DIR,
            stderr=subprocess.DEVNULL,
        ).decode().strip()
    except Exception:
        return "v1.0-mpb"


BUILD = get_build()

# Branding & Owner Identity (User-Configurable via .env)
BOT_NAME = os.getenv("BOT_NAME", "MyPrivateBot").strip() or "MyPrivateBot"
OWNER_NAME = os.getenv("OWNER_NAME", "Owner").strip() or "Owner"
GLOBAL_OWNER_ID = os.getenv("GLOBAL_OWNER_ID", "owner_default").strip() or "owner_default"
DISCORD_OWNER_ID = os.getenv("DISCORD_OWNER_ID", "").strip()
TELEGRAM_OWNER_ID = os.getenv("TELEGRAM_OWNER_ID", "").strip()

# Credentials & Security
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODELS = [
    m.strip()
    for m in os.getenv(
        "GEMINI_FALLBACK_MODELS",
        "gemini-2.5-flash-lite,gemini-2.5-flash,gemini-2.0-flash",
    ).split(",")
    if m.strip()
]
GEMINI_AUTO_FALLBACK = os.getenv("GEMINI_AUTO_FALLBACK", "1") == "1"

BUILTIN_GEMINI_MODELS = [
    {
        "id": "gemini-3.5-flash-lite",
        "label": "Gemini 3.5 Flash-Lite",
        "tier": "Free / Primary",
        "description": "Model utama super cepat untuk chat harian & respons singkat.",
    },
    {
        "id": "gemini-2.5-flash-lite",
        "label": "Gemini 2.5 Flash-Lite",
        "tier": "Free Tier",
        "description": "Model ringan dengan latensi rendah & kuota free tier lega.",
    },
    {
        "id": "gemini-2.5-flash",
        "label": "Gemini 2.5 Flash",
        "tier": "Free Tier",
        "description": "Model seimbang untuk penalaran, ringkasan, dan tool calling.",
    },
    {
        "id": "gemini-2.0-flash",
        "label": "Gemini 2.0 Flash",
        "tier": "Free Tier",
        "description": "Cadangan stabil untuk ketersediaan lintas region & free tier.",
    },
    {
        "id": "gemini-2.5-pro",
        "label": "Gemini 2.5 Pro",
        "tier": "Pro / Reasoning",
        "description": "Penalaran mendalam & coding kompleks (bergantung kuota akun).",
    },
    {
        "id": "gemini-3.1-pro-preview",
        "label": "Gemini 3.1 Pro Preview",
        "tier": "Frontier Reasoning",
        "description": "Model preview dengan penalaran frontier.",
    },
    {
        "id": "gemini-3.1-flash-lite-preview",
        "label": "Gemini 3.1 Flash-Lite Preview",
        "tier": "Fast Preview",
        "description": "Preview model cepat & ringan generasi terbaru.",
    },
]

ADAPTER_SERVICE_TOKEN = os.getenv("ADAPTER_SERVICE_TOKEN", "").strip()
ADAPTER_SHARED_SECRET = os.getenv("ADAPTER_SHARED_SECRET", "").strip()
MOBILE_API_TOKEN = os.getenv("MOBILE_API_TOKEN", "").strip()
MOBILE_CLIENT_ID = os.getenv("MOBILE_CLIENT_ID", "android-mobile").strip() or "android-mobile"
DASHBOARD_TOTP_SECRET = os.getenv("DASHBOARD_TOTP_SECRET", "").strip()
DASHBOARD_SESSION_TTL_SEC = int(os.getenv("DASHBOARD_SESSION_TTL_SEC", "3600"))
DASHBOARD_NETWORK_POLICY = os.getenv("DASHBOARD_NETWORK_POLICY", "lan").strip().lower() or "lan"

# Network & Storage
CORE_HOST = os.getenv("CORE_HOST", "127.0.0.1").strip() or "127.0.0.1"
CORE_PORT = int(os.getenv("CORE_PORT", "8000"))
DB_PATH = os.path.join(BASE_DIR, os.getenv("DB_PATH", "myprivatebot.db").strip() or "myprivatebot.db")

# Timezone & Localization
BOT_TIMEZONE = os.getenv("BOT_TIMEZONE", "Asia/Jakarta").strip() or "Asia/Jakarta"
try:
    LOCAL_TZ = ZoneInfo(BOT_TIMEZONE)
except ZoneInfoNotFoundError:
    LOCAL_TZ = datetime.timezone.utc
TZ_LABEL = os.getenv("BOT_TZ_LABEL", BOT_TIMEZONE.split("/")[-1].replace("_", " ")).strip() or "Local"

# Bot Parameters
PREFIX = os.getenv("COMMAND_PREFIX", "!").strip() or "!"

# Owner Limits
OWNER_HISTORY_LIMIT = 10
OWNER_SHORT_TOKENS = 256
OWNER_DETAIL_TOKENS = 1500
OWNER_LONG_INPUT_CHARS = 300
PROACTIVE_MAX_TOKENS = 200

# Stranger Limits
STRANGER_HISTORY_LIMIT = 2
STRANGER_MAX_INPUT_CHARS = 400
STRANGER_MAX_OUTPUT_TOKENS = 160
STRANGER_MAX_REPLY_CHARS = 300
STRANGER_COOLDOWN_SEC = int(os.getenv("STRANGER_COOLDOWN_SEC", "8"))

# Proactive Thresholds
JEALOUSY_THRESHOLD_HOURS = int(os.getenv("IDLE_CHECKIN_HOURS", "6"))

# Code-as-file Settings
MIN_CODE_LINES = 8
LANG_EXT = {
    "python": "py", "py": "py",
    "cpp": "cpp", "c": "c",
    "javascript": "js", "js": "js",
    "typescript": "ts", "ts": "ts",
    "html": "html", "css": "css",
    "bash": "sh", "sh": "sh", "shell": "sh",
    "powershell": "ps1", "ps1": "ps1",
    "json": "json", "yaml": "yml", "yml": "yml",
    "arduino": "ino", "ino": "ino",
    "sql": "sql", "kotlin": "kt", "java": "java",
    "rust": "rs", "go": "go", "markdown": "md",
}

# Encryption & Google Workspace OAuth2 (Optional)
TOKEN_ENCRYPTION_KEY = os.getenv("TOKEN_ENCRYPTION_KEY", "").strip()
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.getenv(
    "GOOGLE_REDIRECT_URI",
    f"http://{CORE_HOST}:{CORE_PORT}/v1/dashboard/integrations/google/callback",
)
GOOGLE_ALLOWED_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar.events",
]

# Agent & Feature Configuration
AGENT_MAX_STEPS = 5
FEATURE_SCHEDULE_V2 = os.getenv("FEATURE_SCHEDULE_V2", "1") == "1"
FEATURE_FINANCE = os.getenv("FEATURE_FINANCE", "1") == "1"
MPB_MANAGED_ADAPTERS = os.getenv("MPB_MANAGED_ADAPTERS", "0") == "1"
