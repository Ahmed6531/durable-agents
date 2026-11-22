"""check_refund_policy(orderId, amount): read-only, no outbox row."""
from tools.common import require_amount, require_order, run
from tools.payments import REFUND_LIMIT, refund_policy


def _check(args, key):
    allowed, reason = refund_policy(require_order(args), require_amount(args))
    return {"allowed": allowed, "reason": reason, "limit": REFUND_LIMIT}


def handler(event, context=None):
    return run(event, "check_refund_policy", _check)
