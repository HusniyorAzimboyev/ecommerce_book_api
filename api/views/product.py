from rest_framework.pagination import PageNumberPagination
from rest_framework.viewsets import ModelViewSet
from api.models import Book,Flashsale
from api.serializers import BookSer
from rest_framework.permissions import AllowAny, IsAuthenticated
from api.permissions import IsStaffOrReadOnly
from api.throttles import AnonReaderThrottle
from api.ranges import ranged_file_response
from rest_framework import filters
from api.filters import ProductFilter
from api.textnorm import apostrophes_as_letters, normalize
from rest_framework.filters import search_smart_split
from django_filters import rest_framework as django_filters
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone
from django.http import FileResponse
from django.core.exceptions import ObjectDoesNotExist
from django.utils.translation import gettext_lazy as _
class NormalisedSearchFilter(filters.SearchFilter):
    """?search= that ignores apostrophe style, case and script (Latin or Cyrillic).

    The search words are put in the same form as the stored search fields (api.textnorm),
    so "o'tkan", "oʻtkan", "o`tkan" and "Ўткан" all find "Oʻtkan kunlar".
    """

    def get_search_terms(self, request):
        # DRF treats ' as a quote mark when it splits the query, which would mangle "o'tkan"
        # or a lone "'". Turn apostrophes into letters first; normalize() maps them back.
        query = apostrophes_as_letters(request.query_params.get(self.search_param, ""))
        return [t for t in (normalize(term) for term in search_smart_split(query)) if t]


class CustomPagination(PageNumberPagination):
    page_size = 8

class ProductViewSet(ModelViewSet):
    permission_classes = [IsStaffOrReadOnly]

    # Anyone may read a book online; what may be read is decided by the rights gate
    # (_refuse_unless_readable), not by who is asking. Downloading the whole PDF still needs a login.
    OPEN_READING_ACTIONS = ("read", "reader_text")

    def get_permissions(self):
        if self.action in self.OPEN_READING_ACTIONS:
            return [AllowAny()]
        if self.action == "download_pdf":
            return [IsAuthenticated()]
        return super().get_permissions()

    def get_throttles(self):
        # Signed-out visitors are rate limited on the open reading endpoints.
        if self.action in self.OPEN_READING_ACTIONS:
            return [AnonReaderThrottle()]
        return super().get_throttles()

    pagination_class = CustomPagination
    queryset = Book.objects.select_related("genre").prefetch_related("book_authors__author").order_by("-id")

    def get_queryset(self):
        qs = super().get_queryset()
        # Drafts are only visible to staff.
        if not self.request.user.is_staff:
            qs = qs.filter(is_published=True)
        return qs
    serializer_class = BookSer

    filter_backends = (NormalisedSearchFilter,django_filters.DjangoFilterBackend,filters.OrderingFilter)
    # Normalised copies of the title + description and the author names (see api.textnorm).
    search_fields = ["search_text", "authors__search_name"]
    filterset_class = ProductFilter
    ordering_fields = ["price","id","title"]  # e.g. ?ordering=-price

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        serializer = self.get_serializer(instance)
        related_books = (self.get_queryset()
                         .filter(genre=instance.genre).exclude(id=instance.id)[:8])

        related_serializer = BookSer(related_books,many=True,context=self.get_serializer_context())
        return Response({
            'book':serializer.data,
            'related_books':related_serializer.data,
        })
    @action(detail=True,methods=["GET"])
    def average_rating(self,request,pk=None):
        book = self.get_object()
        reviews = book.reviews.all()

        if reviews.count()==0:
            return Response({"message":_("There is no reviews yet(")})

        return Response({"average_rating":sum([review.rating for review in reviews])/reviews.count()})

    @staticmethod
    def _refuse_unless_readable(book):
        """The reading gate. Returns a refusal Response, or None when the book may be read.

        Applies to everyone, staff included: a draft or a book without proven rights is not served,
        and answers 404 like a book that does not exist.
        """
        if book.can_be_read:
            return None
        return Response({"error": _("This book isn't available to read yet.")}, status=404)

    @action(detail=True, methods=["GET"])
    def download_pdf(self, request, pk=None):
        """Download PDF file with X-Frame-Options header"""
        book = self.get_object()
        refusal = self._refuse_unless_readable(book)
        if refusal:
            return refusal

        if not book.pdf:
            return Response({"error": _("PDF file not available")}, status=404)
        
        try:
            response = FileResponse(book.pdf.open('rb'), content_type='application/pdf')
            response['Content-Disposition'] = f'attachment; filename="{book.title}.pdf"'
            response['X-Frame-Options'] = 'SAMEORIGIN'
            return response
        except ObjectDoesNotExist:
            return Response({"error": _("PDF file not found")}, status=404)

    @action(detail=True, methods=["GET"])
    def read(self, request, pk=None):
        """Stream the book's PDF for the in-browser reader (inline, never cached)."""
        book = self.get_object()
        refusal = self._refuse_unless_readable(book)
        if refusal:
            return refusal
        if not book.has_readable_pdf:
            return Response({"error": _("This book can't be read online.")}, status=404)
        try:
            response = ranged_file_response(request, book.pdf, "application/pdf")
        except (FileNotFoundError, ObjectDoesNotExist):
            return Response({"error": _("PDF file not found")}, status=404)
        response["Content-Disposition"] = "inline"
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @action(detail=True, methods=["GET"], url_path="text", url_name="text")
    def reader_text(self, request, pk=None):
        """The book as flowing text (JSON chapters) for the in-browser reader. Open to everyone, through the rights gate."""
        book = self.get_object()
        refusal = self._refuse_unless_readable(book)
        if refusal:
            return refusal
        if not book.has_reader_text:
            return Response({"error": _("This book has no flowing text.")}, status=404)
        try:
            response = FileResponse(book.text.open("rb"), content_type="application/json; charset=utf-8")
        except (FileNotFoundError, ObjectDoesNotExist):
            return Response({"error": _("Text file not found")}, status=404)
        response["Content-Disposition"] = "inline"
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
