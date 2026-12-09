from rest_framework.serializers import ModelSerializer,SerializerMethodField
from api.models import *
from rest_framework import serializers
from django.utils import timezone
from django.shortcuts import get_object_or_404

class BookSer(serializers.ModelSerializer):
    active_sale = serializers.SerializerMethodField()
    has_pdf = serializers.SerializerMethodField()
    class Meta:
        model = Book
        fields = ['id', 'title', 'author', 'author_name', 'genre', 'genre_name', 'pages', 'description',
                  'price', 'stock', 'active_sale', 'cover', 'pdf', 'has_pdf']
        # The PDF file is only handed out through the login-protected download_pdf action.
        extra_kwargs = {'pdf': {'write_only': True}}

    def get_has_pdf(self, obj):
        return obj.has_readable_pdf

    def to_representation(self, obj):
        data = super().to_representation(obj)
        # author_name/genre_name are often empty; fall back to the related objects.
        if not data.get('author_name') and obj.author_id:
            data['author_name'] = obj.author.name
        if not data.get('genre_name') and obj.genre_id:
            data['genre_name'] = obj.genre.name
        return data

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
        fields = "__all__"


class ReviewSer(ModelSerializer):
    class Meta:
        model = Review
        fields = "__all__"
        read_only_fields = ["user", "date"]

    def validate_rating(self, value):
        if not 1 <= value <= 5:
            raise serializers.ValidationError("Rating must be between 1 and 5.")
        return value

class FlashSaleSer(ModelSerializer):
    class Meta:
        model = Flashsale
        fields = "__all__"


class AuthorSer(ModelSerializer):
    class Meta:
        model = Author
        fields = "__all__"
