"""HTML for the book pages and the cover."""
from __future__ import annotations

import html
from pathlib import Path

from .markup import Chapter
from .meta import GENRES, Book, rights_summary

DEFAULT_FONTS = '"Noto Serif", "Georgia", "Cambria", "Times New Roman", serif'

LABELS = {
    "uz": {"contents": "Mundarija", "about": "Bu nashr haqida", "source": "Manba", "edition": "Asos qilingan nashr",
           "pd": "Ommaviy mulk", "prepared": "Book Journey tayyorladi", "translator": "Tarjimon"},
    "ru": {"contents": "Содержание", "about": "Об этом издании", "source": "Источник", "edition": "Издание",
           "pd": "Общественное достояние", "prepared": "Подготовлено Book Journey", "translator": "Переводчик"},
    "en": {"contents": "Contents", "about": "About this edition", "source": "Source", "edition": "Edition used",
           "pd": "Public domain", "prepared": "Prepared by Book Journey", "translator": "Translator"},
}
GENRE_LABELS = {
    "uz": {"novel": "Roman", "stories": "Qissa va hikoyalar", "poetry": "Shoʻriyat", "epic": "Doston va manzumalar",
           "drama": "Dramaturgiya", "folklore": "Xalq ogʻzaki ijodi", "history": "Tarix va xotiralar",
           "philosophy": "Falsafa va axloq", "law": "Huquq va fuqarolik", "children": "Bolalar adabiyoti"},
    "en": {"novel": "Novel", "stories": "Stories", "poetry": "Poetry", "epic": "Epic", "drama": "Drama",
           "folklore": "Folklore", "history": "History", "philosophy": "Philosophy", "law": "Law",
           "children": "Children's books"},
}


def _labels(book: Book) -> dict:
    return LABELS.get(book.language, LABELS["en"])


def _font_face(book: Book) -> tuple[str, str]:
    """(@font-face rule, font stack). A bundled font file wins over the system fonts."""
    if book.font_file:
        path = (book.folder / book.font_file).resolve()
        return (f'@font-face {{ font-family: "BookFont"; src: url("{path.as_uri()}"); }}',
                f'"BookFont", {book.font_family or DEFAULT_FONTS}')
    return "", book.font_family or DEFAULT_FONTS


def font_stack(book: Book) -> str:
    return _font_face(book)[1]


def book_css(book: Book) -> str:
    face, stack = _font_face(book)
    w, h = book.page_mm
    size = book.font_size
    align = "justify" if book.justify else "left"
    return f"""
{face}
@page {{
  size: {w}mm {h}mm;
  margin: 13mm 11mm 16mm 11mm;
  @bottom-center {{ content: counter(page); font: 8pt {stack}; color: #6b625a; }}
}}
@page front {{ @bottom-center {{ content: none; }} }}
* {{ box-sizing: border-box; }}
html {{ -webkit-print-color-adjust: exact; }}
body {{ font-family: {stack}; font-size: {size}pt; line-height: 1.5; color: #1d1a17; margin: 0;
        text-align: {align}; orphans: 2; widows: 2; }}
p {{ margin: 0; text-indent: 1.3em; }}
h1 + p, h2 + p, h3 + p, .orn + p, blockquote + p, .verse + p {{ text-indent: 0; }}
h1 {{ font-size: {size * 1.65:.1f}pt; line-height: 1.2; text-align: center; margin: 22mm 0 10mm; font-weight: 700; break-after: avoid; }}
h2 {{ font-size: {size * 1.25:.1f}pt; margin: 1.4em 0 .5em; text-align: left; break-after: avoid; }}
h3 {{ font-size: {size * 1.08:.1f}pt; margin: 1.1em 0 .4em; font-style: italic; break-after: avoid; }}
.chapter {{ break-before: page; }}
.chapter.first-untitled {{ break-before: auto; }}
.orn {{ text-align: center; text-indent: 0; margin: 1em 0; letter-spacing: .4em; color: #8a7f74; }}
blockquote {{ margin: .8em 0 .8em 1.2em; font-style: italic; }}
blockquote p {{ text-indent: 0; }}
.sp {{ text-indent: 0; margin: .35em 0; padding-left: 0; }}
.who {{ font-variant: small-caps; letter-spacing: .04em; font-weight: 700; }}
.verse {{ margin: .8em 0; }}
.st {{ margin: 0 0 .9em; break-inside: avoid; }}
.l {{ padding-left: 1.6em; text-indent: -1.6em; }}
.l.in {{ padding-left: 3.2em; }}
.title {{ page: front; break-after: page; text-align: center; padding-top: 34mm; }}
.title .by {{ font-size: {size * 1.1:.1f}pt; letter-spacing: .08em; text-transform: uppercase; color: #5a5148; margin-bottom: 14mm; }}
.title h1 {{ margin: 0 0 6mm; font-size: {size * 2.3:.1f}pt; }}
.title .sub {{ font-style: italic; margin-bottom: 8mm; color: #3d362f; text-indent: 0; }}
.title .tr {{ margin-top: 6mm; font-size: {size * .92:.1f}pt; color: #5a5148; text-indent: 0; }}
.title .mark {{ position: absolute; left: 0; right: 0; bottom: 4mm; font-size: {size * .8:.1f}pt; color: #8a7f74; text-indent: 0; }}
.toc {{ page: front; break-after: page; }}
.toc h1 {{ margin-top: 8mm; font-size: {size * 1.5:.1f}pt; }}
.toc ol {{ list-style: none; padding: 0; margin: 0; text-align: left; }}
.toc li {{ margin: .45em 0; }}
.toc a {{ color: inherit; text-decoration: none; }}
.colophon {{ break-before: page; page: front; font-size: {size * .88:.1f}pt; text-align: left; color: #3d362f; }}
.colophon h2 {{ margin-top: 6mm; }}
.colophon p {{ text-indent: 0; margin: .4em 0; }}
.colophon .small {{ font-size: {size * .75:.1f}pt; color: #6b625a; overflow-wrap: anywhere; }}
"""


