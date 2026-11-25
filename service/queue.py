"""Work queue interface, a local implementation and an SQS implementation.

The service only calls send / receive / delete / extend, so the local queue
(laptop) and the SQS queue (EC2) are interchangeable. make_queue() picks one.

Message body (contract): {"taskId": str, "iteration": int}, plus an optional "recovered":
{"previousRegion", "previousStatus", "recoveredBy"} on messages the recovery job sends (#36/T41);
the worker emits task_resumed for those and otherwise ignores the field.

Both implementations behave the same way where it matters for crash recovery:
a received message is hidden, not removed, for the visibility timeout. If the
worker never calls delete (because it crashed), the message becomes visible
again and another worker can take it. extend() pushes the deadline back while
a slow step is still running.
"""

import json
import logging
import os
import threading
import time
import uuid

log = logging.getLogger("queue")


class Queue:
    default_wait = 1.0          # seconds a worker waits in receive()
    visibility_timeout = 60.0   # seconds a received message stays hidden

    def send(self, message: dict) -> None:
        raise NotImplementedError

    def receive(self, max_messages: int = 1, wait_seconds: float = 0) -> list:
        """Return a list of (receipt_handle, message) pairs."""
        raise NotImplementedError

    def delete(self, receipt_handle: str) -> None:
        raise NotImplementedError

    def extend(self, receipt_handle: str, seconds: float) -> None:
        """Keep a message hidden for `seconds` more, counted from now."""


class LocalQueue(Queue):
    def __init__(self, visibility_timeout: float = 60.0):
        self.visibility_timeout = visibility_timeout
        self._ready = []        # messages waiting to be received
        self._in_flight = {}    # handle -> (message, time it becomes visible again)
        self._cond = threading.Condition()

    def send(self, message):
        with self._cond:
            self._ready.append(dict(message))
            self._cond.notify()

    def _requeue_expired(self, now):
        for handle, (message, visible_at) in list(self._in_flight.items()):
            if visible_at <= now:
                del self._in_flight[handle]
                self._ready.append(message)

    def receive(self, max_messages=1, wait_seconds=0):
        deadline = time.time() + wait_seconds
        with self._cond:
            while True:
                now = time.time()
                self._requeue_expired(now)
                if self._ready or now >= deadline:
                    break
                # long polling: wait for a send, but wake up for expiring messages too
                self._cond.wait(timeout=min(0.5, deadline - now))
            out = []
            while self._ready and len(out) < max_messages:
                message = self._ready.pop(0)
                handle = uuid.uuid4().hex
                self._in_flight[handle] = (message, now + self.visibility_timeout)
                out.append((handle, dict(message)))
            return out

    def delete(self, receipt_handle):
        with self._cond:
            self._in_flight.pop(receipt_handle, None)

    def extend(self, receipt_handle, seconds):
        with self._cond:
            if receipt_handle in self._in_flight:
                message, _ = self._in_flight[receipt_handle]
                self._in_flight[receipt_handle] = (message, time.time() + seconds)

    def stats(self):
        with self._cond:
            return {"ready": len(self._ready), "inFlight": len(self._in_flight)}


class SqsQueue(Queue):
    """Amazon SQS. Visibility timeout and dead-letter queue are set on the
    queue itself (Terraform); `visibility_timeout` here must match it, because
    the worker uses it to decide how often to call extend()."""

    default_wait = 20.0   # SQS long polling maximum

    def __init__(self, queue_url, region, visibility_timeout=60.0, client=None):
        import boto3  # imported here so the laptop setup does not need AWS settings

        self.url = queue_url
        self.visibility_timeout = visibility_timeout
        self.sqs = client or boto3.client("sqs", region_name=region)

    def send(self, message):
        self.sqs.send_message(QueueUrl=self.url, MessageBody=json.dumps(message))

    def receive(self, max_messages=1, wait_seconds=20):
        response = self.sqs.receive_message(
            QueueUrl=self.url,
            MaxNumberOfMessages=max(1, min(int(max_messages), 10)),
            WaitTimeSeconds=max(0, min(int(wait_seconds), 20)),
        )
        return [(m["ReceiptHandle"], json.loads(m["Body"])) for m in response.get("Messages", [])]

    def delete(self, receipt_handle):
        self.sqs.delete_message(QueueUrl=self.url, ReceiptHandle=receipt_handle)

    def extend(self, receipt_handle, seconds):
        from botocore.exceptions import ClientError

        try:
            self.sqs.change_message_visibility(
                QueueUrl=self.url, ReceiptHandle=receipt_handle,
                VisibilityTimeout=int(min(seconds, 43200)),  # SQS maximum is 12 hours
            )
        except ClientError as err:
            # e.g. the message was already deleted or its receipt expired
            log.warning("could not extend visibility: %s", err)


def make_queue(env=os.environ):
    """SQS when QUEUE_URL is set (EC2), otherwise the local queue (laptop)."""
    visibility_timeout = float(env.get("VISIBILITY_TIMEOUT", "60"))
    queue_url = env.get("QUEUE_URL", "").strip()
    if queue_url:
        return SqsQueue(queue_url, env.get("REGION", "us-east-1"), visibility_timeout)
    return LocalQueue(visibility_timeout)
