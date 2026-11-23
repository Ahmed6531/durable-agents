"""Recovery job (#32): abandoned RUNNING tasks are claimed, released and re-enqueued."""
import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from service.app import create_app
from service.queue import LocalQueue
from service.recovery import RecoveryJob
from service.store import StateStoreView
from service.worker import Worker
from state import DONE, AlreadyExists, InMemoryStore, LeaseHeld, VersionConflict

LEASE_MS, MARGIN_MS = 30_000, 15_000


class Clock:
    def __init__(self):
        self.ms = 1_000_000

    def __call__(self):
        return self.ms

    def advance(self, seconds):
        self.ms += int(seconds * 1000)


class RecoveryCases:
    """Run against every store backend: the job must behave the same on DynamoDB."""

    def make_state(self):
        raise NotImplementedError

    def setUp(self):
        # Workers take their region from AWS_REGION; pin it to the job's region so these
        # cases are same-region takeovers on every machine (T33 makes cross-region slower).
        env = mock.patch.dict(os.environ, {"AWS_REGION": "us-east-1"})
        env.start()
        self.addCleanup(env.stop)
        self.clock = Clock()
        self.state = self.make_state()
        self.store = StateStoreView(self.state)
        self.q = LocalQueue()
        self.job = RecoveryJob(self.state, self.q, "us-east-1", "i-test", interval=30,
                               quiet_ms=90_000)
        self.store.create_task({"taskId": "t1", "ticketText": "Refund $5 for ORD-1"})

    def messages(self):
        out = []
        for handle, msg in self.q.receive(max_messages=10):
            out.append(msg)
            self.q.delete(handle)
        return out

    def dead_worker(self, iteration_done=0):
        """A worker that claimed t1, saved `iteration_done` iterations, then died."""
        worker = Worker(self.store, self.q, step=lambda t, i: "continue")
        for i in range(iteration_done):
            self.q.send({"taskId": "t1", "iteration": i})
            worker.process(*self.q.receive()[0])
        self.messages()  # the next message is lost with the dead process
        session = worker.worker_state.claim("t1")  # mid-iteration, never released
        return session

    # ---------- which tasks are picked ----------
    def test_live_lease_is_left_alone(self):
        self.dead_worker()
        self.clock.advance(20)  # lease still valid
        self.assertEqual(self.job.scan_once(), [])
        self.assertEqual(self.messages(), [])

    def test_expired_lease_within_margin_is_left_alone(self):
        self.dead_worker()
        self.clock.advance(40)  # expired 10 s ago, margin is 15 s
        self.assertEqual(self.job.scan_once(), [])

    def test_expired_lease_is_reenqueued_at_saved_iteration(self):
        self.dead_worker(iteration_done=2)
        old_epoch = self.state.get_task("t1").lease_epoch
        self.clock.advance(46)
        self.assertEqual(self.job.scan_once(), ["t1"])
        self.assertEqual(self.messages(), [{"taskId": "t1", "iteration": 2}])
        t = self.state.get_task("t1")
        self.assertIsNone(t.lease_owner)  # released so the worker can claim it
        self.assertEqual(t.lease_epoch, old_epoch + 1)  # the dead owner is fenced off
        self.assertEqual(t.owner_region, "us-east-1")

    def test_crash_before_first_checkpoint_restarts_at_zero(self):
        self.dead_worker(iteration_done=0)
        self.clock.advance(46)
        self.job.scan_once()
        self.assertEqual(self.messages(), [{"taskId": "t1", "iteration": 0}])

    def test_task_waiting_between_iterations_is_not_duplicated(self):
        worker = Worker(self.store, self.q, step=lambda t, i: "continue")
        self.q.send({"taskId": "t1", "iteration": 0})
        worker.process(*self.q.receive()[0])  # RUNNING, no lease, next message queued
        self.clock.advance(5)
        self.assertEqual(self.job.scan_once(), [])
        self.assertEqual(self.messages(), [{"taskId": "t1", "iteration": 1}])

    def test_lost_message_without_lease_is_recovered_after_quiet_period(self):
        worker = Worker(self.store, self.q, step=lambda t, i: "continue")
        self.q.send({"taskId": "t1", "iteration": 0})
        worker.process(*self.q.receive()[0])
        self.messages()  # the next message is lost
        self.clock.advance(89)
        self.assertEqual(self.job.scan_once(), [])
        self.clock.advance(2)
        self.assertEqual(self.job.scan_once(), ["t1"])
        self.assertEqual(self.messages(), [{"taskId": "t1", "iteration": 1}])

    def test_new_and_done_tasks_are_ignored(self):
        self.store.create_task({"taskId": "t2", "ticketText": "x"})  # NEW, never started
        worker = Worker(self.store, self.q, step=lambda t, i: "final")
        self.q.send({"taskId": "t1", "iteration": 0})
        worker.process(*self.q.receive()[0])
        self.assertEqual(self.store.get_task("t1")["status"], DONE)
        self.clock.advance(600)
        self.assertEqual(self.job.scan_once(), [])

    def test_other_region_takes_over_and_records_its_region(self):
        self.dead_worker()  # owned by a worker in region A
        self.state.get_task("t1")
        job_b = RecoveryJob(self.state, self.q, "us-west-2", "i-standby", quiet_ms=90_000)
        self.clock.advance(46)  # enough for region A (15 s margin), not for region B
        self.assertEqual(job_b.scan_once(), [])
        self.clock.advance(15)  # lease + 30 s cross-region margin (T33) has passed
        self.assertEqual(job_b.scan_once(), ["t1"])
        self.assertEqual(self.state.get_task("t1").owner_region, "us-west-2")

    # ---------- safety ----------
    def test_dead_worker_late_write_is_rejected_after_recovery(self):
        zombie = self.dead_worker()
        self.clock.advance(46)
        self.job.scan_once()
        with self.assertRaises((LeaseHeld, VersionConflict)):
            zombie.checkpoint(1, [{"late": True}])

    def test_claim_lost_to_another_worker_does_not_enqueue(self):
        self.dead_worker()
        self.clock.advance(46)
        candidates = self.state.find_recoverable()
        Worker(self.store, self.q).worker_state.claim("t1")  # a real worker got there first
        self.assertFalse(self.job.recover(candidates[0]))
        self.assertEqual(self.messages(), [])

    def test_kill_worker_mid_task_finishes_once_with_one_outbox_row(self):
        """#32 done-when: kill mid-task, the same region finishes, one outbox row."""
        calls = []

        def step(task, iteration, session):
            calls.append(iteration)
            key = f"{task['taskId']}:refund"
            try:
                session.call_tool(self.state.put_outbox, key,
                                  {"taskId": task["taskId"], "amount": 5})
            except AlreadyExists:
                pass  # the effect already happened before the crash
            history = list(session.store.get_checkpoint(task["taskId"]).history) \
                if session.store.get_checkpoint(task["taskId"]) else []
            history.append({"iteration": iteration, "tool": "issue_refund"})
            session.checkpoint(iteration + 1, history, {"workerOutcome": "final"})
            return "final"

        # The first worker does the refund, then the process is killed before the
        # checkpoint: the lease stays, the in-flight message dies with it.
        crashed = self.dead_worker()
        self.state.put_outbox("t1:refund", {"taskId": "t1", "amount": 5})

        self.clock.advance(46)
        self.assertEqual(self.job.scan_once(), ["t1"])
        worker = Worker(self.store, self.q, session_step=step)
        handle, msg = self.q.receive()[0]
        worker.process(handle, msg)

        task = self.store.get_task("t1")
        self.assertEqual(task["status"], DONE)
        self.assertEqual(len([o for o in self.state.list_outbox() if o["taskId"] == "t1"]), 1)
        self.assertEqual(self.state.get_checkpoint("t1").history,
                         [{"iteration": 0, "tool": "issue_refund"}])
        self.assertEqual(calls, [0])
        with self.assertRaises((LeaseHeld, VersionConflict)):
            crashed.checkpoint(1, [])
        self.clock.advance(600)
        self.assertEqual(self.job.scan_once(), [])  # nothing left to recover

    # ---------- health ----------
    def test_failed_scan_is_reported(self):
        def boom():
            raise RuntimeError("table unreachable")
        self.state.find_recoverable = boom
        self.job.scan_once()
        h = self.job.health()
        self.assertFalse(h["lastScanOk"])
        self.assertIn("table unreachable", h["lastError"])
        self.assertFalse(h["ok"])


