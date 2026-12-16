"""Build one book: check, lay out, write the PDF, the cover and the manifest."""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, markup, meta, render, templates

MAX_PDF_MB = 15
COVER_SIZE = (1200, 1800)


@dataclass
class Result:
    book: meta.Book
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    info: dict = field(default_factory=dict)
    out_dir: Path | None = None

    @property
    def ok(self) -> bool:
        return not self.errors


def prepare(folder: Path, today_year: int | None = None) -> tuple[Result, markup.Parsed | None]:
    """Load, validate and parse. Renders nothing."""
    book = meta.load(folder)
    result = Result(book=book)
    result.errors, result.warnings = meta.validate(book, today_year)

    text_path = book.folder / book.text_file
    if not text_path.is_file():
        result.errors.append(f"text file not found: {book.text_file}")
        return result, None
    source = text_path.read_text(encoding="utf-8")

    bad = markup.count_bad_apostrophes(source)
    if book.language == "uz" and book.script != "cyrillic" and bad:
        if book.normalize_apostrophes:
            source = markup.fix_apostrophes(source)
            result.info["apostrophes_fixed"] = bad
        else:
            result.warnings.append(
                f"{bad} o'/g' written with a plain or curly apostrophe. Uzbek uses U+02BB (ʻ). "
                "Set layout.normalize_apostrophes = true to fix them while building."
            )
    parsed = markup.parse(source)
    if not parsed.chapters:
        result.errors.append("the text file is empty")
    result.info["chapters"] = len([c for c in parsed.chapters if c.title])
    result.info["words"] = parsed.words
    if parsed.words and parsed.words < 300:
        result.warnings.append(f"only {parsed.words} words: is this the whole text?")
    art = book.art_path
    if book.cover_art and not (art and art.is_file()):
        result.errors.append(f"cover art not found: {book.cover_art}")
    elif art:
        art_error = check_art(art, result)
        if art_error:
            result.errors.append(art_error)
    return result, parsed


