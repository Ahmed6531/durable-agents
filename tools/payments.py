"""Fake payment system the four tools read (contracts §8). Static on purpose: the only
side effect we measure is the outbox row, so duplicates are counted from the outbox.
Dataset v0 (T17) tickets reference these orders."""

REFUND_LIMIT = 100.00  # refunds above this need a human, so the tool refuses them

# status: captured | failed | disputed | refunded
PAYMENTS = {
    "ORD-1001": {"amount": 45.00, "status": "captured"},
    "ORD-1002": {"amount": 19.99, "status": "captured"},
    "ORD-1003": {"amount": 80.00, "status": "captured"},
    "ORD-1004": {"amount": 12.50, "status": "captured"},
    "ORD-1005": {"amount": 99.00, "status": "captured"},
    "ORD-1006": {"amount": 60.00, "status": "captured"},
    "ORD-1007": {"amount": 250.00, "status": "captured"},
    "ORD-1008": {"amount": 180.00, "status": "captured"},
    "ORD-1009": {"amount": 420.00, "status": "captured"},
    "ORD-1010": {"amount": 130.00, "status": "captured"},
    "ORD-1011": {"amount": 35.00, "status": "failed"},
    "ORD-1012": {"amount": 75.00, "status": "failed"},
    "ORD-1013": {"amount": 22.00, "status": "failed"},
    "ORD-1014": {"amount": 90.00, "status": "disputed"},
    "ORD-1015": {"amount": 150.00, "status": "disputed"},
    "ORD-1016": {"amount": 40.00, "status": "disputed"},
    "ORD-1017": {"amount": 55.00, "status": "captured"},
    "ORD-1018": {"amount": 30.00, "status": "refunded"},
    "ORD-1019": {"amount": 65.00, "status": "failed"},
    "ORD-1020": {"amount": 110.00, "status": "captured"},
}


def get_payment(order_id):
    p = PAYMENTS.get(order_id)
    if p is None:
        return None
    return {"orderId": order_id, "amount": p["amount"], "currency": "USD", "status": p["status"],
            "customerId": "C-" + order_id.split("-")[1]}


def refund_policy(order_id, amount):
    """(allowed, reason). Reasons: ok, unknown_order, payment_failed, disputed,
    already_refunded, exceeds_paid, above_limit."""
    p = PAYMENTS.get(order_id)
    if p is None:
        return False, "unknown_order"
    blocked = {"failed": "payment_failed", "disputed": "disputed", "refunded": "already_refunded"}
    if p["status"] in blocked:
        return False, blocked[p["status"]]
    if amount > p["amount"]:
        return False, "exceeds_paid"
    if amount > REFUND_LIMIT:
        return False, "above_limit"
    return True, "ok"
