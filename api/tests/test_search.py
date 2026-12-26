"""Search ignores apostrophe style, case and script: "o'tkan" finds "Oʻtkan kunlar"."""
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TransactionTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from api.models import Author, Book, BookAuthor
from api.textnorm import normalize
from api.tests.helpers import PUBLISHED

TITLE = "Oʻtkan kunlar"  # U+02BB, as stored on the site


class NormalizeTests(SimpleTestCase):
    def test_every_apostrophe_becomes_one_sign(self):
        for typed in ["o'zbek", "oʻzbek", "o`zbek", "o‘zbek", "o’zbek", "oʼzbek", "o´zbek"]:
            self.assertEqual(normalize(typed), "o'zbek", typed)

    def test_g_with_any_apostrophe_is_the_same(self):
        self.assertEqual({normalize(f"g{a}afur") for a in "'ʻʼ`‘’"}, {"g'afur"})

    def test_case_and_spacing_are_ignored(self):
        self.assertEqual(normalize("  OʻZBEK\n  Kitoblari "), "o'zbek kitoblari")

    def test_cyrillic_becomes_latin(self):
        self.assertEqual(normalize("Ўзбек кунлар"), "o'zbek kunlar")
        self.assertEqual(normalize("Абдулла Қодирий"), "abdulla qodiriy")
        self.assertEqual(normalize("Ғафур Ғулом"), "g'afur g'ulom")
        self.assertEqual(normalize("маъно"), "ma'no")

    def test_ye_only_at_the_start_of_a_word_or_after_a_vowel(self):
        self.assertEqual(normalize("Ер"), "yer")
        self.assertEqual(normalize("мезон"), "mezon")

    def test_tk_and_tg_are_the_same_text(self):
        self.assertEqual(normalize("Oʻtkan"), normalize("o'tgan"))
        self.assertEqual(normalize("ўткан"), normalize("ўтган"))
        self.assertEqual(normalize("Oʻtkan kunlar"), "o'tgan kunlar")

    def test_the_rule_leaves_ordinary_words_alone(self):
        for word in ["kitob", "qadam", "kitoblar", "Navoiy", "bahor", "kuz", "gul", "tarix", "toshkent"]:
            self.assertEqual(normalize(word), word.lower(), word)
        # only the pair tk/tg is folded: no general k/g (or t/d) fuzzing
        self.assertNotEqual(normalize("kitob"), normalize("gitob"))
        self.assertNotEqual(normalize("qadam"), normalize("qatam"))

    def test_empty(self):
        self.assertEqual((normalize(""), normalize(None)), ("", ""))


class SearchApiTests(APITestCase):
    def setUp(self):
        self.qodiriy = Author.objects.create(name="Abdulla Qodiriy")
        self.otkan = Book.objects.create(title=TITLE, pages=10, language="uz", **PUBLISHED,
                                         description="Tarixiy roman, Ўзбек адабиёти.")
        BookAuthor.objects.create(book=self.otkan, author=self.qodiriy)
        other = Author.objects.create(name="Oybek")
        self.navoiy = Book.objects.create(title="Navoiy", pages=10, description="d", **PUBLISHED)
        BookAuthor.objects.create(book=self.navoiy, author=other)

    def titles(self, query):
        resp = self.client.get(reverse("book-list"), {"search": query})
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return [b["title"] for b in resp.data["results"]]

    def test_title_found_however_it_is_typed(self):
        for query in ["o'tkan", "oʻtkan", "o`tkan", "O‘TKAN", "ўткан", "ўтган", "Ўтган кунлар", "o'tgan", "o'tkan kunlar"]:
            self.assertEqual(self.titles(query), [TITLE], query)

    def test_author_found_in_any_case_and_script(self):
        for query in ["QODIRIY", "qodiriy", "Қодирий", "abdulla qodiriy"]:
            self.assertEqual(self.titles(query), [TITLE], query)

    def test_description_is_searched_in_any_script(self):
        self.assertEqual(self.titles("o'zbek adabiyoti"), [TITLE])
        self.assertEqual(self.titles("tarixiy"), [TITLE])

    def test_every_word_must_match(self):
        self.assertEqual(self.titles("o'tkan navoiy"), [])

    def test_no_match(self):
        self.assertEqual(self.titles("zzz"), [])

    def test_book_with_two_authors_is_listed_once(self):
        BookAuthor.objects.create(book=self.otkan, author=Author.objects.create(name="Qodiriy Jr"), position=1)
        self.assertEqual(self.titles("qodiriy"), [TITLE])

    def test_ordinary_words_still_find_only_their_books(self):
        kitob = Book.objects.create(title="Kitob", pages=1, description="d", **PUBLISHED)
        Book.objects.create(title="Qadam", pages=1, description="d", **PUBLISHED)
        self.assertEqual(self.titles("kitob"), ["Kitob"])
        self.assertEqual(self.titles("qadam"), ["Qadam"])
        self.assertEqual(kitob.search_text, "kitob d")

    def test_empty_search_lists_everything(self):
        self.assertEqual(len(self.titles("")), 2)

    def test_a_lone_apostrophe_is_an_ordinary_character(self):
        self.assertEqual(self.titles("'"), [TITLE])  # not read as a quote mark


