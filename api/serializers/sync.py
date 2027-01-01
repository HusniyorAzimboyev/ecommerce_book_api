"""Request and response shapes of POST /api/v1/reading/sync/ (see api.reading_sync)."""
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from api.models import Annotation, LibraryEntry
from api.serializers.reading import (MAX_NOTE, MAX_NUMBER, MAX_QUOTE, LibraryEntrySer, PlaceSer,
                                     PositionSer, clean_bookmarks)

MAX_LIBRARY_CHANGES = 200
MAX_ANNOTATION_CHANGES = 500
MAX_ID = 2 ** 63 - 1


class SyncRequestSer(serializers.Serializer):
    """Only the envelope: each change is checked on its own, so one bad item doesn't block the rest."""

    since = serializers.DateTimeField(required=False, allow_null=True, default=None)
    library = serializers.ListField(child=serializers.DictField(), required=False, default=list,
                                    max_length=MAX_LIBRARY_CHANGES)
    annotations = serializers.ListField(child=serializers.DictField(), required=False, default=list,
                                        max_length=MAX_ANNOTATION_CHANGES)


class LibraryChangeSer(serializers.Serializer):
    book = serializers.IntegerField(min_value=1, max_value=MAX_ID)
    deleted = serializers.BooleanField(required=False, default=False)
    shelf = serializers.ChoiceField(choices=LibraryEntry.SHELVES, required=False)
    shelf_updated_at = serializers.DateTimeField(required=False)
    page = serializers.IntegerField(min_value=1, max_value=MAX_NUMBER, required=False)
    total_pages = serializers.IntegerField(min_value=0, max_value=MAX_NUMBER, required=False)
    position = PositionSer(required=False, allow_null=True)
    position_updated_at = serializers.DateTimeField(required=False)
    # Old page-number bookmarks (a guest's, at first sign-in). Only ever added.
    bookmarks = serializers.JSONField(required=False)

    def validate_bookmarks(self, value):
        return clean_bookmarks(value)

    def validate(self, data):
        missing = {}
        required = [_("This field is required.")]
        if (data["deleted"] or "shelf" in data) and "shelf_updated_at" not in data:
            missing["shelf_updated_at"] = required
        if ("page" in data or "position" in data) and "position_updated_at" not in data:
            missing["position_updated_at"] = required
        if missing:
            raise serializers.ValidationError(missing)
        return data


class AnnotationChangeSer(serializers.Serializer):
    id = serializers.UUIDField()
    updated_at = serializers.DateTimeField()
    deleted = serializers.BooleanField(required=False, default=False)
    book = serializers.IntegerField(min_value=1, max_value=MAX_ID, required=False)
    type = serializers.ChoiceField(choices=Annotation.TYPES, required=False)
    start = PlaceSer(required=False)
    end = PlaceSer(required=False, allow_null=True)
    color = serializers.RegexField(r"^[A-Za-z0-9#_-]*$", max_length=20, required=False, allow_blank=True,
                                   default="")
    note = serializers.CharField(max_length=MAX_NOTE, required=False, allow_blank=True, default="",
                                 trim_whitespace=False)
    quote = serializers.CharField(required=False, allow_blank=True, default="", trim_whitespace=False)

    def validate_quote(self, value):
        return value[:MAX_QUOTE]  # only a hint for finding the place again, so never a reason to refuse

    def validate(self, data):
        if data["deleted"]:
            return data
        missing = {name: [_("This field is required.")] for name in ("book", "type", "start") if name not in data}
        if missing:
            raise serializers.ValidationError(missing)
        start = data["start"]
        if data["type"] == Annotation.BOOKMARK or not data.get("end"):
            data["end"] = start
        end = data["end"]
        if end["chapter"] == start["chapter"] and end["offset"] < start["offset"]:
            raise serializers.ValidationError({"end": [_("The end must not come before the start.")]})
        return data


class SyncLibraryEntrySer(LibraryEntrySer):
    deleted = serializers.SerializerMethodField()
    shelf_updated_at = serializers.DateTimeField(source="shelf_time", read_only=True)
    position_updated_at = serializers.DateTimeField(source="position_time", read_only=True)

    class Meta(LibraryEntrySer.Meta):
        fields = LibraryEntrySer.Meta.fields + ["deleted", "shelf_updated_at", "position_updated_at"]

    def get_deleted(self, obj):
        return obj.deleted_at is not None


class AnnotationSer(serializers.ModelSerializer):
    id = serializers.UUIDField(source="uid")
    book = serializers.IntegerField(source="book_id")
    start = serializers.SerializerMethodField()
    end = serializers.SerializerMethodField()

    class Meta:
        model = Annotation
        fields = ["id", "book", "type", "start", "end", "color", "note", "quote", "updated_at", "deleted"]

    def get_start(self, obj):
        return {"chapter": obj.start_chapter, "offset": obj.start_offset}

    def get_end(self, obj):
        return {"chapter": obj.end_chapter, "offset": obj.end_offset}
