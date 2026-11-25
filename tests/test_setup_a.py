"""T37 setup A: no intent, effect or progress checkpoint; a crash restarts the task from iteration 0,
and the repeated tool calls are replays (same keys), so the outbox still has one row per effect."""
import json
from pathlib import Path

import pytest

from agent.loop import LocalSession, LocalToolClient, SimulatedCrash, make_step, run_iteration, run_task
from agent.outcome import actual_outcome
from service.queue import LocalQueue
from service.recovery import RecoveryJob
from service.store import StateStoreView
from service.worker import Worker
from state import DONE, RUNNING, InMemoryStore

TICKETS = [json.loads(l) for l in (Path(__file__).parent.parent / "data/tickets-v0.jsonl").read_text().splitlines()]
V001 = next(t for t in TICKETS if t["taskId"] == "v0-01")  # lookup, check, issue_refund (iteration 2), notify, answer


def events(capsys):
    return [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.startswith("{")]


def refunds(store, task_id):
    return [r for r in store.list_outbox() if r["taskId"] == task_id and r["tool"] == "issue_refund"]


def test_setup_a_finishes_all_20_tickets_without_intents_or_effects():
    store = InMemoryStore()
    tools = LocalToolClient(store)
    for t in TICKETS:
        tid = t["taskId"]
        store.create_task(tid, t["ticketText"])
        run_task(store, tid, tools, setup="A")
        cp = store.get_checkpoint(tid)
        assert store.get_task(tid).status == DONE, tid
        assert actual_outcome(store, tid) == t["expectedOutcome"], tid
        assert cp.iteration == len(cp.history) and cp.last_result == {"workerOutcome": "final"}, tid
        assert all(store.get_intent(tid, i) is None and store.get_effect(tid, i) is None
                   for i in range(len(cp.history))), tid


def test_setup_a_crash_restarts_from_iteration_0_and_replays_the_refund(capsys, monkeypatch):
    monkeypatch.delenv("CRASH_POINT", raising=False)
    store = InMemoryStore()
    tools, tid = LocalToolClient(store), V001["taskId"]
    task = {"taskId": tid, "ticketText": V001["ticketText"]}
    store.create_task(tid, V001["ticketText"])
    session = LocalSession(store, tid)
    session.version = store.set_status(tid, RUNNING, session.version)
    with pytest.raises(SimulatedCrash):
        run_iteration(task, 0, session, tools, setup="A", crash_point=f"after_tool:{tid}:2")
    assert store.get_checkpoint(tid) is None and len(refunds(store, tid)) == 1  # refund done, nothing saved
    events(capsys)

    assert run_iteration(task, 0, session, tools, setup="A") == "final"
    log = events(capsys)
    assert [e["iteration"] for e in log if e["event"] == "iteration_started"] == [0, 1, 2, 3, 4]  # all redone
    refund_call = [e for e in log if e["event"] == "tool_completed" and e["details"]["tool"] == "issue_refund"]
    assert [e["details"]["replayed"] for e in refund_call] == [True]  # repeated work, not a second refund
    assert len(refunds(store, tid)) == 1 and actual_outcome(store, tid) == V001["expectedOutcome"]


class Clock:
    ms = 1_000_000

    def __call__(self):
        return self.ms


def test_worker_and_recovery_rerun_a_crashed_setup_a_task_from_the_start():
    clock, tid = Clock(), "c37-test"
    state = InMemoryStore(clock=clock)
    view, q, tools = StateStoreView(state), LocalQueue(), LocalToolClient(state)
    worker = Worker(view, q, session_step=make_step(tools, setup="A"))
    view.create_task({"taskId": tid, "ticketText": V001["ticketText"]})
    q.send({"taskId": tid, "iteration": 0})
    q.receive()  # the one message for the whole task dies with the process

    session = worker.worker_state.claim(tid)
    session.begin_iteration()
    with pytest.raises(SimulatedCrash):
        run_iteration(view.get_task(tid), 0, session, tools, setup="A", crash_point=f"after_tool:{tid}:2")

    clock.ms += 46_000  # lease (30 s) + takeover margin (15 s)
    assert RecoveryJob(state, q, worker.worker_state.region, "i-test").scan_once() == [tid]
    got = q.receive()
    # nothing saved: back to iteration 0 (the recovery job also marks the message "recovered")
    assert [(m["taskId"], m["iteration"], "recovered" in m) for _, m in got] == [(tid, 0, True)]
    worker.process(*got[0])
    assert q.receive() == []  # one delivery ran the whole task, no next-iteration messages
    assert state.get_task(tid).status == DONE and len(refunds(state, tid)) == 1
    assert state.get_intent(tid, 0) is None and actual_outcome(state, tid) == V001["expectedOutcome"]
