"""Interactive UI Sandbox parser, safety validator, and double-iframe document builder (<ui-widget>)."""

import html as _html
import re
import secrets
from typing import Any, Dict, List, Optional, Tuple

UI_MAX_BYTES = 512 * 1024
UI_MIN_HEIGHT = 120
UI_MAX_HEIGHT = 1400
UI_DEFAULT_HEIGHT = 360
UI_SEND_MAX_BYTES = 16384

SUPPORTED_UI_PLATFORMS = {"web", "mobile"}

MARKER_PREFIX = "[[UI_WIDGET:"
MARKER_RE = re.compile(r"\[\[(?:UI_WIDGET|YUNO_UI):(ui_[a-f0-9]+)\|([^|\]]*)\|(\d+)\]\]")

_UI_BLOCK_RE = re.compile(
    r"(?:```[a-zA-Z0-9_-]*\s*\n)?<(ui-widget|yuno-ui)\b([^>]*)>([\s\S]*?)</\1>(?:\s*\n```)?",
    re.I,
)
_ATTR_RE = re.compile(
    r'([a-zA-Z_:][a-zA-Z0-9_.:-]*)(?:\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s"\'>]+)))?'
)

_EXTERNAL_RESOURCE_PATTERNS = (
    re.compile(r"<script\b[^>]*\bsrc\s*=", re.I),
    re.compile(r"<link\b[^>]*\bhref\s*=", re.I),
    re.compile(r"@import\s+(?:url\s*\(\s*)?[\"']?\s*(?:https?:|//)", re.I),
    re.compile(r"<img\b[^>]*\bsrc\s*=\s*[\"']?\s*(?:https?:|//)", re.I),
    re.compile(r"<(?:iframe|object|embed|frame|base)\b", re.I),
    re.compile(r"<form\b[^>]*\baction\s*=", re.I),
    re.compile(r"\b(?:href|src)\s*=\s*[\"']?\s*javascript:", re.I),
)

UI_CONTENT_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob:; "
    "font-src data:; "
    "media-src data: blob:; "
    "connect-src 'none'; "
    "frame-src 'none'; "
    "worker-src 'none'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none'"
)

UI_SHELL_CSP = (
    "default-src 'none'; "
    "script-src 'unsafe-inline'; "
    "style-src 'unsafe-inline'; "
    "frame-src about:; "
    "connect-src 'none'; "
    "worker-src 'none'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none'"
)

UI_WIDGET_PROMPT_INSTRUCTIONS = """
[WIDGET UI INTERAKTIF (<ui-widget>) — KHUSUS WEB & ANDROID]
- Jika informasi jauh lebih jelas jika disajikan sebagai komponen visual/interaktif (mis. grafik/ringkasan keuangan, panel tombol kontrol cepat IoT, simulator/kalkulator, tabel filter, checklist interaktif, atau form pilihan cepat), kamu BOLEH menyisipkan blok HTML self-contained tepat seperti format:
<ui-widget title="Judul Singkat" height="360">
<style>...</style>
<div>...</div>
<script>...</script>
</ui-widget>
- ATURAN KETAT `<ui-widget>`:
  1. DILARANG membungkus `<ui-widget>` dengan markdown code block (```). Tulis tag `<ui-widget>` langsung bersama narasi singkatmu.
  2. DILARANG memuat script/CSS/gambar/font dari URL eksternal (`<script src=...>`, `<link href=...>`, `@import`, `<img src="https://...">`, `fetch()`, atau `<iframe>`). Semua CSS, JS, dan SVG harus inline 100% di dalam blok.
  3. Untuk tombol aksi di dalam widget yang memicu asisten bekerja (mis. menyalakan/mematikan IoT, catat transaksi, buat pengingat, kirim email), panggil `window.assistant.sendMessage("perintah natural")` langsung di handler `onclick` tombol (wajib dari klik user nyata). Interaksi lokal seperti tab, filter, kalkulasi, atau toggle tampilan cukup di-handle oleh JS lokal tanpa `sendMessage`.
  4. Gunakan CSS variable tema yang sudah tersedia: `var(--bg)`, `var(--surface)`, `var(--fg)`, `var(--muted)`, `var(--border)`, `var(--accent)`, `var(--ok)`, `var(--warn)`, `var(--danger)`, `var(--font-sans)`, `var(--font-mono)`. Jangan buat layout terlalu tinggi dan tetap responsif untuk layar HP sempit (`width: 100%`).
  5. Untuk obrolan santai/emosional biasa, JANGAN memaksa memunculkan `<ui-widget>`; balaslah sebagai chat manusia biasa.
"""


