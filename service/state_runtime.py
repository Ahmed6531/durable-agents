"""Ram's state adapter for Mazen's worker; no HTTP, queue or agent policy here."""
from __future__ import annotations

import os
import uuid
from contextlib import contextmanager

from state import DONE, FAILED, NEW, RUNNING, Checkpoint, InMemoryStore
from state import LeaseHeld, TaskNotFound, VersionConflict


def build_state_store(backend=None):
    """Call once at service startup; inject the same store into all workers."""
    backend = backend or os.environ.get("STATE_BACKEND", "dynamo")
    if backend == "memory":
        return InMemoryStore()
    if backend == "dynamo":
        from state.dynamo_store import DynamoStore
        return DynamoStore()
    raise ValueError(f"Unknown STATE_BACKEND: {backend}")


class TaskSession:
    """A single delivery's lease and checkpoint version.

    Owner tokens are unique per delivery, even when two threads share a worker ID.
    The caller renews at each iteration. A slow iteration that outlives the lease
    must stop; a background heartbeat remains Mazen's later Day 6 work.
    """
    def __init__(self, store, task_id, owner, lease, version):
        self.store, self.task_id, self.owner = store, task_id, owner
        self.lease, self.version = lease, version
        self.closed = False

    def _guard(self):
        return {"lease_owner": self.owner, "lease_epoch": self.lease.epoch}

    def assert_lease(self):
        if self.closed:
            raise LeaseHeld(f"{self.task_id}: session closed")
        task = self.store.get_task(self.task_id)
        if task is None:
            raise TaskNotFound(self.task_id)
        self.store._guard_lease(task, self.owner, self.lease.epoch, self.store.clock())
        if task.status != RUNNING:
            raise LeaseHeld(f"{self.task_id}: task is no longer RUNNING")
        if task.version != self.version:
            raise VersionConflict(f"{self.task_id}: another writer advanced the version")
        return task

    def begin_iteration(self):
        self.assert_lease()
        self.lease = self.store.renew_lease(self.task_id, self.owner)
        return self.store.get_checkpoint(self.task_id)

    def call_tool(self, tool_call, *args, **kwargs):
        """The agent must route EVERY external tool invocation through this."""
        self.assert_lease()
        return tool_call(*args, **kwargs)

    def checkpoint(self, iteration, history, last_result=None):
        if self.closed:
            raise LeaseHeld(f"{self.task_id}: session closed")
        # Version and lease owner/epoch/expiry are checked in the same store write.
        self.version = self.store.save_checkpoint(
            Checkpoint(self.task_id, iteration, history, last_result),
            self.version, **self._guard())
        return self.version

    def finish(self, status=DONE):
        if status not in (DONE, FAILED):
            raise ValueError("finish requires DONE or FAILED")
        if self.closed:
            raise LeaseHeld(f"{self.task_id}: session closed")
        self.version = self.store.set_status(
            self.task_id, status, self.version, **self._guard())
        self.close()

    def close(self):
        if not self.closed:
            try:
                self.store.release_lease(self.task_id, self.owner)
            except LeaseHeld:
                pass  # A newer owner must keep its lease.
            finally:
                self.closed = True


class WorkerState:
    def __init__(self, store, region, worker_id):
        self.store, self.region, self.worker_id = store, region, worker_id

    def claim(self, task_id):
        task = self.store.get_task(task_id)
        if task is None:
            raise TaskNotFound(task_id)
        if task.status in (DONE, FAILED):
            return None
        owner = f"{self.worker_id}:{uuid.uuid4().hex}"
        lease = self.store.claim_lease(task_id, owner, self.region)
        try:
            task = self.store.get_task(task_id)
            if task.status in (DONE, FAILED):
                self.store.release_lease(task_id, owner)
                return None
            version = task.version
            if task.status == NEW:
                version = self.store.set_status(
                    task_id, RUNNING, version, lease_owner=owner, lease_epoch=lease.epoch)
            return TaskSession(self.store, task_id, owner, lease, version)
        except Exception:
            try:
                self.store.release_lease(task_id, owner)
            except LeaseHeld:
                pass
            raise

    @contextmanager
    def task(self, task_id):
        session = self.claim(task_id)
        try:
            yield session
        finally:
            if session is not None:
                session.close()
