"""Authors, genres and the new book fields: models, API payload and the data migration."""
import json
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from api.models import Author, Book, BookAuthor, Genre, LibraryEntry
from api.tests.helpers import PUBLISHED

User = get_user_model()


def make_book(title="B", genre=None, authors=(), **extra):
    # Published and accepted by the publishing rule unless the test says otherwise.
    book = Book.objects.create(title=title, genre=genre, pages=10, description="d", **{**PUBLISHED, **extra})
    for position, author in enumerate(authors):
        BookAuthor.objects.create(book=book, author=author, position=position)
    return book


class SlugTests(TestCase):
    def test_author_slug_is_filled_from_the_name(self):
        self.assertEqual(Author.objects.create(name="Oybek").slug, "oybek")

    def test_same_name_gets_a_numbered_slug(self):
        first = Author.objects.create(name="Jane Smith")
        second = Author.objects.create(name="jane  smith")
        self.assertEqual((first.slug, second.slug), ("jane-smith", "jane-smith-2"))

    def test_cyrillic_name_is_transliterated(self):
        self.assertEqual(Author.objects.create(name="Абдулла Қодирий").slug, "abdulla-qodiriy")

    def test_unusable_name_still_gets_a_slug(self):
        self.assertTrue(Author.objects.create(name="???").slug.startswith("author"))

    def test_resaving_keeps_the_slug(self):
        author = Author.objects.create(name="Oybek")
        author.name = "Oybek Musoxonov"
        author.save()
        self.assertEqual(author.slug, "oybek")

    def test_genre_slug_and_english_name(self):
        genre = Genre.objects.create(name="Web Development")
        self.assertEqual((genre.slug, genre.name_en), ("web-development", "Web Development"))


class GenreLanguageTests(APITestCase):
    def setUp(self):
        self.genre = Genre.objects.create(name="Novel", name_uz="Roman", name_ru="Роман")
        self.plain = Genre.objects.create(name="Poetry")  # no translations

    def name_of(self, genre, **kwargs):
        resp = self.client.get(reverse("genre-detail", args=[genre.id]), **kwargs)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return resp.data["name"]

    def test_defaults_to_english(self):
        self.assertEqual(self.name_of(self.genre), "Novel")

    def test_lang_query_parameter(self):
        for lang, expected in (("uz", "Roman"), ("ru", "Роман"), ("en", "Novel")):
            resp = self.client.get(reverse("genre-detail", args=[self.genre.id]) + f"?lang={lang}")
            self.assertEqual(resp.data["name"], expected)

    def test_accept_language_header(self):
        self.assertEqual(self.name_of(self.genre, HTTP_ACCEPT_LANGUAGE="uz,en;q=0.8"), "Roman")
        self.assertEqual(self.name_of(self.genre, HTTP_ACCEPT_LANGUAGE="de;q=0.9, ru;q=0.5"), "Роман")

    def test_query_parameter_beats_header(self):
        resp = self.client.get(reverse("genre-detail", args=[self.genre.id]) + "?lang=ru",
                               HTTP_ACCEPT_LANGUAGE="uz")
        self.assertEqual(resp.data["name"], "Роман")

    def test_missing_translation_falls_back_to_english(self):
        self.assertEqual(self.name_of(self.plain, HTTP_ACCEPT_LANGUAGE="uz"), "Poetry")

    def test_unknown_language_falls_back_to_english(self):
        resp = self.client.get(reverse("genre-detail", args=[self.genre.id]) + "?lang=zz")
        self.assertEqual(resp.data["name"], "Novel")

    def test_book_genre_name_follows_the_language(self):
        book = make_book(genre=self.genre)
        data = self.client.get(reverse("book-detail", args=[book.id]) + "?lang=uz").data["book"]
        self.assertEqual(data["genre_name"], "Roman")


