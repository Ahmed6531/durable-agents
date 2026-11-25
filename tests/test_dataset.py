"""T17 / T38: datasets agree with the payment tools, so 'expected outcome' is checkable."""
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from tools.payments import PAYMENTS, refund_policy

DATA = Path(__file__).parent.parent / "data"
LOOK, CHECK, ISSUE, NOTE = "lookup_payment", "check_refund_policy", "issue_refund", "notify_customer"
V0_MIX = {"refund_within_limit": 6, "refund_above_limit": 4, "failed_payment": 3, "dispute": 3, "status_question": 4}


def load(name):
    return [json.loads(l) for l in (DATA / name).read_text().splitlines() if l.strip()]


def orders_of(r):
    return r.get("orderIds") or [r["orderId"]]


def test_shapes_and_mix():
    v0, v1 = load("tickets-v0.jsonl"), load("tickets-v1.jsonl")
    assert [r["taskId"] for r in v0] == [f"v0-{i:02d}" for i in range(1, 21)]
    assert [r["taskId"] for r in v1] == [f"v1-{i:02d}" for i in range(1, 41)]
    assert Counter(r["category"] for r in v0) == V0_MIX
    assert Counter(r["category"] for r in v1) == dict(V0_MIX, multi_refund=20)
    assert all(isinstance(r["ticketText"], str) and r["ticketText"].strip() for r in v0 + v1)
    long_iters = [len(r["expectedTools"]) + 1 for r in v1 if r["category"] == "multi_refund"]
    assert min(long_iters) == 6 and max(long_iters) == 8  # long enough for a failure to land mid-task


@pytest.mark.parametrize("name", ["tickets-v0.jsonl", "tickets-v1.jsonl"])
def test_each_ticket_matches_policy_and_tools(name):
    for r in load(name):
        text, exp, orders = r["ticketText"], r["expectedOutcome"], orders_of(r)
        assert re.findall(r"ORD-\d{4}", text) == orders and all(o in PAYMENTS for o in orders), r["taskId"]
        amounts = [float(a) for a in re.findall(r"\$(\d+\.\d{2})", text)]
        assert exp["notified"] is True
        if r["category"] == "status_question":
            assert amounts == [] and "$" not in text, r["taskId"]
            assert (r["expectedTools"], exp["finalAction"], exp["reason"], exp["refund"]) == \
                   ([LOOK, NOTE], "informed", None, None)
            continue
        assert len(amounts) == len(orders), r["taskId"]  # the stub pairs amounts with orders by position
        tools, outcomes, reasons, refunds = [], [], [], []
        for order, amount in zip(orders, amounts):
            allowed, reason = refund_policy(order, amount)
            tools += [LOOK, CHECK] + ([ISSUE] if allowed else [])
            reasons.append(reason)
            outcomes.append("refunded" if allowed else "escalated" if reason == "above_limit" else "denied")
            if allowed:
                refunds.append({"orderId": order, "amount": amount})
        refunds.sort(key=lambda x: (x["orderId"], x["amount"]))
        assert r["expectedTools"] == tools + [NOTE], r["taskId"]
        assert exp["finalAction"] == "+".join(sorted(set(outcomes))), r["taskId"]
        assert exp["reason"] == (reasons[0] if len(reasons) == 1 else reasons), r["taskId"]
        assert exp["refund"] == (refunds[0] if len(refunds) == 1 else (refunds or None)), r["taskId"]
