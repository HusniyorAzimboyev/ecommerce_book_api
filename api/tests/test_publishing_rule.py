"""A book is published only with proof of its rights, and is served only while it has it."""
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from api.models import Book
from api.tests.test_rights_proof import PrivateFilesMixin, make_book

User = get_user_model()

PDF = b"%PDF-1.4\n%%EOF\n"
TEXT = b'{"version": 1, "chapters": [{"title": "One", "blocks": [["p", "Hi"]]}]}'
ENDPOINTS = ("book-read", "book-text", "book-download-pdf")

# rights and evidence that are not enough to publish
NOT_ENOUGH = (
    {"rights": "unknown"},
    {"rights": "unknown", "public_domain_reason": "1938"},
    {"rights": "public_domain"},
    {"rights": "public_domain", "public_domain_reason": "  \n"},
    {"rights": "permission"},
    {"rights": "permission", "public_domain_reason": "1938"},
    {"rights": "licensed"},
)


class Base(PrivateFilesMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.reader = User.objects.create_user(email="r@example.com", password="x12345678!")

    def open_book(self, **extra):
        book = make_book(rights="public_domain", public_domain_reason="1938", is_published=True, **extra)
        book.pdf.save("b.pdf", ContentFile(PDF))
        book.text.save("b.text.json", ContentFile(TEXT))
        return book

    def statuses(self, book):
        self.client.force_authenticate(self.reader)
        return [self.client.get(reverse(name, args=[book.pk])).status_code for name in ENDPOINTS]


class ModelRuleTests(Base):
    def test_a_book_without_proof_cannot_be_published(self):
        for evidence in NOT_ENOUGH:
            with self.subTest(**evidence):
                with self.assertRaises(ValidationError):
                    make_book(is_published=True, **evidence)
                draft = make_book(**evidence)
                draft.is_published = True
                with self.assertRaises(ValidationError):
                    draft.full_clean()
                with self.assertRaises(ValidationError):
                    draft.save(update_fields=["is_published"])
                draft.refresh_from_db()
                self.assertFalse(draft.is_published)

    def test_evidence_cannot_be_removed_from_a_published_book(self):
        book = self.open_book()
        book.public_domain_reason = ""
        with self.assertRaises(ValidationError):
            book.save()

    def test_a_new_book_is_a_draft(self):
        self.assertFalse(make_book().is_published)

    def test_stock_changes_still_work_on_a_book_that_lost_its_proof(self):
        book = self.open_book(stock=2)
        Book.objects.filter(pk=book.pk).update(public_domain_reason="")
        book.refresh_from_db()
        book.reduce_stock(1)
        book.increase_stock(3)
        book.refresh_from_db()
        self.assertEqual(book.stock, 4)


class ServingTests(Base):
    def test_a_public_domain_book_with_a_reason_opens(self):
        self.assertEqual(self.statuses(self.open_book()), [200, 200, 200])

    def test_a_published_book_without_proof_answers_404(self):
        for evidence in NOT_ENOUGH:
            with self.subTest(**evidence):
                book = self.open_book()
                # Straight into the database: the model itself would refuse this.
                Book.objects.filter(pk=book.pk).update(**{"public_domain_reason": "", **evidence})
                self.assertEqual(self.statuses(book), [404, 404, 404])
                self.client.force_authenticate(None)
                self.assertEqual(self.client.get(reverse("book-text", args=[book.pk])).status_code, 404)
                self.assertFalse(self.client.get(reverse("book-detail", args=[book.pk])).data["book"]["can_read"])

    def test_a_proof_file_that_disappears_closes_the_book(self):
        book = self.open_book()
        book.rights, book.public_domain_reason = "permission", ""
        book.rights_proof = SimpleUploadedFile("letter.pdf", PDF)
        book.save()
        self.assertEqual(self.statuses(book), [200, 200, 200])
        book.rights_proof.storage.delete(book.rights_proof.name)
        self.assertEqual(self.statuses(book), [404, 404, 404])

    def test_no_reading_ping_for_a_book_without_proof(self):
        book = self.open_book()
        Book.objects.filter(pk=book.pk).update(public_domain_reason="")
        self.client.force_authenticate(self.reader)
        response = self.client.post(reverse("reading-ping"), {"book": book.pk, "page": 1, "seconds": 30}, format="json")
        self.assertEqual(response.status_code, 400)


class PermissionLabelTests(Base):
    def flag(self, book):
        return self.client.get(reverse("book-detail", args=[book.pk])).data["book"]["permission_proven"]

    def test_only_a_book_with_a_proof_file_says_it_has_permission(self):
        book = self.open_book()
        self.assertFalse(self.flag(book))  # public domain
        book.rights = "licensed"
        book.rights_proof = SimpleUploadedFile("letter.pdf", PDF)
        book.save()
        self.assertTrue(self.flag(book))
        book.rights_proof.storage.delete(book.rights_proof.name)
        self.assertFalse(self.flag(book))


class ApiTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_authenticate(
            User.objects.create_user(email="s@example.com", password="x12345678!", is_staff=True))

    def test_the_api_cannot_publish(self):
        response = self.client.post(reverse("book-list"), {
            "title": "New", "pages": 1, "description": "d", "is_published": True,
            "rights": "public_domain", "public_domain_reason": "1938"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        book = Book.objects.get(pk=response.data["id"])
        self.assertEqual((book.is_published, book.rights), (False, "unknown"))

    def test_editing_a_published_book_without_proof_is_a_400_that_says_why(self):
        book = self.open_book()
        Book.objects.filter(pk=book.pk).update(public_domain_reason="")
        response = self.client.patch(reverse("book-detail", args=[book.pk]), {"title": "Renamed"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("is_published", response.data)


# tests run without collectstatic, so the admin pages need plain static storage
@override_settings(STORAGES={
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
})
class AdminFormTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_superuser(
            email="a@example.com", phone_number="+998900000001", password="x12345678!"))

    def submit(self, **fields):
        data = {
            "title": "Admin book", "pages": "10", "description": "d", "language": "uz", "price": "0", "stock": "0",
            "rights": "unknown", "is_published": "on",
            "book_authors-TOTAL_FORMS": "0", "book_authors-INITIAL_FORMS": "0",
            "book_authors-MIN_NUM_FORMS": "0", "book_authors-MAX_NUM_FORMS": "1000",
            **fields,
        }
        return self.client.post(reverse("admin:api_book_add"), data)

    def assert_refused(self, response, message):
        self.assertEqual(response.status_code, 200)  # the form again, not a redirect
        self.assertContains(response, message)
        self.assertFalse(Book.objects.exists())

    def test_the_form_refuses_in_uzbek(self):
        self.assert_refused(self.submit(), "huquqi nomaʼlum")
        self.assert_refused(self.submit(rights="public_domain"), "«Public domain reason» maydoni boʻsh")
        self.assert_refused(self.submit(rights="permission"), "isbot fayli yoʻq")

    def test_the_form_publishes_with_a_reason(self):
        self.assertEqual(self.submit(rights="public_domain", public_domain_reason="1938").status_code, 302)
        self.assertTrue(Book.objects.get().is_published)

    def test_the_form_publishes_with_a_proof_uploaded_in_the_same_step(self):
        response = self.submit(rights="permission", rights_proof=SimpleUploadedFile("letter.pdf", PDF))
        self.assertEqual(response.status_code, 302)
        book = Book.objects.get()
        self.assertTrue(book.is_published and book.has_proven_rights)

    def test_a_draft_needs_no_proof(self):
        self.assertEqual(self.submit(is_published="").status_code, 302)
        self.assertFalse(Book.objects.get().is_published)