class BookPayloadTests(APITestCase):
    def setUp(self):
        self.staff = User.objects.create_user(phone_number="+998900000001", password="x", is_staff=True)
        self.genre = Genre.objects.create(name="Novel")
        self.a1 = Author.objects.create(name="David Thomas")
        self.a2 = Author.objects.create(name="Andrew Hunt")
        self.tr = Author.objects.create(name="A Translator")
        self.book = make_book("Two authors", self.genre, [self.a1, self.a2], rights_note="secret",
                              source_url="https://example.org/x", publisher="P", published_year=1999,
                              script="latin")
        BookAuthor.objects.create(book=self.book, author=self.tr, role="translator", position=0)

    def detail(self):
        return self.client.get(reverse("book-detail", args=[self.book.id])).data["book"]

    def test_old_fields_are_still_there(self):
        data = self.detail()
        for key in ("id", "title", "author", "author_name", "genre", "genre_name", "pages",
                    "description", "price", "stock", "active_sale", "cover", "has_pdf"):
            self.assertIn(key, data)
        self.assertEqual(data["author"], self.a1.id)
        self.assertEqual(data["author_name"], "David Thomas, Andrew Hunt")
        self.assertEqual(data["genre"], self.genre.id)
        self.assertEqual(data["genre_name"], "Novel")
        self.assertNotIn("pdf", data)

    def test_new_fields(self):
        data = self.detail()
        self.assertEqual(data["authors"], [{"id": self.a1.id, "name": "David Thomas"},
                                           {"id": self.a2.id, "name": "Andrew Hunt"}])
        self.assertEqual(data["translators"], [{"id": self.tr.id, "name": "A Translator"}])
        self.assertEqual((data["language"], data["script"], data["publisher"], data["published_year"]),
                         ("uz", "latin", "P", 1999))

    def test_staff_only_fields_are_never_exposed(self):
        self.client.force_authenticate(self.staff)
        data = self.detail()
        self.assertNotIn("rights_note", data)
        self.assertNotIn("source_url", data)
        self.assertNotIn("is_published", data)

    def test_rights_is_shown_but_only_changed_in_the_admin(self):
        self.client.force_authenticate(self.staff)
        data = self.detail()
        self.assertEqual(data["rights"], "public_domain")
        # Even staff cannot change it through the API.
        resp = self.client.patch(reverse("book-detail", args=[data["id"]]), {"rights": "unknown"}, format="json")
        self.assertIn(resp.status_code, (200, 400))
        self.assertEqual(self.detail()["rights"], "public_domain")

    def test_book_without_authors_or_genre(self):
        book = make_book("Loner")
        data = self.client.get(reverse("book-detail", args=[book.id])).data["book"]
        self.assertEqual((data["author"], data["author_name"], data["authors"], data["genre_name"]),
                         (None, "", [], ""))

    def test_author_queries_do_not_grow_with_the_number_of_books(self):
        def author_queries():
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(reverse("book-list"))
            return len([q for q in ctx.captured_queries if "api_bookauthor" in q["sql"]])

        few = author_queries()
        for i in range(6):
            make_book(f"More {i}", self.genre, [self.a1, self.a2])
        self.assertEqual(author_queries(), few)

    def test_author_name_and_genre_name_are_read_only(self):
        self.client.force_authenticate(self.staff)
        resp = self.client.patch(reverse("book-detail", args=[self.book.id]),
                                 {"author_name": "Hacker", "genre_name": "Hacker"}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_200_OK, resp.data)
        self.assertEqual(self.detail()["author_name"], "David Thomas, Andrew Hunt")
        self.assertEqual(self.detail()["genre_name"], "Novel")

    def test_staff_can_create_a_book_with_two_authors(self):
        self.client.force_authenticate(self.staff)
        resp = self.client.post(reverse("book-list"), {
            "title": "New", "pages": 5, "description": "d", "genre": self.genre.id,
            "author_ids": [self.a2.id, self.a1.id], "language": "uz",
        }, format="json")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertEqual(resp.data["author_name"], "Andrew Hunt, David Thomas")
        self.assertEqual(resp.data["author"], self.a2.id)
        self.assertEqual((resp.data["price"], resp.data["stock"]), (0, 0))  # price and stock are optional now

    def test_updating_authors_keeps_the_translator(self):
        self.client.force_authenticate(self.staff)
        resp = self.client.patch(reverse("book-detail", args=[self.book.id]),
                                 {"author_ids": [self.a2.id]}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_200_OK, resp.data)
        self.assertEqual(resp.data["author_name"], "Andrew Hunt")
        self.assertEqual(len(resp.data["translators"]), 1)


