"""call_model(): Bedrock or a deterministic stub.
The stub reads the ticket and the history, so a resumed iteration picks the same action
after a crash. Its only randomness (message wording) comes from (seed, task_id, iteration)."""
import hashlib, random, re
from dataclasses import dataclass, field

@dataclass
class Action:
    tool: str
    args: dict = field(default_factory=dict)

@dataclass
class Final:
    answer: str

STUB_TOOLS = ["lookup_payment", "check_refund_policy", "issue_refund", "notify_customer"]
ORDER_RE = re.compile(r"ORD-\d{4}")
AMOUNT_RE = re.compile(r"\$(\d+(?:\.\d{2})?)")  # dataset rule: refund requests carry one $ amount

def _rng(seed, task_id, iteration):
    h = hashlib.sha256(f"{seed}|{task_id}|{iteration}".encode()).digest()
    return random.Random(int.from_bytes(h[:8], "big"))

def _result(history, tool):
    for h in history:
        if (h.get("action") or {}).get("tool") == tool:
            return (h.get("observation") or {}).get("result") or {}
    return None

def stub_model(history, task_id, iteration, seed=0, max_iters=8, ticket=""):
    """Policy (data/README.md): lookup -> [check -> issue if allowed] -> notify -> Final(finalAction)."""
    if iteration >= max_iters:
        return Final("gave_up")
    order = ORDER_RE.search(ticket)
    if order is None:
        return Final("no_order")
    order, amount = order.group(0), AMOUNT_RE.search(ticket)
    amount = float(amount.group(1)) if amount else None
    if _result(history, "lookup_payment") is None:
        return Action("lookup_payment", {"orderId": order})
    policy = _result(history, "check_refund_policy")
    if amount is not None and policy is None:
        return Action("check_refund_policy", {"orderId": order, "amount": amount})
    refunded = _result(history, "issue_refund")
    if policy and policy.get("allowed") and refunded is None:
        return Action("issue_refund", {"orderId": order, "amount": amount})
    if amount is None:
        outcome = "informed"
    elif refunded:
        outcome = "refunded"
    else:
        outcome = "escalated" if policy.get("reason") == "above_limit" else "denied"
    if _result(history, "notify_customer") is None:
        greeting = _rng(seed, task_id, iteration).choice(["Hello", "Hi there"])
        return Action("notify_customer", {"orderId": order, "message": f"{greeting}, your request for {order}: {outcome}."})
    return Final(outcome)

def call_model(history, task_id, iteration, mode="stub", seed=0, ticket=""):
    if mode == "stub":
        return stub_model(history, task_id, iteration, seed, ticket=ticket)
    raise NotImplementedError("Bedrock mode: AF implements on Day 3 (T27)")

def idempotency_key(task_id, iteration, tool):
    """Never derived from model output."""
    return f"{task_id}#{iteration}#{tool}"

if __name__ == "__main__":
    for run in range(2):
        print([stub_model([], "t1", i, seed=7, ticket="Refund $45.00 for ORD-1001") for i in range(2)])
