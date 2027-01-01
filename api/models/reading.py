from django.conf import settings
from django.db import models
from django.utils import timezone

from .objects import Book


class LibraryEntry(models.Model):
    """A book on a reader's shelf, with where they stopped reading it."""

    WANT = "want"
    READING = "reading"
    FINISHED = "finished"
    SHELVES = [(WANT, "Want to read"), (READING, "Reading"), (FINISHED, "Finished")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="library")
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="library_entries")
    shelf = models.CharField(max_length=10, choices=SHELVES, default=WANT)
    page = models.PositiveIntegerField(default=1)
    total_pages = models.PositiveIntegerField(default=0)
    bookmarks = models.JSONField(default=list, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)
    last_read_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # The exact place in the flowing text, which (unlike `page`) doesn't move when the font size does.
    # Chapter ids are those of the book's reader text (see api.book_text). Empty when not known.
    position_chapter = models.CharField(max_length=40, blank=True, default="", db_default="")
    position_offset = models.PositiveIntegerField(null=True, blank=True)
    position_percent = models.FloatField(null=True, blank=True)
    # When the reader last changed the place / the shelf. The newest change wins when devices sync.
    position_updated_at = models.DateTimeField(null=True, blank=True)
    shelf_updated_at = models.DateTimeField(null=True, blank=True)
    # When the server last saved this row: "what changed since my last sync". Set in save() rather
    # than with auto_now, which would also stamp every existing row when the column is added.
    synced_at = models.DateTimeField(null=True, blank=True, editable=False)
    # Set when the reader removes the book. The row stays so that other devices learn about it.
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "book"], name="unique_library_entry")]
        ordering = ["-last_read_at", "-added_at"]
        verbose_name_plural = "library entries"

    @property
    def progress(self):
        """Share of the book read, 0..1 (0 when the page count is unknown)."""
        if not self.total_pages:
            return 1.0 if self.shelf == self.FINISHED else 0.0
        if self.shelf == self.FINISHED:
            return 1.0
        return round(min(self.page, self.total_pages) / self.total_pages, 4)

    def save(self, *args, **kwargs):
        self.synced_at = timezone.now()
        fields = kwargs.get("update_fields")
        if fields is not None and "synced_at" not in fields:
            kwargs["update_fields"] = [*fields, "synced_at"]
        return super().save(*args, **kwargs)

    @property
    def position(self):
        """{"chapter", "offset", "percent"}, or None when the exact place isn't known."""
        if not self.position_chapter:
            return None
        return {"chapter": self.position_chapter, "offset": self.position_offset,
                "percent": self.position_percent}

    def set_position(self, position):
        position = position or {}
        self.position_chapter = position.get("chapter", "")
        self.position_offset = position.get("offset")
        self.position_percent = position.get("percent")

    # Rows saved before the two *_updated_at columns existed fall back to the dates they do have.
    @property
    def position_time(self):
        return self.position_updated_at or self.last_read_at

    @property
    def shelf_time(self):
        return self.shelf_updated_at or self.finished_at or self.added_at

    def move_to(self, shelf, at=None):
        """Move to a shelf, keeping finished_at in step."""
        at = at or timezone.now()
        if shelf == self.FINISHED and self.shelf != self.FINISHED:
            self.finished_at = at
        elif shelf != self.FINISHED:
            self.finished_at = None
        if shelf != self.shelf:
            self.shelf_updated_at = at
        self.shelf = shelf

    def mark_deleted(self, at):
        """Take the book off the shelves and forget the place, as removing it always has."""
        self.shelf = self.WANT
        self.page = 1
        self.total_pages = 0
        self.bookmarks = []
        self.set_position(None)
        self.last_read_at = None
        self.finished_at = None
        self.deleted_at = self.shelf_updated_at = self.position_updated_at = at

    def revive(self):
        self.deleted_at = None
        self.added_at = timezone.now()

    def __str__(self):
        return f"{self.user} - {self.book.title} ({self.shelf})"


class Annotation(models.Model):
    """A bookmark, highlight or note at an exact place in a book's flowing text."""

    BOOKMARK = "bookmark"
    HIGHLIGHT = "highlight"
    NOTE = "note"
    TYPES = [(BOOKMARK, "Bookmark"), (HIGHLIGHT, "Highlight"), (NOTE, "Note")]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="annotations")
    book = models.ForeignKey(Book, on_delete=models.CASCADE, related_name="annotations")
    # Made by the reader's device, so sending the same item twice doesn't make two.
    uid = models.UUIDField()
    type = models.CharField(max_length=10, choices=TYPES)
    start_chapter = models.CharField(max_length=40)
    start_offset = models.PositiveIntegerField()
    end_chapter = models.CharField(max_length=40)
    end_offset = models.PositiveIntegerField()
    color = models.CharField(max_length=20, blank=True)
    note = models.TextField(blank=True)
    # The marked words, so the place can be found again if the book's text is corrected.
    quote = models.TextField(blank=True)
    updated_at = models.DateTimeField()  # when the reader made the change
    deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    synced_at = models.DateTimeField(auto_now=True)  # when the server last saved it

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "uid"], name="unique_annotation_uid")]
        indexes = [models.Index(fields=["user", "synced_at"], name="annotation_user_synced")]
        ordering = ["created_at", "id"]

    def mark_deleted(self, at):
        """Keep only the fact that it was deleted: the reader's words are removed."""
        self.deleted = True
        self.color = self.note = self.quote = ""
        self.updated_at = at

    def __str__(self):
        return f"{self.user} - {self.type} in book {self.book_id}"


class ReadingDay(models.Model):
    """Seconds a reader spent in the reader on one (Tashkent) calendar day."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reading_days")
    date = models.DateField()
    seconds = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "date"], name="unique_reading_day")]
        ordering = ["-date"]

    def __str__(self):
        return f"{self.user} {self.date}: {self.seconds}s"
