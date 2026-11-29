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


def test_verification_cannot_contradict_done_or_dataset():
    events, _ = fixture("normal")
    next(e for e in events if e["eventType"] == "task_done" and e["taskId"] == "t1")["details"]["actualOutcome"] = {"ok": False}
    run = calculate(events)["runs"]["normal"]
    assert not run["valid"] and "error" in run
    events, _ = fixture("normal")
    next(e for e in events if e["eventType"] == "run_started")["details"]["datasetHash"] = "different-dataset"
    assert not calculate(events)["runs"]["normal"]["valid"]


def test_conflicting_json_types_under_same_attempt_are_not_deduplicated():
    events, probes = fixture()
    original = next(e for e in events if e["eventType"] == "tool_started")
    events = [e for e in events if e is original or e["eventType"] != "tool_started"
              or e["details"].get("attemptId") != original["details"]["attemptId"]]
    original["details"]["argument"] = True
    assert calculate(events, probes)["runs"]["recovery"]["valid"]
    duplicate = copy.deepcopy(original)
    duplicate["details"]["argument"] = 1
    assert not calculate(events + [duplicate], probes)["runs"]["recovery"]["valid"]


def test_json_numeric_overflow_is_rejected():
    from experiments.metrics import read_json
    with pytest.raises(ValueError):
        read_json('{"outcome":1e999}')


def test_each_failure_measures_recovery_to_done_or_run_end():
    events, probes = fixture()
    later = copy.deepcopy(next(e for e in events if e["eventType"] == "failure_injected"))
    later["timestamp"] = "2026-11-22T12:00:18+00:00"
    later["details"].update(failureId="f2", affectedTaskIds=["t1", "t3"])
    prior = copy.deepcopy(next(e for e in events if e['eventType'] == 'iteration_started' and e['taskId'] == 't1'))
    prior.update(timestamp='2026-11-22T12:00:17+00:00', region='us-east-1')
    prior['details']['attemptId'] = 'second-failure-a'
    resume = copy.deepcopy(next(e for e in events if e['eventType'] == 'task_resumed' and e['taskId'] == 't1'))
    resume.update(timestamp='2026-11-22T12:00:19+00:00')
    resume['details'].update(failureId='f2', previousRegion='us-east-1')
    events += [prior, resume]
    result = metrics(events + [later], probes)["task_recovery_seconds"]
    assert result["value"]["f1"] == {"t1": 10, "t2": 15, "t3": None}
    assert result["value"]["f2"] == {"t1": 2, "t3": None}
    assert result["lower_bounds"] == {"f1": {"t3": 20}, "f2": {"t3": 12}}


@pytest.mark.parametrize("change", ["late_failure", "negative_window"])
def test_invalid_windows_cannot_report_negative_recovery_bounds(change):
    events, probes = fixture()
    if change == "late_failure":
        next(e for e in events if e["eventType"] == "failure_injected")["timestamp"] = "2026-11-22T12:00:40+00:00"
    else:
        next(e for e in events if e["eventType"] == "run_finished")["details"]["observationEnd"] = "2026-11-22T11:59:59+00:00"
    result = calculate(events, probes)["runs"]["recovery"]
    assert not result["valid"] and "error" in result


def test_output_csv_cannot_replace_its_json_or_an_input(tmp_path):
    from experiments.metrics import write_results
    output = tmp_path / "metrics.csv"
    with pytest.raises(ValueError, match=".json"):
        write_results({"runs": {}}, output)
    assert not output.exists()
    probe = tmp_path / "metrics.csv"
    original = (FIXTURES / "recovery-probe.csv").read_bytes()
    probe.write_bytes(original)
    result = subprocess.run([sys.executable, "experiments/metrics.py", "--events", str(FIXTURES / "recovery.jsonl"),
                             "--probe", str(probe), "--output", str(tmp_path / "metrics.json")],
                            capture_output=True, text=True, timeout=5)
    assert result.returncode == 1 and "overwrite input" in result.stderr
    assert probe.read_bytes() == original


@pytest.mark.parametrize("kind,label", [("side_effect_applied", "side_effects"), ("outbox_written", "outbox_records")])
def test_physical_duplicates_count_distinct_effect_ids_even_with_attempt_metadata(kind, label):
    events, probes = fixture()
    original = next(e for e in events if e["eventType"] == kind)
    original["details"]["attemptId"] = "physical-audit-original"
    replica = copy.deepcopy(original)
    replica["details"]["attemptId"] = "physical-audit-replay"
    result = metrics(events + [replica], probes)
    assert result["duplicate_executions"]["value"][label] == 1


@pytest.mark.parametrize("region", [None, 42, ""])
def test_missing_b_region_cannot_assert_failover_censoring_bound(region):
    events, probes = fixture()
    next(e for e in events if e["eventType"] == "run_started")["details"]["regions"] = {"B": region}
    result = metrics(events, probes)["failover_time_seconds"]["value"]["f1"]
    assert result["value"] is None and result["status"] == "unknown"
    assert result["lower_bound_seconds"] is None


