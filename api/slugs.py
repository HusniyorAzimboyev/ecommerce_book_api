"""Slug helpers shared by the models and the data migrations.

Kept free of model imports so migrations can use it safely.
"""
from django.utils.text import slugify

MAX_LEN = 50          # default SlugField length
ROOM_FOR_SUFFIX = 6   # space kept for "-2", "-3", ...

_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "j", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "",
    "ы": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    # Uzbek Cyrillic extras
    "ў": "o", "қ": "q", "ғ": "g", "ҳ": "h",
}


def transliterate(text):
    """Turn Cyrillic letters into Latin ones; every other character is kept."""
    return "".join(_CYRILLIC.get(ch.lower(), ch) for ch in text)


def make_slug(text, fallback):
    """Slug for `text`, or `fallback` when the text gives nothing usable (e.g. '???')."""
    base = slugify(transliterate(text or ""))[: MAX_LEN - ROOM_FOR_SUFFIX].strip("-")
    return base or fallback


def unique_slug(model, text, fallback, exclude_pk=None):
    """A slug for `text` that no other row of `model` uses yet (adds -2, -3, ...)."""
    base = make_slug(text, fallback)
    taken = model.objects.all()
    if exclude_pk is not None:
        taken = taken.exclude(pk=exclude_pk)
    slug, n = base, 2
    while taken.filter(slug=slug).exists():
        slug = f"{base}-{n}"
        n += 1
    return slug
