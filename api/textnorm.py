"""Search normalisation: make "O'tkan", "Oʻtkan", "o`tkan" and "Ўткан" the same text.

Kept free of model imports so migrations can use it. Both the stored search fields
(Book.search_text, Author.search_name) and the user's query go through `normalize`,
so whatever way a title was typed, the two sides meet in the same form.

Not the same as api.slugs.transliterate: that one makes URL slugs (it drops the tutuq and turns
ў into a plain "o"); this one follows the Uzbek Latin alphabet used by the books' titles.
"""
import unicodedata

# One apostrophe for the whole index. Uzbek Latin writes oʻ / gʻ with U+02BB and the tutuq
# with U+02BC, but people type ' ‘ ’ ` ´ instead (or the same sign for both).
APOSTROPHE = "'"
_APOSTROPHES = dict.fromkeys(map(ord, "‘’`´′ʹʻʼʽʾʿ"), APOSTROPHE)

# For splitting a query: the search box treats ' as a quote mark, so a typed o'tkan (or a lone ')
# must reach `normalize` as a letter. U+02BB is one; `normalize` turns it back into APOSTROPHE.
_APOSTROPHES_AS_LETTERS = dict.fromkeys(map(ord, "'‘’`´′ʹʼʽʾʿ"), "ʻ")

# One narrow spelling rule: "tk" and "tg" are the same text. Cyrillic ўтган is the word Latin
# writers spell o'tgan, but the title is Oʻtkan kunlar (ўткан), so a Cyrillic reader typing
# ўтган must still find it. Only this pair; no general k/g folding.
_FOLDED = (("tk", "tg"),)

_VOWELS = set("аеёиоуэюяўі")

# Uzbek Cyrillic -> Uzbek Latin (lower case; `normalize` lowercases first).
_CYRILLIC = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ё": "yo", "ж": "j", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
    "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ц": "ts", "ч": "ch",
    "ш": "sh", "щ": "shch", "ъ": APOSTROPHE, "ы": "i", "ь": "", "э": "e", "ю": "yu",
    "я": "ya",
    "ў": "o" + APOSTROPHE, "қ": "q", "ғ": "g" + APOSTROPHE, "ҳ": "h",
}


def cyrillic_to_latin(text):
    """Cyrillic letters to Latin; everything else is kept. Expects lower-case text.

    "е" is "ye" at the start of a word or after a vowel, and "e" elsewhere (Uzbek spelling).
    """
    out = []
    prev = " "
    for ch in text:
        if ch == "е":
            out.append("ye" if not prev.isalpha() or prev in _VOWELS else "e")
        else:
            out.append(_CYRILLIC.get(ch, ch))
        prev = ch
    return "".join(out)


def normalize(text):
    """The form used for searching: one apostrophe, lower case, Latin letters, single spaces, tk as tg."""
    # Apostrophes first: NFKC would turn ´ into a space plus a combining accent.
    text = unicodedata.normalize("NFKC", (text or "").translate(_APOSTROPHES)).casefold()
    text = cyrillic_to_latin(text)
    for old, new in _FOLDED:
        text = text.replace(old, new)
    return " ".join(text.split())


def apostrophes_as_letters(text):
    """Swap every apostrophe style for U+02BB so that quote-aware word splitting leaves it alone."""
    return (text or "").translate(_APOSTROPHES_AS_LETTERS)
