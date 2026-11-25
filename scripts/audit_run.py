"""T39: audit an experiment run for duplicate tool executions and skipped iterations.

Two sources, because neither is enough on its own:

* The table, read from **each replica** through the StateStore interface. It shows each
  task's status, owner region, lease epoch and history, and whether every iteration has
  its intent, its effect and (for a money tool) its outbox row. It shows a *skipped*
  iteration directly. It cannot show a *duplicate*: tool results are derived from the key
  (tools/common.py), so two regions writing the same outbox key leave one identical row
  (Global Tables keep the last writer).
* The events (`tool_completed` with `replayed: false`), from JSONL files or the service's
  CloudWatch log groups. Two non-replayed executions of one key mean the tool really ran
  twice.
* The outbox row's `region` (which region's Lambda wrote it). A dying instance can lose its
  last log lines (seen in S1 run s1-r2: a refund region A made 27 s after the failure
  started has no event). A row written by a region that has no event for that key is an
  *unlogged execution* and is counted; a row from one region plus a non-replayed event from
  the other is a duplicate even if one side's log was lost.
  Blind spot: if the region whose log was lost also lost the last-writer-wins race on the
  row, its execution leaves no trace here (docs/duplicates.md).

T44 (S2, S3) adds history checks, because the table only keeps each task's latest state:
* `checkpoint_saved` events: a task's checkpoint versions must only go up.
* `task_resumed` events: when a task was taken over, and by which region.
* Stale actions: an intent, tool call, effect or checkpoint by a delivery (attemptId) that
  had been overtaken: another delivery acted on the same or a later iteration after this
  one started. The lease check before each tool call and the guarded checkpoint write must
  stop those (the split-brain guard).
* Optional table samples (`--samples`, JSONL written by the run script, one row per task,
  replica and poll): per replica the version never goes backward, and the owner region
  changes at most once.

Usage (after a run; give the run's task IDs or their common prefix):
  python -m scripts.audit_run --prefix s1-r1- --events-from-cloudwatch --since-min 30
  python -m scripts.audit_run --tasks t1 t2 --events events-a.jsonl events-b.jsonl
Run from the repo root (it imports `state`). Prints a JSON report; exit 1 if any duplicate
money execution or skipped iteration. Read-only: it never writes to the table. CloudWatch
paging is slow on wide windows (about a minute for two days): keep --since-min close to the
run. RUN_ID is not set on the instances, so runs are told apart by task-ID prefix.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict

MONEY_TOOLS = ("issue_refund", "notify_customer")  # contracts §8: tools that change money
LOG_GROUPS = {"us-east-1": "agent-service-use1", "us-west-2": "agent-service-usw2"}


def key_for(task_id, iteration, tool):
    return f"{task_id}#{iteration}#{tool}"  # agent/model.py idempotency_key


# ---------- table ----------
def snapshot(store, task_id):
    """Everything the audit needs about one task, from one replica (read-only)."""
    task = store.get_task(task_id)
    if task is None:
        return None
    cp = store.get_checkpoint(task_id)
    done = cp.iteration if cp else 0
    iterations = []
    for i in range(done + 1):  # +1: an intent may exist for the iteration in flight
        intent = store.get_intent(task_id, i)
        if intent is None and i == done:
            break
        effect = store.get_effect(task_id, i)
        tool = intent.get("tool") if intent else None
        outbox = store.get_outbox(key_for(task_id, i, tool)) if tool in MONEY_TOOLS else None
        iterations.append({"iteration": i, "intent": intent, "effect": effect, "tool": tool,
                           "outbox": outbox, "checkpointed": i < done})
    return {"taskId": task_id, "status": task.status, "ownerRegion": task.owner_region,
            "leaseEpoch": task.lease_epoch, "leaseOwner": task.lease_owner,
            "version": task.version, "iteration": task.iteration,
            "historyLength": len(cp.history) if cp else 0, "iterations": iterations}


def table_problems(snap):
    """(kind, message) pairs for one replica's view of one task. Kinds: "skip" (an
    iteration missing or checkpointed without its intent or effect), "outbox" (money tool
    with no outbox row), "key" (effect under the wrong key), "unfinished"."""
    out = []
    if snap is None:
        return [("unfinished", "task missing in this replica")]
    if snap["historyLength"] != snap["iteration"]:
        out.append(("skip", f"history has {snap['historyLength']} entries but the task is at "
                            f"iteration {snap['iteration']}"))
    seen = [it["iteration"] for it in snap["iterations"] if it["checkpointed"]]
    if seen != list(range(snap["iteration"])):
        out.append(("skip", f"checkpointed iterations {seen} are not 0..{snap['iteration'] - 1}"))
    for it in snap["iterations"]:
        if not it["checkpointed"]:
            continue
        i = it["iteration"]
        if it["intent"] is None:
            out.append(("skip", f"iteration {i} checkpointed without an intent"))
            continue
        if it["tool"] is None:
            continue  # final answer, no tool
        if it["effect"] is None:
            out.append(("skip", f"iteration {i} ({it['tool']}) checkpointed without an effect"))
        elif it["effect"].get("key") != key_for(snap["taskId"], i, it["tool"]):
            out.append(("key", f"iteration {i}: effect key {it['effect'].get('key')} does not match"))
        if it["tool"] in MONEY_TOOLS and it["outbox"] is None:
            out.append(("outbox", f"iteration {i}: money tool {it['tool']} has no outbox row"))
    if snap["status"] not in ("DONE", "FAILED"):
        out.append(("unfinished", f"status {snap['status']}"))
    return out


def divergence(snaps_by_region):
    """Fields on which the replicas disagree (expected for ~1 s after the last write)."""
    fields = ("status", "ownerRegion", "leaseEpoch", "version", "iteration", "historyLength")
    present = {r: s for r, s in snaps_by_region.items() if s is not None}
    if len(present) < len(snaps_by_region):
        return {"present": sorted(present)}
    out = {}
    for f in fields:
        values = {r: s[f] for r, s in present.items()}
        if len(set(map(json.dumps, values.values()))) > 1:
            out[f] = values
    return out


# ---------- events ----------
def parse_event_line(line):
    """An event record from a JSONL line or a CloudWatch message (may carry a prefix)."""
    start = line.find("{")
    if start < 0:
        return None
    try:
        rec = json.loads(line[start:])
    except ValueError:
        return None
    return rec if isinstance(rec, dict) and rec.get("eventType") else None


def executions(events, task_ids):
    """Non-replayed tool executions per idempotency key, for the given tasks."""
    out = defaultdict(list)
    for rec in events:
        if rec.get("eventType") != "tool_completed" or rec.get("taskId") not in task_ids:
            continue
        d = rec.get("details") or {}
        if d.get("replayed") is False and d.get("ok") is not False and d.get("key"):
            out[d["key"]].append({"region": rec.get("region"), "timestamp": rec.get("timestamp"),
                                  "attemptId": d.get("attemptId"), "tool": d.get("tool")})
    return out


ACTION_EVENTS = ("intent_recorded", "tool_started", "tool_completed", "effect_recorded",
                 "checkpoint_saved")


def _ts(rec):
    t = rec.get("ts")
    if isinstance(t, (int, float)):
        return float(t)
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(rec.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _attempt(rec):
    return rec.get("attemptId") or (rec.get("details") or {}).get("attemptId")


def _takeovers(evs):
    """When a task changed hands, for the report: task_resumed events (#108); on app
    versions without them, the first action logged by a new region."""
    found = [{"ts": _ts(e), "region": e.get("region"), "source": "task_resumed",
              "resumeIteration": (e.get("details") or {}).get("resumeIteration")}
             for e in evs if e.get("eventType") == "task_resumed"]
    if found:
        return found
    acts = [e for e in evs if e.get("eventType") in ACTION_EVENTS and e.get("region")]
    for e in acts:
        if e.get("region") != acts[0].get("region"):
            return [{"ts": _ts(e), "region": e.get("region"), "source": "first action by a new region",
                     "resumeIteration": e.get("iteration")}]
    return []


def _overtaken(evs):
    """Stale actions: each delivery runs one iteration under its own attemptId. An action by
    attempt X on iteration i is stale if, after X started, another attempt had already acted
    on iteration i or later: X carried on after being overtaken (a slow worker waking up
    after losing its lease, or two regions at once)."""
    acts = [e for e in evs if e.get("eventType") in ACTION_EVENTS and _attempt(e)
            and isinstance(e.get("iteration"), int)]
    first = {}
    for e in acts:
        first.setdefault(_attempt(e), _ts(e))
    bad = []
    for e in acts:
        x, i, t = _attempt(e), e["iteration"], _ts(e)
        by = next((f for f in acts if _attempt(f) != x and first[x] < _ts(f) < t
                   and f["iteration"] >= i), None)
        if by is not None:
            d = e.get("details") or {}
            bad.append({"event": e.get("eventType"), "region": e.get("region"), "iteration": i,
                        "attemptId": x, "tool": d.get("tool"), "replayed": d.get("replayed"),
                        "overtakenBy": {"attemptId": _attempt(by), "region": by.get("region"),
                                        "iteration": by["iteration"],
                                        "secondsBefore": round(t - _ts(by), 3)}})
    return bad


def history_checks(events, task_ids, samples=None):
    """T44: checkpoint versions only go up, ownership moves at most once, and nobody acts on
    a task after it was taken over from them. Returns report fields."""
    by_task = defaultdict(list)
    for rec in events:
        if rec.get("taskId") in task_ids and _ts(rec) is not None:
            by_task[rec["taskId"]].append(rec)
    backward, takeovers, stale = {}, {}, {}
    for tid in sorted(by_task):
        evs = sorted(by_task[tid], key=_ts)
        versions = [(e.get("details") or {}).get("version") for e in evs
                    if e.get("eventType") == "checkpoint_saved"
                    and not (e.get("details") or {}).get("finalOnly")]
        versions = [v for v in versions if isinstance(v, int)]
        steps = [(a, b) for a, b in zip(versions, versions[1:]) if b <= a]
        if steps:
            backward[tid] = {"source": "checkpoint_saved events", "steps": steps}
        if _takeovers(evs):
            takeovers[tid] = _takeovers(evs)
        bad = _overtaken(evs)
        if bad:
            stale[tid] = bad
    out = {"checkpointVersionsBackward": backward, "takeovers": takeovers,
           "staleActions": stale}
    if samples is not None:
        series = defaultdict(list)
        for s in samples:
            if s.get("taskId") in task_ids:
                series[(s["taskId"], s.get("replica"))].append(s)
        owner_changes = {}
        for (tid, replica), rows in sorted(series.items()):
            rows.sort(key=lambda r: r["ts"])
            vs = [r.get("version") for r in rows if isinstance(r.get("version"), int)]
            steps = [(a, b) for a, b in zip(vs, vs[1:]) if b < a]
            if steps:
                backward.setdefault(tid, {"source": "table samples", "steps": []})
                backward[tid].setdefault("replicas", {})[replica] = steps
            owners = [r.get("ownerRegion") for r in rows if r.get("ownerRegion")]
            changes = sum(1 for a, b in zip(owners, owners[1:]) if a != b)
            owner_changes[tid] = max(owner_changes.get(tid, 0), changes)
        out["ownerRegionChanges"] = owner_changes
        out["ownerChangedMoreThanOnce"] = sorted(t for t, n in owner_changes.items() if n > 1)
        out["samples"] = len(samples)
    return out


# ---------- report ----------
def audit(replicas, task_ids, events=None, samples=None):
    """replicas: {region: StateStore}. events: iterable of event records, or None.
    samples: table samples from the run script (T44), or None."""
    tasks, skipped, unfinished, diverged, holes = {}, [], [], [], []
    outbox_writers = {}  # money key -> region whose Lambda wrote the surviving outbox row
    for tid in task_ids:
        snaps = {region: snapshot(store, tid) for region, store in replicas.items()}
        for s in snaps.values():
            for it in (s or {}).get("iterations", []):
                if it["tool"] in MONEY_TOOLS and it["outbox"]:
                    key = key_for(tid, it["iteration"], it["tool"])
                    outbox_writers.setdefault(key, it["outbox"].get("region"))
        problems = {region: table_problems(s) for region, s in snaps.items()}
        div = divergence(snaps)
        any_snap = next((s for s in snaps.values() if s), None)
        tasks[tid] = {"status": any_snap and any_snap["status"],
                      "ownerRegion": any_snap and any_snap["ownerRegion"],
                      "leaseEpoch": any_snap and any_snap["leaseEpoch"],
                      "iterations": any_snap and any_snap["iteration"],
                      "problems": {r: [m for _, m in p] for r, p in problems.items() if p},
                      "replicaDivergence": div}
        kinds = {kind for ps in problems.values() for kind, _ in ps}
        if "skip" in kinds:
            skipped.append(tid)
        if "unfinished" in kinds:
            unfinished.append(tid)
        if kinds & {"outbox", "key"}:
            holes.append(tid)
        if div:
            diverged.append(tid)

    report = {"tasks": len(task_ids), "replicas": sorted(replicas), "unfinished": unfinished,
              "skippedIterations": skipped, "missingRecords": holes,
              "replicaDivergence": diverged, "perTask": tasks}
    if events is None:
        if samples is not None:
            report.update(history_checks([], set(task_ids), samples))
        report["duplicates"] = None
        report["note"] = "no events given: duplicates cannot be counted from the table alone"
        return report
    ex = executions(events, set(task_ids))
    money = {k: list(v) for k, v in ex.items() if k.rsplit("#", 1)[-1] in MONEY_TOOLS}
    unlogged = {}
    for key, writer in outbox_writers.items():  # rows whose writer left no event
        if writer and writer not in {e["region"] for e in money.get(key, [])}:
            unlogged[key] = writer
            money.setdefault(key, []).append({"region": writer, "timestamp": None,
                                              "attemptId": None, "source": "outbox row only"})
    dup = {k: v for k, v in money.items() if len(v) > 1}
    reads = {k: len(v) for k, v in ex.items() if k not in money and len(v) > 1}
    report.update({
        "moneyExecutions": sum(len(v) for v in money.values()),
        "moneyKeys": len(money),
        "duplicates": len(dup),
        "duplicateKeys": {k: [e["region"] for e in v] for k, v in sorted(dup.items())},
        "duplicateDetail": dict(sorted(dup.items())),
        "unloggedExecutions": dict(sorted(unlogged.items())),  # counted, but no event
        "repeatedReads": reads,  # non-money tools run more than once: harmless, reported
    })
    report.update(history_checks(events, set(task_ids), samples))
    return report


def failed(report):
    """Exit status 1: a duplicate, a skip, or a T44 history violation."""
    return bool(report["skippedIterations"] or report.get("duplicates")
                or report.get("checkpointVersionsBackward") or report.get("staleActions")
                or report.get("ownerChangedMoreThanOnce"))


# ---------- I/O ----------
def read_jsonl(paths):
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for line in f:
                rec = parse_event_line(line)
                if rec:
                    yield rec


def read_samples(paths):
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    yield json.loads(line)


def read_cloudwatch(since_ms, regions, groups=LOG_GROUPS):
    import boto3
    for region in regions:
        logs = boto3.client("logs", region_name=region)
        kw = dict(logGroupName=groups[region], startTime=since_ms,
                  filterPattern=" ".join(f'?"{e}"' for e in ACTION_EVENTS + ("task_resumed",)))
        while True:
            page = logs.filter_log_events(**kw)
            for e in page.get("events", []):
                rec = parse_event_line(e.get("message", ""))
                if rec:
                    yield rec
            if not page.get("nextToken"):
                break
            kw["nextToken"] = page["nextToken"]


def task_ids_with_prefix(store, prefix):
    """Task IDs starting with `prefix`, via a filtered scan of task items (read-only)."""
    from state.dynamo_store import _enc
    items = store._scan(FilterExpression="begins_with(PK, :p) AND SK = :meta",
                        ExpressionAttributeValues=_enc({":p": f"TASK#{prefix}", ":meta": "META"}))
    return sorted(i["taskId"] for i in items)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--tasks", nargs="+")
    who.add_argument("--prefix", help="audit every task whose ID starts with this")
    p.add_argument("--table", default="agent_state")
    p.add_argument("--regions", nargs="+", default=["us-east-1", "us-west-2"])
    p.add_argument("--events", nargs="*", default=[], help="JSONL event files")
    p.add_argument("--events-from-cloudwatch", action="store_true")
    p.add_argument("--since-min", type=float, default=60, help="CloudWatch window, minutes")
    p.add_argument("--samples", nargs="*", default=None,
                   help="T44: JSONL table samples written by the run script")
    p.add_argument("--out", help="also write the report to this file")
    a = p.parse_args(argv)

    from state.dynamo_store import DynamoStore
    replicas = {r: DynamoStore(table_name=a.table, region=r) for r in a.regions}
    ids = a.tasks or task_ids_with_prefix(replicas[a.regions[0]], a.prefix)
    events = None
    if a.events or a.events_from_cloudwatch:
        events = list(read_jsonl(a.events))
        if a.events_from_cloudwatch:
            since = int((time.time() - a.since_min * 60) * 1000)
            events += list(read_cloudwatch(since, a.regions))
    samples = list(read_samples(a.samples)) if a.samples is not None else None
    report = audit(replicas, ids, events, samples)
    text = json.dumps(report, indent=2, default=str)
    print(text)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return 1 if failed(report) else 0


if __name__ == "__main__":
    sys.exit(main())
