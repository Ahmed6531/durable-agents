"""Did each task of a run reach its expected outcome? Read-only (Day 5 S1 runs, setups A and B).

    AWS_PROFILE=durable python -m scripts.check_outcomes --prefix s1-r1- --dataset data/s1-long5.jsonl

Each task with the prefix is matched to its dataset ticket by ticketText, so any ID scheme works
(the runner's scoped IDs, s1r-1-v1-21, ...). actual_outcome() reads the final answer from the
checkpoint and the side effects from the outbox, so a duplicated refund never counts as correct.
Prints one JSON line per task, then a summary line; exits 1 unless every task is DONE and correct.
"""
import argparse
import json
import sys
from pathlib import Path

from agent.outcome import actual_outcome


def check(store, task_ids, dataset):
    by_text = {t["ticketText"]: t for t in dataset}
    rows = []
    for tid in task_ids:
        task = store.get_task(tid)
        ticket = by_text.get(task.ticket_text) if task else None
        actual = actual_outcome(store, tid) if task else None
        row = {"taskId": tid, "ticket": ticket["taskId"] if ticket else None,
               "status": task.status if task else None, "ownerRegion": task.owner_region if task else None,
               "leaseEpoch": task.lease_epoch if task else None,
               "correct": bool(ticket) and actual == ticket["expectedOutcome"]}
        if not row["correct"]:  # enough to see what went wrong without opening the table
            row.update(expected=ticket["expectedOutcome"] if ticket else None, actual=actual)
        rows.append(row)
    return rows


def summary(rows):
    return {"tasks": len(rows), "done": sum(r["status"] == "DONE" for r in rows),
            "correct": sum(r["correct"] for r in rows),
            # Only a takeover from a live lease bumps the epoch. A region scaled to 0 shuts down
            # cleanly and releases its leases, so its tasks are claimed fresh: read byRegion too.
            "leaseTakeovers": sum((r["leaseEpoch"] or 0) >= 1 for r in rows),
            "byRegion": {reg: sum(r["ownerRegion"] == reg for r in rows)
                         for reg in sorted({r["ownerRegion"] for r in rows if r["ownerRegion"]})}}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--prefix", required=True, help="the run's task ID prefix, 3+ characters")
    p.add_argument("--dataset", default="data/s1-long5.jsonl")
    p.add_argument("--region", default="us-east-1", help="replica to read (both hold every task)")
    p.add_argument("--table", default="agent_state")
    a = p.parse_args(argv)
    if len(a.prefix) < 3:
        p.error("--prefix needs at least 3 characters")
    from scripts.audit_run import task_ids_with_prefix
    from state.dynamo_store import DynamoStore
    store = DynamoStore(table_name=a.table, region=a.region)
    dataset = [json.loads(l) for l in Path(a.dataset).read_text().splitlines() if l.strip()]
    rows = check(store, task_ids_with_prefix(store, a.prefix), dataset)
    for r in rows:
        print(json.dumps(r), flush=True)
    s = summary(rows)
    print(json.dumps({"summary": s}), flush=True)
    return 0 if rows and s["done"] == s["correct"] == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
