import logging

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from api.models import Order
from .tasks import send_tg_message
from .services import calculate_total_price

logger = logging.getLogger(__name__)


@receiver(post_save,sender=Order)
def notify_admin(sender, instance, created, **kwargs):
    if not created:
        return
    payload = dict(
        order_id=instance.id,
        product_title=instance.product.title,
        quantity=instance.quantity,
        customer=instance.customer,
        phone_number=instance.phone_number,
        total_price=float(calculate_total_price(instance)),
    )

    def send():
        # A broken broker (e.g. Redis down) must never fail the customer's order.
        try:
            # retry=False: fail fast instead of holding the customer's request open.
            send_tg_message.apply_async(kwargs=payload, retry=False)
        except Exception:
            logger.exception("Could not queue Telegram notification for order %s", instance.id)

    # Only notify once the order (and the stock change) is actually committed.
    transaction.on_commit(send)
