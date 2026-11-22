import pytest
from fastapi.testclient import TestClient

from service.app import create_app
from state import InMemoryStore


@pytest.mark.parametrize("backend", ["memory", "dynamo"])
def test_outbox_returns_store_items_and_can_filter_by_task(backend):
    if backend == "memory":
        check_outbox(InMemoryStore())
        return

    import boto3
    from moto import mock_aws
    from state.dynamo_store import DynamoStore, create_local_table

    with mock_aws():
        db = boto3.client("dynamodb", region_name="us-east-1")
        create_local_table(db, "outbox_test")
        check_outbox(DynamoStore(table_name="outbox_test", client=db))


def check_outbox(store):
    with TestClient(create_app(store=store, start_worker=False)) as client:
        assert client.get("/outbox").json() == {"count": 0, "items": []}
        records = []
        for task_id in ("t-one", "t-two"):
            key = f"{task_id}#0#notify_customer"
            payload = {
                "key": key, "taskId": task_id, "iteration": 0, "tool": "notify_customer",
                "args": {"message": "test"}, "result": {"ok": True},
                "region": "us-east-1", "createdAt": 1000,
            }
            store.put_outbox(key, payload)
            records.append(dict(payload, idempotencyKey=key))

        response = client.get("/outbox")
        assert response.status_code == 200
        assert response.json()["count"] == 2
        assert sorted(response.json()["items"], key=lambda item: item["taskId"]) == records
        assert client.get("/outbox", params={"taskId": "t-one"}).json() == {
            "count": 1, "items": records[:1],
        }
        assert client.get("/outbox", params={"taskId": "missing"}).json() == {
            "count": 0, "items": [],
        }
