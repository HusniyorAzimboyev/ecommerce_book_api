import base64

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APITestCase

User = get_user_model()


class AuthMethodTests(APITestCase):
    """The API is signed in to with a Bearer token only."""

    def test_username_and_password_header_does_not_sign_in(self):
        User.objects.create_user(phone_number="+998900000001", password="Test-only-pass-1")
        header = base64.b64encode(b"+998900000001:Test-only-pass-1").decode()
        res = self.client.get(reverse("auth-me"), HTTP_AUTHORIZATION=f"Basic {header}")
        self.assertEqual(res.status_code, 401)
        self.assertTrue(res["WWW-Authenticate"].startswith("Bearer"))

    def test_api_docs_offer_only_the_token(self):
        res = self.client.get("/swagger.json")
        self.assertEqual(list(res.json()["securityDefinitions"]), ["Bearer"])
