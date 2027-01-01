"""Keeps a reader's shelf, place, bookmarks, highlights and notes the same on all their devices.

The device sends what it changed and gets back everything that changed since its last sync.
The newest change wins (by the time the reader made it), deletions are kept as tombstones so
they travel too, and sending the same changes twice changes nothing, which is also what makes
merging a guest's saved items at first sign-in safe.

Only books that pass Book.can_be_read are touched or returned, and every query is limited to
the signed-in reader.
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from api.models import Annotation, Book, LibraryEntry
from api.serializers.reading import MAX_BOOKMARKS
from api.serializers.sync import AnnotationChangeSer, LibraryChangeSer

MAX_ANNOTATIONS_PER_BOOK = 1000
# The next sync asks again for the last few seconds, so a change another device was saving at
# that moment isn't missed. The same item can therefore arrive twice.
OVERLAP = timedelta(seconds=10)


def is_newer(at, current):
    return current is None or at > current


class Sync:
    """One request: apply the reader's changes, then collect what the device needs to know."""

    def __init__(self, user):
        self.user = user
        self.now = timezone.now()
        self.readable = {}  # book id -> may it be read
        self.entries = set()  # ids of rows the request touched: always sent back
        self.annotations = set()
        self.replaced = {}
        self.rejected = []

    # --- helpers ---

    def clamp(self, at):
        """A device with its clock in the future must not win forever."""
        return None if at is None else min(at, self.now)

    def load_books(self, ids):
        unknown = set(ids) - set(self.readable)
        books = Book.objects.in_bulk(unknown)
        for pk in unknown:
            self.readable[pk] = pk in books and books[pk].can_be_read

    def can_read(self, book_id):
        self.load_books([book_id])
        return self.readable[book_id]

    def reject(self, kind, index, raw, code, errors):
        def plain(value):
            return value if isinstance(value, (str, int)) else None

        self.rejected.append({"type": kind, "index": index, "id": plain(raw.get("id")),
                              "book": plain(raw.get("book")), "code": code, "errors": errors})

    def reject_unavailable(self, kind, index, raw):
        self.reject(kind, index, raw, "unavailable", {"book": [_("This book isn't available to read yet.")]})

    # --- library ---

    def apply_library(self, index, raw):
        ser = LibraryChangeSer(data=raw)
        if not ser.is_valid():
            return self.reject("library", index, raw, "invalid", ser.errors)
        data = ser.validated_data
        if not self.can_read(data["book"]):
            return self.reject_unavailable("library", index, raw)

        entry = LibraryEntry.objects.select_for_update().filter(user=self.user, book_id=data["book"]).first()
        if data["deleted"]:
            if entry is not None:
                self.remove_entry(entry, self.clamp(data["shelf_updated_at"]))
                self.entries.add(entry.pk)
            return

        shelf_at = self.clamp(data.get("shelf_updated_at"))
        position_at = self.clamp(data.get("position_updated_at"))
        changed = created = False
        if entry is None:
            entry, created = LibraryEntry.objects.get_or_create(user=self.user, book_id=data["book"])
            changed = created
        elif entry.deleted_at:
            # only something the reader did after removing the book brings it back
            if not any(at is not None and at > entry.deleted_at for at in (shelf_at, position_at)):
                self.entries.add(entry.pk)
                return
            entry.revive()
            changed = True

        # when the shelf was last chosen; a row made just now has had no choice to be older than
        shelf_since = None if created else entry.shelf_time
        if "shelf" in data and is_newer(shelf_at, shelf_since):
            entry.move_to(data["shelf"], shelf_at)
            entry.shelf_updated_at = shelf_since = shelf_at
            changed = True
        if position_at is not None and is_newer(position_at, entry.position_time):
            self.move_place(entry, data, position_at, shelf_since)
            changed = True
        if data.get("bookmarks"):
            added = [p for p in data["bookmarks"] if p not in entry.bookmarks]
            added = added[:max(0, MAX_BOOKMARKS - len(entry.bookmarks))]
            if added:
                entry.bookmarks = sorted(entry.bookmarks + added)
                changed = True
        if changed:
            entry.save()
        self.entries.add(entry.pk)

    def remove_entry(self, entry, at):
        if entry.deleted_at:
            return
        # reading the book on another device after removing it here keeps it
        latest = max((t for t in (entry.shelf_time, entry.position_time) if t), default=None)
        if latest is None or at >= latest:
            entry.mark_deleted(at)
            entry.save()

    def move_place(self, entry, data, at, shelf_since):
        total = data.get("total_pages") or entry.total_pages
        page = data.get("page", entry.page)
        page = min(page, total) if total else page
        if "position" in data:
            entry.set_position(data["position"])
        elif page != entry.page:
            entry.set_position(None)  # the stored place belonged to the old page
        entry.page = page
        entry.total_pages = total
        entry.position_updated_at = at
        entry.last_read_at = max(entry.last_read_at, at) if entry.last_read_at else at
        # the same shelf moves as a reading ping, unless the reader chose a shelf after this
        if is_newer(at, shelf_since):
            if entry.shelf == LibraryEntry.WANT:
                entry.move_to(LibraryEntry.READING, at)
            if total and page >= total and entry.shelf != LibraryEntry.FINISHED:
                entry.move_to(LibraryEntry.FINISHED, at)

    # --- bookmarks, highlights and notes ---

    def apply_annotation(self, index, raw):
        ser = AnnotationChangeSer(data=raw)
        if not ser.is_valid():
            return self.reject("annotation", index, raw, "invalid", ser.errors)
        data = ser.validated_data
        item = Annotation.objects.select_for_update().filter(user=self.user, uid=data["id"]).first()
        if item is None and data["deleted"]:
            return  # created and deleted before it ever reached the server
        if item is not None and data.get("book", item.book_id) != item.book_id:
            return self.reject("annotation", index, raw, "invalid",
                               {"book": [_("This item belongs to another book.")]})
        book_id = item.book_id if item else data["book"]
        if not self.can_read(book_id):
            return self.reject_unavailable("annotation", index, raw)

        at = self.clamp(data["updated_at"])
        if item is None:
            item = self.same_item(book_id, data)
            if item is None:
                if self.is_full(book_id):
                    return self.reject_full(index, raw)
                item = Annotation(user=self.user, book_id=book_id, uid=data["id"])
                self.write(item, data, at)
                return
            # already saved under another id (a guest merge, or two devices marking the same words)
            self.replaced[str(data["id"])] = str(item.uid)

        self.annotations.add(item.pk)
        if data["deleted"]:
            if at > item.updated_at or (not item.deleted and at == item.updated_at):
                item.mark_deleted(at)
                item.save()
        elif at > item.updated_at:
            if item.deleted and self.is_full(book_id):
                return self.reject_full(index, raw)
            self.write(item, data, at)

    def write(self, item, data, at):
        item.type = data["type"]
        item.start_chapter, item.start_offset = data["start"]["chapter"], data["start"]["offset"]
        item.end_chapter, item.end_offset = data["end"]["chapter"], data["end"]["offset"]
        item.color, item.note, item.quote = data["color"], data["note"], data["quote"]
        item.updated_at = at
        item.deleted = False
        item.save()
        self.annotations.add(item.pk)

    def same_item(self, book_id, data):
        start, end = data["start"], data["end"]
        return Annotation.objects.select_for_update().filter(
            user=self.user, book_id=book_id, deleted=False, type=data["type"], note=data["note"],
            start_chapter=start["chapter"], start_offset=start["offset"],
            end_chapter=end["chapter"], end_offset=end["offset"]).first()

    def is_full(self, book_id):
        live = Annotation.objects.filter(user=self.user, book_id=book_id, deleted=False)
        return live.count() >= MAX_ANNOTATIONS_PER_BOOK

    def reject_full(self, index, raw):
        self.reject("annotation", index, raw, "limit", {"book": [_("This book has too many saved items.")]})

    # --- the answer ---

    def changed(self, model, since, touched):
        rows = model.objects.filter(user=self.user)
        if since is not None:
            rows = rows.filter(Q(synced_at__gte=since - OVERLAP) | Q(pk__in=touched))
        return rows

    def readable_only(self, rows):
        self.load_books(row.book_id for row in rows)
        return [row for row in rows if self.readable[row.book_id]]


@transaction.atomic
def run_sync(user, since, library, annotations):
    # One sync per reader at a time, so two devices can't create the same item together.
    # no_key: saving rows that point at this user (a reading ping) doesn't have to wait.
    get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)
    sync = Sync(user)
    for index, raw in enumerate(library):
        sync.apply_library(index, raw)
    for index, raw in enumerate(annotations):
        sync.apply_annotation(index, raw)

    server_time = timezone.now()
    entries = sync.changed(LibraryEntry, since, sync.entries).select_related("book") \
        .prefetch_related("book__book_authors__author")
    items = sync.changed(Annotation, since, sync.annotations)
    return {
        "server_time": server_time,
        "library": sync.readable_only(list(entries)),
        "annotations": sync.readable_only(list(items)),
        "replaced": sync.replaced,
        "rejected": sync.rejected,
    }
