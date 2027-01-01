import re
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from .models import TelegramLogin

User = get_user_model()
SECRET = "test-webhook-secret"


def link_params(body):
    uid, token = re.search(r"uid=([^&\s]+)&token=([^&\s]+)", body).groups()
    return {"uid": uid, "token": token}


class EmailAuthTests(APITestCase):
    def setUp(self):
        cache.clear()

    def register(self, email="reader@example.com", password="Read1ng-is-fun"):
        return self.client.post(reverse("auth-register"), {"email": email, "password": password, "first_name": "Ann"})

    def login(self, email="reader@example.com", password="Read1ng-is-fun"):
        return self.client.post(reverse("auth-login"), {"email": email, "password": password})

    def test_register_verify_login(self):
        res = self.register(email="Reader@Example.com")
        self.assertEqual(res.status_code, 201, res.data)
        user = User.objects.get(email="reader@example.com")
        self.assertFalse(user.email_verified)
        self.assertIsNone(user.phone_number)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("http://localhost:5173/verify-email?uid=", mail.outbox[0].body)

        res = self.login()
        self.assertEqual(res.status_code, 403)
        self.assertEqual(res.data["code"], "email_not_verified")

        params = link_params(mail.outbox[0].body)
        res = self.client.post(reverse("auth-verify-email"), params)
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn("access", res.data)

        # The same link can't sign anyone in again.
        res = self.client.post(reverse("auth-verify-email"), params)
        self.assertEqual(res.status_code, 400)

        res = self.login()
        self.assertEqual(res.status_code, 200)
        self.assertIn("refresh", res.data)

    def test_wrong_password(self):
        User.objects.create_user(email="reader@example.com", password="Read1ng-is-fun", email_verified=True)
        self.assertEqual(self.login(password="nope").status_code, 400)
        self.assertEqual(self.login(email="ghost@example.com").status_code, 400)

    def test_weak_password_rejected(self):
        res = self.register(password="12345678")
        self.assertEqual(res.status_code, 400)
        self.assertIn("password", res.data)
        self.assertFalse(User.objects.exists())

    def test_cannot_register_taken_verified_email(self):
        User.objects.create_user(email="reader@example.com", password="x", email_verified=True)
        res = self.register()
        self.assertEqual(res.status_code, 400)
        self.assertIn("email", res.data)

    def test_unconfirmed_signup_can_start_over(self):
        self.register(password="First-pass-123")
        self.register(password="Second-pass-456")
        self.assertEqual(User.objects.count(), 1)
        self.assertTrue(User.objects.get().check_password("Second-pass-456"))

    def test_new_signup_cancels_the_earlier_link(self):
        self.register(password="First-pass-123")
        first = link_params(mail.outbox[0].body)
        self.register(password="Second-pass-456")
        second = link_params(mail.outbox[1].body)

        res = self.client.post(reverse("auth-verify-email"), first)
        self.assertEqual(res.status_code, 400)
        self.assertNotIn("access", res.data)
        self.assertFalse(User.objects.get().email_verified)

        res = self.client.post(reverse("auth-verify-email"), second)
        self.assertEqual(res.status_code, 200, res.data)

    def test_resent_link_still_confirms(self):
        self.register()
        self.client.post(reverse("auth-resend-verification"), {"email": "reader@example.com"})
        res = self.client.post(reverse("auth-verify-email"), link_params(mail.outbox[1].body))
        self.assertEqual(res.status_code, 200, res.data)

    def test_bad_verification_link(self):
        self.register()
        params = link_params(mail.outbox[0].body)
        res = self.client.post(reverse("auth-verify-email"), {**params, "token": "bad-token"})
        self.assertEqual(res.status_code, 400)
        res = self.client.post(reverse("auth-verify-email"), {**params, "uid": "zzz"})
        self.assertEqual(res.status_code, 400)

    def test_resend_and_reset_do_not_reveal_accounts(self):
        a = self.client.post(reverse("auth-resend-verification"), {"email": "ghost@example.com"})
        b = self.client.post(reverse("auth-password-reset"), {"email": "ghost@example.com"})
        self.assertEqual((a.status_code, b.status_code), (200, 200))
        self.assertEqual(len(mail.outbox), 0)

    def test_password_reset(self):
        user = User.objects.create_user(email="reader@example.com", password="Old-pass-123")
        self.client.post(reverse("auth-password-reset"), {"email": "reader@example.com", "lang": "uz"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("parol", mail.outbox[0].subject)
        params = link_params(mail.outbox[0].body)

        res = self.client.post(reverse("auth-password-reset-confirm"), {**params, "password": "123"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("password", res.data)

        res = self.client.post(reverse("auth-password-reset-confirm"), {**params, "password": "New-pass-456"})
        self.assertEqual(res.status_code, 200, res.data)
        user.refresh_from_db()
        self.assertTrue(user.check_password("New-pass-456"))
        self.assertTrue(user.email_verified)

        # Changing the password used up the link.
        res = self.client.post(reverse("auth-password-reset-confirm"), {**params, "password": "Other-pass-789"})
        self.assertEqual(res.status_code, 400)

    def test_me(self):
        self.assertEqual(self.client.get(reverse("auth-me")).status_code, 401)
        user = User.objects.create_user(email="reader@example.com", password="x", email_verified=True)
        self.client.force_authenticate(user)
        res = self.client.get(reverse("auth-me"))
        self.assertEqual(res.data["email"], "reader@example.com")
        self.assertFalse(res.data["telegram_linked"])
        res = self.client.patch(reverse("auth-me"), {"first_name": "Ann", "email": "evil@example.com"})
        user.refresh_from_db()
        self.assertEqual((user.first_name, user.email), ("Ann", "reader@example.com"))

    def test_russian_email_and_messages(self):
        User.objects.create_user(email="reader@example.com", password="Old-pass-123", first_name="Анна")
        res = self.client.post(reverse("auth-password-reset"), {"email": "reader@example.com", "lang": "ru"})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(mail.outbox[0].subject, "Book Journey: сброс пароля")
        self.assertIn("Здравствуйте, Анна!", mail.outbox[0].body)

        data = {"email": "reader@example.com", "password": "nope"}
        url = reverse("auth-login")
        self.assertEqual(self.client.post(url, data, HTTP_ACCEPT_LANGUAGE="ru").json()["detail"],
                         "Неверный email или пароль.")
        # Only Russian is translated, and it doesn't stick to the next request.
        for lang in ("uz", "en"):
            self.assertEqual(self.client.post(url, data, HTTP_ACCEPT_LANGUAGE=lang).json()["detail"],
                             "Wrong email or password.")

    def test_old_sms_and_djoser_endpoints_are_gone(self):
        for url in ("/api/v1/sms_auth/send_sms/", "/api/v1/auth/users/", "/api/v1/auth/jwt/create/"):
            self.assertEqual(self.client.post(url, {}).status_code, 404, url)


GOOGLE_CLAIMS = {"sub": "g-123", "email": "Reader@Gmail.com", "email_verified": True, "given_name": "Ann"}


@mock.patch("sms_auth.views.verify_id_token", return_value=GOOGLE_CLAIMS)
class GoogleAuthTests(APITestCase):
    def setUp(self):
        cache.clear()

    def google(self):
        return self.client.post(reverse("auth-google"), {"credential": "id-token"})

    def test_creates_account(self, _):
        res = self.google()
        self.assertEqual(res.status_code, 200, res.data)
        user = User.objects.get()
        self.assertEqual((user.email, user.google_sub, user.first_name), ("reader@gmail.com", "g-123", "Ann"))
        self.assertTrue(user.email_verified)
        self.assertFalse(user.has_usable_password())
        self.google()
        self.assertEqual(User.objects.count(), 1)

    def test_links_unverified_signup_and_drops_its_password(self, _):
        squatter = User.objects.create_user(email="reader@gmail.com", password="Attacker-pass-1")
        self.assertEqual(self.google().status_code, 200)
        squatter.refresh_from_db()
        self.assertEqual(squatter.google_sub, "g-123")
        self.assertFalse(squatter.has_usable_password())

    def test_links_verified_account_and_keeps_password(self, _):
        user = User.objects.create_user(email="reader@gmail.com", password="Own-pass-123", email_verified=True)
        self.google()
        user.refresh_from_db()
        self.assertTrue(user.check_password("Own-pass-123"))

    def test_rejected_token(self, verify):
        from .google import GoogleTokenError
        verify.side_effect = GoogleTokenError("bad")
        self.assertEqual(self.google().status_code, 400)
        self.assertFalse(User.objects.exists())


@override_settings(TELEGRAM_BOT_TOKEN="123:abc", TELEGRAM_WEBHOOK_SECRET=SECRET, TELEGRAM_BOT_USERNAME="book_bot")
@mock.patch("sms_auth.telegram.call", return_value={})
class TelegramAuthTests(APITestCase):
    def setUp(self):
        cache.clear()

    def start(self):
        res = self.client.post(reverse("auth-telegram-start"))
        self.assertEqual(res.status_code, 201, res.data)
        return res.data

    def poll(self, token):
        return self.client.post(reverse("auth-telegram-poll"), {"token": token})

    def update(self, payload, secret=SECRET):
        return self.client.post(reverse("auth-telegram-webhook"), payload, format="json",
                                HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=secret)

    def message(self, user_id, **fields):
        return {"message": {"chat": {"id": user_id, "type": "private"}, "from": {"id": user_id, "first_name": "Tg"}, **fields}}

    def sent(self, call):
        return [c.kwargs for c in call.call_args_list if c.args and c.args[0] == "sendMessage"]

    def test_new_user_signs_in_with_contact(self, call):
        data = self.start()
        self.assertEqual(data["url"], f"https://t.me/book_bot?start={data['token']}")
        self.assertEqual(self.poll(data["token"]).data, {"status": "pending"})

        self.update(self.message(555, text=f"/start {data['token']}"))
        self.assertTrue(self.sent(call)[-1]["reply_markup"]["keyboard"][0][0]["request_contact"])

        self.update(self.message(555, contact={"user_id": 555, "phone_number": "998 90 111 22 33", "first_name": "Tg"}))
        user = User.objects.get(telegram_id=555)
        self.assertEqual(user.phone_number, "+998901112233")

        res = self.poll(data["token"])
        self.assertIn("access", res.data)
        self.assertEqual(self.poll(data["token"]).status_code, 410)

    def test_bot_answers_in_russian_to_a_russian_telegram(self, call):
        message = self.message(555, text="/start")
        message["message"]["from"]["language_code"] = "ru"
        self.update(message)
        text = self.sent(call)[-1]["text"]
        self.assertIn("Этот бот помогает войти", text)
        self.assertNotIn("This bot", text)

    def test_bot_includes_every_language_otherwise(self, call):
        self.update(self.message(555, text="/start"))
        text = self.sent(call)[-1]["text"]
        for part in ("This bot signs you in", "Bu bot orqali", "Этот бот помогает войти"):
            self.assertIn(part, text)

    def test_someone_elses_contact_is_refused(self, call):
        data = self.start()
        self.update(self.message(555, text=f"/start {data['token']}"))
        self.update(self.message(555, contact={"user_id": 999, "phone_number": "+998901112233"}))
        self.assertFalse(User.objects.exists())
        self.assertEqual(self.poll(data["token"]).data, {"status": "pending"})

    def test_existing_phone_account_gets_linked(self, call):
        old = User.objects.create_user(phone_number="+998901112233")
        data = self.start()
        self.update(self.message(555, text=f"/start {data['token']}"))
        self.update(self.message(555, contact={"user_id": 555, "phone_number": "+998901112233"}))
        old.refresh_from_db()
        self.assertEqual(old.telegram_id, 555)
        self.assertEqual(User.objects.count(), 1)
        self.assertIn("access", self.poll(data["token"]).data)

    def test_known_user_confirms_with_button(self, call):
        User.objects.create_user(telegram_id=555, phone_number="+998901112233")
        data = self.start()
        self.update(self.message(555, text=f"/start {data['token']}"))
        button = self.sent(call)[-1]["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(self.poll(data["token"]).data, {"status": "pending"})

        self.update({"callback_query": {"id": "q1", "from": {"id": 555}, "data": button["callback_data"],
                                        "message": {"message_id": 7, "chat": {"id": 555}}}})
        self.assertIn("access", self.poll(data["token"]).data)

    def test_button_from_another_account_does_nothing(self, call):
        User.objects.create_user(telegram_id=555, phone_number="+998901112233")
        User.objects.create_user(telegram_id=777, phone_number="+998907770000")
        data = self.start()
        self.update(self.message(555, text=f"/start {data['token']}"))
        login = TelegramLogin.objects.get()
        self.update({"callback_query": {"id": "q1", "from": {"id": 777}, "data": f"login:{login.pk}",
                                        "message": {"message_id": 7, "chat": {"id": 777}}}})
        self.assertEqual(self.poll(data["token"]).data, {"status": "pending"})

    def test_expired_link(self, call):
        data = self.start()
        TelegramLogin.objects.update(created_at=timezone.now() - timedelta(minutes=6))
        self.update(self.message(555, text=f"/start {data['token']}"))
        self.assertIn("expired", self.sent(call)[-1]["text"])
        self.assertEqual(self.poll(data["token"]).status_code, 410)

    def test_webhook_needs_secret(self, call):
        data = self.start()
        res = self.update(self.message(555, text=f"/start {data['token']}"), secret="wrong")
        self.assertEqual(res.status_code, 403)
        self.assertFalse(self.sent(call))

    def test_unknown_token_in_poll(self, call):
        self.assertEqual(self.poll("nope").status_code, 410)

    @override_settings(TELEGRAM_WEBHOOK_SECRET="")
    def test_not_configured(self, call):
        self.assertEqual(self.client.post(reverse("auth-telegram-start")).status_code, 503)
        self.assertEqual(self.client.get(reverse("auth-providers")).data["telegram"], False)
