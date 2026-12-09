from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import Book, Flashsale, Order
from api.notifications import order_message

User = get_user_model()


@patch("api.notifications.send_order_message.apply_async")
class MultiBookOrderTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(phone_number="+998900000020", email="buyer@example.com")
        self.a = Book.objects.create(title="Alpha <Guide>", price=40, pages=10, stock=5, description="d")
        self.b = Book.objects.create(title="Beta", price=45, pages=10, stock=1, description="d")
        self.client.force_authenticate(self.user)

    def order(self, items, **extra):
        body = {"customer": "Husniyor", "phone_number": "+998903198457", "items": items, **extra}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("order-list"), body, format="json")

    def test_one_checkout_is_one_order_and_one_message(self, send):
        res = self.order([{"product": self.a.id, "quantity": 2}, {"product": self.b.id, "quantity": 1}])
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual([i["title"] for i in res.data["items"]], ["Alpha <Guide>", "Beta"])
        self.assertEqual(res.data["total_price"], 125.0)
        self.a.refresh_from_db(); self.b.refresh_from_db()
        self.assertEqual((self.a.stock, self.b.stock), (3, 0))
        send.assert_called_once_with(args=[res.data["id"]], retry=False)

    def test_same_book_twice_is_merged(self, send):
        res = self.order([{"product": self.a.id, "quantity": 1}, {"product": self.a.id, "quantity": 2}])
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual([(i["product"], i["quantity"]) for i in res.data["items"]], [(self.a.id, 3)])

    def test_not_enough_stock_saves_nothing(self, send):
        res = self.order([{"product": self.a.id, "quantity": 2}, {"product": self.b.id, "quantity": 2}])
        self.assertEqual(res.status_code, 400)
        self.assertIn("Beta", str(res.data))
        self.assertFalse(Order.objects.exists())
        self.a.refresh_from_db()
        self.assertEqual(self.a.stock, 5)
        send.assert_not_called()

    def test_empty_and_bad_items(self, send):
        self.assertEqual(self.order([]).status_code, 400)
        self.assertEqual(self.order([{"product": self.a.id, "quantity": 0}]).status_code, 400)
        self.assertEqual(self.order([{"product": 9999, "quantity": 1}]).status_code, 400)

    def test_old_single_book_form_still_works(self, send):
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(reverse("order-list"), {
                "customer": "Old tab", "phone_number": "+998903198457", "product": self.a.id, "quantity": 1,
            }, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(len(res.data["items"]), 1)

    def test_sale_price_is_kept_on_the_item(self, send):
        now = timezone.now()
        Flashsale.objects.create(book=self.a, discount_perc=25, start_time=now - timedelta(hours=1), end_time=now + timedelta(hours=1))
        res = self.order([{"product": self.a.id, "quantity": 1}])
        self.assertEqual(res.data["items"][0]["unit_price"], 30.0)
        # A later price change doesn't rewrite the order.
        Book.objects.filter(pk=self.a.pk).update(price=100)
        res = self.client.get(reverse("order-detail", args=[res.data["id"]]))
        self.assertEqual(res.data["total_price"], 30.0)

    def test_message_lists_every_book(self, send):
        res = self.order([{"product": self.a.id, "quantity": 2}, {"product": self.b.id, "quantity": 1}])
        text = order_message(Order.objects.get(pk=res.data["id"]))
        self.assertIn(f"<b>New order #{res.data['id']}</b>", text)
        self.assertIn("1. <b>Alpha &lt;Guide&gt;</b>", text)  # HTML in titles is escaped
        self.assertIn("2 × $40.00 = $80.00", text)
        self.assertIn("<b>Total: $125.00</b>  (3 books)", text)
        self.assertIn("buyer@example.com", text)
        self.assertIn(f"#order{res.data['id']}", text)
