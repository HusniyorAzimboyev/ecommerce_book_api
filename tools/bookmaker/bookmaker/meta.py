"""Book metadata (book.toml): loading, rights tiers and validation.

The rights rules mirror the content plan:

    green  author died in (this year - 71) or earlier  -> may publish (check the edition)
    amber  died after that but by 1971                  -> needs a written confirmation
    red    died later, alive, or unknown                -> needs written permission

The numbers are a conservative reading of Uzbekistan's life+70 rule (changed from
life+50 around 2021). A lawyer must confirm them; see the content plan.
"""
from __future__ import annotations

import datetime as _dt
import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

LANGUAGES = ("uz", "ru", "en", "other")
SCRIPTS = ("latin", "cyrillic", "")
RIGHTS = ("public_domain", "permission", "licensed")
OLD_TERM_EXPIRED_UNTIL = 1971   # life+50 had run out by then, before the 2021 change
MIN_DESCRIPTION = 200
ART_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")

# Genre slugs from the content plan, with their cover colours (dark, light, accent).
GENRES = {
    "novel": ("#3b2a5a", "#5c4486", "#f0c36a"),
    "stories": ("#1f4e5a", "#2f7a8a", "#f4d58d"),
    "poetry": ("#5a1f2e", "#8a3347", "#f6d6a8"),
    "epic": ("#4a3417", "#7a5a2b", "#f2d28a"),
    "drama": ("#2a2f4a", "#45507f", "#f0b8b0"),
    "folklore": ("#2f5a2a", "#4d8a45", "#f5e1a0"),
    "history": ("#3a3a3a", "#5e5e5e", "#e8c27a"),
    "philosophy": ("#1d3b4a", "#2e5f78", "#e9d8a6"),
    "law": ("#1f2f4f", "#34508a", "#d9e2f2"),
    "children": ("#a24a1f", "#d9792f", "#fff0c2"),
}

_CYR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh",
    "щ": "sh", "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "ў": "o", "қ": "q", "ғ": "g", "ҳ": "h",
}


def slugify(text: str) -> str:
    text = "".join(_CYR.get(c.lower(), c) for c in text)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[-\s]+", "-", re.sub(r"[^\w\s-]", "", text).strip().lower()).strip("-")


def green_until(today_year: int | None = None) -> int:
    """Latest death year that is free under life+70 today (died in Y: free from 1 Jan Y+71)."""
    return (today_year or _dt.date.today().year) - 71


def tier(died: int | None, today_year: int | None = None) -> str:
    if died is None:
        return "red"
    if died <= green_until(today_year):
        return "green"
    if died <= OLD_TERM_EXPIRED_UNTIL:
        return "amber"
    return "red"


@dataclass
class Person:
    name: str
    role: str = "author"
    born: int | None = None
    died: int | None = None


@dataclass
class Book:
    folder: Path
    slug: str
    title: str
    subtitle: str = ""
    language: str = "uz"
    script: str = ""
    genre: str = ""
    year: int | None = None
    publisher: str = ""
    description: str = ""
    people: list[Person] = field(default_factory=list)
    # rights
    rights: str = "public_domain"
    edition: str = ""
    source_url: str = ""
    verified_by: str = ""
    verified_on: str = ""
    rights_note: str = ""
    confirmation: str = ""
    credit: str = ""
    cover_art: str = ""
    cover_overlay: bool = True   # False: the picture already carries the title and names
    permission_from: str = ""
    permission_date: str = ""
    # layout
    text_file: str = "text.md"
    page: str = "120x190"
    font_size: float = 11.5
    font_family: str = ""
    font_file: str = ""
    justify: bool = False
    normalize_apostrophes: bool = False

    @property
    def authors(self) -> list[Person]:
        return [p for p in self.people if p.role == "author"]

    @property
    def translators(self) -> list[Person]:
        return [p for p in self.people if p.role == "translator"]

    @property
    def author_line(self) -> str:
        return ", ".join(p.name for p in self.authors)

    @property
    def art_path(self) -> Path | None:
        """The painted cover image: [cover] art = "file", else the first cover-art.* in the folder."""
        if self.cover_art:
            return self.folder / self.cover_art
        for ext in ART_EXTENSIONS:
            candidate = self.folder / f"cover-art{ext}"
            if candidate.is_file():
                return candidate
        return None

    @property
    def page_mm(self) -> tuple[float, float]:
        w, h = self.page.lower().split("x")
        return float(w), float(h)


