from unittest import mock

from rest_framework.test import APITestCase

from api.models import Book, Order, OrderItem

from .models import Bill


class NoOnlinePaymentTests(APITestCase):
    """Books aren't sold online: nothing in the API charges a card or marks an order paid."""

    @mock.patch("stripe.Charge.create", return_value={"id": "ch_test"})
    def test_there_is_no_payment_endpoint(self, charge):
        book = Book.objects.create(title="Test book", price=10, stock=5, pages=100)
        order = Order.objects.create(customer="Test", phone_number="+998900000000")
        OrderItem.objects.create(order=order, product=book, title=book.title, quantity=1, unit_price=10)
        res = self.client.post("/api/v1/billing/", {"order_id": order.id, "stripe_token": "tok_test"}, format="json")
        self.assertEqual(res.status_code, 404)
        charge.assert_not_called()
        order.refresh_from_db()
        self.assertFalse(order.is_paid)
        self.assertFalse(Bill.objects.exists())
