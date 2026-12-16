"""Layout with a headless Chromium browser (Edge, Chrome or Chromium).

Why a browser: it lays out Uzbek (Latin and Cyrillic) text correctly, embeds the fonts
it used, and keeps the text selectable. No Python packages are needed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path


class BrowserNotFound(RuntimeError):
    pass


_CANDIDATES = [
    os.environ.get("BOOKMAKER_BROWSER", ""),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]
_ON_PATH = ("microsoft-edge", "msedge", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome")


def find_browser() -> str:
    for path in _CANDIDATES:
        if path and Path(path).is_file():
            return path
    for name in _ON_PATH:
        found = shutil.which(name)
        if found:
            return found
    raise BrowserNotFound(
        "No Chromium browser found. Install Edge or Chrome, or set BOOKMAKER_BROWSER to its full path."
    )


def _run(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess:
    # a throwaway profile, so a browser the user has open does not swallow the command
    with tempfile.TemporaryDirectory(prefix="bookmaker-profile-") as profile:
        cmd = [find_browser(), "--headless", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
               f"--user-data-dir={profile}", *args]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")


def _tail(proc: subprocess.CompletedProcess) -> str:
    text = (proc.stderr or proc.stdout or "").strip().splitlines()
    return " | ".join(text[-3:])[:400]


def html_to_pdf(html_path: Path, pdf_path: Path) -> None:
    pdf_path = Path(pdf_path).resolve()
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if pdf_path.exists():
        pdf_path.unlink()
    proc = _run(["--no-pdf-header-footer", "--generate-pdf-document-outline",
                 f"--print-to-pdf={pdf_path}", html_path.as_uri()])
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        raise RuntimeError("The browser did not write a PDF. " + _tail(proc))


def html_to_png(html_path: Path, png_path: Path, width: int, height: int) -> None:
    png_path = Path(png_path).resolve()
    png_path.parent.mkdir(parents=True, exist_ok=True)
    if png_path.exists():
        png_path.unlink()
    proc = _run([f"--window-size={width},{height}", "--force-device-scale-factor=1",
                 "--virtual-time-budget=3000", f"--screenshot={png_path}", html_path.as_uri()])
    if not png_path.exists():
        raise RuntimeError("The browser did not write a PNG. " + _tail(proc))


def png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    return struct.unpack(">II", head[16:24])


def image_size(path: Path) -> tuple[int, int] | None:
    """Width and height of a PNG, JPEG or WebP, read from the header. None if it is not one of those."""
    data = Path(path).read_bytes()
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
                i += 1 if marker == 0xFF else 2
                continue
            length = struct.unpack(">H", data[i + 2:i + 4])[0]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return w, h
            i += 2 + length
        return None
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = data[12:16]
        if kind == b"VP8 " and len(data) >= 30:
            w, h = struct.unpack("<HH", data[26:30])
            return w & 0x3FFF, h & 0x3FFF
        if kind == b"VP8L" and len(data) >= 25:
            bits = struct.unpack("<I", data[21:25])[0]
            return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if kind == b"VP8X" and len(data) >= 30:
            return int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
    return None


def pdf_info(path: Path) -> dict:
    """Page count and font names, read straight from the file (no PDF library)."""
    data = path.read_bytes()
    counts = [int(m) for m in re.findall(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)", data)]
    counts += [int(m) for m in re.findall(rb"/Count\s+(\d+)[^>]*?/Type\s*/Pages\b", data)]
    pages = max(counts) if counts else len(re.findall(rb"/Type\s*/Page[^s]", data))
    fonts = sorted({m.decode("latin-1") for m in re.findall(rb"/BaseFont\s*/(?:[A-Z]{6}\+)?([A-Za-z0-9\-_,]+)", data)})
    return {"pages": pages, "fonts": fonts, "bytes": len(data)}


def missing_glyphs(chars: str, font_stack: str) -> list[str] | None:
    """Characters of `chars` that no installed font can draw. None if the check could not run."""
    wanted = sorted({c for c in chars if not c.isspace() and ord(c) > 32})
    if not wanted:
        return []
    page = """<!doctype html><meta charset="utf-8"><body><pre id="out">pending</pre><script>
const chars = %s, stack = %s;
const c = document.createElement('canvas'); c.width = 96; c.height = 96;
const g = c.getContext('2d', {willReadFrequently: true});
function sig(ch) {
  g.clearRect(0, 0, 96, 96); g.font = '64px ' + stack; g.textBaseline = 'top'; g.fillStyle = '#000';
  g.fillText(ch, 8, 8);
  const d = g.getImageData(0, 0, 96, 96).data; let h = 0, ink = 0;
  for (let i = 3; i < d.length; i += 4) { if (d[i]) { ink++; h = (h * 31 + d[i] + i) >>> 0; } }
  return [h, ink];
}
const tofu = [sig('\\uE000'), sig('\\uE001')];
const bad = [];
for (const ch of chars) {
  const [h, ink] = sig(ch);
  if (ink === 0 || tofu.some(t => t[0] === h && t[1] === ink)) bad.push(ch);
}
document.getElementById('out').textContent = 'RESULT:' + JSON.stringify(bad) + ':END';
</script>""" % (json.dumps(wanted), json.dumps(font_stack))
    with tempfile.TemporaryDirectory(prefix="bookmaker-glyphs-") as tmp:
        path = Path(tmp) / "glyphs.html"
        path.write_text(page, encoding="utf-8")
        try:
            proc = _run(["--virtual-time-budget=3000", "--dump-dom", path.as_uri()], timeout=90)
        except (subprocess.TimeoutExpired, OSError):
            return None
    m = re.search(r"RESULT:(.*?):END", proc.stdout or "", re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None
