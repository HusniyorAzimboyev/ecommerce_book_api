"""
Sign-in for the storefront: email + password (verified by email), Google, and Telegram.

Every successful sign-in returns a SimpleJWT pair: {"access": ..., "refresh": ...}.
"""
import hmac
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken

from . import emails, telegram
from .google import GoogleTokenError, verify_id_token
from .models import TelegramLogin
from .serializers import (
    EmailSerializer, GoogleSerializer, LoginSerializer, MeSerializer, PasswordResetConfirmSerializer,
    RegisterSerializer, TelegramPollSerializer, UidTokenSerializer,
)

User = get_user_model()
log = logging.getLogger(__name__)

BAD_LINK = {"detail": _("This link is invalid or has expired.")}


def issue_tokens(user):
    refresh = RefreshToken.for_user(user)
    return {"refresh": str(refresh), "access": str(refresh.access_token)}


def user_from_uid(uid):
    try:
        return User.objects.get(pk=force_str(urlsafe_base64_decode(uid)), is_active=True)
    except (User.DoesNotExist, ValueError, TypeError, OverflowError):
        return None


class AuthView(APIView):
    """Public, rate-limited endpoint."""
    authentication_classes = []
    permission_classes = [permissions.AllowAny]
    throttle_scope = "auth"


# ---------- providers ----------
class ProvidersView(AuthView):
    """Which sign-in methods the storefront should show."""
    throttle_scope = None

    def get(self, request):
        return Response({
            "google_client_id": settings.GOOGLE_CLIENT_ID or None,
            "telegram": bool(settings.TELEGRAM_BOT_TOKEN and settings.TELEGRAM_WEBHOOK_SECRET),
        })


# ---------- email + password ----------
class RegisterView(AuthView):
    def post(self, request):
        s = RegisterSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data

        user = User.objects.filter(email=data["email"]).first()
        if user and user.email_verified:
            raise ValidationError({"email": [_("An account with this email already exists. Sign in or reset your password.")]})
        if user:
            # An earlier sign-up that was never confirmed: start over with the new password.
            user.set_password(data["password"])
            user.first_name = data["first_name"] or user.first_name
            user.save()
        else:
            user = User.objects.create_user(email=data["email"], password=data["password"], first_name=data["first_name"])

        sent = emails.send_verification(user, data["lang"])
        return Response({"email": user.email, "email_sent": sent}, status=status.HTTP_201_CREATED)


class LoginView(AuthView):
    def post(self, request):
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = User.objects.filter(email=s.validated_data["email"]).first()
        if not user or not user.is_active or not user.check_password(s.validated_data["password"]):
            return Response({"detail": _("Wrong email or password.")}, status=status.HTTP_400_BAD_REQUEST)
        if not user.email_verified:
            return Response(
                {"code": "email_not_verified", "detail": _("Confirm your email first. We can send the link again.")},
                status=status.HTTP_403_FORBIDDEN,
            )
        return Response(issue_tokens(user))


class VerifyEmailView(AuthView):
    def post(self, request):
        s = UidTokenSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = user_from_uid(s.validated_data["uid"])
        if not user or not user.email:
            return Response(BAD_LINK, status=status.HTTP_400_BAD_REQUEST)
        if user.email_verified:
            # The token stops being valid once the address is confirmed, so an old link can't sign anyone in.
            return Response({"code": "already_verified", "detail": _("Your email is already confirmed. Sign in.")},
                            status=status.HTTP_400_BAD_REQUEST)
        if not emails.verification_token.check_token(user, s.validated_data["token"]):
            return Response(BAD_LINK, status=status.HTTP_400_BAD_REQUEST)
        user.email_verified = True
        user.save(update_fields=["email_verified"])
        return Response(issue_tokens(user))


class ResendVerificationView(AuthView):
    def post(self, request):
        s = EmailSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = User.objects.filter(email=s.validated_data["email"], email_verified=False, is_active=True).first()
        if user:
            emails.send_verification(user, s.validated_data["lang"])
        # Same answer either way, so this can't be used to find out who has an account.
        return Response({"detail": _("If that address needs confirming, we've sent a new link.")})


