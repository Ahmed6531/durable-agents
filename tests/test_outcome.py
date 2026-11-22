"""actual_outcome matches the dataset's expectedOutcome exactly as the runner compares it."""
import json
from pathlib import Path

from agent.loop import LocalToolClient, run_task
from agent.outcome import actual_outcome
from experiments.metrics import canonical
from state import InMemoryStore

import pytest

DATA = Path(__file__).parent.parent / "data"
TICKETS = [json.loads(l) for l in (DATA / "tickets-v0.jsonl").read_text().splitlines()]


@pytest.mark.parametrize("name", ["tickets-v0.jsonl", "tickets-v1.jsonl"])
def test_every_ticket_verifies_with_the_runner_comparison(name):
    store = InMemoryStore()
    tools = LocalToolClient(store)
    for t in [json.loads(l) for l in (DATA / name).read_text().splitlines()]:
        store.create_task(t["taskId"], t["ticketText"])
        run_task(store, t["taskId"], tools)
        assert canonical(actual_outcome(store, t["taskId"])) == canonical(t["expectedOutcome"]), t["taskId"]


def test_duplicate_refund_never_verifies_and_unfinished_is_none():
    store = InMemoryStore()
    t = TICKETS[0]
    store.create_task(t["taskId"], t["ticketText"])
    assert actual_outcome(store, t["taskId"]) is None
    run_task(store, t["taskId"], LocalToolClient(store))
    store.put_outbox("other#9#issue_refund", {"taskId": t["taskId"], "tool": "issue_refund",
                                              "args": {"orderId": "ORD-1001", "amount": 45}})
    actual = actual_outcome(store, t["taskId"])
    assert isinstance(actual["refund"], list) and canonical(actual) != canonical(t["expectedOutcome"])
