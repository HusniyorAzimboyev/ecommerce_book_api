"""Plain-text book format -> HTML.

Format (all optional, blank line = new paragraph, wrapped lines are joined):

    # Chapter title            new chapter (starts a new page, goes in the contents)
    ## Section title           heading inside a chapter
    * * *                      scene break (also ***)
    > text                     quotation or epigraph
    @Name: speech              a line of a play (speaker in small capitals)
    ~~~                        verse block: line breaks kept, blank line = new stanza
    ...
    ~~~
    *italic*  **bold**         inline emphasis
    <!-- comment -->           ignored

The text is never changed, except the optional apostrophe fix (see fix_apostrophes).
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

SCENE_BREAK = re.compile(r"^\s*(\*\s*\*\s*\*|\*{3,}|-{3,})\s*$")
# o' g' (and capitals) written with a plain, curly or backtick apostrophe instead of U+02BB
BAD_APOSTROPHE = re.compile(r"([oOgG])['‘’`´]")
OKLOV = "ʻ"


@dataclass
class Chapter:
    id: str
    title: str          # empty for the text before the first '# '
    html: str = ""


@dataclass
class Parsed:
    chapters: list[Chapter] = field(default_factory=list)
    words: int = 0
    text: str = ""      # all visible text, used for the glyph check


def inline(text: str) -> str:
    out = html.escape(text, quote=False)
    out = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<b>\1</b>", out)
    out = re.sub(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])", r"<i>\1</i>", out)
    return out


def count_bad_apostrophes(text: str) -> int:
    return len(BAD_APOSTROPHE.findall(text))


def fix_apostrophes(text: str) -> str:
    """o' / g' with a straight or curly apostrophe -> oʻ / gʻ (the Uzbek letters)."""
    return BAD_APOSTROPHE.sub(lambda m: m.group(1) + OKLOV, text)


def parse(source: str) -> Parsed:
    source = source.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    source = re.sub(r"<!--.*?-->", "", source, flags=re.DOTALL)

    result = Parsed(text=source)
    chapters = result.chapters
    current = Chapter(id="c0", title="")
    chapters.append(current)
    body: list[str] = []
    para: list[str] = []
    quote: list[str] = []
    verse: list[str] | None = None

    def flush_para():
        if not para:
            return
        text = " ".join(line.strip() for line in para).strip()
        para.clear()
        if not text:
            return
        result.words += len(text.split())
        m = re.match(r"^@([^:]{1,40}):\s*(.*)$", text)
        if m:
            body.append(f'<p class="sp"><span class="who">{html.escape(m.group(1).strip())}</span> {inline(m.group(2))}</p>')
        else:
            body.append(f"<p>{inline(text)}</p>")

    def flush_quote():
        if quote:
            text = " ".join(quote).strip()
            quote.clear()
            result.words += len(text.split())
            body.append(f"<blockquote><p>{inline(text)}</p></blockquote>")

    def flush_verse():
        nonlocal verse
        if verse is None:
            return
        stanzas, cur = [], []
        for line in verse + [""]:
            if line.strip() == "":
                if cur:
                    stanzas.append(cur)
                    cur = []
            else:
                cur.append(line.rstrip())
        rendered = []
        for stanza in stanzas:
            lines = []
            for line in stanza:
                indent = len(line) - len(line.lstrip(" "))
                cls = "l in" if indent >= 2 else "l"
                result.words += len(line.split())
                lines.append(f'<div class="{cls}">{inline(line.strip())}</div>')
            rendered.append('<div class="st">' + "".join(lines) + "</div>")
        body.append('<div class="verse">' + "".join(rendered) + "</div>")
        verse = None

    def close_chapter():
        flush_para()
        flush_quote()
        flush_verse()
        current.html = "\n".join(body)
        body.clear()

    for raw in source.split("\n"):
        if verse is not None:
            if raw.strip() == "~~~":
                flush_verse()
            else:
                verse.append(raw)
            continue
        line = raw.rstrip()
        if line.strip() == "~~~":
            flush_para(); flush_quote()
            verse = []
            continue
        if line.startswith("> "):
            flush_para()
            quote.append(line[2:].strip())
            continue
        if quote and line.strip() == "":
            flush_quote()
            continue
        m = re.match(r"^(#{1,3})\s+(.*\S)\s*$", line)
        if m:
            level, title = len(m.group(1)), m.group(2)
            flush_para(); flush_quote()
            if level == 1:
                close_chapter()
                current = Chapter(id=f"c{len(chapters)}", title=title)
                chapters.append(current)
            else:
                tag = "h2" if level == 2 else "h3"
                body.append(f"<{tag}>{inline(title)}</{tag}>")
            continue
        if SCENE_BREAK.match(line):
            flush_para(); flush_quote()
            body.append('<p class="orn">* * *</p>')
            continue
        if line.strip() == "":
            flush_para()
            continue
        para.append(line)
    close_chapter()

    # drop an empty front chapter
    if chapters and not chapters[0].title and not chapters[0].html.strip():
        chapters.pop(0)
    return result
