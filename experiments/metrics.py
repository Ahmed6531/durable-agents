"""Evidence-based Day 2 metrics. No AWS calls; definitions live in docs/metrics.md."""
import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.probe import COLUMNS, _reject_json_constant


def finite_float(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("JSON number exceeds finite range")
    return value


def read_json(text):
    return json.loads(text, parse_constant=_reject_json_constant, parse_float=finite_float)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("timestamp must include timezone")
    return parsed


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def normalize_event(event):
    if not isinstance(event, dict):
        raise ValueError("event must be an object")
    event = dict(event)
    if "timestamp" not in event and number(event.get("ts")):
        event["timestamp"] = datetime.fromtimestamp(event["ts"], timezone.utc).isoformat()
    event["eventType"] = event.get("eventType", event.get("event"))
    for field in ("runId", "eventType"):
        if not isinstance(event.get(field), str) or not event[field].strip():
            raise ValueError(f"missing/invalid {field}")
    timestamp(event["timestamp"])
    if "event" in event and event["event"] != event["eventType"]:
        raise ValueError("conflicting event aliases")
    for field in ("region", "taskId"):
        if event.get(field) is not None and (not isinstance(event[field], str) or not event[field].strip()):
            raise ValueError(f"invalid {field}")
    iteration = event.get("iteration")
    if iteration is not None and (type(iteration) is not int or iteration < 0):
        raise ValueError("invalid iteration")
    if not isinstance(event.get("details"), dict):
        raise ValueError("details must be an object")
    json.dumps(event, allow_nan=False)
    return {key: event.get(key) for key in
            ("timestamp", "runId", "region", "taskId", "iteration", "eventType", "details")}


def read_events(paths):
    events, issues = [], []
    for path in paths:
        try:
            with Path(path).open(encoding="utf-8") as stream:
                for line_no, line in enumerate(stream, 1):
                    try:
                        events.append(normalize_event(read_json(line)))
                    except (KeyError, TypeError, ValueError, OverflowError, RecursionError) as exc:
                        issues.append(f"{path}:{line_no}: {exc}")
        except (OSError, UnicodeError) as exc:
            issues.append(f"{path}: {exc}")
    return events, issues


def read_probes(path):
    rows, issues, seen = [], [], {}
    if path is None:
        return rows, issues
    try:
        with Path(path).open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != list(COLUMNS):
                raise ValueError("probe CSV header does not match Day 1 contract")
            for line_no, row in enumerate(reader, 2):
                try:
                    if set(row) != set(COLUMNS) or any(v is None for v in row.values()):
                        raise ValueError("incomplete probe row")
                    if not row["runId"] or int(row["sequence"]) < 1:
                        raise ValueError("missing runId/invalid sequence")
                    if row["success"] not in ("true", "false"):
                        raise ValueError("invalid success")
                    if not number(float(row["latencyMs"])):
                        raise ValueError("invalid latency")
                    if timestamp(row["completedAt"]) < timestamp(row["timestamp"]):
                        raise ValueError("negative probe duration")
                    if row["statusCode"] and not (row["statusCode"].isdigit() and 100 <= int(row["statusCode"]) <= 599):
                        raise ValueError("invalid HTTP status")
                    if row["success"] == "false" and not row["error"]:
                        raise ValueError("failed probe needs error")
                    if row["success"] == "true" and (row["statusCode"] != "200" or not row["region"] or row["error"]):
                        raise ValueError("invalid successful probe")
                    key = (row["runId"], row["sequence"])
                    if key in seen:
                        if seen[key] != row:
                            raise ValueError("conflicting probe sequence")
                        continue
                    seen[key] = row
                    rows.append(row)
                except (ValueError, TypeError) as exc:
                    issues.append(f"{path}:{line_no}: {exc}")
    except (OSError, ValueError, UnicodeError, csv.Error) as exc:
        issues.append(f"{path}: {exc}")
    return rows, issues


def measurement(value=None, status="unknown", reason=None, **evidence):
    return dict(value=value, status=status, reason=reason, **evidence)


def correlate_recoveries(events, *, task_ids=None, observation_end=None):
    """Annotate only unambiguous task/region/time joins; never mutate source records."""
    result = []
    for raw in events:
        event = dict(raw, details=dict(raw['details']))
        d = event['details']
        if event['eventType'] not in ('recovery_started', 'task_resumed') or d.get('failureCorrelation'):
            result.append(event)
            continue
        if d.get('failureId'):
            d['failureCorrelation'] = 'explicit'
            result.append(event)
            continue
        failures = [f for f in events if f['runId'] == event['runId'] and f['eventType'] == 'failure_injected']
        manifests = [e for e in events if e['runId'] == event['runId'] and e['eventType'] == 'run_started']
        allowed = set(manifests[0]['details'].get('taskIds', [])) if len(manifests) == 1 else set(task_ids or [])
        candidates = []
        for f in failures:
            start = timestamp(f['details'].get('probeWindowStart', f['timestamp']))
            later = [timestamp(x['details'].get('probeWindowStart', x['timestamp'])) for x in failures
                     if timestamp(x['details'].get('probeWindowStart', x['timestamp'])) > start]
            ends = [timestamp(e['details'].get('observationEnd', e['timestamp'])) for e in events
                    if e['runId'] == event['runId'] and e['eventType'] == 'run_finished']
            if not ends and observation_end is not None:
                ends = [timestamp(observation_end)]
            regions = f['details'].get('affectedRegions') or [f.get('region')]
            previous = d.get('previousRegion') or event.get('region')
            when = timestamp(event['timestamp'])
            if (event['taskId'] in allowed and event['taskId'] in f['details'].get('affectedTaskIds', [])
                    and previous is not None and previous in regions and when >= start
                    and (not later or when < min(later)) and (not ends or when <= min(ends))):
                candidates.append(f)
        d['sourceFailureId'] = d.get('failureId')
        d['failureCorrelation'] = 'inferred_task_region_window' if len(candidates) == 1 else 'ambiguous' if candidates else 'unmatched'
        if len(candidates) == 1:
            d['failureId'] = candidates[0]['details']['failureId']
        result.append(event)
    return result


def calculate(events, probes=(), config=None, issues=(), *, snapshots=None):
    """Group by run, reconcile repeated operation IDs, retain explicit uncertainty."""
    grouped, errors = defaultdict(list), list(issues)
    seen = set()
    for raw in events:
        try:
            event = normalize_event(raw)
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
            errors.append(str(exc))
            continue
        key = canonical(event)
        if key not in seen:
            grouped[event["runId"]].append(event)
            seen.add(key)
    if not grouped and not errors:
        errors.append("no events found")
    if snapshots and set(snapshots) - grouped.keys():
        errors.append('snapshot context references a run with no matching events')
    runs = {}
    for run_id, records in sorted(grouped.items()):
        records.sort(key=lambda e: timestamp(e["timestamp"]))
        try:
            runs[run_id] = calculate_run(records, [p for p in probes if p["runId"] == run_id], config or {},
                                         snapshot=(snapshots or {}).get(run_id))
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError, IndexError) as exc:
            runs[run_id] = {"valid": False, "error": f"invalid metric evidence: {exc}", "metrics": {
                name: measurement(reason=str(exc)) for name in (
                    "completion_percent", "failover_time_seconds", "task_recovery_seconds", "work_lost",
                    "duplicate_executions", "divergence_percent", "cost_per_task_usd")}}
        if errors:
            runs[run_id]["valid"] = False
            for metric in runs[run_id].get("metrics", {}).values():
                if metric["status"] != "not_applicable":
                    metric.update(observed=metric["value"], value=None, status="unknown", reason="input errors; see issues")
    return {"runs": runs, "issues": errors}