class AuthorDeletionTests(APITestCase):
    def test_deleting_an_author_keeps_the_book_and_reading_progress(self):
        author = Author.objects.create(name="Gone")
        other = Author.objects.create(name="Stays")
        book = make_book("Survivor", None, [author, other])
        user = User.objects.create_user(phone_number="+998900000002", password="x")
        LibraryEntry.objects.create(user=user, book=book, page=3, total_pages=10)

        author.delete()

        self.assertTrue(Book.objects.filter(pk=book.pk).exists())
        self.assertEqual(LibraryEntry.objects.filter(book=book).count(), 1)
        self.assertEqual(list(book.book_authors.values_list("author__name", flat=True)), ["Stays"])

    def test_deleting_the_only_author_through_the_api(self):
        staff = User.objects.create_user(phone_number="+998900000003", password="x", is_staff=True)
        author = Author.objects.create(name="Only")
        book = make_book("Orphan", None, [author])
        self.client.force_authenticate(staff)
        resp = self.client.delete(reverse("author-detail", args=[author.id]))
        self.assertEqual(resp.status_code, status.HTTP_204_NO_CONTENT)
        data = self.client.get(reverse("book-detail", args=[book.id])).data["book"]
        self.assertEqual((data["author_name"], data["authors"]), ("", []))


