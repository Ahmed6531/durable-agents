"""T39 audit script against the two-replica harness of the stale-read tests: the audit must
report the outcomes those tests prove (redo without duplicate, the duplicate window, a skip)."""
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

from scripts.audit_run import (MONEY_TOOLS, audit, executions, parse_event_line, snapshot,
                               table_problems)
from tests.test_failover_stale_read import (CROSS, LEASE, TID, TOOLS, Clock, Region,
                                            replicate)


def events_for(region, keys, replayed=False):
    """tool_completed records as the agent loop prints them (agent/loop.py _call_tool)."""
    return [{"eventType": "tool_completed", "region": region.name, "taskId": TID,
             "iteration": int(k.split("#")[1]), "timestamp": "2026-11-24T00:00:00+00:00",
             "details": {"key": k, "tool": k.rsplit("#", 1)[1], "ok": True,
                         "replayed": replayed, "attemptId": f"{region.name}-{k}"}}
            for k in keys]


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.a, self.b = Region("A", self.clock), Region("B", self.clock)
        self.a.store.create_task(TID, "refund payment p1")
        replicate(self.a.store, self.b.store, TID)

    def failover(self, replicate_last_outbox):
        """A runs 0 and 1 (1 not replicated), dies; B takes over, redoes 1, runs 2, finishes;
        then replication catches up in both directions."""
        s = self.a.worker.claim(TID)
        self.a.run_iteration(s, 0)
        replicate(self.a.store, self.b.store, TID)
        self.a.run_iteration(s, 1)
        if replicate_last_outbox:
            replicate(self.a.store, self.b.store, TID, items=("outbox",))
        self.clock.advance(LEASE + CROSS)
        sb = self.b.worker.claim(TID)
        self.b.run_iteration(sb, 1)
        self.b.run_iteration(sb, 2)
        sb.finish()
        replicate(self.b.store, self.a.store, TID)

    def replicas(self):
        return {"us-east-1": self.a.store, "us-west-2": self.b.store}

    def events(self):
        return events_for(self.a, self.a.executed) + events_for(self.b, self.b.executed)

    def test_clean_failover_has_no_duplicate_and_no_skip(self):
        self.failover(replicate_last_outbox=True)
        r = audit(self.replicas(), [TID], self.events())
        self.assertEqual((r["duplicates"], r["skippedIterations"], r["unfinished"]), (0, [], []))
        self.assertEqual(r["moneyKeys"], 2)  # issue_refund at 1, notify_customer at 2
        self.assertEqual(r["replicaDivergence"], [])
        self.assertEqual(r["perTask"][TID]["ownerRegion"], "B")
        self.assertEqual(r["perTask"][TID]["leaseEpoch"], 1)

    def test_duplicate_window_is_counted_from_events_not_the_table(self):
        self.failover(replicate_last_outbox=False)
        dup_key = f"{TID}#1#{TOOLS[1]}"
        # The table cannot show it: one outbox row per key on both replicas.
        for store in (self.a.store, self.b.store):
            self.assertEqual(len([k for k in store._outbox if k == dup_key]), 1)
        r = audit(self.replicas(), [TID], self.events())
        self.assertEqual(r["duplicates"], 1)
        self.assertEqual(r["duplicateKeys"], {dup_key: ["A", "B"]})
        self.assertEqual(r["skippedIterations"], [], "a duplicate is a redo, never a skip")

    # ---------- a dying region can lose its last log lines (S1 run s1-r2) ----------
    def test_lost_log_of_a_dying_region_is_counted_from_its_outbox_row(self):
        self.failover(replicate_last_outbox=True)
        key = f"{TID}#1#{TOOLS[1]}"
        r = audit(self.replicas(), [TID], events_for(self.b, self.b.executed))  # A's log lost
        self.assertEqual(r["unloggedExecutions"], {key: "A"})
        self.assertEqual((r["moneyExecutions"], r["duplicates"]), (2, 0))

    def test_duplicate_found_when_the_dying_regions_log_is_lost_but_its_row_survived(self):
        self.failover(replicate_last_outbox=False)  # A and B both ran the refund
        key = f"{TID}#1#{TOOLS[1]}"
        for store in (self.a.store, self.b.store):  # A's write won last-writer-wins
            store._outbox[key] = {"tool": TOOLS[1], "region": "A"}
        r = audit(self.replicas(), [TID], events_for(self.b, self.b.executed))  # A's log lost
        self.assertEqual(r["duplicates"], 1)
        self.assertEqual(r["duplicateKeys"], {key: ["B", "A"]})
        self.assertEqual(r["duplicateDetail"][key][1]["source"], "outbox row only")

    def test_blind_spot_lost_log_and_lost_row_leave_no_trace(self):
        # Documented limit: A ran the refund, its log was lost AND B's row won the race.
        # Neither the table nor the service logs keep A's execution (docs/duplicates.md).
        self.failover(replicate_last_outbox=False)
        r = audit(self.replicas(), [TID], events_for(self.b, self.b.executed))
        self.assertEqual(r["duplicates"], 0)
        self.assertEqual(r["unloggedExecutions"], {})

    def test_without_events_duplicates_are_unknown_not_zero(self):
        self.failover(replicate_last_outbox=False)
        r = audit(self.replicas(), [TID], None)
        self.assertIsNone(r["duplicates"])
        self.assertIn("cannot be counted", r["note"])

    def test_replayed_and_failed_calls_are_not_executions(self):
        self.failover(replicate_last_outbox=True)
        evs = self.events() + events_for(self.b, [f"{TID}#1#{TOOLS[1]}"], replayed=True)
        failed = events_for(self.b, [f"{TID}#2#{TOOLS[2]}"])
        failed[0]["details"]["ok"] = False
        r = audit(self.replicas(), [TID], evs + failed)
        self.assertEqual(r["duplicates"], 0)

    def test_skipped_iteration_is_reported(self):
        self.failover(replicate_last_outbox=True)
        with self.b.store._lock:
            del self.b.store._intents[(TID, 1)]  # as if B never ran iteration 1
        r = audit(self.replicas(), [TID], self.events())
        self.assertEqual(r["skippedIterations"], [TID])
        self.assertIn("iteration 1 checkpointed without an intent",
                      r["perTask"][TID]["problems"]["us-west-2"])

    def test_missing_outbox_row_is_reported(self):
        self.failover(replicate_last_outbox=True)
        with self.b.store._lock:
            del self.b.store._outbox[f"{TID}#2#{TOOLS[2]}"]
        r = audit(self.replicas(), [TID], self.events())
        self.assertEqual(r["missingRecords"], [TID])

    def test_unreplicated_takeover_shows_as_divergence(self):
        s = self.a.worker.claim(TID)
        self.a.run_iteration(s, 0)  # nothing replicated to B yet
        r = audit(self.replicas(), [TID], [])
        self.assertEqual(r["replicaDivergence"], [TID])
        self.assertIn("version", r["perTask"][TID]["replicaDivergence"])
        self.assertEqual(r["unfinished"], [TID])

    def test_snapshot_and_problems_of_a_finished_task(self):
        self.failover(replicate_last_outbox=True)
        snap = snapshot(self.b.store, TID)
        self.assertEqual([it["iteration"] for it in snap["iterations"]], [0, 1, 2])
        self.assertEqual(table_problems(snap), [])

    def test_event_lines_from_files_and_cloudwatch(self):
        rec = {"eventType": "tool_completed", "taskId": TID, "region": "us-west-2",
               "details": {"key": f"{TID}#1#issue_refund", "replayed": False, "ok": True}}
        line = json.dumps(rec)
        self.assertEqual(parse_event_line(line), rec)
        # The exact CloudWatch shape (journald prefix), seen in agent-service-use1:
        cw = "2026-11-24T17:21:31+0000 ip-10-10-0-179.ec2.internal uvicorn[26147]: " + line
        self.assertEqual(parse_event_line(cw), rec)
        self.assertIsNone(parse_event_line("INFO recovery: recovered t1 at iteration 0"))
        self.assertEqual(list(executions([rec, {**rec, "taskId": "other"}], {TID})),
                         [f"{TID}#1#issue_refund"])

    def test_money_tools_match_the_tool_contract(self):
        self.assertEqual(set(MONEY_TOOLS), {"issue_refund", "notify_customer"})


