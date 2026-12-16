"""The book's flowing text for the online reader (written by tools/bookmaker as <slug>.text.json).

    {"version": 1, "title": "...", "language": "uz", "script": "latin",
     "chapters": [{"id": "c1", "title": "...", "html": "<p>...</p>"}, ...]}

The admin checks the file when it is uploaded, so a broken file cannot reach readers.
The reader sanitises the HTML again before it shows it.
"""
import json

from django.core.exceptions import ValidationError

MAX_BYTES = 8 * 1024 * 1024
SUPPORTED_VERSIONS = (1,)


def validate_book_text(file):
    name = getattr(file, "name", "") or ""
    if not name.lower().endswith(".json"):
        raise ValidationError("The reader text must be the .text.json file made by the bookmaker.")
    size = getattr(file, "size", None)
    if size is not None and size > MAX_BYTES:
        raise ValidationError(f"The reader text is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    try:
        file.open("rb")
        raw = file.read(MAX_BYTES + 1)
        file.seek(0)
    except (OSError, ValueError):
        # a stored file that is no longer there is not an upload problem
        return
    if len(raw) > MAX_BYTES:
        raise ValidationError(f"The reader text is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValidationError("The reader text is not valid UTF-8 JSON.")
    problem = describe_problem(data)
    if problem:
        raise ValidationError(problem)


def describe_problem(data):
    """None when `data` is a usable book text, otherwise a sentence saying what is wrong."""
    if not isinstance(data, dict):
        return "The reader text must be a JSON object."
    if data.get("version") not in SUPPORTED_VERSIONS:
        return f"Unsupported reader text version {data.get('version')!r}."
    chapters = data.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        return "The reader text has no chapters."
    for number, chapter in enumerate(chapters, start=1):
        if not isinstance(chapter, dict):
            return f"Chapter {number} is not an object."
        for key in ("id", "title", "html"):
            if not isinstance(chapter.get(key), str):
                return f"Chapter {number} has no text for {key!r}."
        if not chapter["html"].strip():
            return f"Chapter {number} is empty."
    return None
