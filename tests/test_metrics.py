import copy
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

from experiments.metrics import calculate, read_events, read_probes

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name="recovery"):
    events, issues = read_events([FIXTURES / f"{name}.jsonl"])
    assert not issues
    probes, issues = read_probes(FIXTURES / "recovery-probe.csv" if name == "recovery" else None)
    assert not issues
    return events, probes


def metrics(events, probes=(), run="recovery", **kwargs):
    return calculate(events, probes, **kwargs)["runs"][run]["metrics"]


def test_hand_calculated_recovery_fixture():
    events, probes = fixture()
    result = metrics(events, probes)
    assert len(result) == 7
    assert result["failover_time_seconds"]["value"]["f1"]["value"] == pytest.approx(3.2)
    assert result["task_recovery_seconds"]["value"] == {"f1": {"t1": 10, "t2": 15, "t3": None}}
    assert result["task_recovery_seconds"]["lower_bounds"] == {"f1": {"t3": 20}}
    assert result["work_lost"]["value"] == {"iterations": 2, "seconds": 5}
    completion = result["completion_percent"]["value"]
    assert completion["done_percent"] == pytest.approx(200 / 3)
    assert completion["correct_percent"] == pytest.approx(100 / 3)
    assert completion["done"] == 2 and completion["incorrect"] == 1
    assert result["duplicate_executions"]["value"] == {"tool_attempts": 2, "outbox_records": 1, "side_effects": 1}
    assert result["divergence_percent"]["value"] == 50
    assert result["cost_per_task_usd"]["value"]["accepted_task"] == pytest.approx(0.3)
    assert result["cost_per_task_usd"]["value"]["verified_correct_task"] == pytest.approx(0.9)


def test_hand_calculated_normal_fixture():
    events, _ = fixture("normal")
    result = metrics(events, run="normal")
    assert result["failover_time_seconds"]["status"] == "not_applicable"
    assert result["task_recovery_seconds"]["status"] == "not_applicable"
    assert result["work_lost"]["value"] == {"iterations": 0, "seconds": 0}
    completion = result["completion_percent"]["value"]
    assert completion["done_percent"] == 100 and completion["correct_percent"] == 50
    assert completion["unverified"] == 1
    assert result["duplicate_executions"]["value"] == {"tool_attempts": 0, "outbox_records": 0, "side_effects": 0}
    assert result["divergence_percent"]["value"] is None
    assert result["cost_per_task_usd"]["value"]["accepted_task"] is None


def test_duplicate_delivery_order_and_multiple_runs():
    recovery, probes = fixture()
    normal, _ = fixture("normal")
    result = calculate(list(reversed(recovery * 2)) + normal, probes)
    assert set(result["runs"]) == {"normal", "recovery"}
    assert result["runs"]["recovery"]["metrics"] == metrics(recovery, probes)


def test_legacy_alias_schema():
    events, _ = fixture("normal")
    event = events[0]
    event["event"] = event.pop("eventType")
    from experiments.metrics import timestamp
    event["ts"] = timestamp(event.pop("timestamp")).timestamp()
    assert metrics(events, run="normal")["completion_percent"]["value"]["done_percent"] == 100


@pytest.mark.parametrize("change", [lambda e: e.update(details=[]), lambda e: e.update(timestamp="2026-11-22"),
                                   lambda e: e.update(iteration=-1), lambda e: e.update(runId=""),
                                   lambda e: e.update(timestamp=0), lambda e: e.update(details={"x": float("nan")})])
def test_malformed_event_cannot_produce_confident_zeros(change):
    events, _ = fixture("normal")
    bad = copy.deepcopy(events[0])
    change(bad)
    result = calculate(events + [bad])
    assert result["issues"] and not result["runs"]["normal"]["valid"]
    assert result["runs"]["normal"]["metrics"]["duplicate_executions"]["value"] is None


def test_missing_event_file_and_truncated_line(tmp_path):
    events, issues = read_events([tmp_path / "missing"])
    assert not events and issues
    path = tmp_path / "bad.jsonl"
    path.write_text('{"runId":')
    assert read_events([path])[1]


def test_missing_probe_and_cost_not_zero():
    events, _ = fixture()
    events = [e for e in events if e["eventType"] != "cost_recorded"]
    result = metrics(events)
    assert result["cost_per_task_usd"]["value"]["total_usd"] is None
    assert result["failover_time_seconds"]["value"]["f1"]["value"] is None


def test_no_b_response_is_censored():
    events, probes = fixture()
    result = metrics(events, [p for p in probes if p["region"] != "us-west-2"])
    failure = result["failover_time_seconds"]["value"]["f1"]
    assert failure["status"] == "censored" and failure["lower_bound_seconds"] == 19


def test_incomplete_audit_and_iteration_duration():
    events, probes = fixture()
    for event in events:
        if event["eventType"] == "run_finished":
            event["details"]["auditCoverage"] = {}
    result = metrics(events, probes)
    assert result["work_lost"]["value"] == {"iterations": None, "seconds": None}
    assert all(v is None for v in result["duplicate_executions"]["value"].values())


def test_missing_redo_completion_preserves_count():
    events, probes = fixture()
    events = [e for e in events if e["eventType"] != "iteration_completed"]
    result = metrics(events, probes)
    assert result["work_lost"]["value"] == {"iterations": 2, "seconds": None}


