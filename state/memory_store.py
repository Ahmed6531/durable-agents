"""In-memory StateStore for local development and tests. Same rules as the DynamoDB version."""
from __future__ import annotations

import copy
import threading
from typing import Optional

from .store import (NEW, RUNNING, STATUSES, AlreadyExists, Checkpoint, Lease, LeaseHeld,
                    StateStore, Task, TaskNotFound, VersionConflict)


class InMemoryStore(StateStore):
    def __init__(self, **kw):
        super().__init__(**kw)
        self._lock = threading.Lock()
        self._tasks: dict[str, Task] = {}
        self._checkpoints: dict[str, Checkpoint] = {}
        self._intents: dict[tuple[str, int], dict] = {}
        self._effects: dict[tuple[str, int], dict] = {}
        self._outbox: dict[str, dict] = {}

    def _task(self, task_id: str) -> Task:
        t = self._tasks.get(task_id)
        if t is None:
            raise TaskNotFound(task_id)
        return t

    # tasks
    def create_task(self, task_id, ticket_text):
        with self._lock:
            if task_id in self._tasks:
                raise AlreadyExists(task_id)
            now = self.clock()
            t = Task(task_id, ticket_text, created_at=now, updated_at=now)
            self._tasks[task_id] = t
            return copy.deepcopy(t)

    def get_task(self, task_id):
        with self._lock:
            t = self._tasks.get(task_id)
            return copy.deepcopy(t) if t else None

    def set_status(self, task_id, status, expected_version, *, lease_owner=None, lease_epoch=None):
        if status not in STATUSES:
            raise ValueError(status)
        with self._lock:
            t = self._task(task_id)
            self._guard_lease(t, lease_owner, lease_epoch, self.clock())
            if t.version != expected_version:
                raise VersionConflict(f"{task_id}: stored {t.version}, expected {expected_version}")
            t.status, t.version, t.updated_at = status, t.version + 1, self.clock()
            return t.version

    # checkpoints
    def save_checkpoint(self, checkpoint, expected_version, *, lease_owner=None, lease_epoch=None):
        with self._lock:
            t = self._task(checkpoint.task_id)
            self._guard_lease(t, lease_owner, lease_epoch, self.clock())
            if t.version != expected_version:
                raise VersionConflict(f"{t.task_id}: stored {t.version}, expected {expected_version}")
            t.version += 1
            t.iteration = checkpoint.iteration
            t.updated_at = self.clock()
            cp = copy.deepcopy(checkpoint)
            cp.version = t.version
            self._checkpoints[t.task_id] = cp
            return t.version

    def get_checkpoint(self, task_id):
        with self._lock:
            cp = self._checkpoints.get(task_id)
            return copy.deepcopy(cp) if cp else None

    # intent / effect
    def _write_once(self, table, key, data):
        with self._lock:
            if key in table:
                raise AlreadyExists(str(key))
            table[key] = copy.deepcopy(data)

    def record_intent(self, task_id, iteration, data):
        self._write_once(self._intents, (task_id, iteration), data)

    def get_intent(self, task_id, iteration):
        with self._lock:
            return copy.deepcopy(self._intents.get((task_id, iteration)))

    def record_effect(self, task_id, iteration, data):
        self._write_once(self._effects, (task_id, iteration), data)

    def get_effect(self, task_id, iteration):
        with self._lock:
            return copy.deepcopy(self._effects.get((task_id, iteration)))

    # leases
    def claim_lease(self, task_id, owner, region):
        with self._lock:
            t = self._task(task_id)
            now = self.clock()
            if not self._takeover_allowed(t, owner, now, region):
                raise LeaseHeld(f"{task_id} held by {t.lease_owner} until {t.lease_expires_at}")
            if t.lease_owner not in (None, owner):
                t.lease_epoch += 1
            t.lease_owner, t.owner_region = owner, region
            t.lease_expires_at = now + self.lease_ms
            t.updated_at = now
            return Lease(task_id, owner, region, t.lease_expires_at, t.lease_epoch)

    def renew_lease(self, task_id, owner):
        with self._lock:
            t = self._task(task_id)
            now = self.clock()
            if t.lease_owner != owner or t.lease_expires_at is None or t.lease_expires_at <= now:
                raise LeaseHeld(f"{task_id} now owned by {t.lease_owner}")
            t.lease_expires_at, t.updated_at = now + self.lease_ms, now
            return Lease(task_id, owner, t.owner_region, t.lease_expires_at, t.lease_epoch)

    def release_lease(self, task_id, owner):
        with self._lock:
            t = self._task(task_id)
            if t.lease_owner != owner:
                raise LeaseHeld(f"{task_id} owned by {t.lease_owner}")
            t.lease_owner = t.lease_expires_at = None
            t.updated_at = self.clock()

    # recovery
    def find_recoverable(self, region=None):
        with self._lock:
            now = self.clock()
            return [copy.deepcopy(t) for t in self._tasks.values()
                    if t.status == RUNNING
                    and self._takeover_allowed(t, "\0recovery", now, region)]

    def find_stale_new(self, older_than_ms):
        with self._lock:
            cutoff = self.clock() - older_than_ms
            return [copy.deepcopy(t) for t in self._tasks.values()
                    if t.status == NEW and (t.updated_at or 0) <= cutoff]

    # outbox
    def put_outbox(self, idempotency_key, record):
        self._write_once(self._outbox, idempotency_key, record)

    def get_outbox(self, idempotency_key):
        with self._lock:
            return copy.deepcopy(self._outbox.get(idempotency_key))

    def list_outbox(self):
        with self._lock:
            return [dict(copy.deepcopy(v), idempotencyKey=k) for k, v in self._outbox.items()]