class KeepSearchFieldsFreshTests(APITestCase):
    def test_filled_on_create(self):
        author = Author.objects.create(name="Қодирий")
        book = Book.objects.create(title=TITLE, pages=1, description="Roman")
        self.assertEqual(author.search_name, "qodiriy")
        self.assertEqual(book.search_text, "o'tgan kunlar roman")

    def test_follows_a_rename(self):
        author = Author.objects.create(name="Oybek")
        author.name = "Musa Toshmuhammad Oybek"
        author.save()
        author.refresh_from_db()
        self.assertEqual(author.search_name, "musa toshmuhammad oybek")

        book = Book.objects.create(title="Old", pages=1, description="d")
        book.title = "Oʻtkan"
        book.save(update_fields=["title"])  # a partial save of the title must refresh the search field
        book.refresh_from_db()
        self.assertEqual(book.search_text, "o'tgan d")

    def test_stock_changes_leave_it_alone(self):
        book = Book.objects.create(title="Old", pages=1, description="d")
        book.increase_stock(1)
        book.refresh_from_db()
        self.assertEqual(book.search_text, "old d")

    def test_not_exposed_by_the_api(self):
        Book.objects.create(title="Old", pages=1, description="d", **PUBLISHED)
        resp = self.client.get(reverse("book-list"))
        self.assertNotIn("search_text", resp.data["results"][0])


class FillSearchFieldsMigrationTests(TransactionTestCase):
    """0019 fills the new columns for books and authors that existed before them."""
    before = [("api", "0017_book_text")]
    after = [("api", "0021_rights_proof")]

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        return MigrationExecutor(connection).loader.project_state(target).apps

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_existing_rows_are_filled(self):
        old = self.migrate(self.before)
        author = old.get_model("api", "Author").objects.create(name="Абдулла Қодирий", slug="abdulla")
        old.get_model("api", "Book").objects.create(
            title=TITLE, pages=10, description="Roman", price=1, stock=1)

        self.migrate(self.after)

        self.assertEqual(Author.objects.get(pk=author.pk).search_name, "abdulla qodiriy")
        self.assertEqual(Book.objects.get().search_text, "o'tgan kunlar roman")


class RefillMigrationTests(TransactionTestCase):
    """0020 repairs values that 0019 stored before the tk/tg rule existed (as on the live site)."""

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        return MigrationExecutor(connection).loader.project_state(target).apps

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_stale_values_are_recomputed_like_save_does(self):
        old = self.migrate([("api", "0019_fill_search_fields")])
        old.get_model("api", "Author").objects.create(name="Abdulla Qodiriy", slug="abdulla", search_name="x")
        old.get_model("api", "Book").objects.create(
            title=TITLE, pages=10, description="Roman", price=1, stock=1, search_text="o'tkan kunlar roman")

        self.migrate([("api", "0021_rights_proof")])

        self.assertEqual(Book.objects.get().search_text, "o'tgan kunlar roman")
        self.assertEqual(Author.objects.get().search_name, "abdulla qodiriy")
        # the same value save() would write
        book = Book.objects.get()
        book.save(update_fields=["title", "description"])
        self.assertEqual(book.search_text, "o'tgan kunlar roman")
