"""Text checks for books that came from a scan or a wiki transcription.

Nothing here changes a book. `check_text` only *finds* things; a person reads the report and
approves each one; `apply_fixes` then applies exactly the approved list.

What it looks for
-----------------
1. Hyphens inside a word that look like a line break that was never joined back
   (``oʻzga-rishni`` for ``oʻzgarishni``). Every hyphenated word is sorted into one tier:

   A  the joined spelling also appears in the book without a hyphen  (strong evidence)
   B  the part after the hyphen is an ending (-ning, -lar, -gʻan ...)  (likely)
   C1 a part is only a short piece of a word (ta-yin: "ta" is not a word)    (probably broken)
   C2 a part is not a word the book uses on its own (oʻzga-rishni)          (check by eye)
   ok everything else: real compounds (ota-ona, bir-ikki), repeated words (sekin-sekin)
      and the little particles old Uzbek spelling writes with a hyphen (dedi-da, qoʻying-chi)

2. Words that were run together (``ochibichkariga`` = ochib + ichkariga): rare, long words that
   split into two words that are both common elsewhere in the book.
3. Letters spaced out (``B i t d i``) and lines written in capitals (``YOZGʻUCHIDAN``), which are
   usually headings that lost their markup.
4. A hyphen left at the end of a line.

The word lists below are for Uzbek in the Latin script. Other languages are skipped.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from . import markup

# letters of a word: any letter, plus the apostrophe-like marks Uzbek uses inside words
_L = r"[^\W\d_]|[ʻʼ’']"
WORD = re.compile(rf"(?:{_L})+")
HYPHENATED = re.compile(rf"(?<![\w-])((?:{_L})+(?:-(?:{_L})+)+)(?![\w-])")

# particles that old Uzbek spelling writes after a hyphen (turdi-da, qoʻying-chi, kelsa-ki)
PARTICLES = {"da", "chi", "ku", "mi", "a", "ya", "u", "yu", "ey", "ki", "ov", "yo", "e", "ha"}
# endings that are normally written together with the word. A hyphen before one is suspicious.
ENDINGS = {
    "ning", "ni", "ga", "gʻa", "ka", "qa", "dan", "dagi", "gi", "lar", "lari", "larni", "larning", "larga",
    "laridan", "lariga", "larida", "miz", "mizni", "mizning", "mizdagi", "imiz", "ingiz", "ngiz", "ligi", "lik",
    "liq", "lig", "li", "siz", "gʻan", "gan", "kan", "qan", "gʻani", "gani", "gʻanidan", "ganidan", "dir", "radir",
    "ma", "mas", "moq", "moqda", "ish", "ishni", "sa", "dim", "di", "ib", "ayotgan", "chilar", "chi", "roq",
}


# endings stripped one after another to see whether a piece is an inflected word the book really uses
_STRIP = sorted(ENDINGS | {
    "im", "ing", "i", "si", "ini", "dim", "dik", "dilar", "sin", "ar", "adi", "ydi", "ayapti", "gina", "kina", "qina",
    "ib", "ish", "ishi", "lash", "lashish", "moqchi", "makka", "mak", "mish", "gan", "gʻan", "ganlik", "gʻanlik",
    "rish", "rishi", "ligi", "ligʻi", "lar", "dagi", "idan", "ida", "iga", "ning", "ngiz", "ngni", "nni", "n", "m", "k",
    "ing", "ni", "ka", "qa", "ga", "a", "y", "t", "s", "r", "b", "d", "l", "q", "z", "gʻ", "g",
}, key=len, reverse=True)


def _known(piece: str, vocab: Counter, depth: int = 3) -> bool:
    """The piece is a word the book uses, or a word the book uses plus endings."""
    if vocab[piece]:
        return True
    if depth == 0:
        return False
    for e in _STRIP:
        if len(piece) - len(e) >= 3 and piece.endswith(e) and _known(piece[: -len(e)], vocab, depth - 1):
            return True
    return False


# Written together in Uzbek and not a mistake: a verb stem plus a helper verb (qilabering, chiqolmayman,
# beraturgan), -kina/-gina, -noma, -inchi/-guncha. The run-together finder skips these.
_HELPERS = ("ber", "tur", "yoz", "qol", "yot", "yur", "ol", "bil", "boshla", "qoy", "ko'r", "koʻr")
_NOT_GLUE = ("kina", "gina", "qina", "noma", "inch", "kunch", "gunch", "roq", "ish", "siz")


def _looks_normal(left: str, right: str) -> bool:
    if right.startswith(_NOT_GLUE):
        return True
    return right.startswith(_HELPERS)


@dataclass
class Hit:
    kind: str                 # "hyphen", "joined", "spaced", "caps", "dangling"
    tier: str                 # "A", "B", "C" for hyphens; "" otherwise
    word: str                 # as written
    suggestion: str           # what it might be
    count: int                # how many times it occurs
    evidence: str             # short reason
    contexts: list[str] = field(default_factory=list)


@dataclass
class Report:
    slug: str
    title: str
    words: int = 0
    hits: list[Hit] = field(default_factory=list)
    ok_hyphenated: Counter = field(default_factory=Counter)   # tokens judged to be real
    mixed: list[Hit] = field(default_factory=list)            # spelled both ways, hyphen more common

    def of(self, kind: str, tier: str | None = None) -> list[Hit]:
        return [h for h in self.hits if h.kind == kind and (tier is None or h.tier == tier)]


def _paired(a: str, b: str) -> bool:
    """Two like words side by side (ketma-ket, bilinar-bilinmas, baqirib-chaqirib): a real compound."""
    if len(a) < 3 or len(b) < 3:
        return False
    prefix = 0
    for x, y in zip(a, b):
        if x != y:
            break
        prefix += 1
    suffix = 0
    for x, y in zip(reversed(a), reversed(b)):
        if x != y:
            break
        suffix += 1
    if prefix >= 3 or (suffix >= 2 and min(len(a), len(b)) >= 4 and len(a) + len(b) >= 10):
        return True
    # qip-qizil, qop-qora, bus-butun: a short echo of the first sound, then the word
    if len(a) <= 4 and a[0] == b[0] and len(b) >= 4:
        return True
    # meva-cheva, shovqin-suron style rhymes: same rest after the first consonants
    ra, rb = a.lstrip("bcdfghjklmnpqrstvxyz"), b.lstrip("bcdfghjklmnpqrstvxyzʻʼ’'")
    return len(ra) >= 3 and ra == rb


def _norm(text: str) -> str:
    return markup.fix_apostrophes(text)


def _context(text: str, start: int, end: int, width: int = 38) -> str:
    left = text[max(0, start - width):start].replace("\n", " ")
    right = text[end:end + width].replace("\n", " ")
    return f"…{left}«{text[start:end]}»{right}…"


def _join_case(first: str, joined: str) -> str:
    return joined[:1].upper() + joined[1:] if first[:1].isupper() else joined


def check_text(slug: str, title: str, source: str, max_contexts: int = 2) -> Report:
    text = _norm(source.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n"))
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    report = Report(slug=slug, title=title)

    # vocabulary: words that are not part of a hyphenated token
    plain = HYPHENATED.sub(" ", text)
    vocab = Counter(w.lower() for w in WORD.findall(plain))
    report.words = sum(vocab.values())

    # ---- 1. hyphens inside words
    found: dict[str, list[re.Match]] = {}
    for m in HYPHENATED.finditer(text):
        found.setdefault(m.group(1).lower(), []).append(m)
    for token, matches in sorted(found.items()):
        parts = token.split("-")
        n = len(matches)
        ctx = [_context(text, m.start(), m.end()) for m in matches[:max_contexts]]
        if len(parts) != 2:
            if len(set(parts)) == 1:
                report.ok_hyphenated[token] += n
                continue
            # 3+ parts: only worth a look when a part is a stray fragment
            stray = [p for p in parts if vocab[p] == 0 and len(p) <= 3]
            if stray and len(set(parts)) > 1:
                report.hits.append(Hit("hyphen", "C", token, "".join(parts), n,
                                       f"{'/'.join(stray)} never stands alone", ctx))
            else:
                report.ok_hyphenated[token] += n
            continue
        a, b = parts
        joined = a + b
        if a == b:
            report.ok_hyphenated[token] += n
            continue
        sa, sb, sj = vocab[a], vocab[b], vocab[joined]
        first = matches[0].group(1)
        sugg = joined
        if sj:
            if b in PARTICLES and n >= sj:
                report.ok_hyphenated[token] += n          # dedi-da: the book mostly writes the particle apart
            elif b not in ENDINGS and len(a) >= 3 and len(b) >= 3 and (n >= 3 * sj or (n > sj and sa >= 3 and sb >= 3)):
                report.mixed.append(Hit("hyphen", "", token, joined, n,
                                        f"written {n}x with a hyphen and {sj}x without", ctx))
            else:
                report.hits.append(Hit("hyphen", "A", token, joined, n,
                                       f"“{joined}” is also written without the hyphen {sj}x (this form {n}x)", ctx))
        elif b in PARTICLES or _paired(a, b):
            report.ok_hyphenated[token] += n
        elif b in ENDINGS and sa:
            report.hits.append(Hit("hyphen", "B", token, joined, n, f"“-{b}” is an ending", ctx))
        else:
            unknown = [p for p in (a, b) if not _known(p, vocab)]
            if not unknown:
                report.ok_hyphenated[token] += n
            elif any(len(p) <= 4 and not vocab[p] for p in unknown):
                p = next(p for p in unknown if len(p) <= 4 and not vocab[p])
                report.hits.append(Hit("hyphen", "C1", token, joined, n, f"“{p}” is only a piece of a word", ctx))
            else:
                report.hits.append(Hit("hyphen", "C2", token, joined, n,
                                       f"“{unknown[0]}” is not a word this book uses on its own", ctx))

    # ---- 2. words run together
    seen_join: set[str] = set()
    for word, count in vocab.items():
        if count > 2 or len(word) < 10:
            continue
        best = None
        for i in range(3, len(word) - 3):
            left, right = word[:i], word[i:]
            if len(right) < 4 or len(left) < 4 or left in ENDINGS or right in ENDINGS or _looks_normal(left, right):
                continue
            score = min(vocab[left], vocab[right])
            if vocab[left] >= 5 and vocab[right] >= 3 and (best is None or score > best[0]):
                best = (score, left, right)
        if best and word not in seen_join:
            seen_join.add(word)
            _, left, right = best
            ms = [m for m in re.finditer(rf"(?<![^\W\d_]){re.escape(word)}(?![^\W\d_])", text, flags=re.IGNORECASE)]
            if ms and all(m.group(0)[:1].isupper() for m in ms):
                continue                                   # always capitalised: a name (Xudoyorxonning)
            report.hits.append(Hit("joined", "", word, f"{left} {right}", count,
                                   f"“{left}” x{vocab[left]} and “{right}” x{vocab[right]} are both words here",
                                   [_context(text, m.start(), m.end()) for m in ms[:max_contexts]]))

    # ---- 3. spaced-out letters, capital lines
    for m in re.finditer(r"^(?=(?:\S\s){3,}\S$)(\S(?: \S){3,})\s*$", text, flags=re.MULTILINE):
        letters = m.group(1).replace(" ", "")
        if letters.isalpha():
            report.hits.append(Hit("spaced", "", m.group(1), letters.capitalize(), 1,
                                   "single letters with spaces between them", [_context(text, m.start(), m.end(), 60)]))
    for m in re.finditer(r"^[^\n]+$", text, flags=re.MULTILINE):
        line = m.group(0).strip()
        letters = [c for c in line if c.isalpha()]
        if (len(letters) >= 3 and len(line) <= 60 and line.upper() == line and line.lower() != line
                and not line.startswith(("#", "@", "*", ">", "~", "<"))):
            report.hits.append(Hit("caps", "", line, line.capitalize(), 1,
                                   "a short line in capitals, written as a plain paragraph",
                                   [_context(text, m.start(), m.end(), 60)]))

    # ---- 4. hyphen left at the end of a line
    for m in re.finditer(rf"(?:{_L})+-[ \t]*\n(?=[ \t]*(?:{_L}))", text):
        report.hits.append(Hit("dangling", "", m.group(0).strip(), "", 1, "a word was cut at the end of a line",
                               [_context(text, m.start(), m.end())]))
    return report


# ----------------------------------------------------------------------------- report text

_TIER_TITLES = {
    "A": "A. The joined spelling also appears in the book (very likely a broken word)",
    "B": "B. The part after the hyphen is an ending (likely a broken word)",
    "C1": "C1. A part is only a short piece of a word (probably broken, but check)",
    "C2": "C2. A part is not a word this book uses on its own (could be a real compound; check each)",
}


def render_report(r: Report) -> str:
    out = [f"# Text check: {r.title} ({r.slug})", "",
           f"{r.words:,} words. Nothing has been changed. Read each list, then edit `fixes.proposed.txt` "
           "(delete a line to keep the word as it is) and save the approved file as `books/<slug>/fixes.txt`.", ""]
    counts = {t: len(r.of("hyphen", t)) for t in ("A", "B", "C1", "C2")}
    out.append(f"- hyphens to look at: A {counts['A']}, B {counts['B']}, C1 {counts['C1']}, C2 {counts['C2']}"
               f" (and {sum(r.ok_hyphenated.values())} uses of {len(r.ok_hyphenated)} hyphenated words that look "
               "like real compounds, not listed)")
    out.append(f"- spelled both ways, hyphen more common (left alone, not proposed): {len(r.mixed)}")
    out.append(f"- run-together words to look at: {len(r.of('joined'))}")
    out.append(f"- spaced-out letters: {len(r.of('spaced'))}; capital lines: {len(r.of('caps'))}; "
               f"hyphens left at a line end: {len(r.of('dangling'))}")
    out.append("")
    for tier in ("A", "B", "C1", "C2"):
        hits = r.of("hyphen", tier)
        if not hits:
            continue
        out += [f"## {_TIER_TITLES[tier]}", ""]
        for h in sorted(hits, key=lambda h: (-h.count, h.word)):
            out.append(f"- `{h.word}` → `{h.suggestion}` ({h.count}x): {h.evidence}")
            for c in h.contexts[:1]:
                out.append(f"    - {c}")
        out.append("")
    if r.of("joined"):
        out += ["## Words that may have been run together", ""]
        for h in sorted(r.of("joined"), key=lambda h: h.word):
            out.append(f"- `{h.word}` → `{h.suggestion}`: {h.evidence}")
            for c in h.contexts[:1]:
                out.append(f"    - {c}")
        out.append("")
    for kind, head in (("spaced", "Spaced-out letters"), ("caps", "Lines in capitals"), ("dangling", "Hyphen at a line end")):
        if r.of(kind):
            out += [f"## {head}", ""]
            for h in r.of(kind):
                out.append(f"- `{h.word}`" + (f" → `{h.suggestion}`" if h.suggestion else "") + f": {h.evidence}")
                for c in h.contexts[:1]:
                    out.append(f"    - {c}")
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def proposed_fixes(r: Report) -> str:
    """A fixes file for the person to edit. A and B are on; C and run-together words are commented out."""
    lines = [
        f"# Proposed fixes for {r.slug}. NOT applied yet.",
        "# One per line:  broken => fixed.  Delete a line (or put # in front) to keep the word as it is.",
        "# A, B and C1 are switched on. C2 and the run-together words are switched off: remove the # to accept one.",
        "# Capitals are handled: a fix for 'oʻzga-rishni' also fixes 'Oʻzga-rishni'.",
        "",
    ]
    for tier in ("A", "B", "C1"):
        hits = sorted(r.of("hyphen", tier), key=lambda h: h.word)
        if hits:
            lines.append(f"# --- {tier}")
            lines += [f"{h.word} => {h.suggestion}" for h in hits]
            lines.append("")
    for title, hits in (("C2 (look first)", sorted(r.of("hyphen", "C2"), key=lambda h: h.word)),
                        ("run together (look first)", sorted(r.of("joined"), key=lambda h: h.word))):
        if hits:
            lines.append(f"# --- {title}")
            lines += [f"# {h.word} => {h.suggestion}" for h in hits]
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ----------------------------------------------------------------------------- applying

LINE_PREFIX = "line:"


def parse_fixes(text: str) -> list[tuple[str, str]]:
    pairs = []
    for n, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=>" not in line:
            raise ValueError(f"fixes line {n}: expected  broken => fixed")
        old, new = (s.strip() for s in line.split("=>", 1))
        is_line = old.startswith(LINE_PREFIX)           # "line: BIRINCHI MAJLIS => ## Birinchi majlis"
        if is_line:
            old = old[len(LINE_PREFIX):].strip()
        if not old or not new or old == new:
            raise ValueError(f"fixes line {n}: nothing to change")
        old, new = markup.fix_apostrophes(old), markup.fix_apostrophes(new)
        pairs.append((LINE_PREFIX + old if is_line else old, new))
    return pairs


_APOS_ANY = "[ʻ‘’'`´]"


def _loose(word: str) -> str:
    """A regex for the word that accepts any apostrophe the source used after o/g."""
    return "".join(_APOS_ANY if ch == "ʻ" else re.escape(ch) for ch in word)


def apply_fixes(source: str, pairs: list[tuple[str, str]]) -> tuple[str, Counter]:
    """Whole-word replacement, ignoring case but keeping a capital first letter. Returns (text, counts).

    The rest of the text is left exactly as it is, including whatever apostrophes it uses.
    """
    done: Counter = Counter()
    out = source
    for old, new in pairs:
        if old.startswith(LINE_PREFIX):
            # a whole line (a scene title written in capitals) becomes the given line, e.g. a heading
            whole = old[len(LINE_PREFIX):]
            line_pattern = re.compile(rf"^[ \t]*{_loose(whole)}[ \t]*(?=\r?$)", re.MULTILINE)

            def repl_line(m, old=old, new=new):
                done[old] += 1
                return new
            out = line_pattern.sub(repl_line, out)
            continue
        pattern = re.compile(rf"(?<![^\W\d_ʻʼ’'\-‘`´]){_loose(old)}(?![^\W\d_ʻʼ’'\-‘`´])", re.IGNORECASE)

        def repl(m, new=new, old=old):
            done[old] += 1
            text = m.group(0)
            variant = next((c for c in text if c in "‘’'`´"), "ʻ")
            fixed = new.replace("ʻ", variant) if variant != "’" else new
            if text[:1].isupper() and not text.isupper():
                return fixed[:1].upper() + fixed[1:]
            if text.isupper() and len(text) > 3:
                return fixed.upper()
            return fixed
        out = pattern.sub(repl, out)
    return out, done
