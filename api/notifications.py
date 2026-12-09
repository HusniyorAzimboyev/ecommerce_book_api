"""The Telegram message the shop gets for every new order."""
import logging
from html import escape
from zoneinfo import ZoneInfo

from .tasks import send_order_message

log = logging.getLogger(__name__)
SHOP_TZ = ZoneInfo("Asia/Tashkent")


def money(value):
    return f"${value:,.2f}"


def order_message(order):
    """HTML text for Telegram: one message per order, every book listed."""
    items = list(order.items.all())
    lines = [
        f"🛒 <b>New order #{order.pk}</b>",
        "",
        f"👤 <b>{escape(order.customer)}</b>",
        f"📞 {escape(order.phone_number)}",
    ]
    user = order.user
    if user:
        account = user.email or (f"Telegram, {user.phone_number}" if user.telegram_id else user.phone_number)
        if account:
            lines.append(f"🔑 Account: {escape(account)}")
    lines.append("")
    for n, item in enumerate(items, 1):
        lines.append(f"{n}. <b>{escape(item.title)}</b>")
        lines.append(f"     {item.quantity} × {money(item.unit_price)} = {money(item.subtotal)}")
    copies = sum(i.quantity for i in items)
    lines += [
        "",
        f"💰 <b>Total: {money(order.total_price)}</b>  ({copies} book{'s' if copies != 1 else ''})",
        f"🕒 {order.created_at.astimezone(SHOP_TZ):%d %b %Y, %H:%M}",
        f"#order{order.pk}",
    ]
    return "\n".join(lines)


def queue_order_notification(order_id):
    # A broken broker (e.g. Redis down) must never fail the customer's order.
    try:
        # retry=False: fail fast instead of holding the customer's request open.
        send_order_message.apply_async(args=[order_id], retry=False)
    except Exception:
        log.exception("Could not queue Telegram notification for order %s", order_id)
