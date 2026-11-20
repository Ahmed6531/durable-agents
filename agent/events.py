"""Shared event logger. Every component logs through log_event()."""
import json, time, sys

def log_event(run_id, region, task_id, iteration, event, **details):
    rec = {"ts": time.time(), "runId": run_id, "region": region,
           "taskId": task_id, "iteration": iteration, "event": event, "details": details}
    sys.stdout.write(json.dumps(rec) + "\n")
    return rec