def book_html(book: Book, chapters: list[Chapter]) -> str:
    lab = _labels(book)
    e = html.escape
    parts = ['<section class="title">']
    parts.append(f'<div class="by">{e(book.author_line)}</div>')
    parts.append(f"<h1>{e(book.title)}</h1>")
    if book.subtitle:
        parts.append(f'<p class="sub">{e(book.subtitle)}</p>')
    for t in book.translators:
        parts.append(f'<p class="tr">{e(lab["translator"])}: {e(t.name)}</p>')
    parts.append(f'<p class="mark">Book Journey</p></section>')

    titled = [c for c in chapters if c.title]
    if len(titled) >= 3:
        items = "".join(f'<li><a href="#{c.id}">{e(c.title)}</a></li>' for c in titled)
        parts.append(f'<section class="toc"><h1>{e(lab["contents"])}</h1><ol>{items}</ol></section>')

    first = True
    for c in chapters:
        if c.title:
            parts.append(f'<section class="chapter" id="{c.id}"><h1>{e(c.title)}</h1>{c.html}</section>')
        else:
            parts.append(f'<section class="chapter{" first-untitled" if first else ""}" id="{c.id}">{c.html}</section>')
        first = False

    pd = f'{lab["pd"]} · ' if book.rights == "public_domain" else ""
    source = (f'<p class="small">{e(lab["source"])}: {e(book.source_url)}</p>' if book.source_url else "")
    parts.append(
        f'<section class="colophon"><h2>{e(lab["about"])}</h2>'
        f'<p><b>{e(book.title)}</b> — {e(book.author_line)}{f", {book.year}" if book.year else ""}.</p>'
        f'<p>{e(lab["edition"])}: {e(book.edition)}.</p>'
        f'<p>{e(pd)}{e(lab["prepared"])}.</p>'
        + (f'<p class="small">{e(book.credit)}</p>' if book.credit else "") + f'{source}</section>'
    )
    return (f'<!doctype html><html lang="{e(book.language if book.language != "other" else "en")}">'
            f'<head><meta charset="utf-8"><title>{e(book.title)}</title>'
            f'<meta name="author" content="{e(book.author_line)}"><style>{book_css(book)}</style></head>'
            f'<body>{"".join(parts)}</body></html>')


def _rgba(hex_colour: str, alpha: float) -> str:
    h = hex_colour.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"


def art_cover_html(book: Book, art_name: str) -> str:
    """A painted cover: the art fills the page; shaded bands keep the title and author readable."""
    dark, _light, accent = GENRES.get(book.genre, GENRES["novel"])
    e = html.escape
    if not book.cover_overlay:
        # the picture already has the title and names painted in: just fit it to the cover
        return (f'<!doctype html><html><head><meta charset="utf-8"><style>'
                f'* {{ margin: 0; padding: 0; }} html, body {{ width: 1200px; height: 1800px; overflow: hidden; background: {dark}; }}'
                f'div {{ width: 1200px; height: 1800px; background: url("{e(art_name)}") center / cover no-repeat; }}'
                f'</style></head><body><div></div></body></html>')
    genre_names = GENRE_LABELS.get(book.language if book.language in GENRE_LABELS else "en", GENRE_LABELS["en"])
    label = genre_names.get(book.genre, "")
    year = f" · {book.year}" if book.year else ""
    face = _font_face(book)[0]
    stack = font_stack(book)
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
{face}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: 1200px; height: 1800px; overflow: hidden; }}
body {{ font-family: {stack}; background: {dark}; color: #fff; position: relative; }}
.art {{ position: absolute; inset: 0; background: url("{e(art_name)}") center / cover no-repeat; }}
.shade-top {{ position: absolute; left: 0; right: 0; top: 0; height: 900px;
              background: linear-gradient(to bottom, {_rgba(dark, .94)} 0%, {_rgba(dark, .78)} 38%, {_rgba(dark, 0)} 100%); }}
.shade-bottom {{ position: absolute; left: 0; right: 0; bottom: 0; height: 560px;
                 background: linear-gradient(to top, {_rgba(dark, .96)} 0%, {_rgba(dark, .8)} 45%, {_rgba(dark, 0)} 100%); }}
.top {{ position: absolute; top: 96px; left: 90px; right: 90px; text-align: center; font-size: 32px;
        letter-spacing: .3em; text-transform: uppercase; color: {accent}; text-shadow: 0 2px 12px rgba(0,0,0,.6); }}
.mid {{ position: absolute; top: 170px; left: 90px; right: 90px; height: 520px; display: flex;
        align-items: center; justify-content: center; text-align: center; }}
#title {{ font-weight: 700; line-height: 1.08; font-size: 168px; text-transform: uppercase; letter-spacing: .02em;
          overflow-wrap: break-word; text-shadow: 0 4px 28px rgba(0,0,0,.7); }}
