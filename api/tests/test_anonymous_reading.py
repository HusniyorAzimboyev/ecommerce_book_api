"""Anyone can start reading a book that passes the rights gate, without signing in.

Signing in is only needed for what belongs to an account: orders, the library, progress, reviews
and the full PDF download.
"""
import shutil
import tempfile
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from api.models import LibraryEntry
from api.tests.test_rights_gate import PDF, TEXT, make_book
from api.throttles import AnonReaderThrottle

User = get_user_model()
MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA, PRIVATE_ROOT=MEDIA)
class AnonymousReadingTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()  # the rate limit counters live in the cache
        self.addCleanup(cache.clear)

    def read(self, book, **extra):
        return self.client.get(reverse("book-read", args=[book.id]), **extra)

    def text(self, book, **extra):
        return self.client.get(reverse("book-text", args=[book.id]), **extra)

    # --- a published book with known rights opens for everyone ---

    def test_anonymous_user_can_read_a_public_domain_published_book(self):
        book = make_book("Open", "public_domain")
        pdf = self.read(book)
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(b"".join(pdf.streaming_content), PDF)
        text = self.text(book)
        self.assertEqual(text.status_code, 200)
        self.assertEqual(b"".join(text.streaming_content), TEXT)

    def test_permission_and_licensed_books_open_too(self):
        for rights in ("permission", "licensed"):
            book = make_book(rights, rights)
            self.assertEqual(self.read(book).status_code, 200, rights)
            self.assertEqual(self.text(book).status_code, 200, rights)

    def test_anonymous_pdf_keeps_byte_range_support(self):
        book = make_book("Open", "public_domain")
        resp = self.read(book, HTTP_RANGE="bytes=2-5")
        self.assertEqual(resp.status_code, 206)
        self.assertEqual(resp["Content-Range"], f"bytes 2-5/{len(PDF)}")
        self.assertEqual(resp["Accept-Ranges"], "bytes")
        self.assertEqual(b"".join(resp.streaming_content), PDF[2:6])
        self.assertEqual(self.read(book, HTTP_RANGE="bytes=9999-").status_code, 416)
        self.assertIn("no-store", resp["Cache-Control"])

    # --- the rights gate is unchanged for anonymous visitors ---

    def test_anonymous_user_is_refused_a_book_with_unknown_rights(self):
        book = make_book("Unclear", "unknown")
        self.assertEqual(self.read(book).status_code, 404)
        self.assertEqual(self.text(book).status_code, 404)
        self.assertEqual(self.read(book, HTTP_RANGE="bytes=0-3").status_code, 404)

    def test_anonymous_user_is_refused_an_unpublished_book(self):
        book = make_book("Draft", "public_domain", published=False)
        self.assertEqual(self.read(book).status_code, 404)
        self.assertEqual(self.text(book).status_code, 404)
        self.assertEqual(self.read(book, HTTP_RANGE="bytes=0-3").status_code, 404)

    def test_unpublished_and_unknown_book_is_refused_too(self):
        book = make_book("Draft", "unknown", published=False)
        self.assertEqual(self.read(book).status_code, 404)
        self.assertEqual(self.text(book).status_code, 404)

    def test_the_full_pdf_download_still_needs_a_login(self):
        book = make_book("Open", "public_domain")
        self.assertEqual(self.client.get(reverse("book-download-pdf", args=[book.id])).status_code, 401)

    def test_a_bad_token_is_still_rejected(self):
        # A stale token must not be silently treated as "signed out": the site refreshes it or drops it.
        book = make_book("Open", "public_domain")
        self.assertEqual(self.read(book, HTTP_AUTHORIZATION="Bearer not-a-real-token").status_code, 401)
        self.assertEqual(self.text(book, HTTP_AUTHORIZATION="Bearer not-a-real-token").status_code, 401)

    # --- everything that belongs to an account still needs one ---

    def test_orders_library_progress_and_reviews_still_need_a_login(self):
        book = make_book("Open", "public_domain")
        attempts = [
            ("get", reverse("order-list"), None),
            ("post", reverse("order-list"), {"customer": "x", "product": book.id, "quantity": 1,
                                             "phone_number": "+998901112233"}),
            ("get", reverse("library-list"), None),
            ("put", reverse("library-detail", args=[book.id]), {"shelf": "reading"}),
            ("patch", reverse("library-detail", args=[book.id]), {"page": 3}),
            ("delete", reverse("library-detail", args=[book.id]), None),
            ("post", reverse("reading-ping"), {"book": book.id, "page": 3, "total_pages": 10, "seconds": 30}),
            ("get", reverse("reading-stats"), None),
            ("post", reverse("review-list"), {"book": book.id, "rating": 5, "message": "ok"}),
        ]
        for method, url, body in attempts:
            resp = getattr(self.client, method)(url, body, format="json") if body else getattr(self.client, method)(url)
            self.assertEqual(resp.status_code, 401, f"{method.upper()} {url}")
        self.assertFalse(LibraryEntry.objects.exists())

    def test_the_catalog_is_still_public(self):
        make_book("Open", "public_domain")
        self.assertEqual(self.client.get(reverse("book-list")).status_code, 200)


