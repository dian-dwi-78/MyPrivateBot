import datetime
import io
import logging
import sys
import threading
from collections import deque
from typing import Any, Deque, Dict, List


_LOG_LOCK = threading.Lock()
_LOG_ENTRIES: Deque[Dict[str, Any]] = deque(maxlen=1500)
_SEQ_COUNTER = 0
_INSTALLED = False


def _classify_level(message: str, default_level: str = "INFO") -> str:
    low = message.lower()
    if (
        "traceback (most recent call last)" in low
        or "error:" in low
        or "clienterror" in low
        or "runtimeerror" in low
        or "permission_denied" in low
        or "critical:" in low
        or "exception" in low
        or " 500 " in low
        or " 403 " in low
    ):
        return "ERROR"
    if (
        "warn" in low
        or "fallback" in low
        or " 429 " in low
        or " 404 " in low
        or " 401 " in low
    ):
        return "WARN"
    return default_level


def append_log(message: str, level: str = "INFO", source: str = "core") -> None:
    global _SEQ_COUNTER
    clean = (message or "").rstrip("\r\n")
    if not clean:
        return
    resolved = level.upper() if level and level.upper() != "INFO" else _classify_level(clean, "INFO")
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    with _LOG_LOCK:
        _SEQ_COUNTER += 1
        _LOG_ENTRIES.append({
            "id": _SEQ_COUNTER,
            "ts": ts,
            "level": resolved,
            "source": source,
            "message": clean[:2000],
        })


class _StreamTee(io.TextIOBase):
    """Mirrors writes to the original stdout/stderr stream and captures lines."""

    def __init__(self, original: Any, default_level: str, source: str):
        self._original = original
        self._default_level = default_level
        self._source = source
        self._buf = ""

    def write(self, s: str) -> int:
        if not isinstance(s, str):
            s = str(s)
        try:
            self._original.write(s)
        except Exception:
            pass
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                append_log(line, level=self._default_level, source=self._source)
        return len(s)

    def flush(self) -> None:
        if self._buf.strip():
            append_log(self._buf, level=self._default_level, source=self._source)
            self._buf = ""
        try:
            self._original.flush()
        except Exception:
            pass

    def isatty(self) -> bool:
        return getattr(self._original, "isatty", lambda: False)()

    def fileno(self) -> int:
        return self._original.fileno()


class _RingLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            lvl = "ERROR" if record.levelno >= logging.ERROR else ("WARN" if record.levelno >= logging.WARNING else "INFO")
            append_log(msg, level=lvl, source=record.name or "uvicorn")
        except Exception:
            pass


def install_log_capture() -> None:
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True

    if not isinstance(sys.stdout, _StreamTee):
        sys.stdout = _StreamTee(sys.stdout, "INFO", "stdout")
    if not isinstance(sys.stderr, _StreamTee):
        sys.stderr = _StreamTee(sys.stderr, "INFO", "stderr")

    handler = _RingLogHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    root_logger = logging.getLogger()
    root_logger.addHandler(handler)


def get_logs(level: str = "all", limit: int = 200, q: str = "") -> List[Dict[str, Any]]:
    lvl_filter = (level or "all").strip().lower()
    query = (q or "").strip().lower()
    lim = max(1, min(int(limit), 1000))
    with _LOG_LOCK:
        items = list(_LOG_ENTRIES)

    filtered: List[Dict[str, Any]] = []
    for item in items:
        if lvl_filter in ("error", "errors") and item["level"] != "ERROR":
            continue
        if lvl_filter in ("warn", "warnings", "alerts") and item["level"] not in ("ERROR", "WARN"):
            continue
        if query and query not in item["message"].lower() and query not in item["source"].lower():
            continue
        filtered.append(item)
    return filtered[-lim:]


def get_log_counts() -> Dict[str, int]:
    with _LOG_LOCK:
        items = list(_LOG_ENTRIES)
    errors = sum(1 for it in items if it["level"] == "ERROR")
    warns = sum(1 for it in items if it["level"] == "WARN")
    return {"total": len(items), "errors": errors, "warns": warns}


def clear_logs() -> None:
    with _LOG_LOCK:
        _LOG_ENTRIES.clear()
