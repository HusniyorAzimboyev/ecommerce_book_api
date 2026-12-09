from decimal import Decimal

from django.conf import settings
from django.db import models
from .objects import Book
from django.core.validators import RegexValidator

phone_regex = RegexValidator(
    regex=r'^\+998\d{9}$',
    message="Please enter Uzbek number in format +998XXXXXXXXX"
)

class Order(models.Model):
    PENDING = "Pending"
    PROCESSING = "Processing"
    SHIPPED = "Shipping"
    DELIVERED = "Delivered"
    CANCELED = "Canceled"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                             null=True, blank=True, related_name="orders")
    customer = models.CharField(max_length=100)
    phone_number = models.CharField(max_length=20,validators=[phone_regex])
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20,
                              default=PENDING,
                              choices=(
                                  (PENDING,"Pending"),
                                  (PROCESSING,"Processing"),
                                  (SHIPPED,"Shipping"),
                                  (DELIVERED,"Delivered"),
                                  (CANCELED,"Canceled")
                              ))
    is_paid = models.BooleanField(default=False,blank=True,null=True)


    def set_status(self,new_status):
        allowed = {
            self.PENDING: [self.PROCESSING, self.CANCELED],
            self.PROCESSING: [self.SHIPPED, self.CANCELED],
            self.SHIPPED: [self.DELIVERED, self.CANCELED]
        }
        if new_status in self.status and self.status in allowed.get(self.status):
            self.status = new_status
            self.save()

        return "Invalid status"
    @property
    def total_price(self):
        return sum((item.subtotal for item in self.items.all()), Decimal("0"))

    def __str__(self):
        return f"Order #{self.pk} from {self.customer}"


class OrderItem(models.Model):
    """One book in an order. Title and price are copied, so the order stays right if the book changes."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Book, on_delete=models.SET_NULL, null=True, blank=True, related_name="order_items")
    title = models.CharField(max_length=255)
    quantity = models.PositiveSmallIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Price per copy, after any sale")

    class Meta:
        ordering = ["id"]

    @property
    def subtotal(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f"{self.title} x{self.quantity}"