def _parse_attrs(attr_str: str) -> Dict[str, Any]:
    title = "Widget Interaktif"
    height = UI_DEFAULT_HEIGHT
    for m in _ATTR_RE.finditer(attr_str or ""):
        key = (m.group(1) or "").strip().lower()
        val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else (m.group(4) or ""))
        if key == "title":
            decoded = re.sub(r"[|\[\]\r\n]+", " ", _html.unescape(val)).strip()[:200]
            if decoded:
                title = decoded
        elif key == "height":
            try:
                h_int = int(float(val.strip().rstrip("px")))
                height = max(UI_MIN_HEIGHT, min(h_int, UI_MAX_HEIGHT))
            except Exception:
                pass
    return {"title": title, "height": height}


def find_external_resource_violation(html_body: str) -> Optional[str]:
    src = html_body or ""
    for pat in _EXTERNAL_RESOURCE_PATTERNS:
        if pat.search(src):
            return f"Widget UI ditolak karena mencoba memuat resource eksternal atau tag terlarang ({pat.pattern})."
    return None


def make_ui_marker(widget_id: str, title: str, height: int) -> str:
    safe_title = re.sub(r"[|\[\]\r\n]+", " ", (title or "Widget Interaktif")).strip()[:160] or "Widget Interaktif"
    h_val = max(UI_MIN_HEIGHT, min(int(height or UI_DEFAULT_HEIGHT), UI_MAX_HEIGHT))
    return f"{MARKER_PREFIX}{widget_id}|{safe_title}|{h_val}]]"


def replace_ui_markers_for_llm_history(text: str) -> str:
    """Replace widget markers with short semantic notes so full HTML never bloats LLM history."""
    if not text:
        return text
    if "[[UI_WIDGET:" in text or "[[YUNO_UI:" in text:
        text = MARKER_RE.sub(lambda m: f"[Widget UI '{m.group(2)}' telah ditampilkan ke pengguna]", text)
    low = text.lower()
    if "<ui-widget" in low or "<yuno-ui" in low:
        text = _UI_BLOCK_RE.sub(
            lambda m: f"[Widget UI '{_parse_attrs(m.group(2))['title']}' telah ditampilkan ke pengguna]",
            text,
        )
    return text


def strip_ui_for_non_supporting_platform(text: str) -> str:
    """Convert any stray <ui-widget> / <yuno-ui> block or marker into a safe plain-text fallback."""
    if not text:
        return text

    def _repl_tag(m: re.Match) -> str:
        attrs = _parse_attrs(m.group(2))
        return f'[Widget interaktif "{attrs["title"]}" tersedia di Web Dashboard / Aplikasi Android]'

    out = _UI_BLOCK_RE.sub(_repl_tag, text)
    out = MARKER_RE.sub(
        lambda m: f'[Widget interaktif "{m.group(2)}" tersedia di Web Dashboard / Aplikasi Android]',
        out,
    )
    return out.strip()


def strip_ui_markers_for_speech(text: str) -> str:
    """Strip widget markers and raw tags before TTS output."""
    if not text:
        return text
    txt = re.sub(r"\[\[(?:UI_WIDGET|YUNO_UI):[^\]]*\]\]", " ", text)
    txt = re.sub(r"<(ui-widget|yuno-ui)\b[^>]*>[\s\S]*?</\1>", " ", txt, flags=re.I)
    return txt


