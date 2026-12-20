# Bookmaker

Turns a plain text file and a small metadata file into what the Book Journey library needs for one book:

- a **phone-friendly PDF** (small pages, selectable text, embedded fonts, page numbers, contents, a title page and a source page),
- a **1200 × 1800 cover** in a colour per genre,
- a **`<slug>.text.json`**: the same chapters as flowing text, which the online reader uses for font size and page turns (upload it in the admin as the book's "Reader text"),
- a **`book.json`** with every field of the admin form, and a **`report.txt`**,
- for a whole folder of books, a **`catalog.csv`**.

It checks the rights record before it builds anything, and refuses books that fail it. See the content plan for the reasons.

## Needs

Python 3.11 or newer, and Microsoft Edge, Google Chrome or Chromium (it uses the browser to lay out pages). No packages to install. If the browser is somewhere unusual, set `BOOKMAKER_BROWSER` to its full path.

## One book

```text
books/padarkush/
  book.toml      the metadata and the rights record
  text.md        the text
  cover-art.png  optional: a painted cover picture (see below)
```

```powershell
cd tools/bookmaker
python -m bookmaker check examples/demo-namuna        # check only, writes nothing
python -m bookmaker build examples/demo-namuna --out out
python -m bookmaker build-all books --out out         # every books/*/book.toml, plus out/catalog.csv
python -m bookmaker fonts --out out                   # a picture of every Uzbek letter in the default fonts
```

`examples/demo-namuna` is a **demo with a made-up author**. It shows every feature. Never publish it.

### Painted covers

Without art, the cover is a plain coloured design. To get an illustrated cover, put a picture named `cover-art.png`
(or `.jpg`, `.webp`; or name it with `[cover] art = "file.png"` in `book.toml`) in the book's folder. The tool lays the
title, author, genre label and the Book Journey mark over it, with a dark shade at the top and bottom so the text stays
readable. If the AI tool already painted the text into the picture, set `[cover] overlay = false` and the tool adds none.
The picture should be 2:3 portrait and at least 1200x1800 (smaller is accepted down to 800x1200 with a warning;
anything smaller is refused), with a calm dark top third and no real person's face. Check every letter of any text the AI
painted (Uzbek `Oʻ`, `Gʻ` and `Choʻ` often go wrong); if it cannot be fixed, leave out `overlay = false` and use a
picture with no text.

## book.toml

See `examples/demo-namuna/book.toml`. The parts that matter:

| Key | Meaning |
|---|---|
| `slug`, `title`, `subtitle` | The slug names the output folder. |
| `language` / `script` | `uz`, `ru`, `en`, `other` / `latin`, `cyrillic`. |
| `genre` | One of `novel stories poetry epic drama folklore history philosophy law children`. |
| `year`, `publisher`, `description` | Description should be 200+ characters, written by us. |
| `[[people]]` | `name`, `role` (`author` or `translator`), `born`, `died`. Every person needs `died` for a public-domain book. |
| `[rights]` | `status` (`public_domain`, `permission`, `licensed`), `edition`, `source_url`, `verified_by`, `verified_on` are all required. |
| `credit` | Optional attribution line, printed on the last page and kept in the rights note (needed for Wikisource texts, which are CC BY-SA). |
| `confirmation` | Required for amber authors (died 1956 to 1971): who confirmed it and when. |
| `permission_from`, `permission_date` | Required for `permission` and `licensed` books. |
| `[cover]` | Optional. `art` names the painted cover picture; without it the tool looks for `cover-art.png`, `.jpg`, `.jpeg`, `.webp` in the folder. `overlay = false` means the picture already has the title and names painted in, so the tool only fits it to 1200x1800 and adds no text. |
| `[layout]` | `page` (mm, default `120x190`), `font_size` (pt, default 11.5), `justify`, `font_file`, `normalize_apostrophes`. |

### Rights tiers (computed from `died`)

| Tier | Author died | The tool |
|---|---|---|
| green | this year minus 71, or earlier (1955 or earlier in 2026) | builds |
| amber | after that, up to 1971 | stops unless `rights.confirmation` is filled in |
| red | later, alive, or unknown | stops: use `permission` or `licensed` |

The years are a cautious reading of Uzbekistan's life + 70 rule (it was life + 50 until about 2021). **A lawyer has to confirm them** before anyone relies on this. Translators are checked the same way. The tool cannot check the edition, the translator's rights or the cover: that is the person's job, and the report says so.

## text.md

```text
# Chapter title          new chapter, new page, listed in the contents
## Section               heading inside a chapter
* * *                    scene break
> text                   quotation or epigraph
@Name: speech            a line of a play
~~~                      verse: lines kept, blank line = new stanza (indent a line with 2+ spaces)
...
~~~
*italic*  **bold**       emphasis
<!-- comment -->         ignored
```

Wrapped lines are joined into one paragraph, a blank line starts a new one. The text is never edited. The one optional exception is `normalize_apostrophes = true`, which turns a plain or curly apostrophe after o or g into the Uzbek letter ʻ (U+02BB) and reports how many it changed.

## Broken hyphens and joined words (textcheck / textfix)

Texts copied from wikis or scans often keep the hyphen where a line was broken (`oʻzga-rishni`) or have words stuck together. The tool never fixes these by itself:

```powershell
python -m bookmaker textcheck books --out out      # a report and a proposed fixes file per book, in out/textcheck/
python -m bookmaker textfix books/oʻtkan-kunlar    # dry run of books/<slug>/fixes.txt
python -m bookmaker textfix books/oʻtkan-kunlar --write
python -m bookmaker build books/oʻtkan-kunlar --out out
```

The report sorts hyphenated words: **A** (the joined spelling also appears in the book), **B** (the part after the hyphen is an ending), **C1** (a part is only a short piece of a word), **C2** (a part is not a word the book uses on its own), and leaves real compounds and particles (`ota-ona`, `dedi-da`) alone. It also lists run-together words, letters spaced out (`B i t d i`) and lines in capitals that were probably headings. A person reads it, edits the proposed file (one `broken => fixed` per line, `#` switches a line off) and saves it as `books/<slug>/fixes.txt`. Only whole words are replaced, capitals and the text's own apostrophes and line endings are kept. The word lists are for Uzbek in the Latin script. Other books are skipped.

## What it checks

- Rights record and tiers, genre, language, page size, description length.
- **Every character can be drawn** by an installed font. If not, the build stops and names the letter (put a font with it in the book folder and set `layout.font_file`).
- The PDF has pages, the cover is exactly 1200 × 1800, the PDF is under 15 MB (warning), the embedded fonts are listed.

## What it cannot do (a person must)

- Confirm the rights note, and have a second person read it.
- Proofread at least 10% of the pages against the source edition.
- Open the PDF on a real phone.
- Write or review the Uzbek description and author bio.

`book.json` always has `"is_published": false`. A person switches it on in the admin after the checklist.

## Limits

- The contents page lists chapters as links, without page numbers (the browser cannot know them).
- The PDF is not "linearized" (fast web view). The reader fetches byte ranges, which works, but a first page can load slower on very large books.
- Fonts come from the machine: Georgia and Cambria on Windows. A book that must look the same everywhere should bundle a font with `layout.font_file`.
- A 1,000-page, 165,000-word test book builds in about 12 seconds to a 3 MB PDF.

## Tests

```powershell
cd tools/bookmaker
python -m unittest discover -s tests -t .
```

The rendering tests are skipped when no browser is found.

## Next

A Django management command `import_books` could read `catalog.csv` and the output folders and create the authors, genres and books in one go.
