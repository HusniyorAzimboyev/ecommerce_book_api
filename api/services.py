from api.models import Book
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from django.utils import timezone
from api.models import Flashsale
from django.core.exceptions import ObjectDoesNotExist

@api_view(http_method_names=["post"])
@permission_classes([IsAdminUser])
def replanish_stock(request,book_id,amount):
    try:
        book = Book.objects.get(pk=book_id)
        book.increase_stock(amount)
        book.save()
        return Response({"succes":f"Now stock increased to {book.stock}"})
    except:
        return Response({"error":"Something went wrong :/"},status=400)

def get_active_sale(product_id):
    try:
        sale = Flashsale.objects.get(book__id=product_id) #instance needed
        if not sale:
            return False
        return sale if sale.start_time <= timezone.now() <=sale.end_time else False
    except ObjectDoesNotExist:
        return False
def unit_price(book):
    """What one copy costs right now: the list price minus any running flash sale."""
    from decimal import ROUND_HALF_UP, Decimal

    now = timezone.now()
    sale = Flashsale.objects.filter(book=book, start_time__lte=now, end_time__gte=now).order_by("-discount_perc").first()
    price = Decimal(book.price)
    if sale:
        price = price * (100 - sale.discount_perc) / 100
    return price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
