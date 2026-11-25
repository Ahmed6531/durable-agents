"""T33 stale-read tests: region B takes over from a dead region A while B's copy of the
Global Table is behind A's.

Two InMemoryStores stand in for the two replicas of the Global Table. replicate() copies
one task's items from one replica to the other, item by item, with the source winning
(Global Tables MREC resolve concurrent writes by last writer wins). Nothing replicates
unless a test says so, so each test controls exactly what B has seen when it takes over.

Each iteration follows the write order of the agent loop (agent/loop.py, tools/common.py):
intent, then the tool's outbox row under the idempotency key taskId#iteration#tool, then
the effect, then the lease-guarded checkpoint that names the next iteration.

Both regions share one clock here, so clock skew is not modelled: the cross-region margin
has to cover skew on top of replication lag (docs/failover.md).
"""
import copy
import unittest

from service.state_runtime import WorkerState
from state import AlreadyExists, InMemoryStore, LeaseHeld

LEASE, MARGIN, CROSS = 30_000, 15_000, 30_000
TOOLS = ("lookup_payment", "issue_refund", "notify_customer")
TID = "t1"


class Clock:
    def __init__(self, t=1_000_000):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, ms):
        self.t += ms


def replicate(src, dst, tid, items=("task", "checkpoint", "intent", "effect", "outbox")):
    """Copy one task's items from src to dst (src wins), like one replication batch."""
    with src._lock, dst._lock:
        if "task" in items and tid in src._tasks:
            dst._tasks[tid] = copy.deepcopy(src._tasks[tid])
        if "checkpoint" in items and tid in src._checkpoints:
            dst._checkpoints[tid] = copy.deepcopy(src._checkpoints[tid])
        for name in ("intent", "effect"):
            if name in items:
                for key, value in getattr(src, f"_{name}s").items():
                    if key[0] == tid:
                        getattr(dst, f"_{name}s")[key] = copy.deepcopy(value)
        if "outbox" in items:
            for key, value in src._outbox.items():
                if key.startswith(f"{tid}#"):
                    dst._outbox[key] = copy.deepcopy(value)


class Region:
    def __init__(self, name, clock):
        self.name = name
        self.store = InMemoryStore(clock=clock, lease_ms=LEASE, takeover_margin_ms=MARGIN,
                                   cross_region_margin_ms=CROSS)
        self.worker = WorkerState(self.store, name, f"worker-{name}")
        self.executed = []  # idempotency keys whose tool really ran here (not replayed)

    def run_iteration(self, session, iteration):
        store = self.store
        cp = session.begin_iteration()  # checks and renews the lease
        if iteration != (cp.iteration if cp else 0):
            raise AssertionError(f"{self.name} asked to run {iteration}, checkpoint says "
                                 f"{cp.iteration if cp else 0}")
        tool = TOOLS[iteration % len(TOOLS)]
        key = f"{TID}#{iteration}#{tool}"
        try:
            store.record_intent(TID, iteration, {"tool": tool, "key": key})
        except AlreadyExists:
            pass  # an earlier attempt decided first; the key is the same either way
        if store.get_effect(TID, iteration) is None:
            def tool_call():
                try:
                    store.put_outbox(key, {"tool": tool, "region": self.name})
                except AlreadyExists:
                    return True  # replayed: the stored result is returned, nothing changes
                self.executed.append(key)
                return False
            replayed = session.call_tool(tool_call)
            try:
                store.record_effect(TID, iteration, {"key": key, "replayed": replayed})
            except AlreadyExists:
                pass
        history = (list(cp.history) if cp else []) + [
            {"iteration": iteration, "region": self.name, "key": key}]
        session.checkpoint(iteration + 1, history, {"key": key})


class StaleReadFailoverTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.a, self.b = Region("A", self.clock), Region("B", self.clock)
        self.a.store.create_task(TID, "refund payment p1")
        replicate(self.a.store, self.b.store, TID)

    def a_dies_mid_task(self, unreplicated_ms, replicate_last_outbox):
        """A finishes iteration 0 (replicated to B), keeps working and renewing for
        `unreplicated_ms` with nothing reaching B (the replication lag), finishes
        iteration 1, then dies without releasing its lease. Optionally the outbox row of
        iteration 1 does reach B."""
        session = self.a.worker.claim(TID)
        self.a.run_iteration(session, 0)
        replicate(self.a.store, self.b.store, TID)
        remaining = unreplicated_ms
        while remaining > 0:  # A is alive and renews every 10 s; none of it reaches B
            step = min(10_000, remaining)
            self.clock.advance(step)
            self.a.store.renew_lease(TID, session.owner)
            remaining -= step
        self.a.run_iteration(session, 1)
        if replicate_last_outbox:
            replicate(self.a.store, self.b.store, TID, items=("outbox",))
        return session

    def take_over_in_b(self):
        self.assertIn(TID, {t.task_id for t in self.b.store.find_recoverable(region="B")})
        session = self.b.worker.claim(TID)
        self.assertEqual((session.lease.region, session.lease.epoch), ("B", 1))
        return session

    # ---------- the lease rule ----------
    def test_b_waits_for_cross_region_margin_from_its_stale_view(self):
        self.a_dies_mid_task(unreplicated_ms=20_000, replicate_last_outbox=False)
        a_expiry = self.a.store.get_task(TID).lease_expires_at
        b_view = self.b.store.get_task(TID).lease_expires_at
        self.assertLess(b_view, a_expiry, "B's copy misses A's last renewal")

        # The same-region margin, measured from B's stale copy, ends while A's real lease
        # is still valid: a takeover here would be split-brain.
        self.clock.t = b_view + MARGIN
        self.assertLess(self.clock(), a_expiry)
        self.assertEqual(self.b.store.find_recoverable(region="B"), [])
        with self.assertRaises(LeaseHeld):
            self.b.worker.claim(TID)

        # The cross-region margin ends after A's real lease has expired.
        self.clock.t = b_view + CROSS
        self.assertGreaterEqual(self.clock(), a_expiry)
        self.take_over_in_b()

    def test_lag_longer_than_the_margin_allows_split_brain(self):
        # Documents the limit: the margin only helps if it exceeds the replication lag.
        self.a_dies_mid_task(unreplicated_ms=CROSS + 5_000, replicate_last_outbox=False)
        a_expiry = self.a.store.get_task(TID).lease_expires_at
        self.clock.t = self.b.store.get_task(TID).lease_expires_at + CROSS
        self.assertLess(self.clock(), a_expiry, "A still holds a valid lease in region A")
        self.take_over_in_b()  # ...and B is granted one too

    # ---------- redo, never skip ----------
    def test_b_redoes_the_unreplicated_iteration_and_never_skips_one(self):
        self.a_dies_mid_task(unreplicated_ms=5_000, replicate_last_outbox=True)
        self.clock.advance(LEASE + CROSS)
        a_cp, b_cp = self.a.store.get_checkpoint(TID), self.b.store.get_checkpoint(TID)
        self.assertEqual((a_cp.iteration, b_cp.iteration), (2, 1))
        self.assertEqual(b_cp.version, a_cp.version - 1, "B is one checkpoint behind")

        session = self.take_over_in_b()
        next_iteration = self.b.store.get_task(TID).iteration
        self.assertEqual(next_iteration, 1, "B redoes iteration 1, it does not skip to 2")
        self.b.run_iteration(session, 1)  # outbox row already replicated: replayed
        self.b.run_iteration(session, 2)
        session.finish()

        history = self.b.store.get_checkpoint(TID).history
        self.assertEqual([h["iteration"] for h in history], [0, 1, 2], "no gap in history")
        self.assertEqual([h["region"] for h in history], ["A", "B", "B"])
        executed = self.a.executed + self.b.executed
        self.assertEqual(len(executed), len(set(executed)), "every tool ran exactly once")
        self.assertEqual(self.b.executed, [f"{TID}#2#{TOOLS[2]}"])

    def test_unreplicated_outbox_row_is_the_duplicate_window(self):
        # Risk 2 / design correction 3: the outbox key is atomic per region only. If A's
        # outbox row has not replicated when B redoes the iteration, the tool runs twice.
        self.a_dies_mid_task(unreplicated_ms=5_000, replicate_last_outbox=False)
        self.clock.advance(LEASE + CROSS)
        session = self.take_over_in_b()
        self.b.run_iteration(session, 1)
        duplicated = set(self.a.executed) & set(self.b.executed)
        self.assertEqual(duplicated, {f"{TID}#1#{TOOLS[1]}"})
        # Still redo, not skip, and still exactly one row per key once replication heals.
        self.assertEqual(self.b.store.get_checkpoint(TID).iteration, 2)
        replicate(self.b.store, self.a.store, TID, items=("outbox",))
        self.assertEqual(len([k for k in self.a.store._outbox if k.endswith(TOOLS[1])]), 1)

    # ---------- the dead region cannot act late ----------
    def test_dead_regions_late_write_is_rejected_before_and_after_replication(self):
        zombie = self.a_dies_mid_task(unreplicated_ms=5_000, replicate_last_outbox=True)
        self.clock.advance(LEASE + CROSS)
        self.take_over_in_b()
        # Before B's claim reaches A: A's own lease has expired, so its guarded write fails.
        with self.assertRaises(LeaseHeld):
            zombie.call_tool(lambda: self.fail("tool must not run"))
        with self.assertRaises(LeaseHeld):
            zombie.checkpoint(3, [], None)
        # After B's claim replicates to A, region A cannot claim it back either.
        replicate(self.b.store, self.a.store, TID, items=("task",))
        with self.assertRaises(LeaseHeld):
            self.a.worker.claim(TID)
        self.assertEqual(self.a.store.get_task(TID).lease_epoch, 1)


if __name__ == "__main__":
    unittest.main()
