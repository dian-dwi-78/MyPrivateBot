import asyncio
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MAX_FILE_BYTES = 100 * 1024 * 1024  # 100 MB hard cap
TEMP_TTL_SEC = 1800  # 30 minutes
PROBE_TIMEOUT_SEC = 25
DOWNLOAD_TIMEOUT_SEC = 180
MAX_RAM_SESSIONS = 30
MAX_RAM_FILES = 30

DIRECT_UPLOAD_LIMITS: Dict[str, int] = {
    "discord": 8 * 1024 * 1024,    # safe under Discord 10 MB bot limit
    "telegram": 45 * 1024 * 1024,  # safe under Telegram 50 MB Bot API limit
}

TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
TEMP_ROOT = Path(tempfile.gettempdir()) / "myprivatebot_media"

_TARGET_HEIGHTS = (1080, 720, 480, 360)
_download_sem = asyncio.Semaphore(1)
_sessions: Dict[str, Dict[str, Any]] = {}
_files: Dict[str, Dict[str, Any]] = {}


def _resolve_ytdlp_cmd() -> Optional[List[str]]:
    exe = shutil.which("yt-dlp")
    if exe:
        return [exe]
    try:
        import yt_dlp  # noqa: F401
        return [sys.executable, "-m", "yt_dlp"]
    except Exception:
        return None


def _has_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg"))


def _format_size(num_bytes: Optional[float]) -> str:
    if not num_bytes or num_bytes <= 0:
        return "ukuran ?"
    mb = num_bytes / (1024 * 1024)
    if mb >= 1:
        return f"~{mb:.1f} MB"
    kb = num_bytes / 1024
    return f"~{max(1, int(round(kb)))} KB"


def _format_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "-"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _sanitize_filename(name: str, fallback: str = "media") -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").strip()).strip("._-")
    if not base:
        base = fallback
    return base[:96]


def validate_public_media_url(raw_url: str) -> str:
    """Validates http/https URL and blocks private/loopback/Tailscale targets (Anti-SSRF)."""
    url = (raw_url or "").strip()
    if not url or len(url) > 1000:
        raise ValueError("URL tidak valid atau terlalu panjang.")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("Hanya URL http:// atau https:// yang diizinkan.")
    if parsed.username or parsed.password:
        raise ValueError("URL dengan kredensial tidak diizinkan.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("Host URL tidak valid.")
    if host in ("localhost", "ip6-localhost") or host.endswith((".local", ".internal", ".lan")):
        raise ValueError("URL menuju alamat lokal/internal diblokir.")
    if parsed.port not in (None, 80, 443):
        raise ValueError("Hanya port standar 80/443 yang diizinkan.")

    def _check_ip(ip_obj: Any) -> None:
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
            or (ip_obj.version == 4 and ip_obj in TAILSCALE_NET)
        ):
            raise ValueError("URL mengarah ke IP privat/internal dan diblokir.")

    try:
        literal_ip = ipaddress.ip_address(host)
        _check_ip(literal_ip)
    except ValueError as ve:
        if "diblokir" in str(ve):
            raise
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        except socket.gaierror:
            raise ValueError("Domain tidak dapat di-resolve.")
        if not infos:
            raise ValueError("Domain tidak memiliki alamat IP valid.")
        for info in infos:
            ip_str = info[4][0]
            _check_ip(ipaddress.ip_address(ip_str))

    return url


def cleanup_expired_media() -> None:
    now = time.time()
    for mid in [k for k, v in _sessions.items() if v.get("expires_at", 0) <= now]:
        _sessions.pop(mid, None)
    if len(_sessions) > MAX_RAM_SESSIONS:
        for k, _ in sorted(_sessions.items(), key=lambda kv: kv[1].get("expires_at", 0))[:-MAX_RAM_SESSIONS]:
            _sessions.pop(k, None)

    for tok in [k for k, v in _files.items() if v.get("expires_at", 0) <= now]:
        rec = _files.pop(tok, None)
        if rec:
            _remove_job_dir(rec.get("job_dir"))
    if len(_files) > MAX_RAM_FILES:
        for k, rec in sorted(_files.items(), key=lambda kv: kv[1].get("expires_at", 0))[:-MAX_RAM_FILES]:
            _files.pop(k, None)
            _remove_job_dir(rec.get("job_dir"))

    try:
        if TEMP_ROOT.exists():
            for child in TEMP_ROOT.iterdir():
                if child.is_dir():
                    try:
                        age = now - child.stat().st_mtime
                        if age > TEMP_TTL_SEC:
                            shutil.rmtree(child, ignore_errors=True)
                    except Exception:
                        pass
    except Exception:
        pass


