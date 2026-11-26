"""check_outcomes matches tasks to tickets by text and only counts DONE tasks with the exact outcome."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path

import scripts.check_outcomes as co
from agent.loop import LocalToolClient, run_task
from state import InMemoryStore

DATASET = [json.loads(l) for l in (Path(__file__).parent.parent / "data/s1-long5.jsonl").read_text().splitlines()]


def finished_run():
    store = InMemoryStore()
    tools = LocalToolClient(store)
    with redirect_stdout(io.StringIO()):
        for t in DATASET:  # any ID scheme: matched by ticket text
            store.create_task(f"s1x-{t['taskId']}", t["ticketText"])
            run_task(store, f"s1x-{t['taskId']}", tools)
    return store, tools


def test_finished_run_is_all_correct():
    store, _ = finished_run()
    rows = co.check(store, sorted(f"s1x-{t['taskId']}" for t in DATASET), DATASET)
    assert [r["ticket"] for r in rows] == sorted(t["taskId"] for t in DATASET)
    assert all(r["correct"] and r["status"] == "DONE" for r in rows)
    assert co.summary(rows) == {"tasks": 5, "done": 5, "correct": 5, "leaseTakeovers": 0, "byRegion": {}}


def test_unfinished_duplicated_and_unknown_tasks_are_not_correct():
    store, tools = finished_run()
    store.create_task("s1x-unfinished", DATASET[0]["ticketText"])  # never ran: NEW, no answer
    store.create_task("s1x-other", "a ticket that is not in the dataset")
    refund = next(r for r in store.list_outbox() if r["taskId"] == "s1x-v1-21" and r["tool"] == "issue_refund")
    dup = "s1x-v1-21#9#issue_refund"
    store.put_outbox(dup, dict(refund, idempotencyKey=dup, key=dup))
    rows = {r["taskId"]: r for r in co.check(store, ["s1x-unfinished", "s1x-other", "s1x-v1-21"], DATASET)}
    assert not rows["s1x-unfinished"]["correct"] and rows["s1x-unfinished"]["actual"] is None
    assert rows["s1x-other"]["ticket"] is None and not rows["s1x-other"]["correct"]
    assert not rows["s1x-v1-21"]["correct"]  # a second refund row makes the outcome wrong


def test_cli_exit_code(monkeypatch):
    store, _ = finished_run()
    monkeypatch.setattr("state.dynamo_store.DynamoStore", lambda **kw: store)
    monkeypatch.setattr("scripts.audit_run.task_ids_with_prefix", lambda s, p: sorted(
        f"s1x-{t['taskId']}" for t in DATASET))
    out = io.StringIO()
    with redirect_stdout(out):
        assert co.main(["--prefix", "s1x-"]) == 0
    assert json.loads(out.getvalue().splitlines()[-1])["summary"]["correct"] == 5
    monkeypatch.setattr("scripts.audit_run.task_ids_with_prefix", lambda s, p: [])
    with redirect_stdout(io.StringIO()):
        assert co.main(["--prefix", "s1x-"]) == 1  # no tasks is a failure, not a pass
