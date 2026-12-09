import logging

import requests
from celery import shared_task
from django.conf import settings

log = logging.getLogger(__name__)


@shared_task
def send_order_message(order_id):
    from .models import Order
    from .notifications import order_message

    order = Order.objects.select_related("user").prefetch_related("items").filter(pk=order_id).first()
    if not order:
        return
    res = requests.post(
        f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage",
        json={"chat_id": settings.ADMIN_ID, "text": order_message(order), "parse_mode": "HTML"},
        timeout=15,
    )
    if not res.ok:
        log.warning("Telegram refused order %s message: %s", order_id, res.text[:300])
