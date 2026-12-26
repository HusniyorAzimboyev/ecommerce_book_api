from datetime import date, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase

from api.models import Book, LibraryEntry, ReadingDay
from api.views.reading import MAX_PING_SECONDS, streaks
from api.tests.helpers import PUBLISHED

User = get_user_model()


class LibraryTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="r@example.com", password="x")
        self.other = User.objects.create_user(email="o@example.com", password="x")
        self.book = Book.objects.create(title="B", price=5, pages=10, stock=1, description="d", **PUBLISHED)
        self.client.force_authenticate(self.user)

    def url(self, book_id=None):
        return reverse("library-detail", args=[book_id or self.book.id])

    def test_requires_login(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(reverse("library-list")).status_code, 401)

    def test_add_move_and_remove(self):
        r = self.client.put(self.url(), {"shelf": "want"}, format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["book"]["title"], "B")
        r = self.client.patch(self.url(), {"shelf": "finished"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertIsNotNone(r.data["finished_at"])
        self.assertEqual(r.data["progress"], 1.0)
        r = self.client.patch(self.url(), {"shelf": "reading"}, format="json")
        self.assertIsNone(r.data["finished_at"])
        self.assertEqual(self.client.get(reverse("library-list") + "?shelf=reading").data[0]["shelf"], "reading")
        self.assertEqual(self.client.delete(self.url()).status_code, 204)
        self.assertEqual(self.client.get(self.url()).status_code, 404)

    def test_bookmarks_are_sorted_and_validated(self):
        r = self.client.patch(self.url(), {"bookmarks": [5, 2, 5]}, format="json")
        self.assertEqual(r.data["bookmarks"], [2, 5])
        r = self.client.patch(self.url(), {"bookmarks": ["x"]}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_entries_are_private(self):
        LibraryEntry.objects.create(user=self.other, book=self.book)
        self.assertEqual(self.client.get(reverse("library-list")).data, [])
        self.assertEqual(self.client.get(self.url()).status_code, 404)

    def test_bad_shelf_rejected(self):
        self.assertEqual(self.client.patch(self.url(), {"shelf": "nope"}, format="json").status_code, 400)


class PingAndStatsTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="p@example.com", password="x")
        self.book = Book.objects.create(title="B", price=5, pages=10, stock=1, description="d", **PUBLISHED)
        self.client.force_authenticate(self.user)

    def ping(self, **data):
        return self.client.post(reverse("reading-ping"), {"book": self.book.id, **data}, format="json")

    def test_ping_saves_page_and_moves_to_reading(self):
        r = self.ping(page=3, total_pages=10, seconds=30)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["shelf"], r.data["page"], r.data["progress"]), ("reading", 3, 0.3))
        self.assertEqual(ReadingDay.objects.get(user=self.user).seconds, 30)

    def test_ping_caps_seconds_and_adds_up(self):
        self.ping(page=1, total_pages=10, seconds=10_000)
        self.ping(page=2, seconds=20)
        self.assertEqual(ReadingDay.objects.get(user=self.user).seconds, MAX_PING_SECONDS + 20)

    def test_last_page_finishes_book(self):
        r = self.ping(page=10, total_pages=10)
        self.assertEqual(r.data["shelf"], "finished")

    def test_stats(self):
        today = date(2026, 12, 10)
        for i, secs in enumerate([120, 300, 10, 90]):  # today, -1 (ok), -2 (too short), -3
            ReadingDay.objects.create(user=self.user, date=today - timedelta(days=i), seconds=secs)
        with mock.patch("api.views.reading.local_today", return_value=today):
            r = self.client.get(reverse("reading-stats"))
        self.assertEqual(r.data["streak"], 2)
        self.assertEqual(r.data["best_streak"], 2)
        self.assertTrue(r.data["read_today"])
        self.assertEqual(len(r.data["week"]), 7)
        self.assertEqual(r.data["week"][-1], {"date": "2026-12-10", "seconds": 120})


class StreakTests(APITestCase):
    def test_streak_counts_until_yesterday(self):
        t = date(2026, 1, 10)
        d = lambda n: t - timedelta(days=n)
        self.assertEqual(streaks({d(1), d(2), d(3)}, t), (3, 3))
        self.assertEqual(streaks({d(2), d(3), d(5), d(6), d(7)}, t), (0, 3))
        self.assertEqual(streaks(set(), t), (0, 0))


class UnauthorizedChallengeTests(APITestCase):
    def test_401_does_not_trigger_browser_login_dialog(self):
        r = self.client.get(reverse("library-list"))
        self.assertEqual(r.status_code, 401)
        self.assertTrue(r["WWW-Authenticate"].startswith("Bearer"))
