from api.services import calculate_total_price
from rest_framework.serializers import ModelSerializer,SerializerMethodField,ValidationError
from api.models import Order,Book
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
class OrderSer(ModelSerializer):
    total_price = SerializerMethodField()
    def get_total_price(self,obj):
        total_price = calculate_total_price(obj)
        return total_price

    class Meta:
        model = Order
        fields = ["id","customer","product","quantity","phone_number","created_at","status","is_paid","total_price"]
        # Customers must not be able to mark their own order as paid/shipped.
        read_only_fields = ["status","is_paid","created_at"]

    def validate_quantity(self,value):
        try:
            product_id = self.initial_data["product"]
            product = Book.objects.get(id=product_id)
            if value>product.stock:
                raise ValidationError("There is not enough items in stock!")
            if value<1:
                raise ValidationError("Quantity must be at least 1!")
            return value
        except ObjectDoesNotExist:
            raise ValidationError("Product doesn't exist!")

    def create(self, validated_data):
        # Create the order and reduce stock together, so neither happens without the other.
        with transaction.atomic():
            product = Book.objects.select_for_update().get(pk=validated_data["product"].pk)
            if validated_data["quantity"] > product.stock:
                raise ValidationError({"quantity": "There is not enough items in stock!"})
            order = Order.objects.create(**validated_data)
            product.stock -= order.quantity
            product.save(update_fields=["stock"])
        return order

