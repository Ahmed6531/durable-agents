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


# ---------- report ----------
def audit(replicas, task_ids, events=None):
    """replicas: {region: StateStore}. events: iterable of event records, or None."""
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
    return report


# ---------- I/O ----------
def read_jsonl(paths):
    for path in paths:
        with open(path, encoding="utf-8") as f:
            for line in f:
                rec = parse_event_line(line)
                if rec:
                    yield rec


def read_cloudwatch(since_ms, regions, groups=LOG_GROUPS):
    import boto3
    for region in regions:
        logs = boto3.client("logs", region_name=region)
        kw = dict(logGroupName=groups[region], startTime=since_ms,
                  filterPattern='"tool_completed"')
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
    report = audit(replicas, ids, events)
    text = json.dumps(report, indent=2, default=str)
    print(text)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return 1 if (report["skippedIterations"] or report.get("duplicates")) else 0


if __name__ == "__main__":
    sys.exit(main())