def build(folder: Path, out_root: Path, today_year: int | None = None, skip_glyph_check: bool = False) -> Result:
    result, parsed = prepare(folder, today_year)
    book = result.book
    if not result.ok or parsed is None:
        return result

    # every character must be drawable, or the reader would show boxes
    if not skip_glyph_check:
        visible = "".join(c.title + c.html for c in parsed.chapters) + book.title + book.author_line + book.subtitle
        text_only = _strip_tags(visible)
        missing = render.missing_glyphs(text_only, templates.font_stack(book))
        if missing is None:
            result.warnings.append("could not check the fonts for missing letters; look at the PDF yourself")
        elif missing:
            shown = ", ".join(f"{c} (U+{ord(c):04X})" for c in missing[:12])
            result.errors.append(
                f"no installed font can draw: {shown}. Put a font that has them in the book folder "
                "and set layout.font_file"
            )
            return result

    out_dir = Path(out_root) / book.slug
    out_dir.mkdir(parents=True, exist_ok=True)
    result.out_dir = out_dir
    html_text = templates.book_html(book, parsed.chapters)
    pdf_path, cover_path = out_dir / f"{book.slug}.pdf", out_dir / "cover.png"

    art = book.art_path
    art_name = "cover-art" + art.suffix.lower() if art else ""

    with tempfile.TemporaryDirectory(prefix="bookmaker-") as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "book.html").write_text(html_text, encoding="utf-8")
        if art_name:
            shutil.copyfile(art, tmp_path / art_name)
        (tmp_path / "cover.html").write_text(templates.cover_html(book, art_name), encoding="utf-8")
        render.html_to_pdf(tmp_path / "book.html", pdf_path)
        render.html_to_png(tmp_path / "cover.html", cover_path, *COVER_SIZE)

    info = render.pdf_info(pdf_path)
    size = render.png_size(cover_path)
    result.info.update(pages=info["pages"], pdf_bytes=info["bytes"], fonts=info["fonts"], cover_size=list(size))
    if size != COVER_SIZE:
        result.errors.append(f"cover is {size[0]}x{size[1]}, expected {COVER_SIZE[0]}x{COVER_SIZE[1]}")
    if info["pages"] < 2:
        result.errors.append("the PDF has fewer than 2 pages: the layout failed")
    if info["bytes"] > MAX_PDF_MB * 1024 * 1024:
        result.warnings.append(f"the PDF is {info['bytes'] / 1048576:.1f} MB; the plan asks for under {MAX_PDF_MB} MB")
    if not info["fonts"]:
        result.warnings.append("could not read the embedded font names; check the PDF yourself")

    text_path = out_dir / f"{book.slug}.text.json"
    write_text_json(book, parsed.chapters, text_path)
    result.info["text_bytes"] = text_path.stat().st_size

    manifest = manifest_for(book, result, pdf_path, cover_path, today_year, text_path)
    (out_dir / "book.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "report.txt").write_text(report_text(result), encoding="utf-8")
    return result


MIN_ART = (800, 1200)   # below this the cover would look blurry on a phone
GOOD_ART = COVER_SIZE


def check_art(art: Path, result: Result) -> str:
    """Record the art's size in `result`. Returns an error message, or '' if the art can be used."""
    if art.suffix.lower() not in meta.ART_EXTENSIONS:
        return f"cover art must be PNG, JPG or WebP, got {art.name}"
    size = render.image_size(art)
    if size is None:
        return f"could not read the size of {art.name}: is it a real PNG, JPG or WebP?"
    w, h = size
    result.info["cover_art"] = {"file": art.name, "size": [w, h]}
    if w < MIN_ART[0] or h < MIN_ART[1]:
        return (f"cover art {art.name} is {w}x{h}; the minimum is {MIN_ART[0]}x{MIN_ART[1]} "
                f"and {GOOD_ART[0]}x{GOOD_ART[1]} or more is expected. Upscale it or generate it larger")
    if w < GOOD_ART[0] or h < GOOD_ART[1]:
        result.warnings.append(
            f"cover art is {w}x{h}, smaller than the {GOOD_ART[0]}x{GOOD_ART[1]} cover; it will be enlarged "
            "and may look soft. Upscale it first if you can"
        )
    if abs(w / h - GOOD_ART[0] / GOOD_ART[1]) > 0.05:
        result.warnings.append(f"cover art is {w}x{h}, not 2:3; the edges will be cropped to fit")
    return ""


def _strip_tags(text: str) -> str:
    import html as _html
    import re
    return _html.unescape(re.sub(r"<[^>]+>", "", text))


TEXT_FORMAT_VERSION = 1


def write_text_json(book: meta.Book, chapters, path: Path) -> None:
    """The book as flowing text for the online reader (font size, line height, page turns).

    Same chapters and the same safe HTML as the PDF: p, b, i, h2, h3, blockquote, and the
    verse / scene-break / dialogue markup. The reader sanitises it again before showing it.
    """
    payload = {
        "version": TEXT_FORMAT_VERSION,
        "title": book.title,
        "language": book.language,
        "script": book.script,
        "chapters": [{"id": c.id, "title": c.title, "html": c.html} for c in chapters],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def manifest_for(book: meta.Book, result: Result, pdf: Path, cover: Path, today_year: int | None = None,
                 text: Path | None = None) -> dict:
    """Everything the admin form (or a future import command) needs, in the model's own names."""
    files = {"pdf": pdf.name, "cover": cover.name}
    sha = {"pdf": _sha(pdf), "cover": _sha(cover)}
    size = {"pdf": pdf.stat().st_size, "cover": cover.stat().st_size}
    if text is not None:
        files["text"], sha["text"], size["text"] = text.name, _sha(text), text.stat().st_size
    return {
        "slug": book.slug,
        "title": book.title,
        "authors": [{"name": p.name, "role": p.role, "born": p.born, "died": p.died} for p in book.people],
        "genre": book.genre,
        "language": book.language,
        "script": book.script,
        "publisher": book.publisher,
        "published_year": book.year,
        "description": book.description,
        "pages": result.info.get("pages"),
        "rights": book.rights,
        "rights_note": meta.rights_summary(book, today_year),
        "source_url": book.source_url,
        "is_published": False,  # a person publishes it after the checklist
        "files": files,
        "sha256": sha,
        "bytes": size,
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "tool_version": __version__,
    }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def report_text(result: Result) -> str:
    b = result.book
    lines = [f"{b.title} ({b.slug})", f"Authors: {b.author_line}", ""]
    for key in ("pages", "chapters", "words"):
        if key in result.info:
            lines.append(f"{key}: {result.info[key]}")
    if "pdf_bytes" in result.info:
        lines.append(f"pdf size: {result.info['pdf_bytes'] / 1024:.0f} KB")
        if "text_bytes" in result.info:
            lines.append(f"reader text (.text.json): {result.info['text_bytes'] / 1024:.0f} KB")
        lines.append(f"cover: {result.info['cover_size'][0]}x{result.info['cover_size'][1]}"
                     + (f" (painted art: {result.info['cover_art']['file']}, "
                        f"{result.info['cover_art']['size'][0]}x{result.info['cover_art']['size'][1]})"
                        if "cover_art" in result.info else " (generated, no art)"))
        lines.append("fonts in the PDF: " + ", ".join(result.info["fonts"]))
    if "apostrophes_fixed" in result.info:
        lines.append(f"apostrophes changed to U+02BB: {result.info['apostrophes_fixed']}")
    lines += [f"WARNING: {w}" for w in result.warnings]
    lines += [f"ERROR: {e}" for e in result.errors]
    lines += ["", "Still to do by a person (the tool cannot do these):",
              " - read the rights note and the source; a second person checks it",
              " - proofread at least 10% of the pages against the source edition",
              " - open the PDF on a real phone",
              " - write or review the description and the author bio in Uzbek"]
    return "\n".join(lines) + "\n"


def write_catalog(results: list[Result], out_root: Path) -> Path:
    path = Path(out_root) / "catalog.csv"
    cols = ["slug", "title", "authors", "genre", "language", "script", "published_year", "publisher",
            "rights", "pages", "pdf", "cover", "source_url", "rights_note", "description"]
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in results:
            if not r.ok or not r.out_dir:
                continue
            m = json.loads((r.out_dir / "book.json").read_text(encoding="utf-8"))
            w.writerow({
                "slug": m["slug"], "title": m["title"],
                "authors": "; ".join(a["name"] for a in m["authors"] if a["role"] == "author"),
                "genre": m["genre"], "language": m["language"], "script": m["script"],
                "published_year": m["published_year"] or "", "publisher": m["publisher"],
                "rights": m["rights"], "pages": m["pages"],
                "pdf": f'{m["slug"]}/{m["files"]["pdf"]}', "cover": f'{m["slug"]}/{m["files"]["cover"]}',
                "source_url": m["source_url"], "rights_note": m["rights_note"], "description": m["description"],
            })
    return path
