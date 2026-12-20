import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from api.models import Book

User = get_user_model()
MEDIA = tempfile.mkdtemp()
PDF = b"%PDF-1.4\n%fake\n"


@override_settings(MEDIA_ROOT=MEDIA)
class ReaderTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        self.user = User.objects.create_user(phone_number="+998900000010", password="x")
        self.book = Book.objects.create(title="Readable", price=5, pages=10, stock=1, description="d", rights="public_domain")
        self.book.pdf.save("readable.pdf", ContentFile(PDF))
        self.url = reverse("book-read", args=[self.book.id])

    def test_signed_out_visitor_can_read_a_public_book(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(b"".join(resp.streaming_content), PDF)

    def test_streams_pdf_inline_without_caching(self):
        self.client.force_authenticate(self.user)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "application/pdf")
        self.assertEqual(resp["Content-Disposition"], "inline")
        self.assertIn("no-store", resp["Cache-Control"])
        self.assertEqual(b"".join(resp.streaming_content), PDF)

    def test_serves_byte_ranges(self):
        self.client.force_authenticate(self.user)
        size = len(PDF)
        for header, start, end in [("bytes=0-3", 0, 3), ("bytes=5-", 5, size - 1),
                                   ("bytes=-4", size - 4, size - 1), ("bytes=2-9999", 2, size - 1)]:
            resp = self.client.get(self.url, HTTP_RANGE=header)
            self.assertEqual(resp.status_code, 206, header)
            self.assertEqual(resp["Content-Range"], f"bytes {start}-{end}/{size}")
            self.assertEqual(b"".join(resp.streaming_content), PDF[start:end + 1])
            self.assertIn("no-store", resp["Cache-Control"])

    def test_unsatisfiable_and_ignored_ranges(self):
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url, HTTP_RANGE="bytes=9999-").status_code, 416)
        for header in ("bytes=0-1,3-4", "pages=1", "bytes=5-2"):
            resp = self.client.get(self.url, HTTP_RANGE=header)
            self.assertEqual(resp.status_code, 200, header)
            self.assertEqual(b"".join(resp.streaming_content), PDF)

    def test_signed_out_visitor_gets_byte_ranges_too(self):
        resp = self.client.get(self.url, HTTP_RANGE="bytes=0-3")
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(resp["Content-Range"], f"bytes 0-3/{len(PDF)}")

    def test_book_without_pdf(self):
        book = Book.objects.create(title="No file", price=5, pages=10, stock=1, description="d", rights="public_domain")
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(reverse("book-read", args=[book.id])).status_code, 404)
        self.assertFalse(self.client.get(reverse("book-detail", args=[book.id])).data["book"]["has_pdf"])

    def test_non_pdf_file_is_not_readable(self):
        book = Book.objects.create(title="Slides", price=5, pages=10, stock=1, description="d", rights="public_domain")
        book.pdf.save("slides.pptx", ContentFile(b"PK"))
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(reverse("book-read", args=[book.id])).status_code, 404)
        self.assertFalse(self.client.get(reverse("book-detail", args=[book.id])).data["book"]["has_pdf"])

    def test_has_pdf_true_for_real_pdf(self):
        data = self.client.get(reverse("book-detail", args=[self.book.id])).data["book"]
        self.assertTrue(data["has_pdf"])
        self.assertNotIn("pdf", data)


TEXT = (
    '{"version":1,"title":"T","language":"uz","script":"latin",'
    '"chapters":[{"id":"c1","title":"Bir","html":"<p>Salom</p>"}]}'
).encode("utf-8")


@override_settings(MEDIA_ROOT=MEDIA)
class ReaderTextTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(phone_number="+998900000011", password="x")
        self.book = Book.objects.create(title="Flowing", price=0, pages=10, stock=0, description="d", rights="public_domain")
        self.book.text.save("flowing.text.json", ContentFile(TEXT))
        self.url = reverse("book-text", args=[self.book.id])

    def test_signed_out_visitor_can_read_the_text(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(b"".join(resp.streaming_content), TEXT)

    def test_serves_the_json_without_caching(self):
        self.client.force_authenticate(self.user)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("application/json", resp["Content-Type"])
        self.assertIn("no-store", resp["Cache-Control"])
        self.assertEqual(b"".join(resp.streaming_content), TEXT)

    def test_book_without_text_is_404_and_flagged(self):
        book = Book.objects.create(title="PDF only", price=0, pages=10, stock=0, description="d", rights="public_domain")
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(reverse("book-text", args=[book.id])).status_code, 404)
        self.assertFalse(self.client.get(reverse("book-detail", args=[book.id])).data["book"]["has_text"])

    def test_has_text_is_exposed_but_the_file_is_not(self):
        data = self.client.get(reverse("book-detail", args=[self.book.id])).data["book"]
        self.assertTrue(data["has_text"])
        self.assertNotIn("text", data)

    def test_draft_text_is_hidden_from_readers(self):
        self.book.is_published = False
        self.book.save()
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_text_file_is_not_served_from_public_media(self):
        resp = self.client.get(f"/media/{self.book.text.name}")
        self.assertEqual(resp.status_code, 404)


class BookTextValidationTests(APITestCase):
    def check(self, name, raw):
        from api.book_text import validate_book_text
        validate_book_text(ContentFile(raw, name=name))

    def test_accepts_the_bookmaker_format(self):
        self.check("a.text.json", TEXT)

    def test_rejects_other_files_and_broken_json(self):
        from django.core.exceptions import ValidationError
        for name, raw in [("a.pdf", TEXT), ("a.json", b"not json"), ("a.json", b"[]"),
                          ("a.json", b'{"version":2,"chapters":[]}'),
                          ("a.json", b'{"version":1,"chapters":[]}'),
                          ("a.json", b'{"version":1,"chapters":[{"id":"c","title":"t","html":"  "}]}'),
                          ("a.json", b'{"version":1,"chapters":[{"id":"c","title":1,"html":"x"}]}'),
                          ("a.json", b"\xff\xfe")]:
            with self.assertRaises(ValidationError, msg=(name, raw)):
                self.check(name, raw)