def resume_boundary(event):
    details = event['details']
    iteration = details.get('resumeIteration', event['iteration'])
    if (type(iteration) is not int or iteration < 0
            or event['iteration'] != iteration
            or details.get('checkpointIteration', iteration) != iteration
            or ('checkpointVersion' in details and iteration > 0 and details['checkpointVersion'] is None)):
        return None
    return iteration


def regional_resume(event, events, regions):
    """A failure ID is correlation, not proof that execution moved from A to B."""
    a, b = regions.get('A'), regions.get('B')
    if not a or not b or a == b or event.get('region') != b:
        return False
    previous = event['details'].get('previousRegion')
    if previous is not None and previous != a:
        return False
    prior = [e for e in events if e['runId'] == event['runId'] and e['taskId'] == event['taskId']
             and e['eventType'] in ('task_started', 'iteration_started', 'model_started', 'tool_started')
             and timestamp(e['timestamp']) < timestamp(event['timestamp'])]
    if not prior:
        return False
    last = max(timestamp(e['timestamp']) for e in prior)
    return {e.get('region') for e in prior if timestamp(e['timestamp']) == last} == {a}


def calculate_run(events, probes, config, *, snapshot=None):
    events = correlate_recoveries(events, task_ids=snapshot.get('taskIds') if isinstance(snapshot, dict) else None,
                                  observation_end=snapshot.get('observationEnd') if isinstance(snapshot, dict) else None)
    by_type = defaultdict(list)
    operation_ids = {}
    for event in events:
        kind, details = event["eventType"], event["details"]
        identity = details.get("attemptId") or details.get("effectId") or details.get("resumeId")
        if identity:
            if not isinstance(identity, str) or not identity.strip():
                raise ValueError("operation IDs must be nonempty strings")
            key = (kind, event["taskId"], event["iteration"], identity)
            if key in operation_ids:
                if canonical({k: v for k, v in operation_ids[key]["details"].items() if k not in ('source', 'sourceRunId')}) != canonical({k: v for k, v in details.items() if k not in ('source', 'sourceRunId')}):
                    raise ValueError(f"conflicting {kind} operation {identity}")
                continue
            operation_ids[key] = event
        by_type[kind].append(event)
    starts, ends = by_type["run_started"], by_type["run_finished"]
    if snapshot is not None:
        if starts or ends or by_type["task_done"] or by_type["outcome_verified"]:
            raise ValueError('snapshot context must not replace or conflict with original run boundaries')
        if (not isinstance(snapshot, dict) or not isinstance(snapshot.get('provenance'), dict)
                or not snapshot['provenance'] or not isinstance(snapshot.get('tasks'), dict)
                or snapshot.get('runId') != events[0]['runId']):
            raise ValueError('invalid external snapshot context/provenance')
        meta = snapshot
        end = dict(valid=False, invalidReason='external snapshot analysis, not original runner collection',
                   collectionComplete=True, observationEnd=snapshot['observationEnd'],
                   auditCoverage={})  # snapshots alone certify no complete attempt/executor audit
    else:
        if len(starts) != 1 or len(ends) > 1:
            raise ValueError("need one run_started and at most one run_finished")
        meta = starts[0]["details"]
        end = ends[0]["details"] if ends else {}
    ids = meta["taskIds"]
    if not isinstance(ids, list) or any(not isinstance(t, str) or not t for t in ids) or len(set(ids)) != len(ids):
        raise ValueError("taskIds must be unique strings")
    complete = end.get("collectionComplete") is True
    deadline = timestamp(end.get("observationEnd", ends[0]["timestamp"] if ends else None)) if ends or snapshot is not None else None
    if starts and deadline is not None and deadline < timestamp(starts[0]["timestamp"]):
        raise ValueError("observationEnd precedes run start")
    task_ids = set(ids)
    iteration_events = {"iteration_started", "iteration_completed", "tool_started", "tool_completed", "tool_failed",
                        "model_started", "model_completed", "model_failed", "intent_recorded", "effect_recorded",
                        "checkpoint_saved", "outbox_written", "side_effect_applied", "divergence_checked"}
    task_events = iteration_events | {"task_done", "task_failed", "task_resumed", "outcome_verified", "task_submitted"}
    for event in events:
        if event["eventType"] in task_events and event["taskId"] is None:
            raise ValueError(f"{event['eventType']} needs taskId")
        if event["eventType"] in iteration_events and event["iteration"] is None:
            raise ValueError(f"{event['eventType']} needs iteration")
        if event["taskId"] is not None and event["taskId"] not in task_ids and event["eventType"] != "task_submission_failed":
            raise ValueError(f"{event['eventType']} references task outside manifest")
    done = {}
    for event in by_type["task_done"]:
        if deadline is None or timestamp(event["timestamp"]) <= deadline:
            done.setdefault(event["taskId"], event)
    verified = {}
    for event in by_type["outcome_verified"]:
        d = event["details"]
        if type(d.get("correct")) is not bool or not {"expectedOutcome", "actualOutcome", "datasetHash"} <= d.keys():
            raise ValueError("outcome_verified needs correctness and expected/actual evidence")
        if d["correct"] != (canonical(d["expectedOutcome"]) == canonical(d["actualOutcome"])):
            raise ValueError("correctness flag conflicts with expected/actual outcomes")
        observed = done.get(event["taskId"], {}).get("details", {})
        if "actualOutcome" in observed and canonical(observed["actualOutcome"]) != canonical(d["actualOutcome"]):
            raise ValueError("verification conflicts with DONE outcome")
        if meta.get("datasetHash") is not None and meta["datasetHash"] != d["datasetHash"]:
            raise ValueError("verification conflicts with run datasetHash")
        if event["taskId"] in verified and verified[event["taskId"]] != d["correct"]:
            raise ValueError("conflicting outcome verification")
        verified[event["taskId"]] = d["correct"]
    snapshot_failed = set()
    if snapshot is not None:
        if set(snapshot['tasks']) != task_ids or not task_ids:
            raise ValueError('snapshot task set must exactly match accepted manifest')
        for tid, task in snapshot['tasks'].items():
            if not isinstance(task, dict) or task.get('status') not in ('NEW', 'RUNNING', 'DONE', 'FAILED'):
                raise ValueError('invalid snapshot task status')
            observed_at = timestamp(task['observedAt'])
            if observed_at > deadline:
                raise ValueError('snapshot observation follows the declared deadline')
            if task['status'] in ('NEW', 'RUNNING') and observed_at != deadline:
                raise ValueError('nonterminal snapshot must be observed at the declared deadline')
            if task['status'] == 'DONE':
                done[tid] = dict(timestamp=None, observedAt=observed_at, details={})
                if ({'expectedOutcome', 'actualOutcome'} <= task.keys()
                        and task['expectedOutcome'] is not None and task['actualOutcome'] is not None):
                    verified[tid] = canonical(task['expectedOutcome']) == canonical(task['actualOutcome'])
            elif task['status'] == 'FAILED':
                snapshot_failed.add(tid)
    failed = {e["taskId"] for e in by_type["task_failed"] if deadline is None or timestamp(e["timestamp"]) <= deadline} - done.keys()
    failed |= snapshot_failed
    n = len(ids)
    completion = {"done_percent": 100 * len(done) / n if n and complete else None,
                  "correct_percent": 100 * sum(verified.get(t) is True for t in done) / n if n and complete else None,
                  "accepted": n, "done": len(done), "correct": sum(verified.get(t) is True for t in done),
                  "incorrect": sum(verified.get(t) is False for t in done),
                  "unverified": sum(t not in verified for t in done), "failed": len(failed), "unfinished": n - len(done) - len(failed)}
    metrics = {"completion_percent": measurement(completion,
        "partial" if complete and n and completion['unverified'] else "complete" if complete and n else "unknown",
        "correct_percent counts only verified-correct tasks; some DONE outcomes remain unverified" if completion['unverified']
        else None if complete and n else "missing collection or empty denominator")}
    failures = by_type["failure_injected"]
    failover, recovery, recovery_bounds, recovery_upper = {}, {}, {}, {}
    regional = meta.get('scenario', config.get('scenario')) != 'S0'
    regions = meta.get('regions', config.get('regions', {}))
    takeovers, unverified_recovery = {}, {}
    for failure in failures:
        d = failure["details"]
        failure_id = d["failureId"]
        if not isinstance(failure_id, str) or not failure_id or not isinstance(d.get("affectedTaskIds"), list):
            raise ValueError("failure needs string failureId and affectedTaskIds list")
        if failure_id in failover:
            raise ValueError("duplicate failureId")
        start = timestamp(failure["timestamp"])
        if deadline is not None and start > deadline:
            raise ValueError("failure outside observation window")
        window_end = min([timestamp(e["timestamp"]) for e in failures if timestamp(e["timestamp"]) > start] +
                         ([deadline] if deadline else [datetime.max.replace(tzinfo=timezone.utc)]))
        if meta.get("scenario", config.get("scenario")) == "S0":
            failover[failure_id] = measurement(status="not_applicable", reason="local-only S0")
        else:
            probe_start = timestamp(d.get('probeWindowStart', failure['timestamp']))
            if probe_start > start:
                raise ValueError('probeWindowStart must not follow failure confirmation')
            failed = [p for p in probes if probe_start <= timestamp(p["timestamp"]) <= window_end and p["success"] == "false"]
            first = min(failed, key=lambda p: timestamp(p["timestamp"])) if failed else None
            region_b = meta.get("regions", config.get("regions", {})).get("B")
            if not isinstance(region_b, str) or not region_b.strip():
                region_b = None
            answered = [p for p in probes if first and region_b and p["success"] == "true" and p["region"] == region_b
                        and timestamp(first["timestamp"]) <= timestamp(p["completedAt"]) <= window_end]
            if answered:
                seconds = (min(timestamp(p["completedAt"]) for p in answered) - timestamp(first["timestamp"])).total_seconds()
                failover[failure_id] = measurement(seconds, "complete")
            else:
                bound = (window_end - timestamp(first["timestamp"])).total_seconds() if first and region_b and deadline else None
                failover[failure_id] = measurement(status="censored" if bound is not None else "unknown",
                                                   reason="missing B region, failed probe or later B success", lower_bound_seconds=bound)
        recovery[failure_id], recovery_bounds[failure_id], recovery_upper[failure_id] = {}, {}, {}
        takeovers[failure_id], unverified_recovery[failure_id] = [], []
        for task in d["affectedTaskIds"]:
            if task not in task_ids:
                raise ValueError("affected task outside manifest")
            completed = done.get(task)
            if snapshot is not None and completed and completed['observedAt'] < start:
                raise ValueError('affected task was already observed DONE before failure')
            if completed and completed["timestamp"] is not None and timestamp(completed["timestamp"]) < start:
                continue
            resumes = [r for r in by_type['task_resumed'] if r['taskId'] == task
                       and r['details'].get('failureId') == failure_id
                       and timestamp(d.get('probeWindowStart', failure['timestamp'])) <= timestamp(r['timestamp']) <= window_end
                       and (not regional or timestamp(r['timestamp']) >= start)
                       and (completed is None or timestamp(r['timestamp']) <= (timestamp(completed['timestamp']) if completed['timestamp'] is not None else completed['observedAt']))
                       and (not regional or regional_resume(r, events, regions))]
            if regional and resumes:
                takeovers[failure_id].append(task)
            if regional and not resumes and (completed or any(r['taskId'] == task and r['details'].get('failureId') == failure_id for r in by_type['task_resumed'])):
                recovery[failure_id][task] = None
                unverified_recovery[failure_id].append(task)
                continue
            seconds = (timestamp(completed["timestamp"]) - start).total_seconds() if completed and completed["timestamp"] is not None else None
            recovery[failure_id][task] = seconds
            if seconds is None and completed and snapshot is not None:
                recovery_upper[failure_id][task] = (completed['observedAt'] - start).total_seconds()
            elif seconds is None:
                recovery_bounds[failure_id][task] = (deadline - start).total_seconds() if deadline else None
    failover_states = {value['status'] for value in failover.values()}
    failover_status = (next(iter(failover_states)) if len(failover_states) == 1 else 'partial') if failures else ('not_applicable' if complete else 'unknown')
    metrics["failover_time_seconds"] = measurement(failover or None, failover_status,
                                                   None if failures else "no injected failure")
    metrics["task_recovery_seconds"] = measurement(recovery or None,
        "partial" if any(unverified_recovery.values()) or any(recovery_upper.values()) and any(recovery_bounds.values()) else
        "bounded" if any(recovery_upper.values()) else "censored" if any(recovery_bounds.values()) else ("complete" if failures else ("not_applicable" if complete else "unknown")),
        lower_bounds=recovery_bounds, upper_bounds=recovery_upper,
        regional_takeovers={fid: len(set(tasks)) for fid, tasks in takeovers.items()} if regional else {},
        unverified_tasks=unverified_recovery if regional else {},
        reason='Regional recovery requires verified A-to-B execution/resume evidence' if any(unverified_recovery.values()) else
               'DONE is known only from a grouped external observation; exact task_done time unavailable' if any(recovery_upper.values()) else None)
    repeats = []
    resume_evidence_complete = True
    for failure in failures:
        for task_id in failure["details"]["affectedTaskIds"]:
            if task_id in done and done[task_id]["timestamp"] is not None and timestamp(done[task_id]["timestamp"]) < timestamp(failure["details"].get("probeWindowStart", failure["timestamp"])):
                continue
            resumes = [r for r in by_type["task_resumed"] if r["taskId"] == task_id
                       and r["details"].get("failureId") == failure["details"]["failureId"]
                       and (not regional or regional_resume(r, events, regions))
                       and resume_boundary(r) is not None
                       and timestamp(r["timestamp"]) >= timestamp(failure["details"].get("probeWindowStart", failure["timestamp"]))]
            # Unfinished/censored tasks may have no execution yet; never call that zero redo.
            executed_after = any(e["taskId"] == task_id and timestamp(e["timestamp"]) >= timestamp(failure["details"].get("probeWindowStart", failure["timestamp"])) for e in by_type["iteration_started"])
            boundary = min((timestamp(r['timestamp']) for r in resumes), default=timestamp(failure['details'].get('probeWindowStart', failure['timestamp'])))
            executed_before = any(e['taskId'] == task_id and timestamp(e['timestamp']) < boundary for e in by_type['iteration_started'])
            if (executed_after or task_id in done) and (not executed_after or not resumes or not executed_before):
                resume_evidence_complete = False
    for event in by_type["iteration_started"]:
        if type(event["iteration"]) is not int or not event["details"].get("attemptId"):
            raise ValueError("iteration_started needs iteration and attemptId")
        matching = [f for f in failures if timestamp(f["details"].get("probeWindowStart", f["timestamp"])) <= timestamp(event["timestamp"])
                    and event["taskId"] in f["details"]["affectedTaskIds"]]
        if not matching:
            continue
        failure = matching[-1]
        resumes = [r for r in by_type["task_resumed"] if r["taskId"] == event["taskId"]
                   and r["details"].get("failureId") == failure["details"]["failureId"]
                   and (not regional or regional_resume(r, events, regions))
                   and (not regional or event.get('region') == r.get('region'))
                   and timestamp(failure["details"].get("probeWindowStart", failure["timestamp"])) <= timestamp(r["timestamp"]) <= timestamp(event["timestamp"])
                   and resume_boundary(r) is not None
                   and event["iteration"] >= resume_boundary(r)]
        boundary = max((timestamp(r['timestamp']) for r in resumes), default=timestamp(failure['timestamp']))
        potential_prior = [e for e in by_type['iteration_started'] if e['taskId'] == event['taskId']
                           and e['iteration'] == event['iteration'] and timestamp(e['timestamp']) < boundary
                           and e['details']['attemptId'] != event['details']['attemptId']]
        # probeWindowStart selects outage probes, not which work predates failure.
        prior = [e for e in potential_prior if timestamp(e['timestamp']) < timestamp(failure['timestamp'])]
        if resumes and prior:
            repeats.append(event)
    durations = {(e["taskId"], e["iteration"], e["details"].get("attemptId")): e["details"].get("durationMs")
                 for e in by_type["iteration_completed"]}
    redo_durations = [durations.get((e["taskId"], e["iteration"], e["details"]["attemptId"])) for e in repeats]
    iteration_covered = complete and end.get("auditCoverage", {}).get("iterations") is True and resume_evidence_complete
    work = {"iterations": len(repeats) if iteration_covered else None,
            "seconds": sum(redo_durations) / 1000 if iteration_covered and all(number(d) for d in redo_durations) else None}
    metrics["work_lost"] = measurement(work, "complete" if work["seconds"] is not None else "partial",
                                        None if work["seconds"] is not None else "incomplete iteration audit/durations")
    duplicates = {}
    for label, kind, identity in (("tool_attempts", "tool_started", "attemptId"),
                                  ("outbox_records", "outbox_written", "effectId"),
                                  ("side_effects", "side_effect_applied", "effectId")):
        observations = by_type[kind]
        counts = defaultdict(set)
        for e in observations:
            if any(not isinstance(e["details"].get(field), str) or not e["details"][field].strip() for field in ("key", identity)):
                raise ValueError(f"{kind} needs key and {identity}")
            counts[e["details"]["key"]].add(e["details"][identity])
        # Missing executor/write audit cannot prove zero physical duplicates.
        covered = complete and end.get("auditCoverage", {}).get(label) is True
        duplicates[label] = sum(max(len(ids) - 1, 0) for ids in counts.values()) if covered else None
    metrics["duplicate_executions"] = measurement(duplicates, "complete" if all(v is not None for v in duplicates.values()) else "partial",
                                                   None if all(v is not None for v in duplicates.values()) else "unknown counts require complete per-kind auditCoverage")
    comparable, divergent, uncomparable = 0, 0, 0
    compared = set()
    for event in by_type["divergence_checked"]:
        d = event["details"]
        key = (event["taskId"], event["iteration"], d["failureId"])
        if key in compared:
            raise ValueError("multiple divergence decisions for one replay")
        compared.add(key)
        if (any(d.get(field) is None for field in ("originalAction", "resumedAction"))
                or any(not isinstance(d.get(field), str) or not d[field] for field in ("originalAttemptId", "resumedAttemptId"))):
            uncomparable += 1
            continue
        differs = canonical(d["originalAction"]) != canonical(d["resumedAction"])
        if type(d.get("diverged")) is not bool or d["diverged"] != differs:
            raise ValueError("divergence flag conflicts with actions")
        comparable += 1
        divergent += differs
    metrics["divergence_percent"] = measurement(100 * divergent / comparable if complete and comparable else None,
        "complete" if complete and comparable else "unknown", "no comparable decisions" if not comparable else None,
        comparable=comparable, divergent=divergent, uncomparable=uncomparable)
    costs = by_type["cost_recorded"]
    total, windows, sources = 0, [], set()
    cost_ok = bool(costs)
    for event in costs:
        d = event["details"]
        if not number(d.get("amountUsd")):
            raise ValueError("invalid cost")
        left, right = timestamp(d["windowStart"]), timestamp(d["windowEnd"])
        if left >= right or any(left < b and a < right for a, b in windows):
            raise ValueError("invalid/overlapping cost allocations")
        windows.append((left, right))
        total += d["amountUsd"]
        cost_ok &= d.get("coverageComplete") is True and bool(d.get("allocationMethod")) and bool(d.get("includedServices"))
        if d.get("source") == "estimate":
            cost_ok &= bool(d.get("priceSource")) and bool(d.get("priceDate")) and bool(d.get("usage"))
        sources.add(d["source"])
    if len(sources) > 1 or not sources <= {"billing", "estimate"}:
        cost_ok = False
    correct = completion["correct"]
    metrics["cost_per_task_usd"] = measurement(
        {"accepted_task": total / n if cost_ok and n else None,
         "verified_correct_task": total / correct if cost_ok and complete and correct else None,
         "total_usd": total if cost_ok else None, "source": next(iter(sources)) if len(sources) == 1 else None},
        "complete" if cost_ok and n else "unknown", None if cost_ok else "missing or incomplete cost allocation")
    return {"valid": end.get("valid") is True, "invalidReason": end.get("invalidReason"), "metrics": metrics,
            "sourceKind": "external_snapshot_analysis" if snapshot is not None else "runner_events"}


