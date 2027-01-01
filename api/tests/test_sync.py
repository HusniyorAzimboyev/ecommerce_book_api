import uuid
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import Annotation, Book, LibraryEntry
from api.tests.helpers import PUBLISHED

User = get_user_model()


def make_book(title="B", **extra):
    fields = {**PUBLISHED, **extra}
    return Book.objects.create(title=title, price=5, pages=10, stock=1, description="d", **fields)


def ago(**delta):
    return (timezone.now() - timedelta(**delta)).isoformat()


def place(chapter="c1", offset=0):
    return {"chapter": chapter, "offset": offset}


def position(chapter="c2", offset=100, percent=20.5):
    return {"chapter": chapter, "offset": offset, "percent": percent}


class SyncCase(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(email="a@example.com", password="x")
        self.other = User.objects.create_user(email="b@example.com", password="x")
        self.book = make_book()
        self.client.force_authenticate(self.user)

    def sync(self, since=None, library=(), annotations=(), **params):
        url = reverse("reading-sync") + (f"?lang={params['lang']}" if "lang" in params else "")
        response = self.client.post(url, {"since": since, "library": list(library),
                                          "annotations": list(annotations)}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def age_rows(self):
        """As if everything saved so far was saved an hour ago."""
        before = timezone.now() - timedelta(hours=1)
        LibraryEntry.objects.update(synced_at=before)
        Annotation.objects.update(synced_at=before)

    def where(self, when, page=3, book=None, **extra):
        return {"book": (book or self.book).id, "page": page, "total_pages": 10,
                "position": position(), "position_updated_at": when, **extra}

    def highlight(self, when=None, uid=None, book=None, **extra):
        return {"id": str(uid or uuid.uuid4()), "book": (book or self.book).id, "type": "highlight",
                "start": place(offset=10), "end": place(offset=42), "color": "yellow",
                "updated_at": when or ago(minutes=5), **extra}


class TwoDeviceTests(SyncCase):
    def test_requires_login(self):
        self.client.force_authenticate(None)
        response = self.client.post(reverse("reading-sync"), {}, format="json")
        self.assertEqual(response.status_code, 401)

    def test_second_device_gets_the_first_ones_place_and_marks(self):
        self.sync(library=[self.where(ago(minutes=10))],
                  annotations=[self.highlight(quote="soʻzlar")])
        data = self.sync()
        entry, mark = data["library"][0], data["annotations"][0]
        self.assertEqual((entry["page"], entry["position"], entry["shelf"], entry["deleted"]),
                         (3, position(), "reading", False))
        self.assertEqual(entry["book"]["id"], self.book.id)
        self.assertEqual((mark["start"], mark["end"], mark["color"], mark["quote"], mark["deleted"]),
                         (place(offset=10), place(offset=42), "yellow", "soʻzlar", False))

    def test_newest_change_wins_whatever_order_it_arrives_in(self):
        self.sync(library=[self.where(ago(minutes=10), page=8)])
        data = self.sync(library=[self.where(ago(minutes=30), page=2)])  # an older, late change
        self.assertEqual(data["library"][0]["page"], 8)
        data = self.sync(library=[self.where(ago(minutes=1), page=2)])  # newer, though further back
        self.assertEqual(data["library"][0]["page"], 2)

    def test_the_losing_device_is_sent_the_winner_even_with_nothing_else_new(self):
        self.sync(library=[self.where(ago(minutes=1), page=8)])
        self.age_rows()
        data = self.sync(since=ago(minutes=30), library=[self.where(ago(minutes=30), page=2)])
        self.assertEqual([e["page"] for e in data["library"]], [8])

    def test_shelf_and_place_are_decided_separately(self):
        self.sync(library=[self.where(ago(minutes=10), page=4)])
        data = self.sync(library=[{"book": self.book.id, "shelf": "finished", "shelf_updated_at": ago(minutes=1)}])
        self.assertEqual((data["library"][0]["shelf"], data["library"][0]["page"]), ("finished", 4))
        # an older place arriving late neither moves the shelf back nor replaces the newer place
        data = self.sync(library=[self.where(ago(minutes=20), page=1)])
        self.assertEqual((data["library"][0]["shelf"], data["library"][0]["page"]), ("finished", 4))

    def test_reaching_the_last_page_finishes_the_book(self):
        data = self.sync(library=[self.where(ago(minutes=1), page=99)])
        self.assertEqual((data["library"][0]["page"], data["library"][0]["shelf"]), (10, "finished"))

    def test_a_clock_in_the_future_does_not_win_forever(self):
        self.sync(library=[self.where((timezone.now() + timedelta(days=30)).isoformat(), page=5)])
        self.client.post(reverse("reading-ping"), {"book": self.book.id, "page": 6}, format="json")
        data = self.sync(library=[self.where(timezone.now().isoformat(), page=7)])
        self.assertEqual(data["library"][0]["page"], 7)

    def test_only_changes_since_the_last_sync_come_back(self):
        second = make_book("Second")
        self.sync(library=[self.where(ago(minutes=5))], annotations=[self.highlight()])
        self.age_rows()
        since = ago(minutes=30)
        data = self.sync(since=since)
        self.assertEqual((data["library"], data["annotations"]), ([], []))
        # another device uses the ordinary endpoint
        self.client.put(reverse("library-detail", args=[second.id]), {"shelf": "want"}, format="json")
        data = self.sync(since=since)
        self.assertEqual([e["book"]["id"] for e in data["library"]], [second.id])
        self.assertEqual(data["annotations"], [])

    def test_sending_the_same_changes_twice_changes_nothing(self):
        library, marks = [self.where(ago(minutes=5))], [self.highlight()]
        self.sync(library=library, annotations=marks)
        stamps = (LibraryEntry.objects.get().synced_at, Annotation.objects.get().synced_at)
        self.sync(library=library, annotations=marks)
        self.assertEqual((LibraryEntry.objects.get().synced_at, Annotation.objects.get().synced_at), stamps)


class DeletionTests(SyncCase):
    def test_deleted_mark_reaches_the_other_device_without_its_words(self):
        uid = uuid.uuid4()
        self.sync(annotations=[self.highlight(uid=uid, note="private", quote="words")])
        self.sync(annotations=[{"id": str(uid), "deleted": True, "updated_at": ago(minutes=1)}])
        mark = self.sync()["annotations"][0]
        self.assertEqual((mark["deleted"], mark["note"], mark["quote"], mark["color"]), (True, "", "", ""))
        self.assertEqual(Annotation.objects.get().note, "")

    def test_older_edit_does_not_bring_it_back_but_a_newer_one_does(self):
        uid = uuid.uuid4()
        self.sync(annotations=[self.highlight(uid=uid, when=ago(minutes=10))])
        self.sync(annotations=[{"id": str(uid), "deleted": True, "updated_at": ago(minutes=5)}])
        data = self.sync(annotations=[self.highlight(uid=uid, when=ago(minutes=7))])
        self.assertTrue(data["annotations"][0]["deleted"])
        data = self.sync(annotations=[self.highlight(uid=uid, when=ago(minutes=1))])
        self.assertFalse(data["annotations"][0]["deleted"])

    def test_deleting_something_the_server_never_had_is_fine(self):
        data = self.sync(annotations=[{"id": str(uuid.uuid4()), "deleted": True, "updated_at": ago(minutes=1)}],
                         library=[{"book": self.book.id, "deleted": True, "shelf_updated_at": ago(minutes=1)}])
        self.assertEqual((data["rejected"], data["annotations"], data["library"]), ([], [], []))
        self.assertFalse(LibraryEntry.objects.exists())

    def test_removing_through_the_old_endpoint_syncs_and_adding_again_starts_fresh(self):
        url = reverse("library-detail", args=[self.book.id])
        self.sync(library=[self.where(ago(minutes=5), bookmarks=[2])])
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.delete(url).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(reverse("library-list")).data, [])
        self.assertEqual(self.client.get(reverse("reading-stats")).data["reading"], 0)
        self.assertTrue(self.sync()["library"][0]["deleted"])

        response = self.client.put(url, {"shelf": "want"}, format="json")
        self.assertEqual(response.status_code, 201)
        self.assertEqual((response.data["page"], response.data["bookmarks"], response.data["position"]), (1, [], None))
        self.assertFalse(self.sync()["library"][0]["deleted"])

    def test_ping_brings_a_removed_book_back(self):
        self.sync(library=[self.where(ago(minutes=5))])
        self.client.delete(reverse("library-detail", args=[self.book.id]))
        response = self.client.post(reverse("reading-ping"), {"book": self.book.id, "page": 2}, format="json")
        self.assertEqual((response.data["shelf"], response.data["page"]), ("reading", 2))
        self.assertEqual(len(self.client.get(reverse("library-list")).data), 1)

    def test_only_reading_done_after_a_removal_brings_the_book_back(self):
        self.sync(library=[self.where(ago(minutes=20))])
        self.sync(library=[{"book": self.book.id, "deleted": True, "shelf_updated_at": ago(minutes=10)}])
        data = self.sync(library=[self.where(ago(minutes=15), page=6, bookmarks=[6])])
        self.assertTrue(data["library"][0]["deleted"])
        data = self.sync(library=[self.where(ago(minutes=1), page=7)])
        self.assertEqual((data["library"][0]["deleted"], data["library"][0]["page"]), (False, 7))

    def test_a_removal_older_than_the_latest_reading_is_ignored(self):
        self.sync(library=[self.where(ago(minutes=1))])
        data = self.sync(library=[{"book": self.book.id, "deleted": True, "shelf_updated_at": ago(minutes=10)}])
        self.assertFalse(data["library"][0]["deleted"])


class GuestMergeTests(SyncCase):
    def test_guest_items_join_the_account_once_however_often_they_are_sent(self):
        # the account already has this book, read on another device, with one bookmark and one highlight
        account_uid = uuid.uuid4()
        self.sync(library=[self.where(ago(minutes=5), page=6, bookmarks=[2])],
                  annotations=[self.highlight(uid=account_uid, when=ago(minutes=5))])
        second = make_book("Second")
        guest_library = [self.where(ago(days=1), page=3, bookmarks=[2, 9]),
                         self.where(ago(days=1), page=4, book=second)]
        same_words = self.highlight(when=ago(days=1), color="green")  # marked again while signed out
        own_note = self.highlight(when=ago(days=1), type="note", note="mine")
        for _ in range(2):
            data = self.sync(library=guest_library, annotations=[same_words, own_note])
            self.assertEqual(data["replaced"], {same_words["id"]: str(account_uid)})
            self.assertEqual(data["rejected"], [])
        entries = {e["book"]["id"]: e for e in data["library"]}
        self.assertEqual((entries[self.book.id]["page"], entries[self.book.id]["bookmarks"]), (6, [2, 9]))
        self.assertEqual((entries[second.id]["page"], entries[second.id]["shelf"]), (4, "reading"))
        self.assertEqual(Annotation.objects.count(), 2)
        self.assertEqual(Annotation.objects.get(uid=account_uid).color, "yellow")  # the newer colour stays

    def test_two_notes_on_the_same_words_are_both_kept(self):
        self.sync(annotations=[self.highlight(type="note", note="one")])
        self.sync(annotations=[self.highlight(type="note", note="two")])
        self.assertEqual(Annotation.objects.count(), 2)

    def test_rows_saved_before_sync_existed_are_dated_by_when_they_were_read(self):
        LibraryEntry.objects.create(user=self.user, book=self.book, page=8, total_pages=10, shelf="reading",
                                    last_read_at=timezone.now() - timedelta(hours=1))
        LibraryEntry.objects.update(synced_at=None)
        data = self.sync(library=[self.where(ago(days=1), page=2)])
        self.assertEqual(data["library"][0]["page"], 8)
        self.assertEqual(len(self.sync()["library"]), 1)


class PrivacyAndRightsTests(SyncCase):
    def test_another_readers_data_is_never_returned_or_changed(self):
        uid = uuid.uuid4()
        self.sync(library=[self.where(ago(minutes=30), page=8)],
                  annotations=[self.highlight(uid=uid, note="secret", when=ago(minutes=30))])

        self.client.force_authenticate(self.other)
        data = self.sync()
        self.assertEqual((data["library"], data["annotations"]), ([], []))
        # guessing the id only ever touches the caller's own data
        data = self.sync(annotations=[{"id": str(uid), "deleted": True, "updated_at": ago(minutes=1)}],
                         library=[{"book": self.book.id, "deleted": True, "shelf_updated_at": ago(minutes=1)}])
        self.assertEqual((data["library"], data["annotations"], data["replaced"]), ([], [], {}))
        data = self.sync(annotations=[self.highlight(uid=uid, note="theirs")])
        self.assertEqual([m["note"] for m in data["annotations"]], ["theirs"])

        mine = Annotation.objects.get(user=self.user)
        self.assertEqual((mine.note, mine.deleted), ("secret", False))
        self.assertIsNone(LibraryEntry.objects.get(user=self.user).deleted_at)

    def test_books_that_may_not_be_read_are_refused_and_the_rest_still_syncs(self):
        closed = [make_book("Draft", is_published=False),
                  make_book("Unclear", rights="unknown", is_published=False)]
        Book.objects.filter(pk=closed[1].pk).update(is_published=True)  # listed, but rights unknown
        ids = [b.id for b in closed] + [999_999]
        data = self.sync(
            library=[{"book": i, "shelf": "want", "shelf_updated_at": ago(minutes=1)} for i in ids]
            + [self.where(ago(minutes=1))],
            annotations=[{**self.highlight(), "book": i} for i in ids] + [self.highlight()])
        self.assertEqual({r["code"] for r in data["rejected"]}, {"unavailable"})
        self.assertEqual(len(data["rejected"]), 6)
        self.assertEqual([e["book"]["id"] for e in data["library"]], [self.book.id])
        self.assertEqual([m["book"] for m in data["annotations"]], [self.book.id])
        self.assertEqual((LibraryEntry.objects.count(), Annotation.objects.count()), (1, 1))

    def test_a_book_taken_down_is_neither_returned_nor_changed(self):
        uid = uuid.uuid4()
        self.sync(library=[self.where(ago(minutes=5))], annotations=[self.highlight(uid=uid)])
        self.book.is_published = False
        self.book.save()
        data = self.sync(annotations=[{"id": str(uid), "deleted": True, "updated_at": ago(minutes=1)}])
        self.assertEqual((data["library"], data["annotations"]), ([], []))
        self.assertEqual(data["rejected"][0]["code"], "unavailable")
        self.assertFalse(Annotation.objects.get().deleted)


class BadInputTests(SyncCase):
    def test_a_bad_item_is_refused_on_its_own(self):
        bad_library = [
            self.where(ago(minutes=1), position={**position(), "percent": "nan"}),
            self.where(ago(minutes=1), position={**position(), "percent": 101}),
            {"book": self.book.id, "shelf": "want"},  # no time, so it can't be compared
        ]
        bad_marks = [
            self.highlight(end=place(offset=1)),
            self.highlight(note="x" * 5001),
            self.highlight(color="red; }"),
            {"id": "not-a-uuid", "updated_at": ago(minutes=1)},
            {"id": str(uuid.uuid4()), "updated_at": ago(minutes=1)},  # neither deleted nor described
        ]
        data = self.sync(library=bad_library, annotations=bad_marks + [self.highlight(quote="q" * 2000)])
        self.assertEqual([(r["type"], r["index"], r["code"]) for r in data["rejected"]],
                         [("library", i, "invalid") for i in range(3)]
                         + [("annotation", i, "invalid") for i in range(5)])
        self.assertFalse(LibraryEntry.objects.exists())
        self.assertEqual(len(Annotation.objects.get().quote), 1000)

    def test_an_item_cannot_move_to_another_book(self):
        uid = uuid.uuid4()
        self.sync(annotations=[self.highlight(uid=uid)])
        data = self.sync(annotations=[self.highlight(uid=uid, book=make_book("Second"), when=ago(seconds=1))])
        self.assertEqual(data["rejected"][0]["code"], "invalid")
        self.assertEqual(Annotation.objects.get().book_id, self.book.id)

    def test_a_bookmark_is_a_single_place(self):
        data = self.sync(annotations=[{"id": str(uuid.uuid4()), "book": self.book.id, "type": "bookmark",
                                       "start": place("c3", 7), "updated_at": ago(minutes=1)}])
        self.assertEqual(data["annotations"][0]["end"], place("c3", 7))

    def test_too_many_changes_at_once_is_refused(self):
        response = self.client.post(reverse("reading-sync"), {"library": [{}] * 201}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_saved_items_per_book_are_limited(self):
        with mock.patch("api.reading_sync.MAX_ANNOTATIONS_PER_BOOK", 1):
            data = self.sync(annotations=[self.highlight(), self.highlight(type="note", note="n")])
        self.assertEqual([r["code"] for r in data["rejected"]], ["limit"])
        self.assertEqual(Annotation.objects.count(), 1)

    def test_refusals_are_translated(self):
        data = self.sync(annotations=[self.highlight(end=place(offset=1))], lang="ru")
        self.assertEqual(data["rejected"][0]["errors"]["end"], ["Конец не может быть раньше начала."])


class OldCallsTests(SyncCase):
    """The live website knows nothing about positions; its calls keep working."""

    def ping(self, page, **extra):
        response = self.client.post(reverse("reading-ping"),
                                    {"book": self.book.id, "page": page, "total_pages": 10, **extra}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_ping_keeps_the_position_only_while_the_page_stays(self):
        self.sync(library=[self.where(ago(minutes=5), page=3)])
        self.assertEqual(self.ping(3)["position"], position())
        self.assertIsNone(self.ping(4)["position"])

    def test_ping_can_save_a_position(self):
        self.assertEqual(self.ping(3, position=position())["position"], position())
        self.assertEqual(self.ping(3, position=position(offset=200))["position"]["offset"], 200)

    def test_changing_the_page_on_the_shelf_drops_the_old_position(self):
        url = reverse("library-detail", args=[self.book.id])
        self.sync(library=[self.where(ago(minutes=5), page=3)])
        response = self.client.patch(url, {"bookmarks": [4]}, format="json")
        self.assertEqual((response.data["position"], response.data["page"]), (position(), 3))
        self.assertIsNone(self.client.patch(url, {"page": 5}, format="json").data["position"])
