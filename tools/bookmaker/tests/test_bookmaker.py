"""Run from tools/bookmaker:  python -m unittest discover -s tests -t .

The rendering tests need Edge, Chrome or Chromium and are skipped without one.
"""
import csv
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bookmaker import build, lint, markup, meta, render  # noqa: E402

DEMO = ROOT / "examples" / "demo-namuna"
TODAY = 2026

try:
    render.find_browser()
    HAVE_BROWSER = True
except render.BrowserNotFound:
    HAVE_BROWSER = False


def demo_copy(tmp: Path, toml_edit=None, text_edit=None) -> Path:
    dst = tmp / "book"
    shutil.copytree(DEMO, dst)
    if toml_edit:
        p = dst / "book.toml"
        p.write_text(toml_edit(p.read_text(encoding="utf-8")), encoding="utf-8")
    if text_edit:
        p = dst / "text.md"
        p.write_text(text_edit(p.read_text(encoding="utf-8")), encoding="utf-8")
    return dst


def make_png(path: Path, width: int, height: int, rgb=(40, 90, 140)) -> Path:
    """A plain single-colour PNG, written without any imaging library."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgb) * width
    raw = zlib.compress(row * height, 1)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", raw) + chunk(b"IEND", b""))
    return path


class ImageSizeTests(unittest.TestCase):
    def test_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(render.image_size(make_png(Path(tmp) / "a.png", 30, 20)), (30, 20))

    def test_jpeg_header(self):
        import struct
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.jpg"
            app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9
            sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, 1800, 1200, 3) + b"\x00" * 6
            p.write_bytes(b"\xff\xd8" + app0 + sof + b"\xff\xd9")
            self.assertEqual(render.image_size(p), (1200, 1800))

    def test_webp_lossy_and_lossless(self):
        import struct
        with tempfile.TemporaryDirectory() as tmp:
            lossy = Path(tmp) / "a.webp"
            lossy.write_bytes(b"RIFF" + b"\x00" * 4 + b"WEBPVP8 " + b"\x00" * 7 + b"\x9d\x01\x2a"
                              + struct.pack("<HH", 1200, 1800))
            self.assertEqual(render.image_size(lossy), (1200, 1800))
            lossless = Path(tmp) / "b.webp"
            bits = (1200 - 1) | ((1800 - 1) << 14)
            lossless.write_bytes(b"RIFF" + b"\x00" * 4 + b"WEBPVP8L" + b"\x00" * 4 + b"\x2f"
                                 + struct.pack("<I", bits) + b"\x00" * 4)
            self.assertEqual(render.image_size(lossless), (1200, 1800))

    def test_not_an_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.png"
            p.write_bytes(b"hello")
            self.assertIsNone(render.image_size(p))


class CoverArtTests(unittest.TestCase):
    def prepared(self, width, height, name="cover-art.png", toml_edit=None):
        with tempfile.TemporaryDirectory() as tmp:
            src = demo_copy(Path(tmp), toml_edit)
            make_png(src / name, width, height)
            result, _ = build.prepare(src, TODAY)
            return result

    def test_no_art_is_fine(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, _ = build.prepare(demo_copy(Path(tmp)), TODAY)
            self.assertNotIn("cover_art", result.info)
            self.assertFalse(any("cover art" in m for m in result.errors + result.warnings))

    def test_full_size_art_is_accepted_without_warning(self):
        result = self.prepared(1200, 1800)
        self.assertEqual(result.info["cover_art"]["size"], [1200, 1800])
        self.assertFalse(any("cover art" in m for m in result.errors + result.warnings))

    def test_common_ai_size_is_accepted_with_a_softness_warning(self):
        result = self.prepared(1024, 1536)
        self.assertFalse(any("cover art" in m for m in result.errors))
        self.assertTrue(any("enlarged" in m for m in result.warnings), result.warnings)

    def test_tiny_art_is_refused(self):
        result = self.prepared(600, 900)
        self.assertTrue(any("minimum is 800x1200" in m for m in result.errors), result.errors)

    def test_wrong_shape_warns_about_cropping(self):
        result = self.prepared(1800, 1800)
        self.assertTrue(any("cropped" in m for m in result.warnings), result.warnings)

    def test_named_art_that_is_missing_is_an_error(self):
        result = self.prepared(1200, 1800, toml_edit=lambda s: s + '\n[cover]\nart = "nope.png"\n')
        self.assertTrue(any("cover art not found" in m for m in result.errors), result.errors)


class TierTests(unittest.TestCase):
    def test_boundaries_for_2026(self):
        self.assertEqual(meta.green_until(TODAY), 1955)
        self.assertEqual(meta.tier(1955, TODAY), "green")
        self.assertEqual(meta.tier(1956, TODAY), "amber")
        self.assertEqual(meta.tier(1971, TODAY), "amber")
        self.assertEqual(meta.tier(1972, TODAY), "red")
        self.assertEqual(meta.tier(None, TODAY), "red")

    def test_the_boundary_moves_with_the_year(self):
        self.assertEqual(meta.tier(1956, 2027), "green")

    def test_known_authors(self):
        for died, expected in ((1938, "green"), (1501, "green"), (1966, "amber"), (1968, "amber")):
            self.assertEqual(meta.tier(died, TODAY), expected)


class ValidateTests(unittest.TestCase):
    def check(self, toml_edit=None):
        with tempfile.TemporaryDirectory() as tmp:
            book = meta.load(demo_copy(Path(tmp), toml_edit))
            return meta.validate(book, TODAY)

    def test_demo_is_valid(self):
        errors, _ = self.check()
        self.assertEqual(errors, [])

    def test_amber_needs_a_confirmation(self):
        errors, _ = self.check(lambda s: s.replace("died = 1900", "died = 1966"))
        self.assertTrue(any("amber" in e for e in errors), errors)
        errors, _ = self.check(lambda s: s.replace("died = 1900", "died = 1966")
                               .replace('note = "Demo', 'confirmation = "Lawyer X, 2026-12-01"\nnote = "Demo'))
        self.assertEqual(errors, [])

    def test_red_cannot_be_public_domain(self):
        errors, _ = self.check(lambda s: s.replace("died = 1900", "died = 2010"))
        self.assertTrue(any("still protected" in e for e in errors), errors)

    def test_unknown_death_year_is_an_error(self):
        errors, _ = self.check(lambda s: s.replace("died = 1900\n", ""))
        self.assertTrue(any("'died' is missing" in e for e in errors), errors)

    def test_every_translator_is_checked_too(self):
        extra = '\n[[people]]\nname = "T"\nrole = "translator"\ndied = 1990\n'
        errors, _ = self.check(lambda s: s.replace("[rights]", extra + "\n[rights]", 1))
        self.assertTrue(any("translator" in e for e in errors), errors)

    def test_rights_evidence_is_required(self):
        for key in ("edition", "source_url", "verified_by", "verified_on"):
            errors, _ = self.check(lambda s, k=key: "\n".join(l for l in s.splitlines() if not l.startswith(k)))
            self.assertTrue(any(f"rights.{key}" in e for e in errors), (key, errors))

    def test_permission_books_need_who_and_when(self):
        errors, _ = self.check(lambda s: s.replace('status = "public_domain"', 'status = "permission"'))
        self.assertTrue(any("permission_from" in e for e in errors), errors)
        errors, _ = self.check(lambda s: s.replace('status = "public_domain"',
                                                   'status = "permission"\npermission_from = "Publisher X"\npermission_date = "2026-12-01"'))
        self.assertEqual(errors, [])

    def test_bad_genre_and_page_size(self):
        errors, _ = self.check(lambda s: s.replace('genre = "stories"', 'genre = "nonsense"').replace("120x190", "big"))
        self.assertTrue(any("genre" in e for e in errors))
        self.assertTrue(any("layout.page" in e for e in errors))

    def test_short_description_is_only_a_warning(self):
        errors, warnings = self.check(lambda s: s.replace(s[s.index('description = """'):s.index('[[people]]')],
                                                          'description = "Short."\n\n'))
        self.assertEqual(errors, [])
        self.assertTrue(any("description" in w for w in warnings))

    def test_slug_from_title_and_cyrillic(self):
        self.assertEqual(meta.slugify("Oʻtkan kunlar"), "otkan-kunlar")
        self.assertEqual(meta.slugify("Ўткан кунлар"), "otkan-kunlar")

    def test_rights_summary_mentions_the_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = meta.load(demo_copy(Path(tmp)))
            text = meta.rights_summary(book, TODAY)
        for part in ("public_domain", "Namuna Muallif", "1840-1900", "green", "Edition used", "Checked by Demo"):
            self.assertIn(part, text)


