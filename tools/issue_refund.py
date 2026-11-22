"""issue_refund(orderId, amount): money-changing, one outbox row per key.
Re-checks the policy itself, so a model that skips check_refund_policy cannot overpay."""
from tools.common import ToolError, require_amount, require_order, run, short_id
from tools.payments import refund_policy


def _refund(args, key):
    order_id, amount = require_order(args), require_amount(args)
    allowed, reason = refund_policy(order_id, amount)
    if not allowed:
        raise ToolError("NOT_ALLOWED", reason)
    return {"refundId": short_id("rf-", key), "orderId": order_id, "amount": amount,
            "status": "refunded"}


def handler(event, context=None):
    return run(event, "issue_refund", _refund, money=True)
