from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from api.models import Author, Book, BookAuthor, Genre, Order, OrderItem, Review
from api.tests.helpers import PUBLISHED

User = get_user_model()


class PermissionTests(APITestCase):
    def setUp(self):
        # Order creation queues a Telegram notification via Celery/Redis; stub it out.
        patcher = patch("api.notifications.send_order_message.apply_async")
        patcher.start()
        self.addCleanup(patcher.stop)

        self.staff = User.objects.create_user(phone_number="+998900000001", password="x", is_staff=True)
        self.alice = User.objects.create_user(phone_number="+998900000002", password="x")
        self.bob = User.objects.create_user(phone_number="+998900000003", password="x")
        self.genre = Genre.objects.create(name="novel")
        self.author = Author.objects.create(name="A")
        self.book = Book.objects.create(title="B", genre=self.genre,
                                        price=10, pages=100, stock=10, description="d", **PUBLISHED)
        BookAuthor.objects.create(book=self.book, author=self.author)

    # --- public catalog ---
    def test_anonymous_can_browse_catalog(self):
        for url in (reverse("book-list"), reverse("book-detail", args=[self.book.id]),
                    reverse("genre-list"), reverse("author-list"), reverse("review-list"),
                    reverse("flashsale-list"), reverse("book-average-rating", args=[self.book.id])):
            self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK, url)

    def test_anonymous_cannot_write_catalog(self):
        self.assertEqual(self.client.post(reverse("genre-list"), {"name": "x"}).status_code,
                         status.HTTP_401_UNAUTHORIZED)

    def test_regular_user_cannot_write_catalog(self):
        self.client.force_authenticate(self.alice)
        self.assertEqual(self.client.post(reverse("genre-list"), {"name": "x"}).status_code,
                         status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.delete(reverse("book-detail", args=[self.book.id])).status_code,
                         status.HTTP_403_FORBIDDEN)

    def test_staff_can_write_catalog(self):
        self.client.force_authenticate(self.staff)
        self.assertEqual(self.client.post(reverse("genre-list"), {"name": "x"}).status_code,
                         status.HTTP_201_CREATED)

    def test_pdf_download_requires_login(self):
        url = reverse("book-download-pdf", args=[self.book.id])
        self.assertEqual(self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_replenish_stock_is_admin_only(self):
        url = reverse("replanish_stock", args=[self.book.id, 5])
        self.assertIn(self.client.post(url).status_code,
                      (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))
        self.client.force_authenticate(self.alice)
        self.assertEqual(self.client.post(url).status_code, status.HTTP_403_FORBIDDEN)

    # --- orders ---
    def _order(self, user):
        order = Order.objects.create(user=user, customer="c", phone_number="+998901112233")
        OrderItem.objects.create(order=order, product=self.book, title=self.book.title, quantity=1, unit_price=10)
        return order

    def test_users_see_only_their_orders(self):
        mine, _theirs = self._order(self.alice), self._order(self.bob)
        self.client.force_authenticate(self.alice)
        data = self.client.get(reverse("order-list")).data
        ids = [o["id"] for o in (data["results"] if isinstance(data, dict) else data)]
        self.assertEqual(ids, [mine.id])
        self.assertEqual(self.client.get(reverse("order-detail", args=[_theirs.id])).status_code,
                         status.HTTP_404_NOT_FOUND)

    def test_create_order_sets_user_and_ignores_paid_flag(self):
        self.client.force_authenticate(self.alice)
        resp = self.client.post(reverse("order-list"), {
            "customer": "Alice", "product": self.book.id, "quantity": 2,
            "phone_number": "+998901112233", "is_paid": True, "status": "Delivered",
        }, format="json")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        order = Order.objects.get(id=resp.data["id"])
        self.assertEqual(order.user, self.alice)
        self.assertFalse(order.is_paid)
        self.assertEqual(order.status, Order.PENDING)

    def test_order_survives_broken_broker(self):
        """If Redis is down the order still succeeds and stock is reduced."""
        from api.notifications import send_order_message
        send_order_message.apply_async.side_effect = ConnectionError("redis down")
        self.client.force_authenticate(self.alice)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(reverse("order-list"), {
                "customer": "Alice", "product": self.book.id, "quantity": 3, "phone_number": "+998901112233",
            }, format="json")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 7)

    def test_customer_cannot_edit_order(self):
        order = self._order(self.alice)
        self.client.force_authenticate(self.alice)
        resp = self.client.patch(reverse("order-detail", args=[order.id]), {"is_paid": True}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    # --- book serializer ---
    def test_book_output_fills_names_and_hides_pdf_url(self):
        data = self.client.get(reverse("book-detail", args=[self.book.id])).data["book"]
        self.assertEqual(data["author_name"], "A")
        self.assertEqual(data["genre_name"], "novel")
        self.assertEqual(data["genre"], self.genre.id)
        self.assertNotIn("pdf", data)
        self.assertFalse(data["has_pdf"])

    def test_book_ordering(self):
        Book.objects.create(title="Cheap", price=1, pages=1, stock=1, description="d", **PUBLISHED)
        data = self.client.get(reverse("book-list") + "?ordering=price").data
        self.assertEqual(data["results"][0]["title"], "Cheap")

    # --- auth ---
    def test_jwt_refresh(self):
        from rest_framework_simplejwt.tokens import RefreshToken
        refresh = RefreshToken.for_user(self.alice)
        resp = self.client.post(reverse("jwt-refresh"), {"refresh": str(refresh)}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", resp.data)

    # --- reviews ---
    def test_review_owner_rules(self):
        self.client.force_authenticate(self.alice)
        resp = self.client.post(reverse("review-list"), {"book": self.book.id, "rating": 5, "message": "ok"})
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED, resp.data)
        review = Review.objects.get(id=resp.data["id"])
        self.assertEqual(review.user, self.alice)

        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.delete(reverse("review-detail", args=[review.id])).status_code,
                         status.HTTP_403_FORBIDDEN)

    def test_review_filter_by_book(self):
        Review.objects.create(user=self.alice, book=self.book, rating=4)
        other = Book.objects.create(title="C", price=1, pages=1, stock=1, description="d", **PUBLISHED)
        Review.objects.create(user=self.alice, book=other, rating=3)
        resp = self.client.get(reverse("review-list") + f"?book={self.book.id}")
        self.assertEqual(len(resp.data), 1)
