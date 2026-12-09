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
        self.book = Book.objects.create(title="Readable", price=5, pages=10, stock=1, description="d")
        self.book.pdf.save("readable.pdf", ContentFile(PDF))
        self.url = reverse("book-read", args=[self.book.id])

    def test_requires_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_streams_pdf_inline_without_caching(self):
        self.client.force_authenticate(self.user)
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "application/pdf")
        self.assertEqual(resp["Content-Disposition"], "inline")
        self.assertIn("no-store", resp["Cache-Control"])
        self.assertEqual(b"".join(resp.streaming_content), PDF)

    def test_book_without_pdf(self):
        book = Book.objects.create(title="No file", price=5, pages=10, stock=1, description="d")
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(reverse("book-read", args=[book.id])).status_code, 404)
        self.assertFalse(self.client.get(reverse("book-detail", args=[book.id])).data["book"]["has_pdf"])

    def test_non_pdf_file_is_not_readable(self):
        book = Book.objects.create(title="Slides", price=5, pages=10, stock=1, description="d")
        book.pdf.save("slides.pptx", ContentFile(b"PK"))
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(reverse("book-read", args=[book.id])).status_code, 404)
        self.assertFalse(self.client.get(reverse("book-detail", args=[book.id])).data["book"]["has_pdf"])

    def test_has_pdf_true_for_real_pdf(self):
        data = self.client.get(reverse("book-detail", args=[self.book.id])).data["book"]
        self.assertTrue(data["has_pdf"])
        self.assertNotIn("pdf", data)
