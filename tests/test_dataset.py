"""T17: dataset v0 agrees with the payment tools, so 'expected outcome' is checkable."""
import json
import re
from collections import Counter
from pathlib import Path

from tools.payments import PAYMENTS, refund_policy

ROWS = [json.loads(l) for l in (Path(__file__).parent.parent / "data/tickets-v0.jsonl").read_text().splitlines() if l.strip()]
REFUND = ["lookup_payment", "check_refund_policy", "issue_refund", "notify_customer"]
DECLINE = ["lookup_payment", "check_refund_policy", "notify_customer"]
STATUS = ["lookup_payment", "notify_customer"]


def test_shape_and_mix():
    assert [r["taskId"] for r in ROWS] == [f"v0-{i:02d}" for i in range(1, 21)]
    assert all(isinstance(r["ticketText"], str) and r["ticketText"].strip() for r in ROWS)
    assert Counter(r["category"] for r in ROWS) == {"refund_within_limit": 6, "refund_above_limit": 4,
                                                   "failed_payment": 3, "dispute": 3, "status_question": 4}


def test_each_ticket_matches_policy_and_tools():
    for r in ROWS:
        text, exp = r["ticketText"], r["expectedOutcome"]
        assert re.findall(r"ORD-\d{4}", text) == [r["orderId"]] and r["orderId"] in PAYMENTS, r["taskId"]
        amounts = re.findall(r"\$(\d+\.\d{2})", text)
        assert exp["notified"] is True
        if r["category"] == "status_question":
            assert amounts == [] and "$" not in text, r["taskId"]
            assert (r["expectedTools"], exp["finalAction"], exp["reason"], exp["refund"]) == (STATUS, "informed", None, None)
            continue
        assert len(amounts) == 1, r["taskId"]  # the stub model reads the amount from the text
        amount = float(amounts[0])
        allowed, reason = refund_policy(r["orderId"], amount)
        assert exp["reason"] == reason, r["taskId"]
        if allowed:
            assert r["expectedTools"] == REFUND and exp["finalAction"] == "refunded"
            assert exp["refund"] == {"orderId": r["orderId"], "amount": amount}
        else:
            assert r["expectedTools"] == DECLINE and exp["refund"] is None
            assert exp["finalAction"] == ("escalated" if reason == "above_limit" else "denied"), r["taskId"]
