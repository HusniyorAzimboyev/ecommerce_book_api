"""The proof-of-rights fields, the private file and rights_report. Blocking is in test_publishing_rule."""
import shutil
import tempfile
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from api.models import Author, Book, BookAuthor

User = get_user_model()


def make_book(title="B", **extra):
    return Book.objects.create(title=title, pages=10, description="d", **extra)


class PrivateFilesMixin:
    def setUp(self):
        super().setUp()
        self.private = tempfile.mkdtemp()
        self.media = tempfile.mkdtemp()
        override = override_settings(PRIVATE_ROOT=self.private, MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(shutil.rmtree, self.private, True)
        self.addCleanup(shutil.rmtree, self.media, True)

    def with_proof(self, **extra):
        book = make_book(rights="permission", **extra)
        book.rights_proof.save("Letter from Ali Valiyev.pdf", ContentFile(b"SECRET"))
        book.is_published = True
        book.save()
        return book


class ProofFileTests(PrivateFilesMixin, APITestCase):
    def test_stored_outside_media_under_a_random_name(self):
        book = self.with_proof()
        self.assertTrue(book.rights_proof.path.startswith(self.private))
        self.assertRegex(book.rights_proof.name, r"^rights-proofs/[0-9a-f]{32}\.pdf$")

    def test_no_media_url_reaches_it(self):
        name = self.with_proof().rights_proof.name
        for url in [f"/media/{name}", f"/media/private/{name}", f"/media/books/covers/../../../private/{name}"]:
            self.assertIn(self.client.get(url).status_code, (400, 404), url)

    def test_only_admins_can_download_it(self):
        url = self.with_proof().rights_proof.url
        self.assertTrue(url.startswith("/admin/api/book/rights-proof/"))

        anonymous = self.client.get(url)
        self.assertEqual(anonymous.status_code, 302)
        self.assertIn("/admin/login/", anonymous["Location"])

        reader = User.objects.create_user(email="r@example.com", password="x12345678!")
        self.client.force_login(reader)
        self.assertEqual(self.client.get(url).status_code, 302)

        staff = User.objects.create_user(email="s@example.com", password="x12345678!", is_staff=True)
        self.client.force_login(staff)  # staff without any permission on books
        self.assertEqual(self.client.get(url).status_code, 403)

        admin = User.objects.create_superuser(email="a@example.com", phone_number="+998900000001", password="x12345678!")
        self.client.force_login(admin)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"SECRET")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])

    def test_a_name_no_book_uses_is_not_served(self):
        self.client.force_login(User.objects.create_superuser(email="a@example.com", phone_number="+998900000001", password="x12345678!"))
        url = reverse("admin:api_book_rights_proof", args=["nothing.pdf"])
        self.assertEqual(self.client.get(url).status_code, 404)

    # tests run without collectstatic, so the admin page needs plain static storage
    @override_settings(STORAGES={
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    })
    def test_admin_book_form_opens_with_a_proof_attached(self):
        book = self.with_proof()
        self.client.force_login(User.objects.create_superuser(email="a@example.com", phone_number="+998900000001", password="x12345678!"))
        response = self.client.get(reverse("admin:api_book_change", args=[book.pk]))
        self.assertContains(response, book.rights_proof.url)

    def test_other_file_types_are_refused(self):
        book = make_book()
        book.rights_proof = SimpleUploadedFile("page.html", b"<script></script>")
        with self.assertRaises(ValidationError) as caught:
            book.full_clean()
        self.assertIn("rights_proof", caught.exception.message_dict)

    def test_the_api_never_shows_the_proof_fields(self):
        book = self.with_proof(rights_granted_by="Ali Valiyev", public_domain_reason="sabab")
        for url in [reverse("book-list"), reverse("book-detail", args=[book.pk])]:
            body = self.client.get(url).content.decode()
            for secret in ["rights_proof", "rights-proofs", "rights_granted", "Ali Valiyev", "public_domain_reason", "sabab"]:
                self.assertNotIn(secret, body)


class RightsRuleAndReportTests(PrivateFilesMixin, APITestCase):
    def test_the_rule(self):
        self.assertTrue(make_book(rights="public_domain", public_domain_reason="1938").has_proven_rights)
        self.assertFalse(make_book(rights="public_domain").has_proven_rights)
        self.assertFalse(make_book(rights="public_domain", public_domain_reason="  \n").has_proven_rights)
        self.assertFalse(make_book(rights="permission", public_domain_reason="1938").has_proven_rights)
        self.assertFalse(make_book(rights="licensed").has_proven_rights)
        self.assertTrue(self.with_proof().has_proven_rights)
        self.assertFalse(make_book(rights="unknown", public_domain_reason="1938").has_proven_rights)

    def test_a_proof_that_is_missing_from_disk_does_not_count(self):
        book = self.with_proof()
        book.rights_proof.storage.delete(book.rights_proof.name)
        self.assertFalse(book.has_rights_proof)
        self.assertFalse(book.has_proven_rights)

    def test_report_lists_every_book_and_changes_nothing(self):
        good = make_book("Good", rights="public_domain", public_domain_reason="1938", is_published=True)
        BookAuthor.objects.create(book=good, author=Author.objects.create(name="Choʻlpon"))
        bad = make_book("Bad", rights="unknown")
        Book.objects.filter(pk=bad.pk).update(is_published=True)  # the model itself refuses this
        make_book("Draft", rights="unknown")
        before = list(Book.objects.order_by("id").values())
        out = StringIO()

        call_command("rights_report", stdout=out)

        lines = out.getvalue().splitlines()
        self.assertEqual([c.strip() for c in lines[0].split("|")],
                         ["id", "title", "author", "rights", "proof", "reason", "published", "would pass"])
        row = next(line for line in lines if "Good" in line)
        self.assertEqual([c.strip() for c in row.split("|")],
                         [str(good.id), "Good", "Choʻlpon", "public_domain", "no", "yes", "yes", "yes"])
        self.assertIn("3 books, 2 published, 1 of those would pass.", lines)
        self.assertIn(f"Published but would not pass: {bad.id}", lines)
        self.assertEqual(list(Book.objects.order_by("id").values()), before)


class AddFieldsMigrationTests(TransactionTestCase):
    """0021 only adds empty columns: existing books keep every value."""

    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate(target)
        return MigrationExecutor(connection).loader.project_state(target).apps

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_existing_books_are_unchanged(self):
        old = self.migrate([("api", "0020_refill_search_fields")])
        old.get_model("api", "Book").objects.create(
            title="Old", pages=10, description="d", price=1, stock=1, rights="permission",
            rights_note="note", is_published=True)
        before = old.get_model("api", "Book").objects.values().get()

        self.migrate([("api", "0021_rights_proof")])

        after = Book.objects.values().get()
        self.assertEqual({key: after[key] for key in before}, before)
        added = {key: after[key] for key in set(after) - set(before)}
        self.assertEqual(added, {"rights_proof": "", "rights_granted_by": "", "rights_granted_on": None,
                                 "public_domain_reason": ""})
