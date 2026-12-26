"""The reading gate: a book is served only when it is published AND its rights are
public_domain, permission or licensed. `unknown` is never served."""
import json
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from api.models import Book, LibraryEntry

User = get_user_model()
MEDIA = tempfile.mkdtemp()
PDF = b"%PDF-1.4\n%fake\n"
TEXT = json.dumps({"version": 1, "chapters": [{"id": "c1", "title": "One", "html": "<p>Hello</p>"}]}).encode("utf-8")


def make_book(title, rights, published=True, pdf=True, text=True):
    """A book with the evidence its rights need. `published` is written straight to the database,
    so tests can also build the state the model refuses: published without proven rights."""
    book = Book.objects.create(title=title, price=0, pages=10, stock=0, description="d", rights=rights,
                               public_domain_reason="1938" if rights == "public_domain" else "")
    if rights in ("permission", "licensed"):
        book.rights_proof.save("proof.pdf", ContentFile(PDF))
    if pdf:
        book.pdf.save("b.pdf", ContentFile(PDF))
    if text:
        book.text.save("b.text.json", ContentFile(TEXT))
    Book.objects.filter(pk=book.pk).update(is_published=published)
    book.refresh_from_db()
    return book


@override_settings(MEDIA_ROOT=MEDIA, PRIVATE_ROOT=MEDIA)
class ReadingGateTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.reader = User.objects.create_user(phone_number="+998900000021", password="x")
        self.staff = User.objects.create_user(phone_number="+998900000022", password="x", is_staff=True)

    def statuses(self, book):
        """Status of the PDF stream, the PDF download and the flowing text for the logged-in client."""
        return [self.client.get(reverse(name, args=[book.id])).status_code
                for name in ("book-read", "book-download-pdf", "book-text")]

    # --- the three rights values that open the gate ---

    def test_published_public_domain_book_can_be_read(self):
        book = make_book("Open", "public_domain")
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.statuses(book), [200, 200, 200])

    def test_permission_and_licensed_books_can_be_read(self):
        self.client.force_authenticate(self.reader)
        for rights in ("permission", "licensed"):
            self.assertEqual(self.statuses(make_book(rights, rights)), [200, 200, 200], rights)

    # --- unknown rights never open it ---

    def test_unknown_rights_book_is_refused_everywhere(self):
        book = make_book("Unclear", "unknown")
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.statuses(book), [404, 404, 404])

    def test_default_rights_is_unknown_so_a_new_book_is_closed(self):
        book = Book.objects.create(title="Fresh", price=0, pages=10, stock=0, description="d")
        book.pdf.save("b.pdf", ContentFile(PDF))
        self.assertEqual(book.rights, "unknown")
        self.client.force_authenticate(self.reader)
        self.assertFalse(book.is_published)
        self.assertEqual(self.statuses(book)[0], 404)

    def test_staff_do_not_bypass_the_gate(self):
        book = make_book("Unclear", "unknown")
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.statuses(book), [404, 404, 404])

    def test_signed_out_visitors_read_online_but_cannot_download(self):
        # read (PDF stream) and text are open to everyone through the gate; the full download needs a login.
        book = make_book("Open", "public_domain")
        self.assertEqual(self.statuses(book), [200, 401, 200])

    # --- unpublished books are hidden ---

    def test_unpublished_book_is_hidden_from_readers(self):
        book = make_book("Draft", "public_domain", published=False)
        self.client.force_authenticate(self.reader)
        self.assertEqual(self.statuses(book), [404, 404, 404])
        self.assertEqual(self.client.get(reverse("book-detail", args=[book.id])).status_code, 404)

    def test_unpublished_book_is_not_served_even_to_staff(self):
        book = make_book("Draft", "public_domain", published=False)
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.statuses(book), [404, 404, 404])

    def test_lists_and_search_show_only_published_books(self):
        make_book("Visible Alpha", "public_domain")
        make_book("Visible Beta", "unknown")  # published, so listed; it just can't be read
        make_book("Hidden Alpha", "public_domain", published=False)
        for client_user in (None, self.reader):
            self.client.force_authenticate(client_user)
            titles = {b["title"] for b in self.client.get(reverse("book-list")).data["results"]}
            self.assertEqual(titles, {"Visible Alpha", "Visible Beta"})
            found = {b["title"] for b in self.client.get(reverse("book-list"), {"search": "Alpha"}).data["results"]}
            self.assertEqual(found, {"Visible Alpha"})

    # --- what the book page gets ---

    def test_book_payload_shows_rights_and_can_read_but_not_the_note(self):
        open_book = make_book("Open", "public_domain")
        unclear = make_book("Unclear", "unknown")
        no_file = make_book("NoFile", "public_domain", pdf=False, text=False)
        for book in (open_book, unclear, no_file):
            book.rights_note, book.source_url = "private note", "https://example.org/private"
            book.save(update_fields=["rights_note", "source_url"])
        flags = {}
        for book in (open_book, unclear, no_file):
            data = self.client.get(reverse("book-detail", args=[book.id])).data["book"]
            self.assertNotIn("rights_note", data)
            self.assertNotIn("source_url", data)
            flags[book.title] = (data["rights"], data["can_read"])
        self.assertEqual(flags, {"Open": ("public_domain", True), "Unclear": ("unknown", False),
                                 "NoFile": ("public_domain", False)})

    # --- shelves and reading pings ---

    def test_cannot_add_an_unpublished_book_to_the_library(self):
        book = make_book("Draft", "public_domain", published=False)
        self.client.force_authenticate(self.reader)
        resp = self.client.put(reverse("library-detail", args=[book.id]), {"shelf": "want"}, format="json")
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(LibraryEntry.objects.filter(book=book).exists())

    def test_a_book_taken_down_disappears_from_the_shelves(self):
        book = make_book("Open", "public_domain")
        self.client.force_authenticate(self.reader)
        self.client.put(reverse("library-detail", args=[book.id]), {"shelf": "want"}, format="json")
        self.assertEqual(len(self.client.get(reverse("library-list")).data), 1)
        book.is_published = False
        book.save()
        self.assertEqual(self.client.get(reverse("library-list")).data, [])
        self.assertEqual(self.client.get(reverse("library-detail", args=[book.id])).status_code, 404)

    def test_reading_ping_follows_the_gate(self):
        self.client.force_authenticate(self.reader)
        ok = make_book("Open", "public_domain")
        for book in (make_book("Unclear", "unknown"), make_book("Draft", "public_domain", published=False)):
            resp = self.client.post(reverse("reading-ping"), {"book": book.id, "page": 1, "seconds": 30}, format="json")
            self.assertEqual(resp.status_code, 400, book.title)
            self.assertFalse(LibraryEntry.objects.filter(book=book).exists())
        resp = self.client.post(reverse("reading-ping"), {"book": ok.id, "page": 1, "seconds": 30}, format="json")
        self.assertEqual(resp.status_code, 200)