def extract_ui_widgets(raw_text: str) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Extract valid <ui-widget> (and legacy <yuno-ui>) blocks from raw LLM reply text.
    Returns (text_with_markers, extracted_widgets_list).
    """
    src = str(raw_text or "")
    low = src.lower()
    if "<ui-widget" not in low and "<yuno-ui" not in low:
        return src, []

    widgets: List[Dict[str, Any]] = []
    out_parts: List[str] = []
    last = 0

    for m in _UI_BLOCK_RE.finditer(src):
        out_parts.append(src[last:m.start()])
        last = m.end()

        attrs = _parse_attrs(m.group(2))
        body = (m.group(3) or "").strip()

        if not body or not re.search(r"<[a-zA-Z]", body):
            out_parts.append(m.group(0))
            continue

        body_bytes = len(body.encode("utf-8"))
        if body_bytes > UI_MAX_BYTES:
            out_parts.append(f"\n[Widget UI '{attrs['title']}' ditolak: ukuran melebihi batas {UI_MAX_BYTES // 1024} KB]\n")
            continue

        violation = find_external_resource_violation(body)
        if violation:
            out_parts.append(f"\n[Widget UI '{attrs['title']}' diblokir: {violation}]\n")
            continue

        wid = "ui_" + secrets.token_hex(6)
        widgets.append({
            "widget_id": wid,
            "title": attrs["title"],
            "height": attrs["height"],
            "html": body,
            "content_bytes": body_bytes,
        })
        out_parts.append("\n" + make_ui_marker(wid, attrs["title"], attrs["height"]) + "\n")

    out_parts.append(src[last:])
    combined = re.sub(r"\n{3,}", "\n\n", "".join(out_parts)).strip()
    return combined, widgets


# Compatibility alias
extract_yuno_uis = extract_ui_widgets


def _extract_html_fragments(raw_html: str) -> Tuple[str, str]:
    """Extract inline styles from <head> and body content if LLM emitted a full HTML skeleton."""
    src = (raw_html or "").strip()
    head_styles = ""
    head_m = re.search(r"<head\b[^>]*>([\s\S]*?)</head>", src, re.I)
    if head_m:
        styles = re.findall(r"<style\b[^>]*>[\s\S]*?</style>", head_m.group(1), re.I)
        head_styles = "\n".join(styles)
    body_m = re.search(r"<body\b[^>]*>([\s\S]*?)</body>", src, re.I)
    if body_m:
        body_html = body_m.group(1).strip()
        return head_styles, body_html
    cleaned = re.sub(r"<!DOCTYPE[^>]*>", "", src, flags=re.I)
    cleaned = re.sub(r"</?(?:html|head)\b[^>]*>", "", cleaned, flags=re.I)
    return head_styles, cleaned.strip()


def _theme_css_vars(theme: str) -> str:
    if (theme or "").strip().lower() == "light":
        return """
    :root {
      color-scheme: light;
      --bg: #f4f8fa;
      --surface: #ffffff;
      --surface-2: #e9f2f5;
      --fg: #0f172a;
      --muted: #475569;
      --border: rgba(15, 23, 42, 0.14);
      --accent: #06b6d4;
      --accent-fg: #042f2e;
      --ok: #15803d;
      --warn: #b45309;
      --danger: #b91c1c;
      --font-sans: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
      --font-mono: ui-monospace, 'Cascadia Code', monospace;
    }"""
    return """
    :root {
      color-scheme: dark;
      --bg: #0b1116;
      --surface: #111b22;
      --surface-2: #182630;
      --fg: #e6f4f8;
      --muted: #8eaab8;
      --border: rgba(34, 211, 238, 0.18);
      --accent: #22d3ee;
      --accent-fg: #042f2e;
      --ok: #4ade80;
      --warn: #fbbf24;
      --danger: #f87171;
      --font-sans: system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif;
      --font-mono: ui-monospace, 'Cascadia Code', monospace;
    }"""


def build_inner_widget_html(
    raw_html: str,
    theme: str = "dark",
    allow_send: bool = True,
) -> str:
    head_styles, body_html = _extract_html_fragments(raw_html)
    css_vars = _theme_css_vars(theme)
    allow_send_js = "true" if allow_send else "false"

    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta http-equiv="Content-Security-Policy" content="{UI_CONTENT_CSP}" />
  <style>
{css_vars}
    *, *::before, *::after {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      background: transparent;
      color: var(--fg);
      font-family: var(--font-sans);
      font-size: 13.5px;
      line-height: 1.48;
      overflow-x: hidden;
    }}
    #ui-widget-root {{
      padding: 12px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      width: 100%;
    }}
    :where(button) {{
      background: var(--surface-2);
      color: var(--fg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 6px 12px;
      font: inherit;
      font-weight: 500;
      cursor: pointer;
      transition: opacity 0.15s ease, transform 0.08s ease;
    }}
    :where(button):hover {{ opacity: 0.9; }}
    :where(button):active {{ transform: scale(0.98); }}
    :where(button.primary, button[data-primary]) {{
      background: var(--accent);
      color: var(--accent-fg);
      border-color: transparent;
      font-weight: 600;
    }}
    :where(input, select, textarea) {{
      background: var(--bg);
      color: var(--fg);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 6px 10px;
      font: inherit;
    }}
    :where(table) {{
      width: 100%;
      border-collapse: collapse;
      font-size: 12.5px;
    }}
    :where(th, td) {{
      text-align: left;
      padding: 6px 8px;
      border-bottom: 1px solid var(--border);
    }}
    :where(th) {{ color: var(--muted); font-weight: 600; }}
    ::-webkit-scrollbar {{ width: 5px; height: 5px; }}
    ::-webkit-scrollbar-thumb {{ background: var(--border); border-radius: 99px; }}
  </style>
  {head_styles}
  <script>
    (() => {{
      const parentWin = window.parent;
      const sendPortMsg = MessagePort.prototype.postMessage;
      const sendParentMsg = parentWin ? parentWin.postMessage.bind(parentWin) : () => {{}};
      const MAX_BYTES = {UI_SEND_MAX_BYTES};
      const MIN_H = {UI_MIN_HEIGHT};
      const MAX_H = {UI_MAX_HEIGHT};
      const ALLOW_SEND = {allow_send_js};
      let messagePort = null;
      let clickEvent = null;
      let clickUsed = false;

      function stopMsg(ev) {{
        ev.stopImmediatePropagation();
      }}

      window.addEventListener("message", (ev) => {{
        if (ev.source === parentWin && ev.origin === "null" && ev.data && ev.data.type === "assistant:ui-port" && ev.ports && ev.ports[0]) {{
          stopMsg(ev);
          if (!messagePort) {{
            messagePort = ev.ports[0];
          }}
        }}
      }}, true);

      window.addEventListener("click", (ev) => {{
        if (!ev.isTrusted) return;
        clickEvent = ev;
        clickUsed = false;
        setTimeout(() => {{
          if (clickEvent === ev) clickEvent = null;
        }}, 0);
      }}, true);

      document.addEventListener("click", (ev) => {{
        const a = ev.target && ev.target.closest ? ev.target.closest("a[href]") : null;
        if (!a) return;
        const href = a.getAttribute("href") || "";
        if (href.startsWith("#")) return;
        ev.preventDefault();
        if (!ev.isTrusted || !messagePort) return;
        try {{
          const u = new URL(href, "https://invalid.local");
          if ((u.protocol === "http:" || u.protocol === "https:") && !u.username && !u.password) {{
            sendPortMsg.call(messagePort, {{ type: "assistant:ui-link", url: u.href }});
          }}
        }} catch (_) {{}}
      }}, true);

      const bridgeApi = Object.freeze({{
        sendEnabled: ALLOW_SEND,
        sendMessage(text) {{
          if (!ALLOW_SEND) return false;
          if (!messagePort) return false;
          if (!clickEvent || window.event !== clickEvent || clickUsed) return false;
          if (navigator.userActivation && !navigator.userActivation.isActive) return false;
          const s = String(text || "").trim();
          if (!s) return false;
          if (new TextEncoder().encode(s).length > MAX_BYTES) return false;
          clickUsed = true;
          sendPortMsg.call(messagePort, {{ type: "assistant:ui-send", text: s }});
          return true;
        }}
      }});

      Object.defineProperty(window, "assistant", {{
        configurable: false,
        writable: false,
        value: bridgeApi
      }});
      Object.defineProperty(window, "yuno", {{
        configurable: false,
        writable: false,
        value: bridgeApi
      }});

      let rafPending = false;
      function postHeight() {{
        if (rafPending) return;
        rafPending = true;
        requestAnimationFrame(() => {{
          rafPending = false;
          const root = document.getElementById("ui-widget-root");
          const h = root ? Math.ceil(root.getBoundingClientRect().height) : 0;
          if (h > 0) {{
            const clamped = Math.max(MIN_H, Math.min(h + 2, MAX_H));
            sendParentMsg({{ type: "assistant:resize", height: clamped }}, "*");
          }}
        }});
      }}

      window.addEventListener("load", () => {{
        const root = document.getElementById("ui-widget-root");
        if (root && typeof ResizeObserver !== "undefined") {{
          new ResizeObserver(postHeight).observe(root);
        }}
        if (root && typeof MutationObserver !== "undefined") {{
          new MutationObserver(postHeight).observe(root, {{ childList: true, subtree: true, attributes: true }});
        }}
        if (document.fonts && document.fonts.ready) {{
          document.fonts.ready.then(postHeight).catch(() => {{}});
        }}
        postHeight();
        setTimeout(postHeight, 80);
      }});
    }})();
  </script>
</head>
<body>
  <div id="ui-widget-root">{body_html}</div>
</body>
</html>"""


