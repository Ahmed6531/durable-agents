"""Shared contract suite: memory, optional Moto/Local, and opt-in real AWS table.

AWS: STATE_TEST_TABLE + STATE_TEST_REGION. This NEVER creates/deletes a real
table. Each test writes UUID-prefixed keys and deletes only those exact keys.
Local: DYNAMODB_ENDPOINT. Moto: STATE_TEST_MOTO=1 plus requirements-state-dev.txt.
"""
import os
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor

from state import (DONE, NEW, RUNNING, AlreadyExists, Checkpoint, InMemoryStore,
                   LeaseHeld, TaskNotFound, VersionConflict)

LEASE, MARGIN = 30_000, 15_000


class FakeClock:
    def __init__(self, t=1_000_000):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, ms):
        self.t += ms


class StoreConformance:
    backend = "memory"

    def setUp(self):
        self.clock = FakeClock(int(time.time() * 1000)) if self.backend == "aws" else FakeClock()
        self.prefix = "ram-test-" + uuid.uuid4().hex
        self.tasks, self.outbox = set(), set()
        if self.backend == "memory":
            self.store = InMemoryStore(clock=self.clock)
            return
        import boto3
        from state.dynamo_store import DynamoStore, create_local_table
        self.mock = None
        self.local_created = False
        if self.backend == "moto":
            from moto import mock_aws
            self.mock = mock_aws()
            self.mock.start()
        local = self.backend in ("moto", "local")
        kwargs = {"region_name": os.environ.get("STATE_TEST_REGION", "us-east-1")}
        if local:
            kwargs.update(aws_access_key_id="local", aws_secret_access_key="local")
        if self.backend == "local":
            kwargs["endpoint_url"] = os.environ["DYNAMODB_ENDPOINT"]
        self.client = boto3.client("dynamodb", **kwargs)
        self.table = self.prefix if local else os.environ["STATE_TEST_TABLE"]
        self.addCleanup(self.cleanup_dynamo)
        if local:
            create_local_table(self.client, self.table)
            self.local_created = True
            self.client.get_waiter("table_exists").wait(TableName=self.table)
        self.store = DynamoStore(
            table_name=self.table, client=self.client, clock=self.clock,
            status_index=os.environ.get("STATE_STATUS_INDEX", "status-index"))

    def cleanup_dynamo(self):
        if self.backend in ("local", "moto"):
            try:
                if self.local_created:
                    self.client.delete_table(TableName=self.table)
            finally:
                if self.mock:
                    self.mock.stop()
            return
        # Shared AWS table: query only our exact task partitions, never Scan.
        from state.dynamo_store import _enc
        for tid in self.tasks:
            args = {"TableName": self.table,
                    "KeyConditionExpression": "PK = :pk",
                    "ExpressionAttributeValues": _enc({":pk": f"TASK#{tid}"}),
                    "ConsistentRead": True}
            while True:
                page = self.client.query(**args)
                for item in page.get("Items", []):
                    self.client.delete_item(TableName=self.table,
                                            Key={k: item[k] for k in ("PK", "SK")})
                if not page.get("LastEvaluatedKey"):
                    break
                args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        for key in self.outbox:
            self.client.delete_item(TableName=self.table,
                                    Key=_enc({"PK": f"OUTBOX#{key}", "SK": "OUTBOX"}))

    def tid(self, name="t1"):
        tid = f"{self.prefix}-{name}"
        self.tasks.add(tid)
        return tid

    def key(self, name="refund"):
        key = f"{self.prefix}#1#{name}"
        self.outbox.add(key)
        return key

    def create(self, name="t1"):
        tid = self.tid(name)
        self.store.create_task(tid, "refund payment p1")
        return tid

    def test_create_get_and_copy(self):
        tid = self.create()
        task = self.store.get_task(tid)
        self.assertEqual((task.status, task.version, task.iteration), (NEW, 0, 0))
        task.ticket_text = "changed locally"
        self.assertEqual(self.store.get_task(tid).ticket_text, "refund payment p1")

    def test_duplicate_and_missing(self):
        tid = self.create()
        with self.assertRaises(AlreadyExists):
            self.store.create_task(tid, "duplicate")
        missing = self.tid("missing")
        self.assertIsNone(self.store.get_task(missing))
        self.assertIsNone(self.store.get_checkpoint(missing))
        for call in (lambda: self.store.set_status(missing, RUNNING, 0),
                     lambda: self.store.claim_lease(missing, "w1", "A"),
                     lambda: self.store.save_checkpoint(Checkpoint(missing, 1), 0)):
            with self.assertRaises(TaskNotFound):
                call()

    def test_status_version(self):
        tid = self.create()
        self.assertEqual(self.store.set_status(tid, RUNNING, 0), 1)
        with self.assertRaises(VersionConflict):
            self.store.set_status(tid, DONE, 0)
        self.assertEqual(self.store.get_task(tid).status, RUNNING)
        with self.assertRaises(ValueError):
            self.store.set_status(tid, "invalid", 1)

    def test_checkpoint_is_atomic_and_preserves_floats(self):
        tid = self.create()
        history = [{"thought": "lookup", "action": {"tool": "lookup_payment"},
                    "observation": {"amount": 12.5}}]
        cp = Checkpoint(tid, 1, history, {"amount": 12.5})
        self.assertEqual(self.store.save_checkpoint(cp, 0), 1)
        saved = self.store.get_checkpoint(tid)
        self.assertEqual((saved.history, saved.last_result, saved.version),
                         (history, {"amount": 12.5}, 1))
        self.assertEqual((self.store.get_task(tid).iteration, self.store.get_task(tid).version), (1, 1))
        with self.assertRaises(VersionConflict):
            self.store.save_checkpoint(Checkpoint(tid, 2, [{"wrong": True}]), 0)
        self.assertEqual(self.store.get_checkpoint(tid).history, history)
        self.assertEqual(self.store.get_task(tid).iteration, 1)

    def test_intent_and_effect_are_write_once(self):
        tid = self.create()
        for write, read in ((self.store.record_intent, self.store.get_intent),
                            (self.store.record_effect, self.store.get_effect)):
            self.assertIsNone(read(tid, 3))
            write(tid, 3, {"amount": 12.5})
            with self.assertRaises(AlreadyExists):
                write(tid, 3, {"amount": 99})
            write(tid, 4, {"amount": 20})
            self.assertEqual(read(tid, 3), {"amount": 12.5})

    def test_outbox_write_once(self):
        key = self.key()
        self.store.put_outbox(key, {"amount": 20})
        with self.assertRaises(AlreadyExists):
            self.store.put_outbox(key, {"amount": 99})
        self.assertEqual(self.store.get_outbox(key), {"amount": 20})
        # Other teammates may have rows in the real table.
        ours = [r for r in self.store.list_outbox() if r["idempotencyKey"] == key]
        self.assertEqual(ours, [{"amount": 20, "idempotencyKey": key}])

    def test_lease_claim_reclaim_release(self):
        tid = self.create()
        lease = self.store.claim_lease(tid, "w1", "A")
        self.assertEqual((lease.owner, lease.epoch), ("w1", 0))
        self.assertEqual(self.store.claim_lease(tid, "w1", "A").epoch, 0)
        with self.assertRaises(LeaseHeld):
            self.store.claim_lease(tid, "w2", "B")
        self.assertTrue(self.store.check_lease(tid, "w1"))
        self.assertFalse(self.store.check_lease(tid, "w2"))
        with self.assertRaises(LeaseHeld):
            self.store.release_lease(tid, "w2")
        self.store.release_lease(tid, "w1")
        self.assertEqual(self.store.claim_lease(tid, "w2", "B").owner, "w2")

    def test_expiry_and_margin_boundary(self):
        tid = self.create()
        self.store.claim_lease(tid, "w1", "A")
        self.clock.advance(LEASE)
        self.assertFalse(self.store.check_lease(tid, "w1"))
        with self.assertRaises(LeaseHeld):
            self.store.renew_lease(tid, "w1")
        self.clock.advance(MARGIN - 1)
        with self.assertRaises(LeaseHeld):
            self.store.claim_lease(tid, "w2", "A")
        self.clock.advance(1)
        lease = self.store.claim_lease(tid, "w2", "A")
        self.assertEqual((lease.epoch, lease.region), (1, "A"))
        for call in (lambda: self.store.renew_lease(tid, "w1"),
                     lambda: self.store.release_lease(tid, "w1")):
            with self.assertRaises(LeaseHeld):
                call()

    # ---------- T33: cross-region failover rules ----------
    def recoverable(self, expected, region=None):
        """find_recoverable restricted to this test's tasks; polls because real GSIs lag."""
        deadline = time.monotonic() + 10
        while True:
            found = {t.task_id for t in self.store.find_recoverable(region=region)
                     if t.task_id.startswith(self.prefix)}
            if found == expected or time.monotonic() >= deadline:
                return found
            time.sleep(0.05)

    def test_cross_region_takeover_waits_for_cross_region_margin(self):
        tid = self.create()
        cross = self.store.cross_region_margin_ms
        self.assertGreater(cross, MARGIN)
        self.store.claim_lease(tid, "a1", "A")
        self.clock.advance(LEASE + MARGIN)  # enough for region A, not for region B
        with self.assertRaises(LeaseHeld):
            self.store.claim_lease(tid, "b1", "B")
        self.clock.advance(cross - MARGIN - 1)
        with self.assertRaises(LeaseHeld):
            self.store.claim_lease(tid, "b1", "B")
        self.clock.advance(1)
        lease = self.store.claim_lease(tid, "b1", "B")
        self.assertEqual((lease.owner, lease.region, lease.epoch), ("b1", "B", 1))
        self.assertEqual(self.store.get_task(tid).owner_region, "B")

    def test_same_region_takeover_keeps_short_margin(self):
        tid = self.create()
        self.store.claim_lease(tid, "a1", "A")
        self.clock.advance(LEASE + MARGIN)
        self.assertEqual(self.store.claim_lease(tid, "a2", "A").epoch, 1)

    def test_cross_region_margin_applies_back_to_region_a(self):
        # After failover B owns the task; a recovering region A must wait the long margin too.
        tid = self.create()
        self.store.claim_lease(tid, "b1", "B")
        self.clock.advance(LEASE + MARGIN)
        with self.assertRaises(LeaseHeld):
            self.store.claim_lease(tid, "a1", "A")
        self.clock.advance(self.store.cross_region_margin_ms - MARGIN)
        self.assertEqual(self.store.claim_lease(tid, "a1", "A").region, "A")

    def test_unleased_task_is_claimable_from_any_region(self):
        # No lease means nothing to wait for. (Limit: B's replica may not yet show a lease
        # that A just took; see docs/failover.md.)
        tid = self.create()
        self.store.claim_lease(tid, "a1", "A")
        self.store.release_lease(tid, "a1")
        self.assertEqual(self.store.claim_lease(tid, "b1", "B").owner, "b1")

    def test_find_recoverable_uses_the_callers_region(self):
        dead = self.create("dead")
        free = self.create("free")
        for tid in (dead, free):
            self.store.set_status(tid, RUNNING, 0)
        self.store.claim_lease(dead, "a1", "A")
        self.clock.advance(LEASE + MARGIN)
        self.assertEqual(self.recoverable({dead, free}), {dead, free})
        self.assertEqual(self.recoverable({dead, free}, region="A"), {dead, free})
        self.assertEqual(self.recoverable({free}, region="B"), {free})
        self.clock.advance(self.store.cross_region_margin_ms - MARGIN)
        self.assertEqual(self.recoverable({dead, free}, region="B"), {dead, free})

    def stale_new(self, expected, older_than_ms):
        """find_stale_new restricted to this test's tasks; polls because real GSIs lag."""
        deadline = time.monotonic() + 10
        while True:
            found = {t.task_id for t in self.store.find_stale_new(older_than_ms)
                     if t.task_id.startswith(self.prefix)}
            if found == expected or time.monotonic() > deadline:
                return found
            time.sleep(0.5)

    def test_find_stale_new_lists_only_old_new_tasks(self):
        """T36: a NEW task whose first message was lost, found from the status index."""
        old, started, done = self.create("old"), self.create("started"), self.create("done")
        self.store.set_status(started, RUNNING, 0)
        self.store.set_status(done, DONE, 0)
        self.clock.advance(90_000)
        young = self.create("young")
        self.assertEqual(self.stale_new({old}, 90_000), {old})
        self.assertEqual(self.stale_new({old, young}, 0), {old, young})
        self.assertEqual(self.recoverable({started}), {started})  # NEW stays out of this list

    def test_local_status_index_matches_terraform(self):
        """Review on #99: the test index once had an updatedAt sort key the real one lacks."""
        if self.backend not in ("moto", "local"):
            self.skipTest("only the local/moto table is created by create_local_table")
        import re
        tf = open(os.path.join(os.path.dirname(__file__), "..", "infra", "data.tf")).read()
        block = tf[tf.index('name            = "status-index"'):]
        block = block[:block.index("\n  }\n")]
        tf_keys = re.findall(r'attribute_name = "(\w+)"\s+key_type\s+= "(\w+)"', block)
        tf_proj = re.search(r'projection_type = "(\w+)"', block).group(1)
        gsi = {g["IndexName"]: g for g in
               self.client.describe_table(TableName=self.table)["Table"]["GlobalSecondaryIndexes"]}
        local = gsi["status-index"]
        self.assertEqual([(k["AttributeName"], k["KeyType"]) for k in local["KeySchema"]], tf_keys)
        self.assertEqual(local["Projection"]["ProjectionType"], tf_proj)

    def test_renew_before_expiry(self):
        tid = self.create()
        self.store.claim_lease(tid, "w1", "A")
        self.clock.advance(LEASE - 1000)
        self.store.renew_lease(tid, "w1")
        self.clock.advance(LEASE - 1000)
        self.assertTrue(self.store.check_lease(tid, "w1"))

    def test_guarded_checkpoint_and_status(self):
        tid = self.create()
        lease = self.store.claim_lease(tid, "w1", "A")
        guard = {"lease_owner": "w1", "lease_epoch": lease.epoch}
        version = self.store.set_status(tid, RUNNING, 0, **guard)
        version = self.store.save_checkpoint(Checkpoint(tid, 1, [{"ok": 1}]), version, **guard)
        self.store.set_status(tid, DONE, version, **guard)
        self.assertEqual(self.store.get_task(tid).status, DONE)

    def test_lost_owner_cannot_checkpoint_even_with_current_version(self):
        tid = self.create()
        old = self.store.claim_lease(tid, "w1", "A")
        self.clock.advance(LEASE + MARGIN)
        self.store.claim_lease(tid, "w2", "A")
        for call in (
            lambda: self.store.save_checkpoint(Checkpoint(tid, 99), 0,
                                              lease_owner="w1", lease_epoch=old.epoch),
            lambda: self.store.set_status(tid, DONE, 0, lease_owner="w1", lease_epoch=old.epoch)):
            with self.assertRaises(LeaseHeld):
                call()
        self.assertIsNone(self.store.get_checkpoint(tid))
        self.assertEqual(self.store.get_task(tid).version, 0)

    def test_expired_owner_cannot_checkpoint(self):
        tid = self.create()
        lease = self.store.claim_lease(tid, "w1", "A")
        self.clock.advance(LEASE)
        with self.assertRaises(LeaseHeld):
            self.store.save_checkpoint(Checkpoint(tid, 1), 0,
                                       lease_owner="w1", lease_epoch=lease.epoch)

    def test_wrong_epoch_cannot_write(self):
        tid = self.create()
        self.store.claim_lease(tid, "w1", "A")
        with self.assertRaises(LeaseHeld):
            self.store.set_status(tid, RUNNING, 0, lease_owner="w1", lease_epoch=999)
        with self.assertRaises(ValueError):
            self.store.save_checkpoint(Checkpoint(tid, 1), 0, lease_owner="w1")

    def test_recovery_filters_status_and_live_lease(self):
        for name in ("dead", "live", "done", "new", "unclaimed"):
            self.create(name)
        for name in ("dead", "live", "done", "unclaimed"):
            self.store.set_status(self.tid(name), RUNNING, 0)
        self.store.set_status(self.tid("done"), DONE, 1)
        self.store.claim_lease(self.tid("dead"), "w1", "A")
        self.clock.advance(LEASE + MARGIN)
        self.store.claim_lease(self.tid("live"), "w2", "A")
        expected = {self.tid("dead"), self.tid("unclaimed")}
        deadline = time.monotonic() + 10
        while True:
            found = {t.task_id for t in self.store.find_recoverable()
                     if t.task_id.startswith(self.prefix)}
            if found == expected or time.monotonic() >= deadline:
                self.assertEqual(found, expected)
                break
            time.sleep(0.05)  # Real GSIs are eventually consistent.

    def test_two_workers_only_one_claims(self):
        tid = self.create()
        barrier = threading.Barrier(2)
        def claim(owner):
            barrier.wait(timeout=5)
            try:
                self.store.claim_lease(tid, owner, "A")
                return True
            except LeaseHeld:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(claim, ["w1", "w2"]))
        self.assertEqual(sorted(results), [False, True])

    def test_two_checkpoint_writers_only_one_version_wins(self):
        tid = self.create()
        barrier = threading.Barrier(2)
        def write(number):
            barrier.wait(timeout=5)
            try:
                self.store.save_checkpoint(Checkpoint(tid, 1, [{"winner": number}]), 0)
                return True
            except VersionConflict:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write, [1, 2]))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(self.store.get_checkpoint(tid).version, 1)