class MemoryRecoveryTests(RecoveryCases, unittest.TestCase):
    def make_state(self):
        return InMemoryStore(clock=self.clock, lease_ms=LEASE_MS, takeover_margin_ms=MARGIN_MS)


try:
    from moto import mock_aws
except ImportError:  # pragma: no cover
    mock_aws = None


@unittest.skipIf(mock_aws is None, "moto not installed")
class DynamoRecoveryTests(RecoveryCases, unittest.TestCase):
    """Same cases on Ram's DynamoStore (moto): status index query, conditional claim."""

    def make_state(self):
        import boto3
        from state.dynamo_store import DynamoStore, create_local_table
        mock = mock_aws()
        mock.start()
        self.addCleanup(mock.stop)
        client = boto3.client("dynamodb", region_name="us-east-1",
                              aws_access_key_id="local", aws_secret_access_key="local")
        create_local_table(client, "agent_state_test")
        return DynamoStore(table_name="agent_state_test", client=client, clock=self.clock,
                           lease_ms=LEASE_MS, takeover_margin_ms=MARGIN_MS)


class RegionHealthTests(unittest.TestCase):
    def test_startup_scan_recovers_at_once_and_reports_healthy(self):
        clock = Clock()
        state = InMemoryStore(clock=clock, lease_ms=LEASE_MS, takeover_margin_ms=MARGIN_MS)
        store, q = StateStoreView(state), LocalQueue()
        store.create_task({"taskId": "t1", "ticketText": "x"})
        Worker(store, q).worker_state.claim("t1")  # owner died in the other region
        clock.advance(46)
        app = create_app(store=store, queue=q, step=lambda t, i: "final")
        with TestClient(app) as client:
            for _ in range(100):
                if store.get_task("t1")["status"] == DONE:
                    break
                import time
                time.sleep(0.05)
            self.assertEqual(store.get_task("t1")["status"], DONE)
            r = client.get("/region-health")
            self.assertEqual(r.status_code, 200)
            body = r.json()
            self.assertTrue(body["ok"])
            self.assertTrue(body["worker"]["running"])
            self.assertEqual(body["recovery"]["lastRecovered"], ["t1"])
            self.assertEqual(body["recovery"]["totalRecovered"], 1)

    def test_region_health_is_503_when_nothing_runs(self):
        app = create_app(store=StateStoreView(InMemoryStore()), queue=LocalQueue(),
                         start_worker=False)
        with TestClient(app) as client:
            r = client.get("/region-health")
            self.assertEqual(r.status_code, 503)
            self.assertFalse(r.json()["ok"])
            self.assertEqual(client.get("/health").status_code, 200)  # failover signal unchanged


