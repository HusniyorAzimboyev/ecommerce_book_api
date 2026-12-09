from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from . import views

urlpatterns = [
    path("providers/", views.ProvidersView.as_view(), name="auth-providers"),
    path("register/", views.RegisterView.as_view(), name="auth-register"),
    path("login/", views.LoginView.as_view(), name="auth-login"),
    path("verify-email/", views.VerifyEmailView.as_view(), name="auth-verify-email"),
    path("verify-email/resend/", views.ResendVerificationView.as_view(), name="auth-resend-verification"),
    path("password-reset/", views.PasswordResetView.as_view(), name="auth-password-reset"),
    path("password-reset/confirm/", views.PasswordResetConfirmView.as_view(), name="auth-password-reset-confirm"),
    path("google/", views.GoogleLoginView.as_view(), name="auth-google"),
    path("telegram/start/", views.TelegramStartView.as_view(), name="auth-telegram-start"),
    path("telegram/poll/", views.TelegramPollView.as_view(), name="auth-telegram-poll"),
    path("telegram/webhook/", views.TelegramWebhookView.as_view(), name="auth-telegram-webhook"),
    path("me/", views.MeView.as_view(), name="auth-me"),
    path("jwt/refresh/", TokenRefreshView.as_view(), name="jwt-refresh"),
]
