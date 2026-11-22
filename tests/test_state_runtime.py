import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from service.state_runtime import WorkerState, build_state_store
from state import DONE, RUNNING, InMemoryStore, LeaseHeld, VersionConflict


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.now = 1_000_000
        self.store = InMemoryStore(clock=lambda: self.now)
        self.store.create_task("t1", "payment")
        self.worker = WorkerState(self.store, "A", "worker-1")

    def test_factory_and_bad_backend(self):
        self.assertIsInstance(build_state_store("memory"), InMemoryStore)
        with self.assertRaises(ValueError):
            build_state_store("invalid")

    def test_claim_iteration_tool_checkpoint_finish(self):
        with self.worker.task("t1") as task:
            self.assertIsNone(task.begin_iteration())
            result = task.call_tool(lambda: {"payment": 12.5})
            task.checkpoint(1, [{"action": "lookup", "observation": result}], result)
            cp = task.begin_iteration()
            self.assertEqual(cp.iteration, 1)
            task.finish()
        saved = self.store.get_task("t1")
        self.assertEqual((saved.status, saved.iteration, saved.lease_owner), (DONE, 1, None))
        self.assertIsNone(self.worker.claim("t1"))  # Redelivery after completion.

    def test_duplicate_deliveries_use_different_owners(self):
        first = self.worker.claim("t1")
        with self.assertRaises(LeaseHeld):
            self.worker.claim("t1")  # Even the SAME worker cannot reuse its lease token.
        first.close()

    def test_two_threads_only_one_calls_tool(self):
        barrier, calls, sessions = threading.Barrier(2), [], []
        def process(number):
            barrier.wait(timeout=5)
            try:
                session = self.worker.claim("t1")
            except LeaseHeld:
                return False
            sessions.append(session)
            session.call_tool(calls.append, number)
            return True
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(process, [1, 2]))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(len(calls), 1)
        for session in sessions:
            session.close()

    def test_expired_lease_blocks_tool_and_checkpoint(self):
        task = self.worker.claim("t1")
        self.now += self.store.lease_ms
        calls = []
        with self.assertRaises(LeaseHeld):
            task.call_tool(calls.append, "refund")
        with self.assertRaises(LeaseHeld):
            task.begin_iteration()
        with self.assertRaises(LeaseHeld):
            task.checkpoint(1, [])
        self.assertEqual(calls, [])
        self.assertIsNone(self.store.get_checkpoint("t1"))

    def test_takeover_blocks_old_worker_and_retains_new_lease(self):
        old = self.worker.claim("t1")
        self.now += self.store.lease_ms + self.store.takeover_margin_ms
        new = WorkerState(self.store, "B", "worker-2").claim("t1")
        with self.assertRaises(LeaseHeld):
            old.call_tool(lambda: self.fail("old worker invoked tool"))
        with self.assertRaises(LeaseHeld):
            old.checkpoint(1, [])
        old.close()
        self.assertTrue(self.store.check_lease("t1", new.owner))
        new.finish()

    def test_resume_loads_saved_checkpoint(self):
        with self.worker.task("t1") as task:
            task.checkpoint(1, [{"saved": True}], {"result": 1})
        with WorkerState(self.store, "A", "replacement").task("t1") as resumed:
            self.assertEqual(resumed.begin_iteration().history, [{"saved": True}])
            resumed.checkpoint(2, [{"saved": True}, {"next": True}])
            resumed.finish()

    def test_lease_loss_between_check_and_checkpoint_is_atomic(self):
        old = self.worker.claim("t1")
        old.assert_lease()
        self.now += self.store.lease_ms + self.store.takeover_margin_ms
        new = WorkerState(self.store, "B", "new").claim("t1")
        with self.assertRaises(LeaseHeld):
            old.checkpoint(5, [{"stale": True}])
        self.assertIsNone(self.store.get_checkpoint("t1"))
        new.close()

    def test_version_conflict_blocks_tool_and_keeps_checkpoint(self):
        task = self.worker.claim("t1")
        self.store.set_status("t1", RUNNING, task.version)
        with self.assertRaises(VersionConflict):
            task.call_tool(lambda: self.fail("stale worker invoked tool"))
        with self.assertRaises(VersionConflict):
            task.checkpoint(1, [])
        task.close()

    def test_exception_closes_session(self):
        with self.assertRaises(RuntimeError):
            with self.worker.task("t1"):
                raise RuntimeError("caller failed")
        self.assertIsNone(self.store.get_task("t1").lease_owner)

    def test_closed_session_cannot_reopen(self):
        task = self.worker.claim("t1")
        task.close()
        with self.assertRaises(LeaseHeld):
            task.call_tool(lambda: None)
        with self.assertRaises(LeaseHeld):
            task.checkpoint(1, [])
