from fastapi.testclient import TestClient

from service.app import create_app
from service.queue import LocalQueue
from state import InMemoryStore


def test_refund_reaches_done_without_overwriting_agent_checkpoint(monkeypatch):
    monkeypatch.setenv("TOOL_CLIENT", "local")
    monkeypatch.setenv("MODEL_MODE", "stub")
    state = InMemoryStore()
    queue = LocalQueue()
    app = create_app(store=state, queue=queue, start_worker=False)
    with TestClient(app) as client:
        created = client.post("/tasks", json={
            "taskId": "runner-v0-01",
            "ticketText": "Please refund the $45.00 I paid for the headphones in order ORD-1001.",
        })
        assert created.status_code == 202
        task_id = created.json()["taskId"]
        assert task_id == "runner-v0-01"
        assert client.post("/tasks", json={"taskId": task_id, "ticketText": "Duplicate"}).status_code == 409
        for _ in range(12):
            if state.get_task(task_id).status == "DONE":
                break
            deliveries = queue.receive(max_messages=1, wait_seconds=0)
            assert len(deliveries) == 1
            app.state.worker.process(*deliveries[0])

        done = client.get(f"/tasks/{task_id}").json()
        assert done["status"] == "DONE"
        assert done["outcomeEvidenceComplete"] is True
        assert done["actualOutcome"] == {
            "finalAction": "refunded", "reason": "ok",
            "refund": {"orderId": "ORD-1001", "amount": 45.0}, "notified": True,
        }
        rows = client.get("/outbox", params={"taskId": task_id}).json()
        assert rows["count"] == 2
        assert sorted(item["tool"] for item in rows["items"]) == ["issue_refund", "notify_customer"]
        assert all("workerIteration" not in entry for entry in state.get_checkpoint(task_id).history)
