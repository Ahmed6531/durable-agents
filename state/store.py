"""StateStore interface: the only way the agent loop and the service touch durable state.

All timestamps are integer epoch milliseconds supplied by the store's clock, so tests can
inject a fake clock and both implementations compare times the same way.
"""
from __future__ import annotations

import abc
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

# Task statuses
NEW, RUNNING, DONE, FAILED = "NEW", "RUNNING", "DONE", "FAILED"
STATUSES = (NEW, RUNNING, DONE, FAILED)

# Lease defaults (proposed for the contracts meeting)
LEASE_MS = 30_000          # how long a claim is valid
RENEW_EVERY_MS = 10_000    # owner renews this often (once per iteration at least)
TAKEOVER_MARGIN_MS = 15_000  # another worker may take over only after expiry + margin
# Cross-region takeover (T33). A lease whose ownerRegion differs from the claimer's region may
# be taken over only after expiry + this margin. Global Tables replicate asynchronously, so the
# claimer's copy of the lease can be older than the owner's (renewals not yet replicated). The
# extra wait must exceed the worst replication lag plus clock skew between instances.
# T26 measured at most ~1.3 s (20 runs, docs/replication.md); 30 s is kept on purpose for
# the unmeasured tail and clock skew. Override with STATE_CROSS_REGION_MARGIN_MS.
CROSS_REGION_MARGIN_MS = 30_000


# ---------- exceptions ----------
class StateStoreError(Exception):
    """Base class for store errors."""


class VersionConflict(StateStoreError):
    """The stored version is not the one the caller expected."""


class LeaseHeld(StateStoreError):
    """Another owner holds a valid lease (or the caller no longer owns it)."""


class AlreadyExists(StateStoreError):
    """A write-once record (task, intent, effect, outbox) already exists."""


class TaskNotFound(StateStoreError):
    """No task with this id."""


# ---------- records ----------
@dataclass
class Task:
    task_id: str
    ticket_text: str
    status: str = NEW
    owner_region: Optional[str] = None
    iteration: int = 0
    version: int = 0
    lease_owner: Optional[str] = None
    lease_expires_at: Optional[int] = None
    lease_epoch: int = 0          # +1 on every takeover by a different owner
    created_at: int = 0
    updated_at: int = 0


@dataclass
class Checkpoint:
    task_id: str
    iteration: int
    history: list[dict[str, Any]] = field(default_factory=list)  # [{thought, action, observation}]
    last_result: Any = None
    version: int = 0


@dataclass
class Lease:
    task_id: str
    owner: str
    region: str
    expires_at: int
    epoch: int


def system_clock_ms() -> int:
    return int(time.time() * 1000)