class MemoryConformance(StoreConformance, unittest.TestCase):
    pass


class CrossRegionMarginConfig(unittest.TestCase):
    def test_margin_must_not_be_shorter_than_same_region_margin(self):
        with self.assertRaises(ValueError):
            InMemoryStore(takeover_margin_ms=15_000, cross_region_margin_ms=14_999)

    def test_environment_override(self):
        old = os.environ.get("STATE_CROSS_REGION_MARGIN_MS")
        os.environ["STATE_CROSS_REGION_MARGIN_MS"] = "45000"
        try:
            self.assertEqual(InMemoryStore().cross_region_margin_ms, 45_000)
            self.assertEqual(InMemoryStore(cross_region_margin_ms=20_000).cross_region_margin_ms,
                             20_000)
        finally:
            if old is None:
                del os.environ["STATE_CROSS_REGION_MARGIN_MS"]
            else:
                os.environ["STATE_CROSS_REGION_MARGIN_MS"] = old


@unittest.skipUnless(os.environ.get("DYNAMODB_ENDPOINT"), "DynamoDB Local endpoint not configured")
class LocalConformance(StoreConformance, unittest.TestCase):
    backend = "local"


@unittest.skipUnless(os.environ.get("STATE_TEST_MOTO") == "1", "Moto emulator not enabled")
class MotoConformance(StoreConformance, unittest.TestCase):
    backend = "moto"


@unittest.skipUnless(os.environ.get("STATE_TEST_TABLE"), "Real AWS test table not configured")
class AWSConformance(StoreConformance, unittest.TestCase):
    backend = "aws"
