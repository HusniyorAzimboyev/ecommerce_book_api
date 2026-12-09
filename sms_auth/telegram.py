"""Telegram Bot API calls used by the "Sign in with Telegram" flow."""
import logging

import requests
from django.conf import settings
from django.core.cache import cache

log = logging.getLogger(__name__)


def call(method, **payload):
    """Call a Bot API method. Returns the result, or None if Telegram refused or could not be reached."""
    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        log.error("TELEGRAM_BOT_TOKEN is not set")
        return None
    try:
        res = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=payload, timeout=10)
        data = res.json()
    except (requests.RequestException, ValueError) as exc:
        log.warning("Telegram %s failed: %s", method, exc)
        return None
    if not data.get("ok"):
        log.warning("Telegram %s refused: %s", method, data.get("description"))
        return None
    return data.get("result")


def bot_username():
    """The bot's @username, from settings or asked from Telegram once a day."""
    if settings.TELEGRAM_BOT_USERNAME:
        return settings.TELEGRAM_BOT_USERNAME.lstrip("@")
    name = cache.get("telegram_bot_username")
    if not name:
        me = call("getMe")
        name = me and me.get("username")
        if name:
            cache.set("telegram_bot_username", name, 60 * 60 * 24)
    return name


def send(chat_id, text, **extra):
    return call("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML", **extra)
