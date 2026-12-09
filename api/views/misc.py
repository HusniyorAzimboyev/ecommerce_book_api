from api.models import Review,Genre,Author,Flashsale,Order
from rest_framework import viewsets
from api.permissions import IsStaffOrReadOnly,IsOwnerOrReadOnly
from api.serializers import *
from rest_framework.permissions import IsAuthenticated, IsAdminUser


class OrderViewSet(viewsets.ModelViewSet):
    """
    Customers can create orders and see only their own.
    Only staff can see every order and update/delete orders.
    """
    serializer_class = OrderSer

    def get_permissions(self):
        if self.action in ("update", "partial_update", "destroy"):
            return [IsAdminUser()]
        return [IsAuthenticated()]

    def get_queryset(self):
        qs = Order.objects.prefetch_related("items").order_by("-created_at")
        if self.request.user.is_staff:
            return qs
        return qs.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class ReviewViewSet(viewsets.ModelViewSet):
    """Anyone can read reviews (filter with ?book=<id>); logged-in users write their own."""
    permission_classes = [IsOwnerOrReadOnly]
    serializer_class = ReviewSer

    def get_queryset(self):
        qs = Review.objects.all().order_by("-date")
        book = self.request.query_params.get("book")
        if book:
            qs = qs.filter(book_id=book)
        return qs

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class GenreViewSet(viewsets.ModelViewSet):
    permission_classes = [IsStaffOrReadOnly]
    queryset = Genre.objects.all()
    serializer_class = GenreSer

class AuthorViewSet(viewsets.ModelViewSet):
    permission_classes = [IsStaffOrReadOnly]
    queryset = Author.objects.all()
    serializer_class = AuthorSer

class FlashSaleViewSet(viewsets.ModelViewSet):
    permission_classes = [IsStaffOrReadOnly]
    queryset = Flashsale.objects.all()
    serializer_class = FlashSaleSer