class ServiceLoggingTests(unittest.TestCase):
    """The "recovered" line must reach stderr (journald, CloudWatch), once."""

    def test_recovered_line_is_printed_once(self):
        # Same-region takeover: the worker's region (AWS_REGION) must match the job's.
        env = mock.patch.dict(os.environ, {"AWS_REGION": "us-east-1"})
        env.start()
        self.addCleanup(env.stop)
        import io
        import logging
        from service.app import setup_logging
        setup_logging()
        setup_logging()  # create_app runs it every time: no second handler
        logger = logging.getLogger("recovery")
        ours = [h for h in logger.handlers if getattr(h, "_agent_service", False)]
        self.assertEqual(len(ours), 1)
        self.assertTrue(logger.isEnabledFor(logging.INFO))
        self.assertFalse(logger.propagate)

        buf = io.StringIO()
        old = ours[0].setStream(buf)
        self.addCleanup(ours[0].setStream, old)
        clock = Clock()
        state = InMemoryStore(clock=clock, lease_ms=LEASE_MS, takeover_margin_ms=MARGIN_MS)
        store = StateStoreView(state)
        store.create_task({"taskId": "t1", "ticketText": "x"})
        Worker(store, LocalQueue()).worker_state.claim("t1")
        clock.advance(46)
        RecoveryJob(state, LocalQueue(), "us-east-1", "i-test").scan_once()
        lines = [l for l in buf.getvalue().splitlines() if "recovered t1" in l]
        self.assertEqual(len(lines), 1, buf.getvalue())
        self.assertTrue(lines[0].startswith("INFO recovery: recovered t1 at iteration 0"))


if __name__ == "__main__":
    unittest.main()
