"""notify_customer(orderId, message): money-changing class (customer-visible), one outbox row per key."""
from tools.common import ToolError, require_order, run, short_id
from tools.payments import get_payment


def _notify(args, key):
    order_id, message = require_order(args), args.get("message")
    if get_payment(order_id) is None:
        raise ToolError("INVALID_ARGS", "unknown orderId")
    if not isinstance(message, str) or not message.strip() or len(message) > 1000:
        raise ToolError("INVALID_ARGS", "message must be 1-1000 characters")
    return {"messageId": short_id("msg-", key), "orderId": order_id, "delivered": True}


def handler(event, context=None):
    return run(event, "notify_customer", _notify, money=True)
