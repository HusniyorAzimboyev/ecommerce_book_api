"""Command line.

    python -m bookmaker check  books/oʻtkan-kunlar
    python -m bookmaker build  books/oʻtkan-kunlar  --out out
    python -m bookmaker build-all books --out out
    python -m bookmaker fonts  --out out
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from . import build as builder, markup, meta, render, templates


def _print(result: builder.Result) -> None:
    b = result.book
    status = "OK" if result.ok else "FAILED"
    print(f"[{status}] {b.slug}: {b.title}")
    for key in ("pages", "chapters", "words"):
        if key in result.info:
            print(f"    {key}: {result.info[key]}")
    if "pdf_bytes" in result.info:
        print(f"    pdf: {result.info['pdf_bytes'] / 1024:.0f} KB, fonts: {', '.join(result.info['fonts']) or '?'}")
    for w in result.warnings:
        print(f"    warning: {w}")
    for e in result.errors:
        print(f"    ERROR: {e}")
    if result.ok and result.out_dir:
        print(f"    wrote {result.out_dir}")


def _book_dirs(root: Path) -> list[Path]:
    return sorted(p.parent for p in root.glob("*/book.toml"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bookmaker", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("check", "build"):
        p = sub.add_parser(name)
        p.add_argument("folder", type=Path)
        p.add_argument("--out", type=Path, default=Path("out"))
        p.add_argument("--skip-glyph-check", action="store_true")
    pa = sub.add_parser("build-all")
    pa.add_argument("root", type=Path)
    pa.add_argument("--out", type=Path, default=Path("out"))
    pf = sub.add_parser("fonts")
    pf.add_argument("--out", type=Path, default=Path("out"))
    args = parser.parse_args(argv)

    try:
        if args.cmd == "check":
            result, _ = builder.prepare(args.folder)
            _print(result)
            return 0 if result.ok else 1
        if args.cmd == "build":
            result = builder.build(args.folder, args.out, skip_glyph_check=args.skip_glyph_check)
            _print(result)
            return 0 if result.ok else 1
        if args.cmd == "build-all":
            dirs = _book_dirs(args.root)
            if not dirs:
                print(f"no book.toml found one level below {args.root}")
                return 1
            results = [builder.build(d, args.out) for d in dirs]
            for r in results:
                _print(r)
            catalog = builder.write_catalog(results, args.out)
            failed = [r for r in results if not r.ok]
            print(f"\n{len(results) - len(failed)} built, {len(failed)} failed. Catalog: {catalog}")
            return 1 if failed else 0
        if args.cmd == "fonts":
            return _fonts(args.out)
    except render.BrowserNotFound as exc:
        print(f"ERROR: {exc}")
        return 2
    return 0


SAMPLE = ("Oʻ o‘ Gʻ g‘ — Ў ў Қ қ Ғ ғ Ҳ ҳ — Latin: Abdulla Qodiriy, Choʻlpon, Oʻtkan kunlar "
          "— Кирилл: Абдулла Қодирий, Чўлпон, Ўтган кунлар — 0123456789 «» “” ‘’ ʻ ʼ")


def _fonts(out: Path) -> int:
    """A one-page sample so a person can see every Uzbek letter in the default font stack."""
    out.mkdir(parents=True, exist_ok=True)
    stack = templates.DEFAULT_FONTS
    missing = render.missing_glyphs(SAMPLE, stack)
    page = (f'<!doctype html><meta charset="utf-8"><body style="font-family:{stack};padding:30px;width:900px">'
            f'<h2>Default font stack</h2><p style="font-size:22px">{SAMPLE}</p>'
            f'<p style="font-size:14px;color:#555">{stack}</p></body>')
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "fonts.html"
        path.write_text(page, encoding="utf-8")
        render.html_to_png(path, out / "fonts-sample.png", 1000, 360)
    print(f"wrote {out / 'fonts-sample.png'}")
    print("missing letters: " + (", ".join(f"{c} U+{ord(c):04X}" for c in missing) if missing else "none") if missing is not None
          else "could not check")
    return 0


if __name__ == "__main__":
    sys.exit(main())
