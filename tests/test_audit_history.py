"""T44: history checks of the audit (checkpoint versions, takeovers, stale actions, table
samples), on hand-made event and sample records shaped like agent/events.py output."""
import unittest

from scripts.audit_run import failed, history_checks

T = "s2-r1-v1-21"


def ev(event, ts, region="us-east-1", attempt="a1", iteration=0, **details):
    return {"eventType": event, "ts": ts, "region": region, "taskId": T, "iteration": iteration,
            "attemptId": attempt, "details": details}


def sample(ts, replica, version, owner):
    return {"ts": ts, "replica": replica, "taskId": T, "version": version, "ownerRegion": owner}


def clean_takeover():
    """A runs iteration 0 (delivery a0) and 1 (a1), dies; B resumes at 2 (b1)."""
    return [ev("intent_recorded", 1, attempt="a0", iteration=0),
            ev("checkpoint_saved", 2, attempt="a0", version=1),
            ev("intent_recorded", 3, iteration=1), ev("checkpoint_saved", 4, iteration=1, version=2),
            ev("task_resumed", 100, region="us-west-2", attempt=None, resumeIteration=2),
            ev("intent_recorded", 101, region="us-west-2", attempt="b1", iteration=2),
            ev("checkpoint_saved", 102, region="us-west-2", attempt="b1", version=3)]


class HistoryChecks(unittest.TestCase):
    def test_clean_takeover_passes(self):
        r = history_checks(clean_takeover(), {T})
        self.assertEqual((r["checkpointVersionsBackward"], r["staleActions"]), ({}, {}))
        self.assertEqual([t["region"] for t in r["takeovers"][T]], ["us-west-2"])

    def test_checkpoint_version_going_back_is_reported(self):
        evs = clean_takeover() + [ev("checkpoint_saved", 103, region="us-west-2", attempt="b1",
                                     version=2)]
        r = history_checks(evs, {T})
        self.assertEqual(r["checkpointVersionsBackward"][T]["steps"], [(3, 2)])

    def test_final_only_checkpoint_of_setup_a_is_ignored(self):
        evs = clean_takeover() + [ev("checkpoint_saved", 103, attempt="x", version=1,
                                     finalOnly=True)]
        self.assertEqual(history_checks(evs, {T})["checkpointVersionsBackward"], {})

    def test_old_owner_acting_after_takeover_is_a_stale_action(self):
        """A's delivery for iteration 1 wakes after B already worked on iteration 2."""
        evs = clean_takeover() + [ev("tool_started", 105, iteration=1, tool="issue_refund")]
        r = history_checks(evs, {T})
        self.assertEqual(len(r["staleActions"][T]), 1)
        bad = r["staleActions"][T][0]
        self.assertEqual((bad["event"], bad["attemptId"]), ("tool_started", "a1"))
        self.assertEqual(bad["overtakenBy"]["attemptId"], "b1")
        self.assertEqual(bad["overtakenBy"]["secondsBefore"], 4)
        self.assertTrue(failed({"skippedIterations": [], "duplicates": 0, **r}))

    def test_same_region_takeover_counts_the_new_attempt_as_owner(self):
        """S3 inside A: the slow attempt loses its lease, a new attempt in A resumes."""
        evs = [ev("intent_recorded", 1), ev("checkpoint_saved", 2, version=1),
               ev("task_resumed", 50, attempt=None, resumeIteration=1),
               ev("intent_recorded", 51, attempt="a2", iteration=1),
               ev("checkpoint_saved", 52, attempt="a2", version=2)]
        self.assertEqual(history_checks(evs, {T})["staleActions"], {})
        evs.append(ev("checkpoint_saved", 60, attempt="a1", version=2))  # the slow one wakes
        self.assertIn(T, history_checks(evs, {T})["staleActions"])

    def test_redo_of_an_unfinished_iteration_is_not_stale(self):
        """A records the intent for 2 and dies; B redoes 2 (allowed: redo, never skip)."""
        evs = clean_takeover()[:4] + [
            ev("intent_recorded", 5, attempt="a2", iteration=2),
            ev("intent_recorded", 101, region="us-west-2", attempt="b2", iteration=2),
            ev("checkpoint_saved", 102, region="us-west-2", attempt="b2", iteration=2, version=3)]
        r = history_checks(evs, {T})
        self.assertEqual((r["staleActions"], r["checkpointVersionsBackward"]), ({}, {}))
        self.assertEqual(r["takeovers"][T][0]["source"], "first action by a new region")

    def test_samples_owner_changes_and_versions(self):
        rows = [sample(1, "us-east-1", 1, "us-east-1"), sample(2, "us-east-1", 2, "us-east-1"),
                sample(3, "us-east-1", 3, "us-west-2"), sample(1, "us-west-2", 1, "us-east-1"),
                sample(4, "us-west-2", 3, "us-west-2")]
        r = history_checks(clean_takeover(), {T}, rows)
        self.assertEqual((r["ownerRegionChanges"][T], r["ownerChangedMoreThanOnce"]), (1, []))
        self.assertEqual(r["checkpointVersionsBackward"], {})
        rows += [sample(5, "us-west-2", 2, "us-east-1")]  # back to A, and version 3 -> 2
        r = history_checks(clean_takeover(), {T}, rows)
        self.assertEqual(r["ownerChangedMoreThanOnce"], [T])
        self.assertEqual(r["checkpointVersionsBackward"][T]["replicas"]["us-west-2"], [(3, 2)])

    def test_other_tasks_are_ignored(self):
        evs = clean_takeover() + [dict(ev("tool_started", 105), taskId="other")]
        self.assertEqual(history_checks(evs, {T})["staleActions"], {})

    def test_clean_report_does_not_fail(self):
        r = history_checks(clean_takeover(), {T}, [])
        self.assertFalse(failed({"skippedIterations": [], "duplicates": 0, **r}))


if __name__ == "__main__":
    unittest.main()
