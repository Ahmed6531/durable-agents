"""T34 locally: a worker dies at each crash point in the refund iteration, the recovery job (#32)
takes the task over, the worker finishes it, and crash_test.check() passes. The same checks
fail on a duplicated outbox row or a cut history."""
import json
from pathlib import Path

import pytest

from agent.loop import CRASH_POINTS, LocalToolClient, SimulatedCrash, make_step, run_iteration
from scripts.crash_test import check
from service.queue import LocalQueue
from service.recovery import RecoveryJob
from service.store import StateStoreView
from service.worker import Worker
from state import Checkpoint, InMemoryStore

TICKET = next(t for t in map(json.loads, (Path(__file__).parent.parent / "data/tickets-v0.jsonl")
                             .read_text().splitlines()) if t["taskId"] == "v0-01")
TID = "c34-test"


class Clock:
    ms = 1_000_000

    def __call__(self):
        return self.ms


def drain(worker, q):
    while True:
        got = q.receive(max_messages=1)
        if not got:
            return
        worker.process(*got[0])


def crashed_and_recovered(point):
    clock = Clock()
    state = InMemoryStore(clock=clock)
    view, q, tools = StateStoreView(state), LocalQueue(), LocalToolClient(state)
    worker = Worker(view, q, session_step=make_step(tools))
    view.create_task({"taskId": TID, "ticketText": TICKET["ticketText"]})
    for i in (0, 1):  # lookup_payment, check_refund_policy
        q.send({"taskId": TID, "iteration": i})
        worker.process(*q.receive()[0])
    q.receive()  # the iteration-2 message dies with the process

    session = worker.worker_state.claim(TID)  # the dying worker: never closes its session
    session.begin_iteration()
    with pytest.raises(SimulatedCrash):
        run_iteration(view.get_task(TID), 2, session, tools, crash_point=point)

    clock.ms += 46_000  # lease (30 s) + takeover margin (15 s) have passed
    # Same-region recovery, as in service/app.py: the job runs in its worker's region.
    assert RecoveryJob(state, q, worker.worker_state.region, "i-test").scan_once() == [TID]
    drain(worker, q)
    return state


@pytest.mark.parametrize("point", CRASH_POINTS)
def test_crash_then_recovery_passes_every_check(point):
    state = crashed_and_recovered(point)
    assert check(state, TID, TICKET["expectedOutcome"]) == {
        "recovered": True, "finishedOnce": True, "noDuplicateOutbox": True,
        "historyComplete": True, "outcomeCorrect": True}


def test_duplicate_outbox_row_fails():
    state = crashed_and_recovered("after_tool")
    state.put_outbox(f"{TID}#5#issue_refund", {"taskId": TID, "tool": "issue_refund",
                                               "args": {"orderId": "ORD-1001", "amount": 1.0}})
    result = check(state, TID, TICKET["expectedOutcome"])
    assert not result["noDuplicateOutbox"] and not result["outcomeCorrect"]


def test_cut_history_fails():
    state = crashed_and_recovered("before_checkpoint")
    cp = state.get_checkpoint(TID)
    state._checkpoints[TID] = Checkpoint(TID, cp.iteration, cp.history[:-1], cp.last_result)
    result = check(state, TID, TICKET["expectedOutcome"])
    assert not result["historyComplete"] and not result["finishedOnce"]


def test_no_crash_means_not_recovered():
    state = InMemoryStore()
    view, q = StateStoreView(state), LocalQueue()
    worker = Worker(view, q, session_step=make_step(LocalToolClient(state)))
    view.create_task({"taskId": TID, "ticketText": TICKET["ticketText"]})
    q.send({"taskId": TID, "iteration": 0})
    drain(worker, q)
    result = check(state, TID, TICKET["expectedOutcome"])
    assert result["finishedOnce"] and result["outcomeCorrect"] and not result["recovered"]


def test_run_once_polls_through_the_restart(monkeypatch):
    """The crash restarts the service, so a GET can fail (ALB 502) before the task is DONE."""
    import experiments.run_experiment as rx
    import scripts.crash_test as ct
    answers = iter([RuntimeError("GET: HTTP Error 502"), {"status": "RUNNING"}, {"status": "DONE"}])

    def fake_request(api, path, method="GET", data=None):
        if method == "POST":
            return {}
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a

    class Ssm:
        values = []

        def put_parameter(self, Name, Value, Overwrite):
            self.values.append(Value)

    monkeypatch.setattr(rx, "request_json", fake_request)
    monkeypatch.setattr(ct.time, "sleep", lambda s: None)
    monkeypatch.setattr(ct, "check", lambda store, tid, outcome: {"recovered": True})
    r = ct.run_once("http://x", Ssm(), None, {"ticketText": "t", "expectedOutcome": "refund"},
                    "before_intent", 2, "c34", timeout=60)
    assert r["status"] == "DONE" and r["passed"] and Ssm.values[-1] == "none"
