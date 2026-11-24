"""T37: submitting a task works on whichever region answers.

Two service instances share one table (the Global Table) and each has its own queue,
as in AWS. A client that submitted to A and retries on B (A died before answering) gets
the existing task back instead of a 409, and B finishes it via the recovery job (#36).
"""
from fastapi.testclient import TestClient

from service.app import create_app
from service.queue import LocalQueue
from service.recovery import RecoveryJob
from state import InMemoryStore

TICKET = "Please refund the $45.00 I paid for the headphones in order ORD-1001."


class Clock:
    def __init__(self):
        self.ms = 1_000_000

    def __call__(self):
        return self.ms


def drain(app, queue):
    for _ in range(20):
        got = queue.receive(max_messages=1, wait_seconds=0)
        if not got:
            return
        app.state.worker.process(*got[0])


def test_retry_on_b_returns_the_task_and_b_finishes_it(monkeypatch):
    monkeypatch.setenv("MODEL_MODE", "stub")
    monkeypatch.setenv("AWS_REGION", "us-west-2")  # the workers below run in B
    clock = Clock()
    state = InMemoryStore(clock=clock)
    queue_a, queue_b = LocalQueue(), LocalQueue()
    app_a = create_app(store=state, queue=queue_a, start_worker=False)
    app_b = create_app(store=state, queue=queue_b, start_worker=False)
    with TestClient(app_a) as a, TestClient(app_b) as b:
        assert a.post("/tasks", json={"taskId": "s1-x-01", "ticketText": TICKET}).status_code == 202
        # A dies with the first message still in its queue; the client retries on B.
        retry = b.post("/tasks", json={"taskId": "s1-x-01", "ticketText": TICKET})
        assert retry.status_code == 200
        assert retry.json()["alreadyExisted"] is True and retry.json()["status"] == "NEW"
        assert queue_b.receive(max_messages=10, wait_seconds=0) == []  # B does not race A on iteration 0

        # A different ticket under the same ID is still a conflict.
        assert b.post("/tasks", json={"taskId": "s1-x-01", "ticketText": "other"}).status_code == 409

        # B's recovery job finds the NEW task after the quiet period and B finishes it.
        job_b = RecoveryJob(state, queue_b, "us-west-2", "i-b", quiet_ms=90_000)
        assert job_b.scan_once() == []
        clock.ms += 90_000
        assert job_b.scan_once() == ["s1-x-01"]
        drain(app_b, queue_b)
        done = b.get("/tasks/s1-x-01").json()
        assert done["status"] == "DONE" and done["ownerRegion"] == "us-west-2"

        # A retry after the task finished reports it as DONE, still not re-run.
        late = b.post("/tasks", json={"taskId": "s1-x-01", "ticketText": TICKET})
        assert late.status_code == 200 and late.json()["status"] == "DONE"
        assert queue_b.receive(max_messages=10, wait_seconds=0) == []


def test_region_health_reports_the_setup(monkeypatch):
    for setup, shown in ((None, "B"), ("a", "A"), ("C", "C")):
        if setup is None:
            monkeypatch.delenv("SETUP", raising=False)
        else:
            monkeypatch.setenv("SETUP", setup)
        app = create_app(store=InMemoryStore(), queue=LocalQueue(), start_worker=False)
        with TestClient(app) as client:
            assert client.get("/region-health").json()["setup"] == shown
