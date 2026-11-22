"""SqsQueue tests against a fake SQS (moto). No AWS account needed."""

import time

import boto3
import pytest
from moto import mock_aws

from service.queue import LocalQueue, SqsQueue, make_queue
from service.store import MemoryStore
from service.worker import Worker

REGION = "us-east-1"


@pytest.fixture
def sqs(monkeypatch):
    for key, value in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
                       "AWS_SESSION_TOKEN": "testing", "AWS_DEFAULT_REGION": REGION}.items():
        monkeypatch.setenv(key, value)
    with mock_aws():
        yield boto3.client("sqs", region_name=REGION)


def new_queue(sqs, visibility_timeout=1):
    url = sqs.create_queue(QueueName="agents-queue",
                           Attributes={"VisibilityTimeout": str(visibility_timeout)})["QueueUrl"]
    return SqsQueue(url, REGION, visibility_timeout=visibility_timeout, client=sqs)


def test_send_then_receive(sqs):
    q = new_queue(sqs)
    q.send({"taskId": "t1", "iteration": 0})
    [(handle, message)] = q.receive(wait_seconds=0)
    assert message == {"taskId": "t1", "iteration": 0}
    assert handle


def test_hidden_while_in_flight(sqs):
    q = new_queue(sqs, visibility_timeout=5)
    q.send({"taskId": "t1", "iteration": 0})
    assert len(q.receive(wait_seconds=0)) == 1
    assert q.receive(wait_seconds=0) == []


def test_not_deleted_comes_back(sqs):
    q = new_queue(sqs, visibility_timeout=1)
    q.send({"taskId": "t1", "iteration": 0})
    q.receive(wait_seconds=0)            # worker takes it, then "crashes"
    time.sleep(1.2)
    again = q.receive(wait_seconds=0)
    assert again and again[0][1] == {"taskId": "t1", "iteration": 0}


def test_deleted_is_gone(sqs):
    q = new_queue(sqs, visibility_timeout=1)
    q.send({"taskId": "t1", "iteration": 0})
    [(handle, _)] = q.receive(wait_seconds=0)
    q.delete(handle)
    time.sleep(1.2)
    assert q.receive(wait_seconds=0) == []


def test_extend_keeps_message_hidden(sqs):
    q = new_queue(sqs, visibility_timeout=1)
    q.send({"taskId": "t1", "iteration": 0})
    [(handle, _)] = q.receive(wait_seconds=0)
    q.extend(handle, 5)                  # "still working"
    time.sleep(1.2)                      # past the normal timeout
    assert q.receive(wait_seconds=0) == []


def test_extend_after_delete_does_not_crash(sqs):
    q = new_queue(sqs)
    q.send({"taskId": "t1", "iteration": 0})
    [(handle, _)] = q.receive(wait_seconds=0)
    q.delete(handle)
    q.extend(handle, 5)                  # logged, not raised


def test_worker_finishes_task_through_sqs(sqs):
    q, store = new_queue(sqs, visibility_timeout=5), MemoryStore()
    store.create_task({"taskId": "t1", "status": "NEW", "iteration": 0})
    q.send({"taskId": "t1", "iteration": 0})
    worker = Worker(store, q, step=lambda task, i: "final" if i == 2 else "continue", poll_wait=0)
    for _ in range(3):
        worker.process(*q.receive(wait_seconds=0)[0])
    assert store.get_task("t1")["status"] == "DONE"
    assert store.get_task("t1")["iteration"] == 3
    assert q.receive(wait_seconds=0) == []


def test_slow_step_is_not_picked_up_twice(sqs):
    """A step longer than the visibility timeout: the worker keeps the message hidden."""
    q, store = new_queue(sqs, visibility_timeout=1), MemoryStore()
    store.create_task({"taskId": "t1", "status": "NEW", "iteration": 0})
    q.send({"taskId": "t1", "iteration": 0})
    seen_by_other_worker = []

    def slow_step(task, iteration):
        time.sleep(1.6)                  # longer than the 1 s timeout
        seen_by_other_worker.extend(q.receive(wait_seconds=0))
        return "final"

    Worker(store, q, step=slow_step).process(*q.receive(wait_seconds=0)[0])
    assert seen_by_other_worker == []
    assert store.get_task("t1")["status"] == "DONE"


def test_local_queue_extend():
    q = LocalQueue(visibility_timeout=0.2)
    q.send({"taskId": "t1", "iteration": 0})
    [(handle, _)] = q.receive()
    q.extend(handle, 1)
    time.sleep(0.3)
    assert q.receive() == []


def test_make_queue_picks_the_right_one(sqs):
    assert isinstance(make_queue({}), LocalQueue)
    url = sqs.create_queue(QueueName="q")["QueueUrl"]
    chosen = make_queue({"QUEUE_URL": url, "REGION": REGION, "VISIBILITY_TIMEOUT": "45"})
    assert isinstance(chosen, SqsQueue)
    assert chosen.visibility_timeout == 45