class MarkupTests(unittest.TestCase):
    def test_chapters_paragraphs_and_inline(self):
        parsed = markup.parse("# One\n\nline a\nline b\n\nsecond *it* and **bold**\n\n# Two\n\ntext")
        self.assertEqual([c.title for c in parsed.chapters], ["One", "Two"])
        self.assertIn("<p>line a line b</p>", parsed.chapters[0].html)
        self.assertIn("<i>it</i>", parsed.chapters[0].html)
        self.assertIn("<b>bold</b>", parsed.chapters[0].html)

    def test_text_is_escaped(self):
        parsed = markup.parse("# T\n\n<script>alert(1)</script> & more")
        self.assertNotIn("<script>", parsed.chapters[0].html)
        self.assertIn("&lt;script&gt;", parsed.chapters[0].html)

    def test_verse_keeps_lines_and_stanzas(self):
        parsed = markup.parse("# V\n\n~~~\na\n  b\n\nc\n~~~\n")
        html = parsed.chapters[0].html
        self.assertEqual(html.count('class="st"'), 2)
        self.assertIn('class="l in">b<', html)

    def test_play_lines_and_scene_break_and_quote(self):
        parsed = markup.parse("# P\n\n@Boy: Salom!\n\n* * *\n\n> epigraph\n")
        html = parsed.chapters[0].html
        self.assertIn('<span class="who">Boy</span>', html)
        self.assertIn('class="orn"', html)
        self.assertIn("<blockquote>", html)

    def test_comments_are_dropped_and_untitled_front_text_kept(self):
        parsed = markup.parse("front text\n<!-- hidden -->\n\n# One\n\nx")
        self.assertEqual(parsed.chapters[0].title, "")
        self.assertNotIn("hidden", parsed.chapters[0].html)

    def test_apostrophes(self):
        self.assertEqual(markup.count_bad_apostrophes("O'zbek g‘oya o`rdak so'z yo'q"), 5)
        fixed = markup.fix_apostrophes("O'zbek g‘oya She'r")
        self.assertEqual(fixed, "Oʻzbek gʻoya She'r")  # the apostrophe in She'r is a different sign
        self.assertEqual(markup.count_bad_apostrophes(fixed), 0)