# ---------- interface ----------
class StateStore(abc.ABC):
    def __init__(
        self,
        clock: Callable[[], int] = system_clock_ms,
        lease_ms: int = LEASE_MS,
        takeover_margin_ms: int = TAKEOVER_MARGIN_MS,
        cross_region_margin_ms: Optional[int] = None,
    ):
        self.clock = clock
        self.lease_ms = lease_ms
        self.takeover_margin_ms = takeover_margin_ms
        if cross_region_margin_ms is None:
            cross_region_margin_ms = int(os.environ.get("STATE_CROSS_REGION_MARGIN_MS",
                                                        CROSS_REGION_MARGIN_MS))
        if cross_region_margin_ms < takeover_margin_ms:
            raise ValueError("cross_region_margin_ms must be >= takeover_margin_ms")
        self.cross_region_margin_ms = cross_region_margin_ms

    # tasks
    @abc.abstractmethod
    def create_task(self, task_id: str, ticket_text: str) -> Task:
        """Create a NEW task. Raises AlreadyExists."""

    @abc.abstractmethod
    def get_task(self, task_id: str) -> Optional[Task]:
        """Return the task or None."""

    @abc.abstractmethod
    def set_status(self, task_id: str, status: str, expected_version: int,
                   *, lease_owner: Optional[str] = None, lease_epoch: Optional[int] = None) -> int:
        """Change status if version matches. Returns new version.
        Optional lease_owner/lease_epoch must both be supplied; reject lost/expired
        leases atomically with the write. Raises VersionConflict, TaskNotFound, LeaseHeld."""

    # checkpoints
    @abc.abstractmethod
    def save_checkpoint(self, checkpoint: Checkpoint, expected_version: int,
                        *, lease_owner: Optional[str] = None, lease_epoch: Optional[int] = None) -> int:
        """Write checkpoint and bump task version/iteration atomically, only if the task's
        version equals expected_version. Optional lease_owner/lease_epoch also
        guard the task update atomically. Returns new version.
        Raises VersionConflict, TaskNotFound, LeaseHeld."""

    @abc.abstractmethod
    def get_checkpoint(self, task_id: str) -> Optional[Checkpoint]:
        """Latest checkpoint or None."""

    # intent / effect (write once per task+iteration)
    @abc.abstractmethod
    def record_intent(self, task_id: str, iteration: int, data: dict) -> None:
        """Raises AlreadyExists."""

    @abc.abstractmethod
    def get_intent(self, task_id: str, iteration: int) -> Optional[dict]:
        ...

    @abc.abstractmethod
    def record_effect(self, task_id: str, iteration: int, data: dict) -> None:
        """Raises AlreadyExists."""

    @abc.abstractmethod
    def get_effect(self, task_id: str, iteration: int) -> Optional[dict]:
        ...

    # leases
    @abc.abstractmethod
    def claim_lease(self, task_id: str, owner: str, region: str) -> Lease:
        """Grant if free, already ours, or expired for longer than the takeover margin.
        The margin is cross_region_margin_ms when `region` differs from the task's
        ownerRegion, takeover_margin_ms otherwise (see margin_for).
        Raises LeaseHeld, TaskNotFound."""

    @abc.abstractmethod
    def renew_lease(self, task_id: str, owner: str) -> Lease:
        """Extend our unexpired lease. Raises LeaseHeld if ownership/expiry is invalid."""

    @abc.abstractmethod
    def release_lease(self, task_id: str, owner: str) -> None:
        """Drop our lease. Raises LeaseHeld if we do not own it."""

    def check_lease(self, task_id: str, owner: str) -> bool:
        """Call before every tool call: True only if we own an unexpired lease."""
        t = self.get_task(task_id)
        return bool(t and t.lease_owner == owner and t.lease_expires_at is not None
                    and self.clock() < t.lease_expires_at)

    # recovery
    @abc.abstractmethod
    def find_recoverable(self, region: Optional[str] = None) -> list[Task]:
        """RUNNING tasks with no lease or a lease expired for longer than the takeover margin.
        Pass the caller's region to apply the cross-region margin to tasks owned elsewhere,
        so the list matches what claim_lease(..., region) will grant. Without it, the
        same-region margin is used for every task (claim_lease still enforces the rule)."""

    @abc.abstractmethod
    def find_stale_new(self, older_than_ms: int) -> list[Task]:
        """NEW tasks not updated for at least `older_than_ms` (T36). Such a task's first queue
        message was lost, e.g. with region A's queue. Discovery only, from the status index:
        the caller still claims the lease before re-enqueueing."""

    # outbox (written once per idempotency key)
    @abc.abstractmethod
    def put_outbox(self, idempotency_key: str, record: dict) -> None:
        """Raises AlreadyExists."""

    @abc.abstractmethod
    def get_outbox(self, idempotency_key: str) -> Optional[dict]:
        ...

    @abc.abstractmethod
    def list_outbox(self) -> list[dict]:
        ...

    # helper shared by implementations
    @staticmethod
    def _validate_guard(lease_owner, lease_epoch):
        if (lease_owner is None) != (lease_epoch is None):
            raise ValueError("Supply both lease_owner and lease_epoch, or neither")

    def _guard_lease(self, task, lease_owner, lease_epoch, now):
        self._validate_guard(lease_owner, lease_epoch)
        if lease_owner is not None and (
            task.lease_owner != lease_owner or task.lease_epoch != lease_epoch
            or task.lease_expires_at is None or task.lease_expires_at <= now
        ):
            raise LeaseHeld(f"{task.task_id}: lease lost or expired")

    def margin_for(self, t: Task, region: Optional[str]) -> int:
        """Takeover margin for a claimer in `region` (None means same-region rules)."""
        cross = region is not None and t.owner_region is not None and region != t.owner_region
        return self.cross_region_margin_ms if cross else self.takeover_margin_ms

    def _takeover_allowed(self, t: Task, owner: str, now: int,
                          region: Optional[str] = None) -> bool:
        if t.lease_owner is None or t.lease_owner == owner:
            return True
        return (t.lease_expires_at is not None
                and now >= t.lease_expires_at + self.margin_for(t, region))
