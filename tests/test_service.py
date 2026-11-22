import time

from fastapi.testclient import TestClient

from service.app import create_app
from service.queue import LocalQueue
from service.store import MemoryStore
from service.worker import Worker


def wait_for_status(client, task_id, status, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f"/tasks/{task_id}").json()
        if body["status"] == status:
            return body
        time.sleep(0.05)
    raise AssertionError(f"task {task_id} did not reach {status}: {body}")


def test_health():
    with TestClient(create_app()) as client:
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["ok"] is True


def test_task_reaches_done(monkeypatch):
    monkeypatch.setenv("PLACEHOLDER_STEP_SECONDS", "0.01")
    with TestClient(create_app()) as client:
        r = client.post("/tasks", json={"ticketText": "refund $40 for order 123"})
        assert r.status_code == 202
        task_id = r.json()["taskId"]
        done = wait_for_status(client, task_id, "DONE")
        assert done["iteration"] == 1
        counts = client.get("/status").json()["counts"]
        assert counts["DONE"] == 1


def test_multi_step_task(monkeypatch):
    monkeypatch.setenv("PLACEHOLDER_STEP_SECONDS", "0.01")
    monkeypatch.setenv("PLACEHOLDER_STEPS", "3")
    with TestClient(create_app()) as client:
        task_id = client.post("/tasks", json={"ticketText": "dispute"}).json()["taskId"]
        assert wait_for_status(client, task_id, "DONE")["iteration"] == 3


def test_validation_and_404():
    with TestClient(create_app(start_worker=False)) as client:
        assert client.post("/tasks", json={}).status_code == 422
        assert client.post("/tasks", json={"ticketText": ""}).status_code == 422
        assert client.get("/tasks/nope").status_code == 404


def test_queue_message_reappears_after_visibility_timeout():
    q = LocalQueue(visibility_timeout=0.2)
    q.send({"taskId": "t1", "iteration": 0})
    first = q.receive()
    assert len(first) == 1
    assert q.receive() == []          # hidden while in flight
    time.sleep(0.25)                  # worker "crashed" and never deleted it
    again = q.receive()
    assert again and again[0][1] == {"taskId": "t1", "iteration": 0}
    q.delete(again[0][0])
    time.sleep(0.25)
    assert q.receive() == []          # deleted for good


def test_crashed_iteration_is_retried():
    store, q = MemoryStore(), LocalQueue(visibility_timeout=0.1)
    calls = []

    def flaky_step(task, iteration):
        calls.append(iteration)
        if len(calls) == 1:
            raise RuntimeError("simulated crash")
        return "final"

    store.create_task({"taskId": "t1", "status": "NEW", "iteration": 0})
    q.send({"taskId": "t1", "iteration": 0})
    w = Worker(store, q, step=flaky_step)
    w.process(*q.receive()[0])          # fails, message not deleted
    assert store.get_task("t1")["status"] == "RUNNING"
    time.sleep(0.15)
    w.process(*q.receive()[0])          # retried after the visibility timeout
    assert store.get_task("t1")["status"] == "DONE"
    assert calls == [0, 0]


def test_duplicate_message_for_finished_task_is_dropped():
    store, q = MemoryStore(), LocalQueue()
    store.create_task({"taskId": "t1", "status": "DONE", "iteration": 1})
    q.send({"taskId": "t1", "iteration": 0})
    Worker(store, q, step=lambda t, i: 1 / 0).process(*q.receive()[0])
    assert q.stats() == {"ready": 0, "inFlight": 0}