@override_settings(MEDIA_ROOT=MEDIA, PRIVATE_ROOT=MEDIA)
class AnonymousRateLimitTests(APITestCase):
    """Signed-out requests to the text and PDF endpoints are counted per visitor address."""

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        rates = patch.dict(AnonReaderThrottle.THROTTLE_RATES, {"anon_read": "3/min"})
        rates.start()
        self.addCleanup(rates.stop)
        self.book = make_book("Open", "public_domain")
        self.pdf = reverse("book-read", args=[self.book.id])
        self.text = reverse("book-text", args=[self.book.id])

    def test_a_signed_out_visitor_is_limited_across_both_endpoints(self):
        codes = [self.client.get(u).status_code for u in (self.pdf, self.text, self.pdf, self.text, self.pdf)]
        self.assertEqual(codes, [200, 200, 200, 429, 429])
        self.assertIn("Retry-After", self.client.get(self.pdf))

    def test_other_visitors_are_not_affected(self):
        for _ in range(4):
            self.client.get(self.pdf, REMOTE_ADDR="10.0.0.1")
        self.assertEqual(self.client.get(self.pdf, REMOTE_ADDR="10.0.0.1").status_code, 429)
        self.assertEqual(self.client.get(self.pdf, REMOTE_ADDR="10.0.0.2").status_code, 200)

    def test_signed_in_readers_are_not_counted(self):
        reader = User.objects.create_user(phone_number="+998900000031", password="x")
        self.client.force_authenticate(reader)
        for _ in range(6):
            self.assertEqual(self.client.get(self.pdf).status_code, 200)

    def test_the_limit_only_applies_to_the_reading_endpoints(self):
        for _ in range(4):
            self.client.get(self.pdf)
        self.assertEqual(self.client.get(self.pdf).status_code, 429)
        self.assertEqual(self.client.get(reverse("book-list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("book-detail", args=[self.book.id])).status_code, 200)

    def test_a_made_up_forwarded_for_header_does_not_dodge_the_limit(self):
        # nginx appends the real address to whatever the visitor sent; only that last entry counts.
        rest = {**settings.REST_FRAMEWORK, "NUM_PROXIES": 1}
        with override_settings(REST_FRAMEWORK=rest):
            codes = [self.client.get(self.pdf, HTTP_X_FORWARDED_FOR=f"6.6.6.{n}, 9.9.9.9").status_code
                     for n in range(5)]
            other = self.client.get(self.pdf, HTTP_X_FORWARDED_FOR="6.6.6.6, 8.8.8.8").status_code
        self.assertEqual(codes, [200, 200, 200, 429, 429])
        self.assertEqual(other, 200)
