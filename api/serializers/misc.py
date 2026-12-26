from rest_framework.serializers import ModelSerializer,SerializerMethodField
from api.models import *
from rest_framework import serializers
from django.utils import timezone
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext_lazy as _
from api.i18n import request_language

class PersonSer(ModelSerializer):
    """Short {id, name} form used inside a book."""
    class Meta:
        model = Author
        fields = ["id", "name"]


class BookSer(serializers.ModelSerializer):
    active_sale = serializers.SerializerMethodField()
    has_pdf = serializers.SerializerMethodField()
    has_text = serializers.SerializerMethodField()
    can_read = serializers.SerializerMethodField()
    permission_proven = serializers.SerializerMethodField()
    # Compatibility fields for the current frontend, now derived from the relations.
    author = serializers.SerializerMethodField()
    author_name = serializers.SerializerMethodField()
    genre_name = serializers.SerializerMethodField()
    authors = serializers.SerializerMethodField()
    translators = serializers.SerializerMethodField()
    # Writing: ids in display order (first one is shown first). rights_note and source_url
    # are staff-only and never appear here.
    author_ids = serializers.PrimaryKeyRelatedField(
        queryset=Author.objects.all(), many=True, write_only=True, required=False,
    )

    class Meta:
        model = Book
        fields = ['id', 'title', 'author', 'author_name', 'authors', 'translators', 'author_ids',
                  'genre', 'genre_name', 'language', 'script', 'publisher', 'published_year',
                  'pages', 'description', 'price', 'stock', 'active_sale', 'cover', 'pdf', 'has_pdf', 'has_text',
                  'rights', 'can_read', 'permission_proven']
        # The PDF file is only handed out through the login-protected download_pdf action.
        # `rights` is shown to readers but only changed in the admin; rights_note and source_url stay staff-only.
        extra_kwargs = {'pdf': {'write_only': True}, 'rights': {'read_only': True}}

    def get_has_pdf(self, obj):
        return obj.has_readable_pdf

    def get_has_text(self, obj):
        return obj.has_reader_text

    def get_can_read(self, obj):
        """True when the reading gate is open and a file exists: what the book page uses for \"Read\" vs \"Coming soon\"."""
        return obj.can_read

    def get_permission_proven(self, obj):
        """True when permission or licence is claimed and the proof file is there. The file itself is never exposed."""
        return obj.rights in (Book.Rights.PERMISSION, Book.Rights.LICENSED) and obj.has_rights_proof

    def get_author(self, obj):
        """Id of the first author (what the old single-author field held)."""
        people = obj.people(BookAuthor.Role.AUTHOR)
        return people[0].id if people else None

    def get_author_name(self, obj):
        return obj.author_names

    def get_genre_name(self, obj):
        if not obj.genre_id:
            return ""
        return obj.genre.localized_name(request_language(self.context.get("request")))

    def get_authors(self, obj):
        return PersonSer(obj.people(BookAuthor.Role.AUTHOR), many=True).data

    def get_translators(self, obj):
        return PersonSer(obj.people(BookAuthor.Role.TRANSLATOR), many=True).data

    def _set_authors(self, book, author_ids):
        """Replace the book's *authors* (translators are kept) and keep the given order."""
        book.book_authors.filter(role=BookAuthor.Role.AUTHOR).delete()
        seen = set()
        for position, author in enumerate(author_ids):
            if author.id in seen:
                continue
            seen.add(author.id)
            BookAuthor.objects.create(book=book, author=author, role=BookAuthor.Role.AUTHOR, position=position)

    def validate(self, attrs):
        # Publishing, rights and proof are set in the admin only. A published book that fails the
        # rule cannot be saved at all, so say why with a 400 instead of failing inside save().
        book = self.instance
        if book and book.is_published and (problem := book.publishing_problem()):
            raise serializers.ValidationError({"is_published": problem})
        return attrs

    def create(self, validated_data):
        author_ids = validated_data.pop("author_ids", [])
        book = super().create(validated_data)
        self._set_authors(book, author_ids)
        return book

    def update(self, instance, validated_data):
        author_ids = validated_data.pop("author_ids", None)
        book = super().update(instance, validated_data)
        if author_ids is not None:
            self._set_authors(book, author_ids)
        return book

    def get_active_sale(self, obj):
        now = timezone.now()
        flash_sale = Flashsale.objects.filter(book=obj, start_time__lte=now, end_time__gte=now).first()
        return {
            "discount_perc": flash_sale.discount_perc,
            "start_time": flash_sale.start_time,
            "end_time": flash_sale.end_time
        } if flash_sale else None





class GenreSer(ModelSerializer):
    class Meta:
        model = Genre
        fields = ["id", "name", "name_uz", "name_ru", "name_en", "slug"]
        extra_kwargs = {"slug": {"required": False}}

    def to_representation(self, obj):
        data = super().to_representation(obj)
        # `name` follows ?lang= / Accept-Language and defaults to English.
        data["name"] = obj.localized_name(request_language(self.context.get("request")))
        return data


class ReviewSer(ModelSerializer):
    class Meta:
        model = Review
        fields = "__all__"
        read_only_fields = ["user", "date"]

    def validate_rating(self, value):
        if not 1 <= value <= 5:
            raise serializers.ValidationError(_("Rating must be between 1 and 5."))
        return value

class FlashSaleSer(ModelSerializer):
    class Meta:
        model = Flashsale
        fields = "__all__"


class AuthorSer(ModelSerializer):
    class Meta:
        model = Author
        fields = ["id", "name", "slug", "birth_year", "death_year", "bio", "photo"]
        extra_kwargs = {"slug": {"required": False}}