class PasswordResetView(AuthView):
    def post(self, request):
        s = EmailSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = User.objects.filter(email=s.validated_data["email"], is_active=True).first()
        if user:
            emails.send_password_reset(user, s.validated_data["lang"])
        return Response({"detail": _("If an account uses that address, we've sent a reset link.")})


class PasswordResetConfirmView(AuthView):
    def post(self, request):
        s = PasswordResetConfirmSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = user_from_uid(s.validated_data["uid"])
        if not user or not emails.reset_token.check_token(user, s.validated_data["token"]):
            return Response(BAD_LINK, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(s.validated_data["password"], user)
        except DjangoValidationError as exc:
            raise ValidationError({"password": exc.messages})
        user.set_password(s.validated_data["password"])
        user.email_verified = True  # They opened a link sent to the address.
        user.save()
        return Response(issue_tokens(user))


# ---------- Google ----------
class GoogleLoginView(AuthView):
    def post(self, request):
        s = GoogleSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            claims = verify_id_token(s.validated_data["credential"])
        except GoogleTokenError as exc:
            log.info("Rejected Google token: %s", exc)
            return Response({"detail": _("Google sign-in failed. Try again.")}, status=status.HTTP_400_BAD_REQUEST)

        sub, email = claims["sub"], claims["email"].lower()
        with transaction.atomic():
            user = User.objects.select_for_update().filter(google_sub=sub).first()
            if not user:
                user = User.objects.select_for_update().filter(email=email).first()
                if user:
                    if not user.email_verified:
                        # Someone may have signed up with this address and a password without owning it.
                        # Google just proved who owns it, so that password must not keep working.
                        user.set_unusable_password()
                    user.google_sub = sub
                    user.email_verified = True
                    user.save()
                else:
                    user = User.objects.create_user(
                        email=email,
                        google_sub=sub,
                        email_verified=True,
                        first_name=(claims.get("given_name") or "")[:30],
                        last_name=(claims.get("family_name") or "")[:30],
                    )
        if not user.is_active:
            return Response({"detail": _("This account is disabled.")}, status=status.HTTP_403_FORBIDDEN)
        return Response(issue_tokens(user))


# ---------- Telegram ----------
class TelegramStartView(AuthView):
    """Begin a Telegram sign-in: the browser opens the returned bot link, then polls."""

    def post(self, request):
        username = telegram.bot_username() if settings.TELEGRAM_WEBHOOK_SECRET else None
        if not username:
            return Response({"detail": _("Telegram sign-in is not available right now.")},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)
        TelegramLogin.objects.filter(created_at__lt=timezone.now() - timedelta(days=1)).delete()
        login = TelegramLogin.objects.create()
        return Response({
            "token": login.token,
            "url": f"https://t.me/{username}?start={login.token}",
            "expires_in": int(TelegramLogin.LIFETIME.total_seconds()),
        }, status=status.HTTP_201_CREATED)


class TelegramPollView(AuthView):
    """{"status": "pending"} until the user confirms in the bot, then the token pair (once)."""
    throttle_scope = "auth_poll"

    def post(self, request):
        s = TelegramPollSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        login = TelegramLogin.objects.filter(token=s.validated_data["token"]).select_related("user").first()
        gone = Response({"detail": _("This sign-in has expired. Start again.")}, status=status.HTTP_410_GONE)
        if not login or login.status == TelegramLogin.Status.USED:
            return gone
        if login.status == TelegramLogin.Status.PENDING:
            return gone if login.expired else Response({"status": "pending"})
        # Confirmed: hand out tokens exactly once, even if two polls race.
        if timezone.now() > login.created_at + 2 * TelegramLogin.LIFETIME:
            return gone
        taken = TelegramLogin.objects.filter(pk=login.pk, status=TelegramLogin.Status.CONFIRMED).update(
            status=TelegramLogin.Status.USED
        )
        if not taken or not login.user.is_active:
            return gone
        return Response(issue_tokens(login.user))


SITE = "Book Journey"
REMOVE_KEYBOARD = {"remove_keyboard": True}


def _russian(sender):
    """Is this person's Telegram app in Russian?"""
    return (sender.get("language_code") or "").lower().startswith("ru")


def _say(sender, en, uz, ru):
    """Russian alone for a Russian Telegram app. Otherwise all three, because the bot
    can't see which language the website was in."""
    return ru if _russian(sender) else f"{en}\n\n{uz}\n\n{ru}"


def _expired(chat_id, sender):
    telegram.send(
        chat_id,
        _say(
            sender,
            "⌛ This sign-in link has expired. Press <b>Sign in with Telegram</b> on the website again.",
            "⌛ Havola eskirgan. Saytda <b>Telegram orqali kirish</b> tugmasini qayta bosing.",
            "⌛ Ссылка устарела. Снова нажмите <b>Войти через Telegram</b> на сайте.",
        ),
        reply_markup=REMOVE_KEYBOARD,
    )


def _confirm(login, user):
    login.user = user
    login.status = TelegramLogin.Status.CONFIRMED
    login.save(update_fields=["user", "status"])


def _signed_in(chat_id, sender):
    telegram.send(
        chat_id,
        _say(
            sender,
            f"✅ You're signed in to {SITE}. Go back to the website.",
            f"✅ {SITE} ga kirdingiz. Saytga qayting.",
            f"✅ Вы вошли в {SITE}. Вернитесь на сайт.",
        ),
        reply_markup=REMOVE_KEYBOARD,
    )


def _on_start(chat_id, sender, payload):
    if not payload:
        telegram.send(
            chat_id,
            _say(
                sender,
                f"👋 This bot signs you in to <b>{SITE}</b>.\nOpen {settings.FRONTEND_URL}/login and press "
                "<b>Sign in with Telegram</b>.",
                f"👋 Bu bot orqali <b>{SITE}</b> saytiga kirasiz. {settings.FRONTEND_URL}/login sahifasida "
                "<b>Telegram orqali kirish</b> tugmasini bosing.",
                f"👋 Этот бот помогает войти в <b>{SITE}</b>.\nОткройте {settings.FRONTEND_URL}/login и нажмите "
                "<b>Войти через Telegram</b>.",
            ),
        )
        return
    login = TelegramLogin.objects.filter(token=payload, status=TelegramLogin.Status.PENDING).first()
    if not login or login.expired:
        return _expired(chat_id, sender)
    login.chat_id = chat_id
    login.save(update_fields=["chat_id"])

    user = User.objects.filter(telegram_id=sender["id"], is_active=True).first()
    if user:
        # Known account: ask before signing in, so a forwarded link can't quietly sign a stranger into it.
        telegram.send(
            chat_id,
            _say(
                sender,
                f"Sign in to <b>{SITE}</b>? Only press the button if you just asked to sign in on the website.",
                f"<b>{SITE}</b> ga kirasizmi? Faqat saytda o'zingiz kirishni bosgan bo'lsangiz tasdiqlang.",
                f"Войти в <b>{SITE}</b>? Нажимайте кнопку, только если вы сами только что начали вход на сайте.",
            ),
            reply_markup={"inline_keyboard": [[{
                "text": "✅ Войти" if _russian(sender) else "✅ Sign in / Kirish",
                "callback_data": f"login:{login.pk}",
            }]]},
        )
    else:
        telegram.send(
            chat_id,
            _say(
                sender,
                "To sign in, share your phone number with the button below.",
                "Kirish uchun quyidagi tugma orqali telefon raqamingizni yuboring.",
                "Чтобы войти, отправьте свой номер телефона кнопкой ниже.",
            ),
            reply_markup={
                "keyboard": [[{
                    "text": "📱 Отправить мой номер" if _russian(sender) else "📱 Share my phone number / Raqamni yuborish",
                    "request_contact": True,
                }]],
                "resize_keyboard": True,
                "one_time_keyboard": True,
            },
        )


def _on_contact(chat_id, sender, contact):
    if contact.get("user_id") != sender["id"]:
        telegram.send(chat_id, _say(
            sender,
            "Please share your own number with the button.",
            "Iltimos, tugma orqali o'z raqamingizni yuboring.",
            "Пожалуйста, отправьте свой собственный номер с помощью кнопки.",
        ))
        return
    login = (
        TelegramLogin.objects.filter(chat_id=chat_id, status=TelegramLogin.Status.PENDING)
        .order_by("-created_at").first()
    )
    if not login or login.expired:
        return _expired(chat_id, sender)

    phone = "+" + re.sub(r"\D", "", contact.get("phone_number", ""))
    with transaction.atomic():
        user = User.objects.select_for_update().filter(telegram_id=sender["id"]).first()
        if not user:
            user = User.objects.select_for_update().filter(phone_number=phone).first()
            if user and user.telegram_id and user.telegram_id != sender["id"]:
                telegram.send(chat_id, _say(
                    sender,
                    "This phone number is linked to another Telegram account.",
                    "Bu raqam boshqa Telegram hisobiga bog'langan.",
                    "Этот номер телефона привязан к другому аккаунту Telegram.",
                ), reply_markup=REMOVE_KEYBOARD)
                return
            if user:
                user.telegram_id = sender["id"]
                user.save()
            else:
                user = User.objects.create_user(
                    phone_number=phone if len(phone) <= 15 else None,
                    telegram_id=sender["id"],
                    first_name=(contact.get("first_name") or sender.get("first_name") or "")[:30],
                    last_name=(contact.get("last_name") or sender.get("last_name") or "")[:30],
                )
    if not user.is_active:
        telegram.send(chat_id, _say(
            sender,
            "This account is disabled.",
            "Bu hisob o'chirib qo'yilgan.",
            "Этот аккаунт отключён.",
        ), reply_markup=REMOVE_KEYBOARD)
        return
    _confirm(login, user)
    _signed_in(chat_id, sender)


def _on_callback(query):
    data = query.get("data") or ""
    message = query.get("message") or {}
    chat_id = (message.get("chat") or {}).get("id")
    ok = False
    if data.startswith("login:") and data[6:].isdigit():
        login = TelegramLogin.objects.filter(
            pk=int(data[6:]), status=TelegramLogin.Status.PENDING, chat_id=chat_id
        ).first()
        user = User.objects.filter(telegram_id=query["from"]["id"], is_active=True).first()
        if login and not login.expired and user:
            _confirm(login, user)
            ok = True
    telegram.call("answerCallbackQuery", callback_query_id=query["id"], text="✅" if ok else "⌛")
    if chat_id and message.get("message_id"):
        telegram.call("editMessageReplyMarkup", chat_id=chat_id, message_id=message["message_id"])
    if ok:
        _signed_in(chat_id, query["from"])
    elif chat_id:
        _expired(chat_id, query.get("from") or {})


class TelegramWebhookView(APIView):
    """Receives bot updates. Telegram sends our secret in a header; anything else is refused."""
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        secret = settings.TELEGRAM_WEBHOOK_SECRET
        given = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not secret or not hmac.compare_digest(given, secret):
            return Response(status=status.HTTP_403_FORBIDDEN)
        try:
            self.handle(request.data)
        except Exception:
            # Always answer 200, or Telegram resends the same update again and again.
            log.exception("Telegram update failed")
        return Response({"ok": True})

    def handle(self, update):
        if "callback_query" in update:
            return _on_callback(update["callback_query"])
        message = update.get("message")
        if not message or (message.get("chat") or {}).get("type") != "private" or "from" not in message:
            return
        chat_id, sender = message["chat"]["id"], message["from"]
        if "contact" in message:
            return _on_contact(chat_id, sender, message["contact"])
        text = (message.get("text") or "").strip()
        parts = text.split(maxsplit=1)
        payload = parts[1].strip() if text.startswith("/start") and len(parts) > 1 else ""
        _on_start(chat_id, sender, payload)


# ---------- current user ----------
class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(MeSerializer(request.user).data)

    def patch(self, request):
        s = MeSerializer(request.user, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return Response(s.data)
