"""Conformance tests: every StateStore implementation must pass all of these.

DynamoDB runs only when DYNAMODB_ENDPOINT is set (e.g. http://localhost:8000 for DynamoDB Local).
"""
import os
import uuid

import pytest

from state import (DONE, RUNNING, AlreadyExists, Checkpoint, InMemoryStore, LeaseHeld,
                   TaskNotFound, VersionConflict)

LEASE, MARGIN = 30_000, 15_000


class FakeClock:
    def __init__(self, t=1_000_000):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, ms):
        self.t += ms


def _memory(clock):
    return InMemoryStore(clock=clock, lease_ms=LEASE, takeover_margin_ms=MARGIN)


def _dynamo(clock):
    endpoint = os.environ.get("DYNAMODB_ENDPOINT")
    if not endpoint:
        pytest.skip("DYNAMODB_ENDPOINT not set")
    boto3 = pytest.importorskip("boto3")
    from state.dynamo_store import DynamoStore, create_local_table
    client = boto3.client("dynamodb", endpoint_url=endpoint, region_name="us-east-1",
                          aws_access_key_id="local", aws_secret_access_key="local")
    name = f"agent_state_test_{uuid.uuid4().hex[:8]}"
    create_local_table(client, name)
    return DynamoStore(table_name=name, client=client, clock=clock,
                       lease_ms=LEASE, takeover_margin_ms=MARGIN)


@pytest.fixture(params=[_memory, _dynamo], ids=["memory", "dynamo"])
def env(request):
    clock = FakeClock()
    return request.param(clock), clock


# ---------- tasks ----------
def test_create_and_get_task(env):
    s, _ = env
    t = s.create_task("t1", "refund order 42")
    assert t.status == "NEW" and t.version == 0
    got = s.get_task("t1")
    assert got.ticket_text == "refund order 42" and got.iteration == 0


def test_create_twice_raises(env):
    s, _ = env
    s.create_task("t1", "x")
    with pytest.raises(AlreadyExists):
        s.create_task("t1", "x")


def test_missing_task(env):
    s, _ = env
    assert s.get_task("nope") is None
    with pytest.raises(TaskNotFound):
        s.set_status("nope", RUNNING, 0)
    with pytest.raises(TaskNotFound):
        s.claim_lease("nope", "w1", "A")


def test_set_status_version_conflict(env):
    s, _ = env
    s.create_task("t1", "x")
    assert s.set_status("t1", RUNNING, 0) == 1
    with pytest.raises(VersionConflict):
        s.set_status("t1", DONE, 0)          # stale version
    assert s.get_task("t1").status == RUNNING


# ---------- checkpoints ----------
def test_checkpoint_bumps_version_and_iteration(env):
    s, _ = env
    s.create_task("t1", "x")
    hist = [{"thought": "look up", "action": {"tool": "lookup_payment", "args": {"id": "p1"}},
             "observation": {"amount": 12.5}}]
    v = s.save_checkpoint(Checkpoint("t1", 1, hist, {"amount": 12.5}), expected_version=0)
    assert v == 1
    cp = s.get_checkpoint("t1")
    assert cp.history == hist and cp.last_result == {"amount": 12.5} and cp.version == 1
    t = s.get_task("t1")
    assert t.iteration == 1 and t.version == 1


def test_checkpoint_version_conflict_keeps_old(env):
    s, _ = env
    s.create_task("t1", "x")
    s.save_checkpoint(Checkpoint("t1", 1, [{"n": 1}]), 0)
    with pytest.raises(VersionConflict):
        s.save_checkpoint(Checkpoint("t1", 2, [{"n": 2}]), 0)   # two writers, one loses
    assert s.get_checkpoint("t1").history == [{"n": 1}]
    assert s.get_task("t1").iteration == 1


def test_checkpoint_missing_task(env):
    s, _ = env
    with pytest.raises(TaskNotFound):
        s.save_checkpoint(Checkpoint("ghost", 1), 0)


