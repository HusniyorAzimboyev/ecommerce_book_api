from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from sms_auth import telegram

DEFAULT_URL = "https://api.azimboyev.uz/api/v1/auth/telegram/webhook/"


class Command(BaseCommand):
    help = "Point the Telegram bot at this API's webhook (or show/remove it)."

    def add_arguments(self, parser):
        parser.add_argument("--url", default=settings.TELEGRAM_WEBHOOK_URL or DEFAULT_URL)
        parser.add_argument("--info", action="store_true", help="Only show the current webhook")
        parser.add_argument("--delete", action="store_true", help="Remove the webhook")

    def handle(self, *args, url, info, delete, **options):
        if not settings.TELEGRAM_BOT_TOKEN:
            raise CommandError("TELEGRAM_BOT_TOKEN is not set")
        if delete:
            self.stdout.write(str(telegram.call("deleteWebhook")))
        elif not info:
            if not settings.TELEGRAM_WEBHOOK_SECRET:
                raise CommandError("TELEGRAM_WEBHOOK_SECRET is not set")
            ok = telegram.call(
                "setWebhook",
                url=url,
                secret_token=settings.TELEGRAM_WEBHOOK_SECRET,
                allowed_updates=["message", "callback_query"],
                drop_pending_updates=True,
            )
            if not ok:
                raise CommandError("Telegram refused the webhook; see the log above")
            self.stdout.write(self.style.SUCCESS(f"Webhook set to {url}"))
        info = telegram.call("getWebhookInfo") or {}
        self.stdout.write(f"Bot: @{telegram.bot_username()}")
        for key in ("url", "pending_update_count", "last_error_message"):
            if info.get(key) not in (None, ""):
                self.stdout.write(f"{key}: {info[key]}")
