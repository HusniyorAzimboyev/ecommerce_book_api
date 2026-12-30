import math

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from api.models import Annotation, Book, LibraryEntry

MAX_BOOKMARKS = 200
MAX_NUMBER = 100_000_000  # offsets and page numbers; keeps them inside the database's integers
MAX_NOTE = 5000
MAX_QUOTE = 1000


class PlaceSer(serializers.Serializer):
    """A place in the flowing text: a chapter id and the characters into that chapter's text."""

    chapter = serializers.CharField(max_length=40)
    offset = serializers.IntegerField(min_value=0, max_value=MAX_NUMBER)


class PositionSer(PlaceSer):
    """Where the reader is, with the share of the whole book (0-100) as a fallback."""

    percent = serializers.FloatField()

    def validate_percent(self, value):
        # also turns away "nan", which passes ordinary minimum and maximum checks
        if not (math.isfinite(value) and 0 <= value <= 100):
            raise serializers.ValidationError(_("Percent must be a number from 0 to 100."))
        return value


def clean_bookmarks(value):
    if not isinstance(value, list) or not all(isinstance(p, int) and 1 <= p <= MAX_NUMBER for p in value):
        raise serializers.ValidationError(_("Bookmarks must be a list of page numbers."))
    pages = sorted(set(value))
    if len(pages) > MAX_BOOKMARKS:
        raise serializers.ValidationError(_("At most %(max)d bookmarks.") % {"max": MAX_BOOKMARKS})
    return pages


class LibraryBookSer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()
    has_pdf = serializers.BooleanField(source="has_readable_pdf", read_only=True)

    class Meta:
        model = Book
        fields = ["id", "title", "author_name", "cover", "pages", "has_pdf"]

    def get_author_name(self, obj):
        return obj.author_names


class LibraryEntrySer(serializers.ModelSerializer):
    book = LibraryBookSer(read_only=True)
    progress = serializers.FloatField(read_only=True)
    position = serializers.JSONField(read_only=True)

    class Meta:
        model = LibraryEntry
        fields = ["book", "shelf", "page", "total_pages", "bookmarks", "progress", "position",
                  "added_at", "last_read_at", "finished_at"]
        read_only_fields = ["added_at", "last_read_at", "finished_at"]

    def validate_page(self, value):
        return max(1, value)

    def validate_bookmarks(self, value):
        return clean_bookmarks(value)


class ReadingPingSer(serializers.Serializer):
    # Only books that may be read; pinging a draft or a book without proven rights is refused.
    book = serializers.PrimaryKeyRelatedField(queryset=Book.objects.filter(is_published=True))
    page = serializers.IntegerField(min_value=1)
    total_pages = serializers.IntegerField(min_value=0, required=False, default=0)
    # Seconds read since the last ping; the client pings at least once a minute.
    seconds = serializers.IntegerField(min_value=0, required=False, default=0)
    position = PositionSer(required=False, allow_null=True)

    def validate_book(self, book):
        if not book.can_be_read:
            message = self.fields["book"].error_messages["does_not_exist"]
            raise serializers.ValidationError(message.format(pk_value=book.pk))
        return book