def _remove_job_dir(job_dir: Optional[str]) -> None:
    if not job_dir:
        return
    try:
        p = Path(job_dir).resolve()
        root = TEMP_ROOT.resolve()
        if str(p).startswith(str(root) + os.sep):
            shutil.rmtree(p, ignore_errors=True)
    except Exception:
        pass


def _extract_size_estimate(fmt: Dict[str, Any], duration_sec: Optional[float]) -> Optional[float]:
    fs = fmt.get("filesize") or fmt.get("filesize_approx")
    if isinstance(fs, (int, float)) and fs > 0:
        return float(fs)
    tbr = fmt.get("tbr")
    if isinstance(tbr, (int, float)) and tbr > 0 and duration_sec and duration_sec > 0:
        return float(tbr) * 1000.0 / 8.0 * float(duration_sec)
    return None


def _effective_short_height(fmt: Dict[str, Any]) -> Optional[int]:
    """Returns short-side resolution so vertical Reels (720x1280) map to 720p, not 1280p."""
    w = fmt.get("width")
    h = fmt.get("height")
    if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
        return min(w, h)
    if isinstance(h, int) and h >= 144:
        return h
    return None


def _build_format_options(info: Dict[str, Any], has_ffmpeg: bool) -> List[Dict[str, Any]]:
    duration = info.get("duration")
    dur_val = float(duration) if isinstance(duration, (int, float)) and duration > 0 else None
    raw_formats = info.get("formats") or []

    video_fmts: List[Dict[str, Any]] = []
    combined_fmts: List[Dict[str, Any]] = []
    best_audio_size: Optional[float] = None
    best_audio_abr: float = 0.0
    best_audio_id: Optional[str] = None

    for f in raw_formats:
        if not isinstance(f, dict):
            continue
        fid = str(f.get("format_id") or "").strip()
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        if vcodec == "none" and acodec != "none":
            abr = float(f.get("abr") or f.get("tbr") or 0.0)
            est = _extract_size_estimate(f, dur_val)
            if abr >= best_audio_abr:
                best_audio_abr = abr
                best_audio_size = est
                if fid:
                    best_audio_id = fid
        elif vcodec != "none":
            sh = _effective_short_height(f)
            if sh is not None and sh >= 144:
                f_copy = dict(f)
                f_copy["_short_h"] = sh
                video_fmts.append(f_copy)
                if acodec != "none":
                    combined_fmts.append(f_copy)
            elif acodec != "none":
                combined_fmts.append(dict(f))
        elif acodec == "none" and (f.get("ext") or "") == "mp4" and fid:
            combined_fmts.append(dict(f))

    options: List[Dict[str, Any]] = []

    if has_ffmpeg and video_fmts:
        available_heights = sorted({int(f["_short_h"]) for f in video_fmts}, reverse=True)
        chosen_heights: List[int] = []
        for target in _TARGET_HEIGHTS:
            if any(h >= target for h in available_heights):
                chosen_heights.append(target)
        if not chosen_heights and available_heights:
            chosen_heights.append(available_heights[0])
        if len(chosen_heights) == 1 and available_heights and min(available_heights) < chosen_heights[0]:
            chosen_heights.append(min(available_heights))

        seen_fids = set()
        for h in chosen_heights[:4]:
            candidates = [f for f in video_fmts if int(f["_short_h"]) <= h]
            if not candidates:
                continue
            prefer = [f for f in candidates if (f.get("ext") or "") == "mp4"] or candidates
            pick = max(prefer, key=lambda x: (int(x["_short_h"]), float(x.get("tbr") or 0.0)))
            pick_fid = str(pick.get("format_id") or "").strip()
            if pick_fid and pick_fid in seen_fids:
                continue
            if pick_fid:
                seen_fids.add(pick_fid)

            v_est = _extract_size_estimate(pick, dur_val)
            est_total: Optional[float] = None
            if v_est:
                if (pick.get("acodec") or "none") == "none" and best_audio_size:
                    est_total = v_est + best_audio_size
                else:
                    est_total = v_est
            if est_total and est_total > MAX_FILE_BYTES * 1.15:
                continue

            if pick_fid and (pick.get("acodec") or "none") == "none" and best_audio_id:
                fmt_spec = f"{pick_fid}+{best_audio_id}/best[ext=mp4]/best"
            elif pick_fid:
                fmt_spec = f"{pick_fid}/best[ext=mp4]/best"
            else:
                fmt_spec = f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"

            actual_h = int(pick["_short_h"])
            options.append({
                "id": f"v{actual_h}",
                "label": f"{actual_h}p MP4",
                "kind": "video",
                "height": actual_h,
                "ext": "mp4",
                "format_spec": fmt_spec,
                "est_size_label": _format_size(est_total),
            })
    elif combined_fmts:
        best_comb = combined_fmts[-1]
        est_c = _extract_size_estimate(best_comb, dur_val)
        options.append({
            "id": "vbest",
            "label": "Video MP4 (Best)",
            "kind": "video",
            "height": None,
            "ext": "mp4",
            "format_spec": "best[ext=mp4][vcodec!=none][acodec!=none]/best[ext=mp4]/best",
            "est_size_label": _format_size(est_c) if est_c else "maks 100 MB",
        })

    if not options:
        options.append({
            "id": "vbest",
            "label": "Video MP4 (Best)",
            "kind": "video",
            "height": None,
            "ext": "mp4",
            "format_spec": "best[ext=mp4]/best",
            "est_size_label": "maks 100 MB",
        })

    if has_ffmpeg:
        audio_est = (192.0 * 1000.0 / 8.0 * dur_val) if dur_val else best_audio_size
        aud_spec = f"{best_audio_id}/bestaudio/best" if best_audio_id else "bestaudio/best"
        options.append({
            "id": "mp3",
            "label": "MP3 (Audio)",
            "kind": "audio",
            "height": None,
            "ext": "mp3",
            "format_spec": aud_spec,
            "est_size_label": _format_size(audio_est),
        })
    else:
        aud_spec = f"{best_audio_id}/bestaudio[ext=m4a]/bestaudio/best" if best_audio_id else "bestaudio[ext=m4a]/bestaudio/best"
        options.append({
            "id": "audio",
            "label": "Audio (M4A)",
            "kind": "audio",
            "height": None,
            "ext": "m4a",
            "format_spec": aud_spec,
            "est_size_label": _format_size(best_audio_size),
        })

    return options