@unittest.skipUnless(os.environ.get("STATE_TEST_MOTO") == "1", "Moto emulator not enabled")
class AuditMainOnDynamo(unittest.TestCase):
    def test_prefix_scan_and_report_on_dynamodb(self):
        import boto3
        from moto import mock_aws

        from scripts.audit_run import main
        from service.state_runtime import WorkerState
        from state.dynamo_store import DynamoStore, create_local_table
        with mock_aws(), mock.patch.dict(os.environ, {"AWS_ACCESS_KEY_ID": "x",
                                                      "AWS_SECRET_ACCESS_KEY": "x"}):
            client = boto3.client("dynamodb", region_name="us-east-1")
            create_local_table(client, "agent_state")
            store = DynamoStore(table_name="agent_state", client=client)
            for tid in ("s1-r1-a", "s1-r1-b", "other"):
                store.create_task(tid, "refund")
            s = WorkerState(store, "us-east-1", "w").claim("s1-r1-a")
            s.checkpoint(1, [{"action": None}], None)  # iteration 0 without an intent
            s.finish()
            out = io.StringIO()
            with redirect_stdout(out):
                code = main(["--prefix", "s1-r1-", "--regions", "us-east-1"])
            report = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(report["tasks"], 2)  # "other" is not part of the run
        self.assertEqual(report["skippedIterations"], ["s1-r1-a"])
        self.assertEqual(report["unfinished"], ["s1-r1-b"])
        self.assertIsNone(report["duplicates"])


if __name__ == "__main__":
    unittest.main()