# ---------- intent / effect ----------
def test_intent_written_once(env):
    s, _ = env
    s.create_task("t1", "x")
    s.record_intent("t1", 3, {"tool": "issue_refund", "key": "t1#3"})
    with pytest.raises(AlreadyExists):
        s.record_intent("t1", 3, {"tool": "issue_refund", "key": "t1#3"})
    assert s.get_intent("t1", 3)["tool"] == "issue_refund"
    assert s.get_intent("t1", 4) is None
    s.record_intent("t1", 4, {"tool": "notify_customer"})   # different iteration is fine


def test_effect_written_once(env):
    s, _ = env
    s.create_task("t1", "x")
    s.record_effect("t1", 3, {"refundId": "r1"})
    with pytest.raises(AlreadyExists):
        s.record_effect("t1", 3, {"refundId": "r2"})
    assert s.get_effect("t1", 3) == {"refundId": "r1"}


def test_outbox_written_once(env):
    s, _ = env
    s.put_outbox("t1#3", {"tool": "issue_refund", "amount": 20})
    with pytest.raises(AlreadyExists):
        s.put_outbox("t1#3", {"tool": "issue_refund", "amount": 20})
    assert s.get_outbox("t1#3")["amount"] == 20
    assert [r["idempotencyKey"] for r in s.list_outbox()] == ["t1#3"]


# ---------- leases ----------
def test_lease_claim_and_held(env):
    s, _ = env
    s.create_task("t1", "x")
    lease = s.claim_lease("t1", "w1", "A")
    assert lease.owner == "w1" and lease.epoch == 0
    with pytest.raises(LeaseHeld):
        s.claim_lease("t1", "w2", "B")
    assert s.check_lease("t1", "w1") and not s.check_lease("t1", "w2")


def test_reclaim_by_same_owner(env):
    s, _ = env
    s.create_task("t1", "x")
    s.claim_lease("t1", "w1", "A")
    assert s.claim_lease("t1", "w1", "A").epoch == 0


def test_lease_expiry_needs_margin(env):
    s, clock = env
    s.create_task("t1", "x")
    s.claim_lease("t1", "w1", "A")
    clock.advance(LEASE + 1)                 # expired, but inside the safety margin
    assert not s.check_lease("t1", "w1")     # owner must not call tools now
    with pytest.raises(LeaseHeld):
        s.claim_lease("t1", "w2", "B")
    clock.advance(MARGIN)                    # past expiry + margin
    lease = s.claim_lease("t1", "w2", "B")
    assert lease.owner == "w2" and lease.epoch == 1
    t = s.get_task("t1")
    assert t.lease_owner == "w2" and t.owner_region == "B"


def test_old_owner_cannot_renew_after_takeover(env):
    s, clock = env
    s.create_task("t1", "x")
    s.claim_lease("t1", "w1", "A")
    clock.advance(LEASE + MARGIN)
    s.claim_lease("t1", "w2", "B")
    with pytest.raises(LeaseHeld):
        s.renew_lease("t1", "w1")
    with pytest.raises(LeaseHeld):
        s.release_lease("t1", "w1")
    assert not s.check_lease("t1", "w1")


def test_renew_extends_lease(env):
    s, clock = env
    s.create_task("t1", "x")
    s.claim_lease("t1", "w1", "A")
    clock.advance(LEASE - 1000)
    s.renew_lease("t1", "w1")
    clock.advance(LEASE - 1000)              # would have expired without renewal
    assert s.check_lease("t1", "w1")


def test_release_frees_lease(env):
    s, _ = env
    s.create_task("t1", "x")
    s.claim_lease("t1", "w1", "A")
    s.release_lease("t1", "w1")
    assert s.claim_lease("t1", "w2", "B").owner == "w2"


# ---------- recovery ----------
def test_find_recoverable(env):
    s, clock = env
    for tid in ("live", "dead", "done", "new"):
        s.create_task(tid, "x")
    for tid in ("live", "dead", "done"):
        s.set_status(tid, RUNNING, 0)
    s.set_status("done", DONE, 1)
    s.claim_lease("dead", "w1", "A")
    clock.advance(LEASE + MARGIN)
    s.claim_lease("live", "w2", "A")         # fresh lease
    ids = sorted(t.task_id for t in s.find_recoverable())
    assert ids == ["dead"]
