"""Shared JSON event logger; see docs/metrics.md for event and field semantics."""
import json
import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

_lock = threading.Lock()


def log_event(run_id, region=None, task_id=None, iteration=None, event=None,
              *, jsonl_path=None, **details):
    """Write to stdout and optionally JSONL; return the record. Errors propagate.

    The original five positional arguments and arbitrary detail keywords still work.
    jsonl_path (or EVENT_LOG_PATH) selects an append-only local experiment file.
    """
    for name, value in (("run_id", run_id), ("event", event)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a nonempty string")
    for name, value in (("region", region), ("task_id", task_id)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"{name} must be a nonempty string or None")
    if iteration is not None and (type(iteration) is not int or iteration < 0):
        raise ValueError("iteration must be a nonnegative integer or None")
    now = datetime.now(timezone.utc)
    record = {
        "timestamp": now.isoformat(), "runId": run_id, "region": region,
        "taskId": task_id, "iteration": iteration, "eventType": event,
        "details": details, "ts": now.timestamp(), "event": event,
    }
    line = json.dumps(record, allow_nan=False) + "\n"
    path = jsonl_path if jsonl_path is not None else os.environ.get("EVENT_LOG_PATH")
    with _lock:
        if path is not None:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size:
                with path.open("rb") as existing:
                    existing.seek(-1, 2)
                    if existing.read(1) != b"\n":
                        raise ValueError("existing JSONL must end with a newline; preserve and repair its incomplete tail")
            with path.open("a", encoding="utf-8") as output:
                if output.write(line) != len(line):
                    raise OSError("short JSONL write")
                output.flush()
        if sys.stdout.write(line) != len(line):
            raise OSError("short stdout write")
        sys.stdout.flush()
    return record
