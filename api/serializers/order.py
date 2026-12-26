from django.db import transaction
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from api.models import Book, Order, OrderItem
from api.notifications import queue_order_notification
from api.services import unit_price

MAX_LINES = 50


class OrderItemSer(serializers.ModelSerializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Book.objects.all())
    quantity = serializers.IntegerField(min_value=1, max_value=100)
    subtotal = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = ["product", "title", "quantity", "unit_price", "subtotal"]
        read_only_fields = ["title", "unit_price"]

    def get_subtotal(self, obj):
        return float(obj.subtotal)

    def to_representation(self, obj):
        data = super().to_representation(obj)
        data["unit_price"] = float(obj.unit_price)
        return data


class OrderSer(serializers.ModelSerializer):
    """
    One order holds every book from one checkout:
    {"customer": ..., "phone_number": ..., "items": [{"product": 3, "quantity": 2}, ...]}
    The old single-book form {"product": 3, "quantity": 2} is still accepted.
    """
    items = OrderItemSer(many=True)
    total_price = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["id", "customer", "phone_number", "items", "created_at", "status", "is_paid", "total_price"]
        # Customers must not be able to mark their own order as paid/shipped.
        read_only_fields = ["status", "is_paid", "created_at"]

    def get_total_price(self, obj):
        return float(obj.total_price)

    def to_internal_value(self, data):
        if hasattr(data, "get") and "items" not in data and "product" in data:
            data = {**{k: data.get(k) for k in data}, "items": [{"product": data.get("product"), "quantity": data.get("quantity")}]}
        return super().to_internal_value(data)

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError(_("Add at least one book."))
        if len(items) > MAX_LINES:
            raise serializers.ValidationError(_("An order can hold at most %(max)d different books.") % {"max": MAX_LINES})
        merged = {}
        for item in items:  # The same book twice becomes one line.
            book = item["product"]
            merged[book.pk] = {"product": book, "quantity": merged.get(book.pk, {}).get("quantity", 0) + item["quantity"]}
        return list(merged.values())

    def create(self, validated_data):
        lines = validated_data.pop("items")
        # Create the order and reduce stock together, so neither happens without the other.
        with transaction.atomic():
            books = {b.pk: b for b in Book.objects.select_for_update().filter(pk__in=[l["product"].pk for l in lines]).order_by("pk")}
            short = [books[l["product"].pk].title for l in lines if l["quantity"] > books[l["product"].pk].stock]
            if short:
                raise serializers.ValidationError({"items": [_("Not enough copies in stock: %(titles)s") % {"titles": ", ".join(short)}]})
            order = Order.objects.create(**validated_data)
            for line in lines:
                book = books[line["product"].pk]
                OrderItem.objects.create(order=order, product=book, title=book.title,
                                         quantity=line["quantity"], unit_price=unit_price(book))
                book.stock -= line["quantity"]
                book.save(update_fields=["stock"])
            # Tell the shop only once the order and its items are really saved.
            transaction.on_commit(lambda: queue_order_notification(order.pk))
        return order

    def update(self, instance, validated_data):
        validated_data.pop("items", None)  # The books in an order can't be changed afterwards.
        return super().update(instance, validated_data)
