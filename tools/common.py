"""Shared Lambda plumbing for the payment tools (contracts §8).

Request:  {"key": "<taskId>#<iteration>#<tool>", "tool": "<tool>", "args": {...}}
Response: {"ok": true,  "result": {...}, "replayed": bool}
          {"ok": false, "error": {"code": INVALID_ARGS|NOT_ALLOWED|TRANSIENT, "message": str},
           "replayed": false}

Money-changing tools write one outbox row per key (conditional put). A second call with
the same key returns the stored result with replayed = true and changes nothing.
"""
import hashlib
import os
import time

from state import AlreadyExists

_store = None  # tests set this to an InMemoryStore


def get_store():
    global _store
    if _store is None:
        from state.dynamo_store import DynamoStore  # STATE_TABLE and AWS_REGION from env
        _store = DynamoStore()
    return _store


class ToolError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def parse_key(key, tool):
    """Validate `taskId#iteration#tool`; the key is built by the agent, never by the model."""
    if not isinstance(key, str):
        raise ToolError("INVALID_ARGS", "key must be a string")
    parts = key.rsplit("#", 2)
    if len(parts) != 3 or not parts[0] or not parts[1].isdigit() or parts[2] != tool:
        raise ToolError("INVALID_ARGS", f"key must be taskId#iteration#{tool}")
    return parts[0], int(parts[1])


def require_order(args):
    order_id = args.get("orderId")
    if not isinstance(order_id, str) or not order_id:
        raise ToolError("INVALID_ARGS", "orderId must be a non-empty string")
    return order_id


def require_amount(args):
    amount = args.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0 \
            or round(amount, 2) != amount:
        raise ToolError("INVALID_ARGS", "amount must be a positive number with at most 2 decimals")
    return amount


def short_id(prefix, key):
    """Deterministic id from the key, so a retried call computes the same result."""
    return prefix + hashlib.sha256(key.encode()).hexdigest()[:10]


def _is_aws_error(err):
    return type(err).__module__.split(".")[0] in ("botocore", "boto3")


def run(event, tool, fn, money=False):
    """fn(args, key) -> result dict, or raises ToolError."""
    try:
        if not isinstance(event, dict):
            raise ToolError("INVALID_ARGS", "request must be a JSON object")
        key = event.get("key")
        task_id, iteration = parse_key(key, tool)
        if event.get("tool", tool) != tool:
            raise ToolError("INVALID_ARGS", f"this function is {tool}")
        args = event.get("args") or {}
        if not isinstance(args, dict):
            raise ToolError("INVALID_ARGS", "args must be an object")

        if not money:
            return {"ok": True, "result": fn(args, key), "replayed": False}

        store = get_store()
        stored = store.get_outbox(key)
        if stored is not None:
            return {"ok": True, "result": stored["result"], "replayed": True}
        result = fn(args, key)
        record = {"key": key, "taskId": task_id, "iteration": iteration, "tool": tool,
                  "args": args, "result": result, "region": os.environ.get("AWS_REGION", "local"),
                  "createdAt": int(time.time() * 1000)}
        try:
            store.put_outbox(key, record)
        except AlreadyExists:
            # A concurrent call with the same key won the conditional put: return its row.
            stored = store.get_outbox(key)
            if stored is None:
                raise ToolError("TRANSIENT", "outbox row exists but is not readable yet")
            return {"ok": True, "result": stored["result"], "replayed": True}
        return {"ok": True, "result": result, "replayed": False}
    except ToolError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}, "replayed": False}
    except Exception as e:
        if _is_aws_error(e):  # throttling, network: safe for the caller to retry with the same key
            return {"ok": False, "error": {"code": "TRANSIENT", "message": str(e)}, "replayed": False}
        raise
