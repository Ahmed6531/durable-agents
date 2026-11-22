"""lookup_payment(orderId): read-only, no outbox row."""
from tools.common import require_order, run
from tools.payments import get_payment


def _lookup(args, key):
    payment = get_payment(require_order(args))
    return {"found": False} if payment is None else dict(payment, found=True)


def handler(event, context=None):
    return run(event, "lookup_payment", _lookup)
