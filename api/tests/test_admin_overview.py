"""The owner's overview on the admin home page: the counts, their links and who may see them."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.base import ContentFile
from django.db import connection
from django.test import RequestFactory, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from api.admin_overview import overview
from api.models import (Author, Book, BookAuthor, Flashsale, Genre, LibraryEntry, Order, OrderItem, ReadingDay,
                        Review)
from api.views.reading import local_today
from billing.models import Bill

from .helpers import PUBLISHED
from .test_rights_proof import PrivateFilesMixin, make_book

User = get_user_model()

# Tests run without collectstatic, so the production storage has no manifest to look names up in.
PLAIN_STATIC = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


def make_user(n, joined_days_ago=0, **extra):
    user = User.objects.create_user(email=f"u{n}@example.com", password="x12345678!", **extra)
    if joined_days_ago:
        User.objects.filter(pk=user.pk).update(date_joined=timezone.now() - timedelta(days=joined_days_ago))
    return user


def staff_with(*codenames, n="staff"):
    user = make_user(n, is_staff=True)
    user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
    assert user.user_permissions.count() == len(codenames)
    return User.objects.get(pk=user.pk)  # a fresh copy, without cached permissions


def numbers(user):
    request = RequestFactory().get("/admin/")
    request.user = user
    return {item["label"]: item for section in overview(request) for item in section["items"]}


@override_settings(STORAGES=PLAIN_STATIC,
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class OverviewData(PrivateFilesMixin, APITestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser(
            email="owner@example.com", phone_number="+998900000001", password="x12345678!")
        self.old = make_user(1, joined_days_ago=60)
        self.month = make_user(2, joined_days_ago=20)
        self.week = make_user(3)

        self.author = Author.objects.create(name="Abdulla Qodiriy", death_year=1938)
        Genre.objects.create(name="Novel")

        # Readable: public domain with a PDF, and a permission book with its proof and reader text.
        self.readable = make_book("Readable", pdf="books/pdfs/a.pdf", **PUBLISHED)
        BookAuthor.objects.create(book=self.readable, author=self.author)
        permitted = make_book("Permitted", rights="permission", text="books/texts/a.json")
        permitted.rights_proof.save("letter.pdf", ContentFile(b"SECRET"))
        permitted.is_published = True
        permitted.save()
        # Published but nothing to open; published before the rule, without proof.
        make_book("No file", **PUBLISHED)
        unproven = make_book("Unproven", pdf="books/pdfs/b.pdf")
        Book.objects.filter(pk=unproven.pk).update(is_published=True)
        make_book("Draft", pdf="books/pdfs/c.pdf")

        today = local_today()
        ReadingDay.objects.create(user=self.old, date=today, seconds=3600)
        ReadingDay.objects.create(user=self.old, date=today - timedelta(days=1), seconds=300)
        ReadingDay.objects.create(user=self.month, date=today - timedelta(days=6), seconds=60)
        ReadingDay.objects.create(user=self.week, date=today - timedelta(days=7), seconds=999)
        LibraryEntry.objects.create(user=self.old, book=self.readable, shelf="reading")
        LibraryEntry.objects.create(user=self.month, book=self.readable, shelf="finished")

        Review.objects.create(user=self.old, book=self.readable, rating=5, message="Zoʻr")
        old_review = Review.objects.create(user=self.month, book=self.readable, rating=2)
        Review.objects.filter(pk=old_review.pk).update(date=timezone.now() - timedelta(days=30))

        paid = Order.objects.create(customer="Ali", phone_number="+998901112233", is_paid=True,
                                    status=Order.PROCESSING)
        OrderItem.objects.create(order=paid, product=self.readable, title="Readable", quantity=2,
                                 unit_price=Decimal("6.25"))
        Order.objects.create(customer="Vali", phone_number="+998901112244")
        Bill.objects.create(order=paid, stripe_charge_id="ch_test_1", amount=Decimal("12.50"))

        now = timezone.now()
        Flashsale.objects.create(book=self.readable, discount_perc=10,
                                 start_time=now - timedelta(days=1), end_time=now + timedelta(days=1))
        Flashsale.objects.create(book=self.readable, discount_perc=20,
                                 start_time=now - timedelta(days=9), end_time=now - timedelta(days=8))


class OverviewCountTests(OverviewData):
    def test_numbers(self):
        values = {label: item["value"] for label, item in numbers(self.admin).items()}
        self.assertEqual(values, {
            "Books": 5, "Published": 4, "Readable by the public": 2, "Drafts": 1, "Authors": 1, "Genres": 1,
            "Users": 4, "New users, 7 days": 2, "New users, 30 days": 3, "Active readers, 7 days": 2,
            "Time read, 7 days": "1 h 6 min", "Books being read": 1, "Books finished": 1, "Saved for later": 0,
            "Reviews": 2, "New reviews, 7 days": 1, "Average rating": "3.5",
            "Orders": 2, "Paid orders": 1, "Waiting orders": 1,
            "Card payments received": "$12.50", "Flash sales running": 1,
        })

    def test_every_count_opens_a_list_with_that_many_rows(self):
        self.client.force_login(self.admin)
        request = RequestFactory().get("/admin/")
        request.user = self.admin
        checked = 0
        for section in overview(request):
            for item in section["items"]:
                response = self.client.get(item["url"])
                self.assertEqual(response.status_code, 200, item)
                if isinstance(item["value"], int):
                    self.assertEqual(response.context["cl"].result_count, item["value"], item)
                    checked += 1
        self.assertEqual(checked, 19)

    def test_home_page_shows_the_overview_and_says_there_are_no_paid_plans(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, "Readable by the public")
        self.assertContains(response, "There are no paid plans or subscriptions")
        self.assertContains(response, reverse("admin:api_book_changelist") + "?readable=yes")

    def test_app_pages_do_not_repeat_the_overview(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("admin:app_list", args=["api"]))
        self.assertNotContains(response, "Readable by the public")

    def test_queries_do_not_grow_with_the_data(self):
        with CaptureQueriesContext(connection) as before:
            numbers(User.objects.get(pk=self.admin.pk))
        for i in range(20):
            reader = make_user(100 + i)
            book = make_book(f"More {i}", **PUBLISHED)
            ReadingDay.objects.create(user=reader, date=local_today(), seconds=60)
            Review.objects.create(user=reader, book=book, rating=4)
        with CaptureQueriesContext(connection) as after:
            numbers(User.objects.get(pk=self.admin.pk))
        self.assertEqual(len(after), len(before))
        self.assertLessEqual(len(after), 20)


class OverviewPermissionTests(OverviewData):
    def test_only_staff_reach_it(self):
        for user in (None, self.week):
            if user:
                self.client.force_login(user)
            response = self.client.get(reverse("admin:index"))
            self.assertEqual(response.status_code, 302)
            self.assertIn("/admin/login/", response["Location"])

    def test_staff_without_permissions_see_no_numbers(self):
        staff = staff_with()
        self.assertEqual(numbers(staff), {})
        self.client.force_login(staff)
        response = self.client.get(reverse("admin:index"))
        self.assertNotContains(response, 'class="number"')

    def test_each_number_needs_its_model_permission(self):
        self.assertEqual(set(numbers(staff_with("view_book"))),
                         {"Books", "Published", "Readable by the public", "Drafts"})
        self.assertEqual(set(numbers(staff_with("change_order", n=5))),
                         {"Orders", "Paid orders", "Waiting orders"})

    def test_active_readers_without_the_user_list_are_not_linked(self):
        shown = numbers(staff_with("view_readingday"))
        self.assertEqual(set(shown), {"Active readers, 7 days", "Time read, 7 days"})
        self.assertIsNone(shown["Active readers, 7 days"]["url"])

    def test_user_list_does_not_reveal_who_reads_without_the_reading_permission(self):
        self.client.force_login(staff_with("view_customuser"))
        response = self.client.get(reverse("admin:sms_auth_customuser_changelist") + "?read=7")
        self.assertNotContains(response, "Read in the last 7 days")
        # Ignored, not applied: everyone is still listed.
        self.assertEqual(response.context["cl"].result_count, User.objects.count())

    def test_lists_stay_closed_without_permission(self):
        self.client.force_login(staff_with("view_author"))
        for name in ("api_book", "api_order", "api_review", "api_flashsale", "billing_bill",
                     "sms_auth_customuser"):
            self.assertEqual(self.client.get(reverse(f"admin:{name}_changelist")).status_code, 403, name)
        authors = self.client.get(reverse("admin:api_author_changelist"))
        self.assertEqual(authors.status_code, 200)
        self.assertNotContains(authors, "?authors__id__exact=")  # book counts need the book permission


class AdminListTests(OverviewData):
    def test_search_and_filters_load(self):
        self.client.force_login(self.admin)
        for name, query in [
            ("api_book", "?q=Read&readable=no"), ("api_author", "?q=Qodiriy&death_year__isempty=0"),
            ("sms_auth_customuser", "?q=u1&joined=30&read=7"), ("api_review", "?q=Read&rating=5"),
            ("api_order", "?q=Ali&ordered=7"), ("api_flashsale", "?q=Read&state=ended"),
            ("api_flashsale", "?state=upcoming"), ("billing_bill", "?q=ch_test&paid=7"),
            ("api_readingday", "?q=u1"), ("api_libraryentry", "?q=Read"),
        ]:
            response = self.client.get(reverse(f"admin:{name}_changelist") + query)
            self.assertEqual(response.status_code, 200, name + query)
        readable_no = self.client.get(reverse("admin:api_book_changelist") + "?readable=no")
        self.assertEqual(readable_no.context["cl"].result_count, 3)

    def test_user_pages_never_show_the_password_hash(self):
        self.client.force_login(self.admin)
        for url in (reverse("admin:sms_auth_customuser_changelist"),
                    reverse("admin:sms_auth_customuser_change", args=[self.week.pk])):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, self.week.password)
            self.assertNotContains(response, "md5$")

    def test_payments_are_read_only(self):
        self.client.force_login(self.admin)
        bill = Bill.objects.get()
        self.assertEqual(self.client.get(reverse("admin:billing_bill_add")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:billing_bill_delete", args=[bill.pk])).status_code, 403)
        url = reverse("admin:billing_bill_change", args=[bill.pk])
        self.assertContains(self.client.get(url), "ch_test_1")
        self.assertEqual(self.client.post(url, {"amount": "1"}).status_code, 403)

    def test_add_and_change_forms_load(self):
        self.client.force_login(self.admin)
        for name, model in [("api_review", Review), ("api_flashsale", Flashsale), ("api_order", Order)]:
            self.assertEqual(self.client.get(reverse(f"admin:{name}_add")).status_code, 200, name)
            url = reverse(f"admin:{name}_change", args=[model.objects.first().pk])
            self.assertEqual(self.client.get(url).status_code, 200, name)