@pytest.mark.parametrize("kind,change", [
    ("cost_recorded", lambda d: d.update(amountUsd=-1)),
    ("outcome_verified", lambda d: d.update(correct=not d["correct"])),
    ("divergence_checked", lambda d: d.update(diverged=not d["diverged"])),
    ("tool_started", lambda d: d.pop("attemptId")),
])
def test_invalid_semantic_evidence_is_explicit(kind, change):
    events, probes = fixture()
    event = next(e for e in events if e["eventType"] == kind)
    change(event["details"])
    result = calculate(events, probes)["runs"]["recovery"]
    assert not result["valid"] and result["error"]
    assert len(result["metrics"]) == 7
    assert all(m["value"] is None for m in result["metrics"].values())


def test_conflicting_attempt_and_overlapping_costs():
    events, probes = fixture()
    attempt = copy.deepcopy(next(e for e in events if e["eventType"] == "tool_started"))
    attempt["details"]["key"] = "changed"
    assert "error" in calculate(events + [attempt], probes)["runs"]["recovery"]
    cost = copy.deepcopy(next(e for e in events if e["eventType"] == "cost_recorded"))
    cost["timestamp"] = "2026-11-22T12:00:28+00:00"
    assert "overlapping" in calculate(events + [cost], probes)["runs"]["recovery"]["error"]


def test_unknown_event_does_not_change_results():
    events, probes = fixture()
    extra = dict(events[0], eventType="future_event", details={})
    assert metrics(events + [extra], probes) == metrics(events, probes)


def test_probe_validation(tmp_path):
    source = (FIXTURES / "recovery-probe.csv").read_text()
    path = tmp_path / "probe.csv"
    path.write_text(source + source.splitlines()[1] + "\n")
    rows, issues = read_probes(path)
    assert len(rows) == 4 and not issues
    path.write_text(source.replace(",false,", ",maybe,", 1))
    assert read_probes(path)[1]
    path.write_text("timestamp,bad\n")
    assert read_probes(path)[1]


def test_metrics_cli_json_and_csv(tmp_path):
    output = tmp_path / "metrics.json"
    command = [sys.executable, "experiments/metrics.py", "--events", str(FIXTURES / "recovery.jsonl"),
               "--probe", str(FIXTURES / "recovery-probe.csv"), "--output", str(output)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text())["runs"]["recovery"]["valid"]
    with output.with_suffix(".csv").open() as stream:
        assert len(list(csv.DictReader(stream))) == 7
    command[command.index("--events") + 1] = str(tmp_path / "missing")
    assert subprocess.run(command, capture_output=True, timeout=5).returncode == 1


def test_deadline_failed_tasks_and_no_events():
    events, _ = fixture("normal")
    done = next(e for e in events if e["eventType"] == "task_done" and e["taskId"] == "t2")
    done["timestamp"] = "2026-11-22T12:00:10+00:00"
    events.append(dict(done, timestamp="2026-11-22T12:00:03+00:00", eventType="task_failed", details={"error":"failed"}))
    value = metrics(events, run="normal")["completion_percent"]["value"]
    assert value["done_percent"] == 50 and value["failed"] == 1 and value["unfinished"] == 0
    assert calculate([])["issues"] == ["no events found"]


def test_unfinished_run_and_missing_comparison():
    events, probes = fixture()
    events = [e for e in events if e["eventType"] != "run_finished"]
    compared = next(e for e in events if e["eventType"] == "divergence_checked")
    compared["details"].pop("originalAction")
    result = metrics(events, probes)
    assert result["completion_percent"]["value"]["done_percent"] is None
    assert result["divergence_percent"]["value"] is None
    assert result["divergence_percent"]["uncomparable"] == 1


def test_nested_invalid_shapes_are_reported_not_crashes():
    events, _ = fixture("normal")
    end = next(e for e in events if e["eventType"] == "run_finished")
    end["details"]["auditCoverage"] = []
    result = calculate(events)["runs"]["normal"]
    assert not result["valid"] and "error" in result


def test_estimates_need_sources_and_json_boolean_is_not_a_number():
    events, probes = fixture()
    cost = next(e for e in events if e["eventType"] == "cost_recorded")
    cost["details"]["source"] = "estimate"
    assert metrics(events, probes)["cost_per_task_usd"]["value"]["total_usd"] is None
    comparison = next(e for e in events if e["eventType"] == "divergence_checked" and not e["details"]["diverged"])
    comparison["details"].update(originalAction={"args":1}, resumedAction={"args":True}, diverged=True)
    assert metrics(events, probes)["divergence_percent"]["value"] == 100


def test_null_decision_is_uncomparable_and_missing_task_cannot_affect_rate():
    events, probes = fixture()
    decision = next(e for e in events if e["eventType"] == "divergence_checked" and e["details"]["diverged"])
    decision["details"]["originalAction"] = None
    result = metrics(events, probes)["divergence_percent"]
    assert result["value"] == 0 and result["comparable"] == 1 and result["uncomparable"] == 1
    decision["taskId"] = None
    invalid = calculate(events, probes)["runs"]["recovery"]
    assert not invalid["valid"] and "needs taskId" in invalid["error"]


@pytest.mark.parametrize("kind,field,value", [("tool_started", "attemptId", True),
    ("outbox_written", "key", 1), ("failure_injected", "affectedTaskIds", "t1")])
def test_invalid_identifier_evidence_does_not_produce_counts(kind, field, value):
    events, probes = fixture()
    next(e for e in events if e["eventType"] == kind)["details"][field] = value
    run = calculate(events, probes)["runs"]["recovery"]
    assert not run["valid"] and "error" in run