def test_script_confirmation_does_not_hide_earlier_outage_probe():
    events, probes = fixture()
    failure = next(e for e in events if e['eventType'] == 'failure_injected')
    failure['details']['probeWindowStart'] = failure['timestamp']
    # Derive the confirmation from the fixture's actual date instead of assuming it.
    from datetime import timedelta
    from experiments.metrics import timestamp
    failure['timestamp'] = (timestamp(failure['details']['probeWindowStart']) + timedelta(seconds=2)).isoformat()
    result = metrics(events, probes)
    assert result['failover_time_seconds']['value']['f1']['value'] == pytest.approx(3.2)
    assert result['task_recovery_seconds']['value']['f1']['t1'] == 8


def test_probe_window_cannot_begin_after_failure_confirmation():
    from datetime import timedelta
    from experiments.metrics import timestamp
    events, probes=fixture()
    failure=next(e for e in events if e['eventType']=='failure_injected')
    failure['details']['probeWindowStart']=(timestamp(failure['timestamp'])+timedelta(seconds=1)).isoformat()
    result=calculate(events,probes)['runs']['recovery']
    assert 'probeWindowStart' in result['error']


def test_completed_tasks_without_execution_logs_do_not_prove_zero_work_lost():
    events, probes = fixture()
    events = [e for e in events if e['eventType'] not in ('iteration_started', 'iteration_completed', 'task_resumed')]
    assert metrics(events, probes)['work_lost']['value'] == {'iterations': None, 'seconds': None}


def test_regional_resume_requires_actual_a_execution_then_b():
    events,probes=fixture()
    m=metrics(events,probes)
    assert m['task_recovery_seconds']['regional_takeovers']=={'f1':2}
    assert m['task_recovery_seconds']['value']['f1']['t1']==10
    assert m['work_lost']['value']==dict(iterations=2,seconds=5)


@pytest.mark.parametrize('problem',['same_region','missing_region','wrong_previous','missing_prior','ambiguous_prior','missing_mapping'])
def test_failure_id_alone_cannot_verify_regional_recovery(problem):
    events,probes=fixture()
    for e in events:
        if e['eventType']=='task_resumed' and e['taskId']=='t1':
            e['details']['previousRegion']='us-east-1'
            if problem=='same_region':e['region']='us-east-1'
            if problem=='missing_region':e['region']=None
            if problem=='wrong_previous':e['details']['previousRegion']='us-west-2'
    execution=('task_started','iteration_started','model_started','tool_started')
    if problem=='missing_prior':
        events=[e for e in events if not (e['taskId']=='t1' and e['eventType'] in execution and e['region']=='us-east-1')]
    if problem=='ambiguous_prior':
        extra=copy.deepcopy(max((e for e in events if e['taskId']=='t1' and e['eventType'] in execution and e['region']=='us-east-1'),key=lambda e:e['timestamp']))
        extra['region']='us-west-2';extra['details']['attemptId']='ambiguous-b';events.append(extra)
    if problem=='missing_mapping':next(e for e in events if e['eventType']=='run_started')['details']['regions'].pop('A')
    m=metrics(events,probes)
    assert m['task_recovery_seconds']['value']['f1']['t1'] is None
    assert 't1' in m['task_recovery_seconds']['unverified_tasks']['f1']
    assert m['task_recovery_seconds']['regional_takeovers']['f1']==(0 if problem=='missing_mapping' else 1)
    assert m['work_lost']['value']==dict(iterations=None,seconds=None)


def test_same_region_resume_does_not_shift_real_takeover_or_count_a_redo():
    events,probes=fixture()
    local=copy.deepcopy(next(e for e in events if e['eventType']=='task_resumed' and e['taskId']=='t1'))
    local.update(timestamp='2026-11-22T12:00:10.500+00:00',region='us-east-1')
    local['details']['previousRegion']='us-east-1'
    stale=copy.deepcopy(next(e for e in events if e['eventType']=='iteration_started' and e['taskId']=='t1' and e['region']=='us-east-1'))
    stale['timestamp']='2026-11-22T12:00:13+00:00';stale['details']['attemptId']='stale-a'
    m=metrics(events+[local,stale],probes)
    assert m['task_recovery_seconds']['regional_takeovers']=={'f1':2}
    assert m['work_lost']['value']==dict(iterations=2,seconds=5)


def test_regional_resume_before_confirmation_is_not_post_failure_recovery():
    events, probes = fixture()
    failure = next(e for e in events if e['eventType'] == 'failure_injected')
    failure['details']['probeWindowStart'] = '2026-11-22T12:00:08+00:00'
    resume = next(e for e in events if e['eventType'] == 'task_resumed' and e['taskId'] == 't1')
    resume['timestamp'] = '2026-11-22T12:00:09+00:00'
    result = metrics(events, probes)
    assert result['task_recovery_seconds']['value']['f1']['t1'] is None
    assert 't1' in result['task_recovery_seconds']['unverified_tasks']['f1']
    assert result['task_recovery_seconds']['regional_takeovers']['f1'] == 1


def test_instance_crash_keeps_same_region_recovery_and_redo():
    events,_=fixture()
    for e in events:
        e['region']='us-east-1'
        if e['eventType']=='run_started':e['details']['scenario']='S0'
        if e['eventType']=='task_resumed':e['details']['previousRegion']='us-east-1'
    m=metrics(events)
    assert m['task_recovery_seconds']['value']['f1']['t1']==10
    assert m['task_recovery_seconds']['regional_takeovers']=={}
    assert m['work_lost']['value']==dict(iterations=2,seconds=5)
