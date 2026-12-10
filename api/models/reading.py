from django.conf import settings
from django.db import models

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

    def __str__(self):
        return f"{self.user} - {self.book.title} ({self.shelf})"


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