.rule {{ position: absolute; bottom: 330px; left: 50%; width: 200px; margin-left: -100px; height: 4px; background: {accent}; }}
.author {{ position: absolute; bottom: 170px; left: 90px; right: 90px; height: 130px; display: flex; align-items: center;
           justify-content: center; text-align: center; font-size: 66px; line-height: 1.2; text-shadow: 0 3px 18px rgba(0,0,0,.7); }}
.bottom {{ position: absolute; bottom: 80px; left: 90px; right: 90px; text-align: center; font-size: 28px;
           letter-spacing: .26em; text-transform: uppercase; color: {accent}; opacity: .95; }}
</style></head><body>
<div class="art"></div><div class="shade-top"></div><div class="shade-bottom"></div>
<div class="top">{e(label)}{e(year)}</div>
<div class="mid"><div id="title">{e(book.title)}</div></div>
<div class="rule"></div>
<div class="author"><span>{e(book.author_line)}</span></div>
<div class="bottom">Book Journey</div>
<script>
const t = document.getElementById('title'), box = t.parentElement;
let size = 168; t.style.fontSize = size + 'px';
while ((t.scrollHeight > box.clientHeight || t.scrollWidth > box.clientWidth) && size > 48) {{ size -= 4; t.style.fontSize = size + 'px'; }}
const a = document.querySelector('.author'), s = a.firstElementChild; let s2 = 66;
while ((s.scrollWidth > a.clientWidth || s.offsetHeight > a.clientHeight) && s2 > 30) {{ s2 -= 2; a.style.fontSize = s2 + 'px'; }}
</script></body></html>"""


def cover_html(book: Book, art_name: str = "") -> str:
    if art_name:
        return art_cover_html(book, art_name)
    dark, light, accent = GENRES.get(book.genre, GENRES["novel"])
    e = html.escape
    genre_names = GENRE_LABELS.get(book.language if book.language in GENRE_LABELS else "en", GENRE_LABELS["en"])
    label = genre_names.get(book.genre, "")
    stack = font_stack(book)
    face = _font_face(book)[0]
    year = f" · {book.year}" if book.year else ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
{face}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: 1200px; height: 1800px; overflow: hidden; }}
body {{ font-family: {stack}; background: linear-gradient(165deg, {light} 0%, {dark} 70%); color: #fff; position: relative; }}
.frame {{ position: absolute; inset: 56px; border: 3px solid {accent}; opacity: .85; }}
.frame::after {{ content: ""; position: absolute; inset: 14px; border: 1px solid {accent}; opacity: .5; }}
.top {{ position: absolute; top: 130px; left: 120px; right: 120px; text-align: center; font-size: 34px;
        letter-spacing: .28em; text-transform: uppercase; color: {accent}; }}
.mid {{ position: absolute; top: 330px; left: 110px; right: 110px; height: 860px; display: flex;
        align-items: center; justify-content: center; text-align: center; }}
#title {{ font-weight: 700; line-height: 1.12; font-size: 150px; overflow-wrap: break-word; }}
.rule {{ position: absolute; top: 1260px; left: 50%; width: 220px; margin-left: -110px; height: 4px; background: {accent}; }}
.author {{ position: absolute; top: 1320px; left: 120px; right: 120px; text-align: center; font-size: 62px; line-height: 1.25; }}
.bottom {{ position: absolute; bottom: 130px; left: 120px; right: 120px; text-align: center; font-size: 30px;
           letter-spacing: .22em; text-transform: uppercase; color: {accent}; opacity: .9; }}
</style></head><body>
<div class="frame"></div>
<div class="top">{e(label)}{e(year)}</div>
<div class="mid"><div id="title">{e(book.title)}</div></div>
<div class="rule"></div>
<div class="author">{e(book.author_line)}</div>
<div class="bottom">Book Journey</div>
<script>
const t = document.getElementById('title'), box = t.parentElement;
let size = 150; t.style.fontSize = size + 'px';
while ((t.scrollHeight > box.clientHeight || t.scrollWidth > box.clientWidth) && size > 40) {{ size -= 4; t.style.fontSize = size + 'px'; }}
const a = document.querySelector('.author'); let s2 = 62;
while (a.scrollHeight > 170 && s2 > 30) {{ s2 -= 2; a.style.fontSize = s2 + 'px'; }}
</script></body></html>"""
