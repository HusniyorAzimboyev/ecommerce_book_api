from django_filters import rest_framework as django_filters
from .models import Author, Book


class ProductFilter(django_filters.FilterSet):
    min_price = django_filters.NumberFilter(field_name="price",lookup_expr="gte")
    max_price = django_filters.NumberFilter(field_name="price",lookup_expr="lte")
    # ?author=<id> also finds books where the author is one of several (or the translator).
    author = django_filters.ModelChoiceFilter(field_name="authors", queryset=Author.objects.all(), distinct=True)

    class Meta:
        model = Book
        fields = ['genre', 'language', 'author', 'min_price', 'max_price']
