"""Verification and password-reset emails. Links point at the storefront, which calls the API."""
import logging
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

log = logging.getLogger(__name__)


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    """Valid until the address is verified or changed, or the password is (a newer sign-up sets one)."""

    key_salt = "sms_auth.EmailVerificationTokenGenerator"

    def _make_hash_value(self, user, timestamp):
        # user.password is the salted hash: it changes every time a password is set.
        return f"{user.pk}{user.password}{user.email}{user.email_verified}{timestamp}"


verification_token = EmailVerificationTokenGenerator()
reset_token = default_token_generator

TEXT = {
    "en": {
        "verify_subject": "Confirm your Book Journey email",
        "verify_body": "Hi{name},\n\nConfirm your email to finish creating your Book Journey account:\n{link}\n\n"
                       "If you didn't sign up, ignore this email.",
        "reset_subject": "Reset your Book Journey password",
        "reset_body": "Hi{name},\n\nSomeone asked to reset the password for this email. To choose a new one, open:\n{link}\n\n"
                      "The link works for {days} days. If it wasn't you, ignore this email; your password stays the same.",
    },
    "uz": {
        "verify_subject": "Book Journey: emailingizni tasdiqlang",
        "verify_body": "Salom{name},\n\nBook Journey hisobingizni yaratishni yakunlash uchun emailingizni tasdiqlang:\n{link}\n\n"
                       "Agar siz ro'yxatdan o'tmagan bo'lsangiz, bu xatni e'tiborsiz qoldiring.",
        "reset_subject": "Book Journey: parolni tiklash",
        "reset_body": "Salom{name},\n\nUshbu email uchun parolni tiklash so'raldi. Yangi parol o'rnatish uchun oching:\n{link}\n\n"
                      "Havola {days} kun amal qiladi. Agar bu siz bo'lmasangiz, xatni e'tiborsiz qoldiring.",
    },
    "ru": {
        "verify_subject": "Book Journey: подтвердите email",
        "verify_body": "Здравствуйте{name}!\n\nПодтвердите email, чтобы завершить создание аккаунта Book Journey:\n{link}\n\n"
                       "Если вы не регистрировались, просто проигнорируйте это письмо.",
        "reset_subject": "Book Journey: сброс пароля",
        "reset_body": "Здравствуйте{name}!\n\nДля этого email запросили сброс пароля. Чтобы задать новый, откройте ссылку:\n{link}\n\n"
                      "Срок действия ссылки: {days} дн. Если это были не вы, проигнорируйте письмо — пароль останется прежним.",
    },
}


def _link(path, user, token):
    query = urlencode({"uid": urlsafe_base64_encode(force_bytes(user.pk)), "token": token})
    return f"{settings.FRONTEND_URL.rstrip('/')}{path}?{query}"


def _send(user, lang, kind, link):
    text = TEXT.get(lang, TEXT["en"])
    # Russian puts a comma between the greeting and the name.
    comma = "," if lang == "ru" else ""
    name = f"{comma} {user.first_name}" if user.first_name else ""
    days = max(1, settings.PASSWORD_RESET_TIMEOUT // 86400)
    try:
        send_mail(
            text[f"{kind}_subject"],
            text[f"{kind}_body"].format(name=name, link=link, days=days),
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
        )
        return True
    except Exception:  # SMTP down or misconfigured: report it, don't crash the request.
        log.exception("Could not send %s email to user %s", kind, user.pk)
        return False


def send_verification(user, lang="en"):
    return _send(user, lang, "verify", _link("/verify-email", user, verification_token.make_token(user)))


def send_password_reset(user, lang="en"):
    return _send(user, lang, "reset", _link("/reset-password", user, reset_token.make_token(user)))