@unittest.skipUnless(HAVE_BROWSER, "no Edge/Chrome/Chromium found")
class RenderTests(unittest.TestCase):
    def test_glyph_check_finds_only_the_missing_letter(self):
        bad = render.missing_glyphs("ʻ ғ қ ҳ ў Қ Ғ Ҳ Ў abc ͸", '"Georgia","Times New Roman",serif')
        self.assertEqual(bad, ["͸"])

    def test_build_demo(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            result = build.build(DEMO, out, TODAY)
            self.assertTrue(result.ok, result.errors)
            d = out / "namuna-kitob"
            self.assertGreaterEqual(result.info["pages"], 6)
            self.assertEqual(render.png_size(d / "cover.png"), (1200, 1800))
            pdf = (d / "namuna-kitob.pdf").read_bytes()
            self.assertTrue(pdf.startswith(b"%PDF"))
            info = render.pdf_info(d / "namuna-kitob.pdf")
            self.assertTrue(info["fonts"])
            m = json.loads((d / "book.json").read_text(encoding="utf-8"))
            self.assertFalse(m["is_published"])
            self.assertEqual((m["language"], m["script"], m["genre"], m["rights"]), ("uz", "latin", "stories", "public_domain"))
            self.assertEqual(m["pages"], result.info["pages"])
            self.assertIn("Edition used", m["rights_note"])
            self.assertEqual(len(m["sha256"]["pdf"]), 64)
            text = json.loads((d / m["files"]["text"]).read_text(encoding="utf-8"))
            self.assertEqual(text["version"], 1)
            self.assertEqual(text["title"], m["title"])
            self.assertTrue(text["chapters"] and all(c["html"] for c in text["chapters"]))
            self.assertEqual(len(m["sha256"]["text"]), 64)
            self.assertIn("apostrophes_fixed", result.info)

    def test_painted_cover_is_built_from_the_art(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = demo_copy(Path(tmp))
            make_png(src / "cover-art.png", 1200, 1800, rgb=(250, 20, 20))
            result = build.build(src, Path(tmp) / "out", TODAY)
            self.assertTrue(result.ok, result.errors)
            cover = Path(tmp) / "out" / "namuna-kitob" / "cover.png"
            self.assertEqual(render.png_size(cover), (1200, 1800))
            self.assertIn("painted art", (Path(tmp) / "out" / "namuna-kitob" / "report.txt").read_text(encoding="utf-8"))
            plain = Path(tmp) / "plain"
            plain_src = demo_copy(Path(tmp) / "p")
            build.build(plain_src, plain, TODAY)
            self.assertNotEqual(cover.read_bytes(), (plain / "namuna-kitob" / "cover.png").read_bytes())

    def test_art_with_its_own_text_gets_no_overlay(self):
        from bookmaker import templates
        with tempfile.TemporaryDirectory() as tmp:
            src = demo_copy(Path(tmp), lambda s: s + "\n[cover]\noverlay = false\n")
            book = meta.load(src)
            self.assertFalse(book.cover_overlay)
            page = templates.cover_html(book, "cover-art.png")
            self.assertNotIn(book.title, page)
            self.assertIn("cover-art.png", page)
            self.assertIn(book.title, templates.cover_html(meta.load(demo_copy(Path(tmp) / "x")), "cover-art.png"))
            make_png(src / "cover-art.png", 1200, 1800, rgb=(10, 120, 60))
            result = build.build(src, Path(tmp) / "out", TODAY)
            self.assertTrue(result.ok, result.errors)
            self.assertEqual(render.png_size(Path(tmp) / "out" / "namuna-kitob" / "cover.png"), (1200, 1800))

    def test_a_blocked_book_produces_no_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = demo_copy(Path(tmp), lambda s: s.replace("died = 1900", "died = 1968"))
            out = Path(tmp) / "out"
            result = build.build(src, out, TODAY)
            self.assertFalse(result.ok)
            self.assertFalse((out / "namuna-kitob").exists())

    def test_unprintable_letter_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = demo_copy(Path(tmp), text_edit=lambda s: s + "\n\nBelgi: ͸ shu.\n")
            result = build.build(src, Path(tmp) / "out", TODAY)
            self.assertFalse(result.ok)
            self.assertTrue(any("U+0378" in e for e in result.errors), result.errors)

    def test_build_all_writes_a_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "books"
            shutil.copytree(DEMO, root / "a")
            out = Path(tmp) / "out"
            results = [build.build(root / "a", out, TODAY)]
            path = build.write_catalog(results, out)
            with path.open(encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["slug"], "namuna-kitob")
            self.assertEqual(rows[0]["authors"], "Namuna Muallif")
            self.assertTrue(rows[0]["pdf"].endswith(".pdf"))


class TextCheckTests(unittest.TestCase):
    """The text check only reports; the fixes file is what changes a book."""

    TEXT = (
        "# Bob\n\n"
        "Bu kishining ishi emas. Bu kishi-ning ishi emas. Ular bir-ikki kun turdi-da ketdi. Bir-ikki kishi keldi. Bir kishi, ikki kishi.\n\n"
        "Bu oʻzga-rishni kutdi. Oʻzgarish ham, oʻzgarishlar ham bor edi. Uzoq yoʻl. Ular yozil-gʻanidan keyin ketdi.\n\n"
        "B i t d i\n\nYOZGʻUCHIDAN\n\n"
    )

    def check(self, text=None):
        return lint.check_text("x", "X", text or self.TEXT)

    def test_a_hyphen_before_an_ending_is_reported_with_the_joined_spelling(self):
        r = self.check(self.TEXT + "Kishining uyi. " * 3)
        hit = next(h for h in r.of("hyphen") if h.word == "kishi-ning")
        self.assertEqual(hit.suggestion, "kishining")
        self.assertEqual(hit.tier, "A")

    def test_real_compounds_and_particles_are_left_alone(self):
        r = self.check()
        words = {h.word for h in r.hits}
        self.assertNotIn("turdi-da", words)
        self.assertNotIn("bir-ikki", words)

    def test_a_piece_that_is_not_a_word_is_reported(self):
        r = self.check()
        self.assertIn("yozil-gʻanidan", {h.word for h in r.of("hyphen", "C2")})

    def test_spaced_letters_and_capital_lines_are_found(self):
        r = self.check()
        self.assertEqual([h.suggestion for h in r.of("spaced")], ["Bitdi"])
        self.assertEqual([h.word for h in r.of("caps")], ["YOZGʻUCHIDAN"])

    def test_run_together_finder_flags_glued_words_but_not_helper_verbs_or_names(self):
        text = ("Ochib kirdi. " * 6 + "Ichkariga bordi. " * 4 + "Qilaberingiz, dedi. Qila beringiz. Bering. " * 4
                + "Qil. Qil. Qil. Qil. Qil. Ular ochibichkariga kirdi. Siz qilaberingiz. "
                + "Xudoy aytdi. Xudoy kuldi. Bachcha keldi. Bachcha ketdi. Xudoy bachcha. Xudoybachcha keldi.")
        r = self.check(text)
        words = {h.word for h in r.of("joined")}
        self.assertIn("ochibichkariga", words)
        self.assertNotIn("qilaberingiz", words)       # verb + helper written together is normal
        self.assertNotIn("xudoybachcha", words)       # always capitalised: a name

    def test_the_check_changes_nothing(self):
        before = self.TEXT
        self.check(before)
        self.assertEqual(before, self.TEXT)

    def test_fixes_replace_whole_words_only_and_keep_capitals_and_apostrophes(self):
        src = "Oʻzga-rishni ko‘rdi. oʻzga-rishni yana. Oʻzga-rishnilar emas. Bo‘l-g‘an edi.\r\n"
        pairs = lint.parse_fixes("oʻzga-rishni => oʻzgarishni\nboʻl-gʻan => boʻlgʻan\n# bu => u\n")
        out, done = lint.apply_fixes(src, pairs)
        self.assertEqual(out, "Oʻzgarishni ko‘rdi. oʻzgarishni yana. Oʻzga-rishnilar emas. Bo‘lg‘an edi.\r\n")
        self.assertEqual(done["oʻzga-rishni"], 2)

    def test_a_line_fix_turns_a_whole_capital_line_into_a_heading_and_nothing_else(self):
        src = "Yorqin. Birinchi majlis keldi.\r\n\r\nBIRINCHI MAJLIS\r\n\r\nPoʻlat BIRINCHI MAJLIS dedi.\r\nTO’RTINCHI MAJLIS\r\n"
        pairs = lint.parse_fixes("line: BIRINCHI MAJLIS => ## Birinchi majlis\nline: TOʻRTINCHI MAJLIS => ## Toʻrtinchi majlis\n")
        out, done = lint.apply_fixes(src, pairs)
        self.assertEqual(out, "Yorqin. Birinchi majlis keldi.\r\n\r\n## Birinchi majlis\r\n\r\n"
                              "Poʻlat BIRINCHI MAJLIS dedi.\r\n## Toʻrtinchi majlis\r\n")
        self.assertEqual(sum(done.values()), 2)

    def test_a_bad_fixes_line_is_refused(self):
        with self.assertRaises(ValueError):
            lint.parse_fixes("just one word\n")

    def test_the_proposed_file_switches_on_only_the_sure_tiers(self):
        r = self.check(self.TEXT + "Kishining uyi. " * 3)
        proposed = lint.proposed_fixes(r)
        self.assertIn("\nkishi-ning => kishining", proposed)
        active = [ln for ln in proposed.splitlines() if ln and not ln.startswith("#")]
        self.assertNotIn("yozil-gʻanidan => yozilgʻanidan", active)


if __name__ == "__main__":
    unittest.main()