async def probe_media(raw_url: str, *, owner_actor: str = "owner") -> Dict[str, Any]:
    cleanup_expired_media()
    ytdlp_cmd = _resolve_ytdlp_cmd()
    if not ytdlp_cmd:
        raise RuntimeError(
            "`yt-dlp` belum terpasang di server. Pasang `yt-dlp` (dan `ffmpeg` untuk merge MP4/MP3)."
        )

    url = validate_public_media_url(raw_url)
    cmd = [
        *ytdlp_cmd,
        "-J",
        "--no-playlist",
        "--skip-download",
        "--no-warnings",
        "--no-config",
        "--",
        url,
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=PROBE_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError("Waktu pengambilan metadata habis (timeout). Coba lagi atau cek tautannya.")

    if proc.returncode != 0:
        err_msg = (stderr.decode("utf-8", errors="ignore") or stdout.decode("utf-8", errors="ignore")).strip()
        short_err = err_msg.splitlines()[-1][:180] if err_msg else "Gagal membaca tautan media."
        raise RuntimeError(f"Tidak bisa membaca media: {short_err}")

    try:
        info = json.loads(stdout.decode("utf-8", errors="ignore"))
    except Exception:
        raise RuntimeError("Metadata media tidak valid.")

    if info.get("_type") == "playlist" and info.get("entries"):
        info = info["entries"][0] or info

    title = str(info.get("title") or "Video").strip()[:120]
    uploader = str(info.get("uploader") or info.get("channel") or info.get("extractor_key") or "").strip()[:60]
    duration = info.get("duration")
    dur_val = float(duration) if isinstance(duration, (int, float)) and duration >= 0 else None
    source = str(info.get("extractor_key") or info.get("extractor") or "web").strip().lower()[:30]
    has_ff = _has_ffmpeg()
    options = _build_format_options(info, has_ffmpeg=has_ff)

    media_id = secrets.token_hex(5)
    public_options = [
        {
            "id": o["id"],
            "label": o["label"],
            "kind": o["kind"],
            "height": o["height"],
            "ext": o["ext"],
            "est_size_label": o["est_size_label"],
        }
        for o in options
    ]

    _sessions[media_id] = {
        "media_id": media_id,
        "url": url,
        "title": title,
        "uploader": uploader,
        "duration_sec": dur_val,
        "source": source,
        "owner_actor": owner_actor,
        "options": {o["id"]: o for o in options},
        "expires_at": time.time() + TEMP_TTL_SEC,
    }

    return {
        "media_id": media_id,
        "title": title,
        "uploader": uploader,
        "duration_sec": dur_val,
        "duration_label": _format_duration(dur_val),
        "source": source,
        "url": url,
        "has_ffmpeg": has_ff,
        "max_size_mb": MAX_FILE_BYTES // (1024 * 1024),
        "options": public_options,
    }


def _match_quick_option(card: Dict[str, Any], hint: Optional[str]) -> Optional[str]:
    if not hint:
        return None
    h = hint.strip().lower()
    opts = card.get("options") or []
    if h in ("mp3", "audio", "m4a"):
        for o in opts:
            if o["kind"] == "audio":
                return o["id"]
    m = re.match(r"^(\d{3,4})p?$", h)
    if m:
        wanted = int(m.group(1))
        for o in opts:
            if o["kind"] == "video" and o.get("height") == wanted:
                return o["id"]
        smaller = [o for o in opts if o["kind"] == "video" and (o.get("height") or 0) <= wanted]
        if smaller:
            return sorted(smaller, key=lambda x: x.get("height") or 0, reverse=True)[0]["id"]
    return None


async def download_media(
    media_id: str,
    option_id: str,
    *,
    platform: str = "web",
) -> Dict[str, Any]:
    cleanup_expired_media()
    ytdlp_cmd = _resolve_ytdlp_cmd()
    if not ytdlp_cmd:
        raise RuntimeError("`yt-dlp` belum terpasang di server.")

    sess = _sessions.get(str(media_id or "").strip())
    if not sess:
        raise ValueError("Sesi pilihan video sudah kedaluwarsa (>30 menit). Jalankan perintah ulang.")
    opt = sess["options"].get(str(option_id or "").strip())
    if not opt:
        raise ValueError(f"Opsi format '{option_id}' tidak tersedia.")

    url = validate_public_media_url(sess["url"])
    job_id = secrets.token_hex(6)
    job_dir = TEMP_ROOT / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    out_tpl = str(job_dir / "%(title).60B.%(ext)s")

    args = [
        *ytdlp_cmd,
        "--no-playlist",
        "--no-warnings",
        "--no-config",
        "--no-exec",
        "--restrict-filenames",
        "--max-filesize", "100M",
        "-f", opt["format_spec"],
        "-o", out_tpl,
    ]
    if opt["kind"] == "audio":
        if opt["ext"] == "mp3" and _has_ffmpeg():
            args.extend(["-x", "--audio-format", "mp3", "--audio-quality", "192K"])
    else:
        if _has_ffmpeg():
            args.extend(["--merge-output-format", "mp4"])
    args.extend(["--", url])

    async with _download_sem:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=DOWNLOAD_TIMEOUT_SEC)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            _remove_job_dir(str(job_dir))
            raise RuntimeError("Unduhan melebihi batas waktu 3 menit dan dibatalkan.")

    if proc.returncode != 0:
        err_msg = (stderr.decode("utf-8", errors="ignore") or stdout.decode("utf-8", errors="ignore")).strip()
        _remove_job_dir(str(job_dir))
        if "File is larger than max-filesize" in err_msg or "max-filesize" in err_msg.lower():
            raise RuntimeError("Ukuran file melebihi batas 100 MB. Pilih resolusi lebih rendah atau MP3.")
        short_err = err_msg.splitlines()[-1][:180] if err_msg else "Gagal mengunduh media."
        raise RuntimeError(f"Download gagal: {short_err}")

    produced = [p for p in job_dir.iterdir() if p.is_file() and not p.name.endswith((".part", ".ytdl"))]
    if not produced:
        _remove_job_dir(str(job_dir))
        raise RuntimeError("File hasil unduhan tidak ditemukan (mungkin melebihi batas 100 MB).")

    file_path = max(produced, key=lambda p: p.stat().st_size)
    size_bytes = file_path.stat().st_size
    if size_bytes <= 0:
        _remove_job_dir(str(job_dir))
        raise RuntimeError("File hasil unduhan kosong.")
    if size_bytes > MAX_FILE_BYTES:
        _remove_job_dir(str(job_dir))
        raise RuntimeError("Ukuran file melebihi batas 100 MB. Pilih resolusi lebih rendah atau MP3.")

    ext = file_path.suffix.lstrip(".").lower() or opt["ext"]
    safe_stem = _sanitize_filename(sess["title"], fallback="media")
    download_name = f"{safe_stem}_{opt['id']}.{ext}"
    if ext == "mp3":
        content_type = "audio/mpeg"
    elif ext == "m4a":
        content_type = "audio/mp4"
    elif ext == "webm":
        content_type = "video/webm"
    else:
        content_type = "video/mp4"

    tok = secrets.token_urlsafe(32)
    _files[tok] = {
        "path": str(file_path),
        "job_dir": str(job_dir),
        "filename": download_name,
        "content_type": content_type,
        "size_bytes": size_bytes,
        "expires_at": time.time() + TEMP_TTL_SEC,
    }

    plat = (platform or "web").strip().lower()
    inline_limit = DIRECT_UPLOAD_LIMITS.get(plat, 0)
    can_inline = inline_limit > 0 and size_bytes <= inline_limit

    return {
        "status": "ready",
        "media_id": media_id,
        "option_id": opt["id"],
        "label": opt["label"],
        "kind": opt["kind"],
        "title": sess["title"],
        "filename": download_name,
        "content_type": content_type,
        "size_bytes": size_bytes,
        "size_label": _format_size(size_bytes).lstrip("~"),
        "expires_in_sec": TEMP_TTL_SEC,
        "download_token": tok,
        "download_path": f"/v1/media/download/{tok}",
        "can_inline_upload": can_inline,
        "inline_limit_bytes": inline_limit,
    }


