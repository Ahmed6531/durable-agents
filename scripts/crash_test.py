"""T34: crash one ticket at one point in a region, let recovery finish it, then check the result.

    export AWS_PROFILE=durable
    python -m scripts.crash_test --point after_tool --runs 3 --url http://<a_alb_dns>

Each run sets /agents/crash-point to "<point>:<taskId>:<iteration>", so only that ticket's
iteration crashes, and only before the first takeover (agent/loop.py). It waits for the
instances' 5-second cache, submits the ticket, waits for DONE, and always resets the point to
"none". Then it reads the table and checks:
  recovered          the lease epoch went up: the crash happened and another owner took over
  finishedOnce       DONE, with the checkpoint, the task and the history at the same iteration
  noDuplicateOutbox  exactly one outbox row per side-effect call in the history, keyed taskId#iteration#tool
  historyComplete    one entry per iteration, every tool call has an observation, only the last one answers
  outcomeCorrect     actualOutcome equals the dataset's expectedOutcome
One JSON line per run; exit 1 if any check fails. Needs SSM write and DynamoDB read in --region.
"""
import argparse
import json
import sys
import time
import uuid
from pathlib import Path

from agent.loop import CRASH_POINTS, SSM_CRASH_PARAM
from agent.outcome import actual_outcome
from state import DONE, FAILED

EFFECT_TOOLS = ("issue_refund", "notify_customer")  # the tools that write an outbox row
DATASET = Path(__file__).resolve().parents[1] / "data/tickets-v0.jsonl"


def check(store, task_id, expected_outcome):
    """The five checks above, from the table only."""
    task, cp = store.get_task(task_id), store.get_checkpoint(task_id)
    history = cp.history if cp else []
    calls = [((h.get("action") or {}).get("tool"), i) for i, h in enumerate(history)]
    expected_keys = sorted(f"{task_id}#{i}#{tool}" for tool, i in calls if tool in EFFECT_TOOLS)
    keys = sorted(r["idempotencyKey"] for r in store.list_outbox() if r.get("taskId") == task_id)
    answers = [i for i, h in enumerate(history) if "answer" in h]
    return {
        "recovered": task is not None and task.lease_epoch >= 1,
        "finishedOnce": task is not None and task.status == DONE and cp is not None
                        and cp.iteration == task.iteration == len(history),
        "noDuplicateOutbox": keys == expected_keys,
        "historyComplete": bool(history) and answers == [len(history) - 1]
                           and all(h.get("observation") is not None for h in history[:-1]),
        "outcomeCorrect": actual_outcome(store, task_id) == expected_outcome,
    }


def run_once(api, ssm, store, ticket, point, iteration, prefix, timeout, cache_s=6):
    from experiments.run_experiment import request_json
    task_id = f"{prefix}-{point.replace('_', '')}-{uuid.uuid4().hex[:6]}"
    ssm.put_parameter(Name=SSM_CRASH_PARAM, Value=f"{point}:{task_id}:{iteration}", Overwrite=True)
    try:
        time.sleep(cache_s)  # every instance's cached value has expired
        started = time.time()
        request_json(api, "/tasks", method="POST", data={"taskId": task_id, "ticketText": ticket["ticketText"]})
        status = None
        while time.time() - started < timeout:
            try:
                status = request_json(api, f"/tasks/{task_id}")["status"]
            except RuntimeError:  # the crash restarts the service; with one instance the ALB answers 502 meanwhile
                pass
            if status in (DONE, FAILED):
                break
            time.sleep(2)
        seconds = round(time.time() - started, 1)
    finally:
        ssm.put_parameter(Name=SSM_CRASH_PARAM, Value="none", Overwrite=True)
    checks = check(store, task_id, ticket["expectedOutcome"])
    return {"taskId": task_id, "point": point, "iteration": iteration, "status": status,
            "secondsToDone": seconds, "passed": all(checks.values()), **checks}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", required=True, help="service base URL, e.g. the region A ALB")
    p.add_argument("--point", required=True, choices=CRASH_POINTS)
    p.add_argument("--iteration", type=int, default=2, help="2 is issue_refund for v0-01..v0-07")
    p.add_argument("--ticket", default="v0-01", help="taskId in data/tickets-v0.jsonl")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--region", default="us-east-1")
    p.add_argument("--table", default="agent_state")
    p.add_argument("--prefix", default="c34", help="clear later with scripts.clear_tasks --prefix")
    p.add_argument("--timeout", type=float, default=300, help="seconds per run; recovery takes 45-75 s")
    a = p.parse_args(argv)
    ticket = next(t for t in map(json.loads, DATASET.read_text().splitlines()) if t["taskId"] == a.ticket)
    import boto3
    from state.dynamo_store import DynamoStore
    ssm = boto3.client("ssm", region_name=a.region)
    store = DynamoStore(a.table, region=a.region)
    results = [run_once(a.url, ssm, store, ticket, a.point, a.iteration, a.prefix, a.timeout)
               for _ in range(a.runs)]
    for r in results:
        print(json.dumps(r), flush=True)
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