def build_sandbox_shell_html(
    widget_id: str,
    raw_html: str,
    initial_height: int = UI_DEFAULT_HEIGHT,
    theme: str = "dark",
    android_bridge_token: str = "",
    allow_send: bool = True,
) -> str:
    """
    Build the double-iframe sandbox wrapper:
    Outer shell (`sandbox="allow-scripts"`) holds inner `#ui` (`sandbox="allow-scripts"` without `allow-same-origin`).
    Communicates with inner frame via private MessageChannel (`port2`).
    """
    inner_doc = build_inner_widget_html(raw_html, theme=theme, allow_send=allow_send)
    inner_escaped = _html.escape(inner_doc, quote=True)
    h_init = max(UI_MIN_HEIGHT, min(int(initial_height or UI_DEFAULT_HEIGHT), UI_MAX_HEIGHT))
    wid_js = _html.escape(widget_id, quote=True).replace("\\", "\\\\").replace('"', '\\"')
    bridge_js = android_bridge_token.replace("\\", "\\\\").replace('"', '\\"')
    scheme = "light" if (theme or "").strip().lower() == "light" else "dark"
    allow_send_js = "true" if allow_send else "false"

    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta http-equiv="Content-Security-Policy" content="{UI_SHELL_CSP}" />
  <style>
    html, body {{
      margin: 0;
      padding: 0;
      background: transparent;
      color-scheme: {scheme};
      overflow: hidden;
    }}
    iframe#ui {{
      width: 100%;
      height: {h_init}px;
      border: 0;
      display: block;
      background: transparent;
    }}
  </style>
