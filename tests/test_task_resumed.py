"""task_resumed (T41 metric input, found in the Day 5 rehearsal): the worker that runs a
recovered message emits it, with the failureId fail_region.sh wrote to SSM, so metrics.py
can count work lost after a takeover."""
import json
import os
from pathlib import Path
from unittest import mock

import pytest

import agent.loop as loop
from experiments.metrics import calculate, correlate_recoveries, read_events
from service.queue import LocalQueue
from service.recovery import RecoveryJob
from service.store import StateStoreView
from service.worker import Worker
from state import DONE, InMemoryStore

FIXTURES = Path(__file__).parent / "fixtures"


class Clock:
    def __init__(self):
        self.ms = 1_000_000

    def __call__(self):
        return self.ms


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setenv("AWS_REGION", "us-west-2")  # the worker and job below are region B
    clock = Clock()
    state = InMemoryStore(clock=clock)
    store = StateStoreView(state)
    q = LocalQueue()
    store.create_task({"taskId": "t1", "ticketText": "Refund $5 for ORD-1"})
    return clock, state, store, q


def a_dies_after(state, store, iterations):
    """Region A ran `iterations` iterations of t1, then died holding no lease."""
    with mock.patch.dict(os.environ, {"AWS_REGION": "us-east-1"}):
        worker_a = Worker(store, LocalQueue(), step=lambda t, i: "continue")
    for i in range(iterations):
        worker_a.queue.send({"taskId": "t1", "iteration": i})
        worker_a.process(*worker_a.queue.receive()[0])
    worker_a.queue.receive(max_messages=10)  # the next message dies with A's queue


def resumed_events(calls):
    return [c for c in calls.call_args_list if c.args[4] == "task_resumed"]


def test_recovered_message_carries_the_marker_and_the_worker_emits_task_resumed(world):
    clock, state, store, q = world
    a_dies_after(state, store, 2)
    clock.ms += 120_000
    assert RecoveryJob(state, q, "us-west-2", "i-b").scan_once() == ["t1"]
    handle, msg = q.receive()[0]
    assert msg["iteration"] == 2
    assert msg["recovered"] == {"previousRegion": "us-east-1", "previousStatus": "RUNNING",
                                "recoveredBy": "i-b"}
    worker_b = Worker(store, q, step=lambda t, i: "final")
    with mock.patch("agent.events.log_event") as ev, \
            mock.patch.object(loop, "current_failure_id", return_value="fail-use1-1795"):
        worker_b.process(handle, msg)
    (call,) = resumed_events(ev)
    assert call.args[1:4] == ("us-west-2", "t1", 2)
    d = call.kwargs
    assert d["failureId"] == "fail-use1-1795"
    assert (d["resumeIteration"], d["previousRegion"], d["previousStatus"]) == (2, "us-east-1", "RUNNING")
    assert d["checkpointVersion"] is not None and d["leaseEpoch"] is not None
    assert state.get_task("t1").status == DONE


def test_normal_and_stale_messages_emit_nothing(world):
    clock, state, store, q = world
    worker = Worker(store, q, step=lambda t, i: "continue")
    with mock.patch("agent.events.log_event") as ev:
        q.send({"taskId": "t1", "iteration": 0})  # an ordinary message
        worker.process(*q.receive()[0])
        q.receive(max_messages=10)
        # a recovered message that is already behind the task (stale duplicate): dropped
        q.send({"taskId": "t1", "iteration": 0, "recovered": {"previousRegion": "us-east-1"}})
        worker.process(*q.receive()[0])
    assert resumed_events(ev) == []


def test_event_failure_never_blocks_the_resumed_work(world):
    clock, state, store, q = world
    q.send({"taskId": "t1", "iteration": 0, "recovered": {"previousRegion": "us-east-1"}})
    worker = Worker(store, q, step=lambda t, i: "final")
    with mock.patch("agent.events.log_event", side_effect=ValueError("bad field")):
        worker.process(*q.receive()[0])
    assert state.get_task("t1").status == DONE


class FakeSsm:
    def __init__(self, value):
        self.value = value

    def get_parameter(self, Name):
        if isinstance(self.value, Exception):
            raise self.value
        return {"Parameter": {"Value": self.value}}


@pytest.mark.parametrize("tool_client, value, expected", [
    ("local", "fail-use1-1", None),          # off EC2: never read
    ("lambda", "fail-use1-1", "fail-use1-1"),
    ("lambda", " fail-use1-1 ", "fail-use1-1"),
    ("lambda", "none", None),                # after reset_state.sh
    ("lambda", RuntimeError("ssm down"), None),
])
def test_current_failure_id(monkeypatch, tool_client, value, expected):
    monkeypatch.setenv("TOOL_CLIENT", tool_client)
    monkeypatch.setattr(loop, "_ssm_failure_id",
                        loop.SsmCrashPoint(FakeSsm(value), name=loop.SSM_FAILURE_PARAM, default="none"))
    assert loop.current_failure_id() == expected


def _worker_line(capsys, monkeypatch, task_id, iteration, failure_id):
    """What the real worker prints for task_resumed (then read back like CloudWatch exports)."""
    monkeypatch.setenv("RUN_ID", "recovery")
    worker = Worker(StateStoreView(InMemoryStore()), LocalQueue())
    session = mock.Mock(version=3, lease=mock.Mock(epoch=1))
    with mock.patch.object(loop, "current_failure_id", return_value=failure_id):
        worker._resumed({"taskId": task_id}, iteration, session, object(), {"previousRegion": "us-east-1"})
    line = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert line["eventType"] == "task_resumed" and line["region"] == "us-west-2"
    line["timestamp"] = "2026-11-22T12:00:12.000+00:00"  # the fixture's resume time
    return line


@pytest.mark.parametrize("failure_id, iterations, correlation", [
    ("f1", 2, "explicit"),                    # failureId from SSM (fail_region.sh)
    (None, 2, "inferred_task_region_window"),  # no ID: #105 infers it; missing is unknown, not zero
])
def test_work_lost_counts_with_the_workers_real_event(tmp_path, capsys, monkeypatch,
                                                       failure_id, iterations, correlation):
    """The hand-calculated recovery fixture, with its hand-written task_resumed lines replaced
    by the worker's own output: work lost is 2 iterations either way. With the failureId the
    match is explicit; without it metrics.py (#105) infers it from task, region and time."""
    monkeypatch.setenv("AWS_REGION", "us-west-2")
    lines = [json.loads(l) for l in (FIXTURES / "recovery.jsonl").read_text().splitlines() if l.strip()]
    kept = [e for e in lines if e.get("eventType") != "task_resumed"]
    ours = [_worker_line(capsys, monkeypatch, "t2", 0, failure_id),
            _worker_line(capsys, monkeypatch, "t1", 1, failure_id)]
    path = tmp_path / "events.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in kept + ours))
    events, issues = read_events([path])
    assert not issues
    work = calculate(events, ())["runs"]["recovery"]["metrics"]["work_lost"]["value"]
    assert work["iterations"] == iterations
    resumed = [e for e in correlate_recoveries(events) if e["eventType"] == "task_resumed"]
    assert {e["details"]["failureCorrelation"] for e in resumed} == {correlation}
    assert {e["details"]["failureId"] for e in resumed} == {"f1"}
