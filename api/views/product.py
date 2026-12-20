from rest_framework.pagination import PageNumberPagination
from rest_framework.viewsets import ModelViewSet
from api.models import Book,Flashsale
from api.serializers import BookSer
from rest_framework.permissions import IsAuthenticated
from api.permissions import IsStaffOrReadOnly
from api.ranges import ranged_file_response
from rest_framework import filters
from api.filters import ProductFilter
from django_filters import rest_framework as django_filters
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone
from django.http import FileResponse
from django.core.exceptions import ObjectDoesNotExist
class CustomPagination(PageNumberPagination):
    page_size = 8

class ProductViewSet(ModelViewSet):
    permission_classes = [IsStaffOrReadOnly]

    def get_permissions(self):
        # Browsing the catalog is public; reading or downloading the PDF needs a login.
        if self.action in ("download_pdf", "read", "reader_text"):
            return [IsAuthenticated()]
        return super().get_permissions()

    pagination_class = CustomPagination
    queryset = Book.objects.select_related("genre").prefetch_related("book_authors__author").order_by("-id")

    def get_queryset(self):
        qs = super().get_queryset()
        # Drafts are only visible to staff.
        if not self.request.user.is_staff:
            qs = qs.filter(is_published=True)
        return qs
    serializer_class = BookSer

    filter_backends = (filters.SearchFilter,django_filters.DjangoFilterBackend,filters.OrderingFilter)
    search_fields = ["title","description","authors__name"]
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
            return Response({"message":"There is no reviews yet("})

        return Response({"average_rating":sum([review.rating for review in reviews])/reviews.count()})

    @staticmethod
    def _refuse_unless_readable(book):
        """The reading gate. Returns a refusal Response, or None when the book may be read.

        Applies to everyone, staff included: a draft or a book of unknown rights is not served.
        """
        if book.can_be_read:
            return None
        return Response({"error": "This book isn't available to read yet."}, status=403)

    @action(detail=True, methods=["GET"])
    def download_pdf(self, request, pk=None):
        """Download PDF file with X-Frame-Options header"""
        book = self.get_object()
        refusal = self._refuse_unless_readable(book)
        if refusal:
            return refusal

        if not book.pdf:
            return Response({"error": "PDF file not available"}, status=404)
        
        try:
            response = FileResponse(book.pdf.open('rb'), content_type='application/pdf')
            response['Content-Disposition'] = f'attachment; filename="{book.title}.pdf"'
            response['X-Frame-Options'] = 'SAMEORIGIN'
            return response
        except ObjectDoesNotExist:
            return Response({"error": "PDF file not found"}, status=404)

    @action(detail=True, methods=["GET"])
    def read(self, request, pk=None):
        """Stream the book's PDF for the in-browser reader (inline, never cached)."""
        book = self.get_object()
        refusal = self._refuse_unless_readable(book)
        if refusal:
            return refusal
        if not book.has_readable_pdf:
            return Response({"error": "This book can't be read online."}, status=404)
        try:
            response = ranged_file_response(request, book.pdf, "application/pdf")
        except (FileNotFoundError, ObjectDoesNotExist):
            return Response({"error": "PDF file not found"}, status=404)
        response["Content-Disposition"] = "inline"
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response

    @action(detail=True, methods=["GET"], url_path="text", url_name="text")
    def reader_text(self, request, pk=None):
        """The book as flowing text (JSON chapters) for the in-browser reader. Needs a login."""
        book = self.get_object()
        refusal = self._refuse_unless_readable(book)
        if refusal:
            return refusal
        if not book.has_reader_text:
            return Response({"error": "This book has no flowing text."}, status=404)
        try:
            response = FileResponse(book.text.open("rb"), content_type="application/json; charset=utf-8")
        except (FileNotFoundError, ObjectDoesNotExist):
            return Response({"error": "Text file not found"}, status=404)
        response["Content-Disposition"] = "inline"
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