</head>
<body>
  <iframe id="ui" sandbox="allow-scripts" referrerpolicy="no-referrer" srcdoc="{inner_escaped}"></iframe>
  <script>
    (() => {{
      const WIDGET_ID = "{wid_js}";
      const ANDROID_TOKEN = "{bridge_js}";
      const ALLOW_SEND = {allow_send_js};
      const MIN_H = {UI_MIN_HEIGHT};
      const MAX_H = {UI_MAX_HEIGHT};
      const MAX_BYTES = {UI_SEND_MAX_BYTES};
      const frame = document.getElementById("ui");
      let port1 = null;

      function emitToHost(kind, payload) {{
        const bridge = window.AssistantAndroidBridge || window.YunoAndroidBridge;
        if (ANDROID_TOKEN && bridge) {{
          try {{
            if (kind === "send") {{
              if (!ALLOW_SEND) return;
              bridge.onSendMessage(ANDROID_TOKEN, WIDGET_ID, String(payload.text || ""));
            }} else if (kind === "resize") {{
              bridge.onResize(ANDROID_TOKEN, WIDGET_ID, Number(payload.height || {h_init}));
            }} else if (kind === "link") {{
              bridge.onOpenLink(ANDROID_TOKEN, WIDGET_ID, String(payload.url || ""));
            }}
            return;
          }} catch (_) {{}}
        }}
        if (window.parent && window.parent !== window) {{
          window.parent.postMessage(Object.assign({{ type: "assistant:ui-" + kind, widgetId: WIDGET_ID }}, payload), "*");
        }}
      }}

      function attachPort() {{
        if (!frame || !frame.contentWindow) return;
        const mc = new MessageChannel();
        port1 = mc.port1;
        port1.onmessage = (ev) => {{
          const d = ev.data || {{}};
          if (d.type === "assistant:ui-send" && typeof d.text === "string") {{
            if (!ALLOW_SEND) return;
            const txt = d.text.trim();
            if (txt && new TextEncoder().encode(txt).length <= MAX_BYTES) {{
              emitToHost("send", {{ text: txt }});
            }}
          }} else if (d.type === "assistant:ui-link" && typeof d.url === "string") {{
            emitToHost("link", {{ url: d.url }});
          }}
        }};
        frame.contentWindow.postMessage({{ type: "assistant:ui-port" }}, "*", [mc.port2]);
      }}

      frame.addEventListener("load", attachPort);

      window.addEventListener("message", (ev) => {{
        if (!frame || ev.source !== frame.contentWindow || ev.origin !== "null") return;
        const d = ev.data || {{}};
        if (d.type === "assistant:resize" && typeof d.height === "number" && isFinite(d.height)) {{
          const clamped = Math.max(MIN_H, Math.min(Math.ceil(d.height), MAX_H));
          frame.style.height = clamped + "px";
          emitToHost("resize", {{ height: clamped }});
        }}
      }});
    }})();
  </script>
</body>
</html>"""


def create_android_bridge_token() -> str:
    return secrets.token_hex(16)