def load(folder: Path) -> Book:
    folder = Path(folder)
    data = tomllib.loads((folder / "book.toml").read_text(encoding="utf-8"))
    rights, layout = data.get("rights", {}), data.get("layout", {})
    people = [
        Person(
            name=str(p.get("name", "")).strip(), role=p.get("role", "author"),
            born=p.get("born"), died=p.get("died"),
        )
        for p in data.get("people", [])
    ]
    title = str(data.get("title", "")).strip()
    return Book(
        folder=folder,
        slug=str(data.get("slug") or slugify(title)),
        title=title,
        subtitle=str(data.get("subtitle", "")).strip(),
        language=data.get("language", "uz"),
        script=data.get("script", ""),
        genre=data.get("genre", ""),
        year=data.get("year"),
        publisher=str(data.get("publisher", "")).strip(),
        description=" ".join(str(data.get("description", "")).split()),
        people=people,
        rights=rights.get("status", "public_domain"),
        edition=str(rights.get("edition", "")).strip(),
        source_url=str(rights.get("source_url", "")).strip(),
        verified_by=str(rights.get("verified_by", "")).strip(),
        verified_on=str(rights.get("verified_on", "")).strip(),
        rights_note=" ".join(str(rights.get("note", "")).split()),
        confirmation=str(rights.get("confirmation", "")).strip(),
        credit=" ".join(str(rights.get("credit", "")).split()),
        permission_from=str(rights.get("permission_from", "")).strip(),
        permission_date=str(rights.get("permission_date", "")).strip(),
        cover_art=str(data.get("cover", {}).get("art", "")).strip(),
        cover_overlay=bool(data.get("cover", {}).get("overlay", True)),
        text_file=layout.get("text_file", "text.md"),
        page=str(layout.get("page", "120x190")),
        font_size=float(layout.get("font_size", 11.5)),
        font_family=str(layout.get("font_family", "")),
        font_file=str(layout.get("font_file", "")),
        justify=bool(layout.get("justify", False)),
        normalize_apostrophes=bool(layout.get("normalize_apostrophes", False)),
    )


def validate(book: Book, today_year: int | None = None) -> tuple[list[str], list[str]]:
    """Return (errors, warnings). Any error stops the build."""
    errors: list[str] = []
    warnings: list[str] = []

    if not book.title:
        errors.append("title is empty")
    if not book.slug:
        errors.append("slug is empty")
    if not book.authors:
        errors.append("no person with role 'author' (use [[people]])")
    if book.language not in LANGUAGES:
        errors.append(f"language must be one of {LANGUAGES}, got {book.language!r}")
    if book.script not in SCRIPTS:
        errors.append(f"script must be 'latin' or 'cyrillic', got {book.script!r}")
    if book.genre not in GENRES:
        errors.append(f"genre must be one of {sorted(GENRES)}, got {book.genre!r}")
    if not re.fullmatch(r"\d{2,3}(\.\d+)?x\d{2,3}(\.\d+)?", book.page):
        errors.append(f"layout.page must look like '120x190' (mm), got {book.page!r}")
    if len(book.description) < MIN_DESCRIPTION:
        warnings.append(f"description has {len(book.description)} characters; the plan asks for {MIN_DESCRIPTION}+")
    if book.language == "uz" and not book.script:
        warnings.append("script is empty; set 'latin' or 'cyrillic' for Uzbek books")

    # --- rights -----------------------------------------------------------
    if book.rights not in RIGHTS:
        errors.append(f"rights.status must be one of {RIGHTS}, got {book.rights!r}")
    for field_name in ("edition", "source_url", "verified_by", "verified_on"):
        if not getattr(book, field_name):
            errors.append(f"rights.{field_name} is required: every book needs its rights evidence")
    if book.verified_on and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", book.verified_on):
        errors.append("rights.verified_on must look like 2026-12-20")

    if book.rights == "public_domain":
        for person in book.people:
            t = tier(person.died, today_year)
            who = f"{person.role} {person.name!r}"
            if person.died is None:
                errors.append(f"{who}: 'died' is missing, so the work cannot be called public domain")
            elif t == "amber" and not book.confirmation:
                errors.append(
                    f"{who} died in {person.died} (amber): add rights.confirmation "
                    "(who confirmed it, and when) or do not publish"
                )
            elif t == "red":
                errors.append(f"{who} died in {person.died}: still protected. Use status 'permission' or 'licensed'")
    else:
        if not book.permission_from:
            errors.append("rights.permission_from is required for permission or licensed books")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", book.permission_date or ""):
            errors.append("rights.permission_date (2026-12-20) is required for permission or licensed books")

    if book.year and book.year > _dt.date.today().year:
        errors.append(f"year {book.year} is in the future")
    return errors, warnings


def rights_summary(book: Book, today_year: int | None = None) -> str:
    """The text for the admin's rights_note field and the PDF's last page."""
    parts = []
    for p in book.people:
        years = f"{p.born or '?'}-{p.died or '?'}"
        parts.append(f"{p.role} {p.name} ({years}, {tier(p.died, today_year)})")
    out = [f"Status: {book.rights}.", "People: " + "; ".join(parts) + "."]
    out.append(f"Edition used: {book.edition}.")
    out.append(f"Checked by {book.verified_by} on {book.verified_on}.")
    if book.confirmation:
        out.append(f"Confirmation: {book.confirmation}.")
    if book.permission_from:
        out.append(f"Permission from {book.permission_from} on {book.permission_date}.")
    if book.credit:
        out.append(f"Credit: {book.credit}.")
    if book.rights_note:
        out.append(book.rights_note)
    return " ".join(out)