def write_results(result, output):
    output = Path(output)
    if output.suffix != ".json":
        raise ValueError("output must use .json; a companion .csv is also written")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    with output.with_suffix(".csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("runId", "metric", "status", "value", "reason"))
        for run_id, run in result["runs"].items():
            for name, metric in run["metrics"].items():
                writer.writerow((run_id, name, metric["status"], json.dumps(metric["value"]), metric["reason"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", nargs="+", required=True)
    parser.add_argument("--probe")
    parser.add_argument("--config")
    parser.add_argument("--snapshot-context", nargs="+", default=[], help="explicit offline snapshot contexts; no fabricated runner events")
    parser.add_argument("--output", required=True, help="JSON path ending .json; also writes companion CSV")
    args = parser.parse_args(argv)
    try:
        output = Path(args.output).resolve()
        inputs = [*args.snapshot_context, *args.events, *([args.probe] if args.probe else []), *([args.config] if args.config else [])]
        if {output, output.with_suffix(".csv")} & {Path(path).resolve() for path in inputs}:
            raise ValueError("output must not overwrite input files")
        if args.snapshot_context and (output.exists() or output.with_suffix('.csv').exists()):
            raise ValueError('snapshot output must be new; preserve original evidence')
        config = {}
        if args.config:
            from experiments.config import load_config
            config = load_config(args.config)
        events, issues = read_events(args.events)
        probes, probe_issues = read_probes(args.probe)
        snapshots = {}
        for path in args.snapshot_context:
            context = read_json(Path(path).read_text())
            if not isinstance(context, dict) or not isinstance(context.get('runId'), str) or not context['runId'] or context['runId'] in snapshots:
                raise ValueError('snapshot contexts need unique runId strings')
            snapshots[context['runId']] = context
        result = calculate(events, probes, config, issues + probe_issues, snapshots=snapshots)
        write_results(result, args.output)
        print(json.dumps(result, indent=2))
        return 1 if result["issues"] or any("error" in r for r in result["runs"].values()) else 0
    except (OSError, ValueError, TypeError) as exc:
        print(f"Metrics failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