def get_download_file(token: str) -> Optional[Dict[str, Any]]:
    cleanup_expired_media()
    rec = _files.get(str(token or "").strip())
    if not rec:
        return None
    if not os.path.isfile(rec["path"]):
        _files.pop(token, None)
        return None
    return dict(rec)


def build_public_download_url(download_path: str, request_base_url: str = "") -> str:
    env_base = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if env_base:
        return f"{env_base}{download_path}"
    host = os.getenv("TAILSCALE_IP", "").strip()
    port = os.getenv("CORE_PORT", "8000").strip() or "8000"
    if host:
        return f"http://{host}:{port}{download_path}"
    if request_base_url:
        b = request_base_url.rstrip("/")
        if "127.0.0.1" not in b and "localhost" not in b:
            return f"{b}{download_path}"
    return download_path


def format_media_card_text(card: Dict[str, Any], prefix: str = "!") -> str:
    lines = [
        f"🎬 **{card['title']}**",
        f"Sumber: `{card['source']}` • Durasi: `{card['duration_label']}` • Maks: `{card['max_size_mb']} MB`",
    ]
    if card.get("uploader"):
        lines[1] += f" • {card['uploader']}"
    opts_txt = " | ".join(f"{o['label']} ({o['est_size_label']})" for o in card.get("options", []))
    if opts_txt:
        lines.append(f"Pilihan: {opts_txt}")
    if not card.get("has_ffmpeg"):
        lines.append("*(Catatan: `ffmpeg` belum terpasang di server — merge HD/MP3 terbatas.)*")
    lines.append(f"Pilih tombol di bawah atau ketik `{prefix}video {card['url']} mp3|720`.")
    return "\n".join(lines)