class SearchAndFilterTests(APITestCase):
    def setUp(self):
        self.g1 = Genre.objects.create(name="Novel")
        self.g2 = Genre.objects.create(name="Poetry")
        self.oybek = Author.objects.create(name="Oybek")
        self.qodiriy = Author.objects.create(name="Abdulla Qodiriy")
        self.b1 = make_book("Navoiy", self.g1, [self.oybek], language="uz")
        self.b2 = make_book("O'tgan kunlar", self.g1, [self.qodiriy, self.oybek], language="uz")
        self.b3 = make_book("War and Peace", self.g2, [], language="en")

    def titles(self, query):
        resp = self.client.get(reverse("book-list") + query)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return sorted(b["title"] for b in resp.data["results"])

    def test_search_by_author_name(self):
        self.assertEqual(self.titles("?search=oybek"), ["Navoiy", "O'tgan kunlar"])

    def test_search_does_not_repeat_books(self):
        resp = self.client.get(reverse("book-list") + "?search=o")
        ids = [b["id"] for b in resp.data["results"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_filter_by_language(self):
        self.assertEqual(self.titles("?language=en"), ["War and Peace"])

    def test_filter_by_author_finds_books_with_several_authors(self):
        self.assertEqual(self.titles(f"?author={self.oybek.id}"), ["Navoiy", "O'tgan kunlar"])
        self.assertEqual(self.titles(f"?author={self.qodiriy.id}"), ["O'tgan kunlar"])

    def test_filter_by_genre(self):
        self.assertEqual(self.titles(f"?genre={self.g2.id}"), ["War and Peace"])

    def test_filters_combine(self):
        self.assertEqual(self.titles(f"?genre={self.g1.id}&author={self.qodiriy.id}&language=uz"),
                         ["O'tgan kunlar"])

    def test_author_endpoint_fields(self):
        self.oybek.birth_year, self.oybek.death_year, self.oybek.bio = 1905, 1968, "Poet"
        self.oybek.save()
        data = self.client.get(reverse("author-detail", args=[self.oybek.id])).data
        self.assertEqual(sorted(data), sorted(["id", "name", "slug", "birth_year", "death_year", "bio", "photo"]))
        self.assertEqual((data["slug"], data["birth_year"], data["bio"]), ("oybek", 1905, "Poet"))
        self.assertNotIn("age", data)

    def test_staff_can_create_an_author_without_a_slug(self):
        staff = User.objects.create_user(phone_number="+998900000004", password="x", is_staff=True)
        self.client.force_authenticate(staff)
        resp = self.client.post(reverse("author-list"), {"name": "Cho'lpon"}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.assertEqual(resp.data["slug"], "cholpon")


class DraftTests(APITestCase):
    def setUp(self):
        self.staff = User.objects.create_user(phone_number="+998900000005", password="x", is_staff=True)
        self.genre = Genre.objects.create(name="Novel")
        self.live = make_book("Live", self.genre)
        self.draft = make_book("Draft", self.genre, is_published=False)

    def test_public_list_hides_drafts(self):
        resp = self.client.get(reverse("book-list"))
        self.assertEqual([b["title"] for b in resp.data["results"]], ["Live"])

    def test_public_detail_of_a_draft_is_404(self):
        self.assertEqual(self.client.get(reverse("book-detail", args=[self.draft.id])).status_code, 404)

    def test_related_books_skip_drafts(self):
        data = self.client.get(reverse("book-detail", args=[self.live.id])).data
        self.assertEqual(data["related_books"], [])

    def test_staff_see_drafts(self):
        self.client.force_authenticate(self.staff)
        resp = self.client.get(reverse("book-list"))
        self.assertEqual(sorted(b["title"] for b in resp.data["results"]), ["Draft", "Live"])


class CheckCatalogCommandTests(TestCase):
    def test_report_lists_mismatches_and_changes_nothing(self):
        g_fk = Genre.objects.create(name="Data Science")
        a1 = Author.objects.create(name="Jane Smith")
        a2 = Author.objects.create(name="jane  smith")
        Author.objects.create(name="David Thomas, Andrew Hunt")
        Author.objects.create(name="Nobody")
        Book.objects.create(title="Men", pages=1, description="d", genre=g_fk, genre_name="Roman",
                            author=a1, author_name="Somebody Else")
        Book.objects.create(title="Text only", pages=1, description="d", genre_name="Edu", author_name="X Y")
        Book.objects.create(title="Empty", pages=1, description="d")
        before = (Book.objects.count(), Author.objects.count(), Genre.objects.count())

        out = StringIO()
        call_command("check_catalog", stdout=out)
        report = out.getvalue()

        self.assertIn("link says 'Data Science', text says 'Roman'", report)
        self.assertIn("link says 'Jane Smith', text says 'Somebody Else'", report)
        self.assertIn("text 'Edu'", report)
        self.assertIn("text 'X Y'", report)
        self.assertIn("Books with no author at all ==\n  book", report)
        self.assertIn(f"id {a1.id} 'Jane Smith', id {a2.id} 'jane  smith'", report)
        self.assertIn("David Thomas, Andrew Hunt", report)
        self.assertIn("'Nobody'", report)
        self.assertEqual(before, (Book.objects.count(), Author.objects.count(), Genre.objects.count()))


class CatalogMigrationTests(TransactionTestCase):
    """Builds the old schema (0012), fills it with live-like rows, then migrates forward."""

    before = [("api", "0012_reading_library")]
    after = [("api", "0021_rights_proof")]  # the latest schema, because the checks use the real models

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        return MigrationExecutor(connection).loader.project_state(target).apps

    def setUp(self):
        self.old = self.migrate(self.before)

    def tearDown(self):
        # leave the shared test database on the latest schema for the other tests
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def old_book(self, pk, title, **fields):
        return self.old.get_model("api", "Book").objects.create(
            pk=pk, title=title, pages=10, description="d", price=1, stock=1, **fields)

    def test_live_like_data(self):
        Author_, Genre_ = self.old.get_model("api", "Author"), self.old.get_model("api", "Genre")
        ds = Genre_.objects.create(pk=4, name="Data Science")
        se = Genre_.objects.create(pk=6, name="Software Engineering")
        web = Genre_.objects.create(pk=2, name="Web Development")
        jane = Author_.objects.create(pk=2, name="Jane Smith", age=38)          # no books: stays
        pair = Author_.objects.create(pk=3, name="David Thomas, Andrew Hunt", age=50)
        joel = Author_.objects.create(pk=4, name="Joel Grus", age=40)
        joel2 = Author_.objects.create(pk=5, name="joel  grus", age=41)         # duplicate spelling
        ayt = Author_.objects.create(pk=12, name="Chingiz Aytmatov", age=36)    # no books: stays

        self.old_book(11, "Men (Bas qil ey nafs)", genre_id=ds.pk, genre_name="Roman",
                      author_id=joel.pk, author_name="Joel Grus")
        self.old_book(10, "The Pragmatic Programmer", genre_id=se.pk, genre_name="Roman",
                      author_id=pair.pk, author_name="David Thomas, Andrew Hunt")
        self.old_book(7, "Data Science from Scratch", genre_id=ds.pk, genre_name="Programming",
                      author_id=joel2.pk, author_name="joel  grus")
        self.old_book(5, "RESTful APIs with Django", genre_id=web.pk, genre_name="Edu", author_name="New Person")
        self.old_book(6, "Text genre only", genre_name="Brand New Genre", author_id=joel.pk)
        self.old_book(8, "No author, no genre")

        self.migrate(self.after)

        def authors(pk):
            return [(l.author.name, l.role) for l in BookAuthor.objects.filter(book_id=pk).select_related("author")]

        # the FK is trusted for the genre, even when the text disagrees
        self.assertEqual(Book.objects.get(pk=11).genre.name, "Data Science")
        self.assertEqual(Book.objects.get(pk=10).genre.name, "Software Engineering")
        self.assertEqual(Book.objects.get(pk=7).genre.name, "Data Science")
        self.assertEqual(Book.objects.get(pk=5).genre.name, "Web Development")
        # text-only genre is created
        self.assertEqual(Book.objects.get(pk=6).genre.name, "Brand New Genre")
        self.assertEqual(Book.objects.get(pk=6).genre.slug, "brand-new-genre")
        self.assertIsNone(Book.objects.get(pk=8).genre)
        # the combined author becomes two, in order
        self.assertEqual(authors(10), [("David Thomas", "author"), ("Andrew Hunt", "author")])
        self.assertFalse(Author.objects.filter(name="David Thomas, Andrew Hunt").exists())
        # duplicate spellings are merged and the books repointed
        self.assertEqual(Author.objects.filter(name__iexact="joel grus").count(), 1)
        self.assertEqual(authors(7), [("Joel Grus", "author")])
        self.assertEqual(authors(11), [("Joel Grus", "author")])
        # text-only author is created; a book with nothing gets nothing
        self.assertEqual(authors(5), [("New Person", "author")])
        self.assertEqual(authors(8), [])
        # authors without books are untouched
        self.assertTrue(Author.objects.filter(pk=jane.pk, name="Jane Smith").exists())
        self.assertTrue(Author.objects.filter(pk=ayt.pk, name="Chingiz Aytmatov").exists())
        # every author and genre has a slug, all different
        slugs = list(Author.objects.values_list("slug", flat=True))
        self.assertEqual(len(slugs), len(set(slugs)))
        self.assertTrue(all(slugs))
        self.assertTrue(all(Genre.objects.values_list("slug", flat=True)))
        # language and script
        self.assertEqual(Book.objects.get(pk=11).language, "uz")
        self.assertEqual(Book.objects.get(pk=10).language, "en")
        self.assertEqual(Book.objects.get(pk=10).script, "latin")
        # new defaults
        self.assertEqual(Book.objects.get(pk=10).rights, "unknown")
        self.assertTrue(Book.objects.get(pk=10).is_published)
        # the old columns are still there (dropped by a later migration)
        self.assertEqual(Book.objects.get(pk=10).author_name, "David Thomas, Andrew Hunt")

    def test_seed_export_copy(self):
        """Runs the migration on the exported live catalog, when the file is present."""
        path = Path(settings.BASE_DIR) / "seed_export" / "catalog.json"
        if not path.exists():
            self.skipTest("seed_export/catalog.json is not in this checkout")
        rows = json.loads(path.read_text(encoding="utf-8"))
        Genre_, Author_ = self.old.get_model("api", "Genre"), self.old.get_model("api", "Author")
        Book_old = self.old.get_model("api", "Book")
        for row in rows:
            if row["model"] == "api.genre":
                Genre_.objects.create(pk=row["pk"], **row["fields"])
        for row in rows:
            if row["model"] == "api.author":
                Author_.objects.create(pk=row["pk"], **row["fields"])
        fk_books = {}
        for row in rows:
            if row["model"] == "api.book":
                f = dict(row["fields"])
                f["author_id"], f["genre_id"] = f.pop("author", None), f.pop("genre", None)
                f.setdefault("price", 0)
                f.setdefault("stock", 0)
                book = Book_old.objects.create(pk=row["pk"], **f)
                fk_books[book.pk] = (book.author_id, book.genre_id, book.title, book.genre_name)

        self.migrate(self.after)

        self.assertEqual(Book.objects.count(), len(fk_books))
        for pk, (author_id, genre_id, title, genre_text) in fk_books.items():
            book = Book.objects.get(pk=pk)
            self.assertEqual(book.title, title)
            if genre_id:
                self.assertEqual(book.genre_id, genre_id)      # a set FK is never changed
            elif genre_text:
                self.assertEqual(book.genre.name, genre_text)  # text only: found or created
            else:
                self.assertIsNone(book.genre)
            if author_id:
                self.assertTrue(book.book_authors.exists(), title)
        slugs = list(Author.objects.values_list("slug", flat=True))
        self.assertEqual(len(slugs), len(set(slugs)))
        self.assertTrue(all(slugs))

    def test_migration_can_be_reversed_and_repeated(self):
        self.old_book(1, "Any")
        self.migrate(self.after)
        self.migrate(self.before)
        self.migrate(self.after)
        self.assertTrue(Book.objects.filter(pk=1).exists())

