import secrets
from datetime import timedelta

from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin, BaseUserManager
from django.db import models
from django.utils import timezone


class CustomUserManager(BaseUserManager):
    """
    Users sign in with email + password, Google or Telegram, so any one of
    email, phone number or Telegram id is enough to create an account.
    Superusers still need a phone number: it is the admin login field.
    """

    def create_user(self, phone_number=None, password=None, **extra_fields):
        email = extra_fields.get("email")
        if email:
            extra_fields["email"] = self.normalize_email(email).lower()
        if not (phone_number or extra_fields.get("email") or extra_fields.get("telegram_id")):
            raise ValueError("A user needs an email, a phone number or a Telegram account")

        extra_fields.setdefault("is_active", True)
        user = self.model(phone_number=(phone_number or "").strip() or None, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, phone_number, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        if not phone_number:
            raise ValueError("Superuser must have a phone number.")

        return self.create_user(phone_number, password, **extra_fields)


class CustomUser(AbstractBaseUser, PermissionsMixin):
    phone_number = models.CharField(max_length=15, unique=True, null=True, blank=True)
    first_name = models.CharField(max_length=30, blank=True)
    last_name = models.CharField(max_length=30, blank=True)
    email = models.EmailField(unique=True, blank=True, null=True)
    email_verified = models.BooleanField(default=False)
    telegram_id = models.BigIntegerField(unique=True, null=True, blank=True)
    google_sub = models.CharField("Google account id", max_length=64, unique=True, null=True, blank=True)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    date_joined = models.DateTimeField(auto_now_add=True)
    last_login = models.DateTimeField(auto_now=True)

    objects = CustomUserManager()

    USERNAME_FIELD = "phone_number"
    REQUIRED_FIELDS = []

    def save(self, *args, **kwargs):
        # Unique nullable columns: store "no value" as NULL, never "".
        self.phone_number = (self.phone_number or "").strip() or None
        self.email = (self.email or "").strip().lower() or None
        self.google_sub = self.google_sub or None
        super().save(*args, **kwargs)

    def __str__(self):
        if self.email or self.phone_number:
            return self.email or self.phone_number
        return f"telegram:{self.telegram_id}" if self.telegram_id else f"user {self.pk}"


def _login_token():
    # 43 URL-safe characters: fits Telegram's 64-character /start payload.
    return secrets.token_urlsafe(32)


class TelegramLogin(models.Model):
    """One "Sign in with Telegram" attempt, from the button press to the browser picking up its tokens."""

    LIFETIME = timedelta(minutes=5)

    class Status(models.TextChoices):
        PENDING = "pending"
        CONFIRMED = "confirmed"
        USED = "used"

    token = models.CharField(max_length=64, unique=True, default=_login_token)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    chat_id = models.BigIntegerField(null=True, blank=True)
    user = models.ForeignKey(CustomUser, null=True, blank=True, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def expired(self):
        return timezone.now() > self.created_at + self.LIFETIME

    def __str__(self):
        return f"{self.status} login {self.pk}"
