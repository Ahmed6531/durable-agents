"""call_model(): Bedrock or a deterministic stub.
The stub reads the ticket and the history, so a resumed iteration picks the same action
after a crash. Its only randomness (message wording) comes from (seed, task_id, iteration)."""
import hashlib, os, random, re
from dataclasses import dataclass, field

@dataclass
class Action:
    tool: str
    args: dict = field(default_factory=dict)
    usage: dict = field(default=None, compare=False)  # Bedrock token counts, for cost metrics

@dataclass
class Final:
    answer: str
    usage: dict = field(default=None, compare=False)

STUB_TOOLS = ["lookup_payment", "check_refund_policy", "issue_refund", "notify_customer"]
ORDER_RE = re.compile(r"ORD-\d{4}")
AMOUNT_RE = re.compile(r"\$(\d+(?:\.\d{2})?)")  # dataset rule: refund requests carry one $ amount

def _rng(seed, task_id, iteration):
    h = hashlib.sha256(f"{seed}|{task_id}|{iteration}".encode()).digest()
    return random.Random(int.from_bytes(h[:8], "big"))

MAX_ITERS = 10  # longest dataset ticket needs 8 (two refunds + notify + final)

def _result(history, tool, order=None):
    for h in history:
        action = h.get("action") or {}
        if action.get("tool") == tool and (order is None or (action.get("args") or {}).get("orderId") == order):
            return (h.get("observation") or {}).get("result") or {}
    return None

def stub_model(history, task_id, iteration, seed=0, max_iters=MAX_ITERS, ticket=""):
    """Policy (data/README.md), per order in ticket order: lookup -> [check -> issue if allowed];
    then one notify -> Final(finalAction). Several orders give "+"-joined sorted outcomes."""
    if iteration >= max_iters:
        return Final("gave_up")
    orders = ORDER_RE.findall(ticket)
    if not orders:
        return Final("no_order")
    amounts = [float(a) for a in AMOUNT_RE.findall(ticket)]
    if amounts and len(amounts) != len(orders):
        return Final("unclear_ticket")  # dataset rule: one $ amount per order in refund requests
    outcomes = []
    for i, order in enumerate(orders):
        amount = amounts[i] if amounts else None
        if _result(history, "lookup_payment", order) is None:
            return Action("lookup_payment", {"orderId": order})
        policy = _result(history, "check_refund_policy", order)
        if amount is not None and policy is None:
            return Action("check_refund_policy", {"orderId": order, "amount": amount})
        refunded = _result(history, "issue_refund", order)
        if policy and policy.get("allowed") and refunded is None:
            return Action("issue_refund", {"orderId": order, "amount": amount})
        if amount is None:
            outcomes.append("informed")
        elif refunded:
            outcomes.append("refunded")
        else:
            outcomes.append("escalated" if policy.get("reason") == "above_limit" else "denied")
    outcome = "+".join(sorted(set(outcomes)))
    if _result(history, "notify_customer") is None:
        greeting = _rng(seed, task_id, iteration).choice(["Hello", "Hi there"])
        return Action("notify_customer", {"orderId": orders[0],
                                          "message": f"{greeting}, your request for {', '.join(orders)}: {outcome}."})
    return Final(outcome)

# ---------- Bedrock (T27): Converse API with the four tools ----------
OUTCOMES = ("refunded", "escalated", "denied", "informed")
SYSTEM = (
    "You are a payment support agent. Handle the customer's ticket with the tools, one tool per turn. "
    "Always call lookup_payment first. For a refund request call check_refund_policy, then issue_refund "
    "only if it says allowed. Always finish by calling notify_customer with a short message. "
    "When notify_customer has succeeded, reply with exactly one word: "
    "refunded (you called issue_refund in this conversation and it succeeded), "
    "escalated (check_refund_policy returned reason above_limit), "
    "denied (check_refund_policy refused for any other reason), "
    "informed (the ticket did not ask for a refund, even if the order was refunded before).")
_ORDER = {"orderId": {"type": "string", "description": "Order id like ORD-1001"}}
_AMOUNT = {"amount": {"type": "number", "description": "Refund amount in USD"}}
TOOL_SPECS = [{"toolSpec": {"name": n, "description": d, "inputSchema": {"json": {
    "type": "object", "properties": p, "required": list(p)}}}} for n, d, p in [
    ("lookup_payment", "Look up a payment by order id.", _ORDER),
    ("check_refund_policy", "Check whether a refund of this amount is allowed.", {**_ORDER, **_AMOUNT}),
    ("issue_refund", "Refund the customer. Only after check_refund_policy allowed it.", {**_ORDER, **_AMOUNT}),
    ("notify_customer", "Send the customer a message about their request.",
     {**_ORDER, "message": {"type": "string"}}),
]]
_clients = {}

def _bedrock(region):
    if region not in _clients:
        import boto3
        from botocore.config import Config
        _clients[region] = boto3.client("bedrock-runtime", region_name=region,
                                        config=Config(retries={"max_attempts": 4, "mode": "adaptive"}))
    return _clients[region]

def bedrock_messages(ticket, history):
    """History -> Converse messages: ticket, then one toolUse/toolResult pair per tool iteration."""
    msgs = [{"role": "user", "content": [{"text": f"Ticket: {ticket}"}]}]
    for i, h in enumerate(history):
        if not h.get("action"):
            continue
        tid = f"it{i}"
        msgs.append({"role": "assistant", "content": [
            {"toolUse": {"toolUseId": tid, "name": h["action"]["tool"], "input": h["action"]["args"]}}]})
        msgs.append({"role": "user", "content": [
            {"toolResult": {"toolUseId": tid, "content": [{"json": h["observation"] or {}}]}}]})
    return msgs

def bedrock_model(history, task_id, iteration, ticket="", max_iters=MAX_ITERS, client=None, model_id=None):
    if iteration >= max_iters:
        return Final("gave_up")
    model_id = model_id or os.environ.get("BEDROCK_MODEL_ID", DEFAULT_BEDROCK_MODEL)
    client = client or _bedrock(os.environ.get("AWS_REGION", "us-east-1"))
    r = client.converse(modelId=model_id, system=[{"text": SYSTEM}], messages=bedrock_messages(ticket, history),
                        toolConfig={"tools": TOOL_SPECS}, inferenceConfig={"maxTokens": 300, "temperature": 0})
    usage = {"modelId": model_id, "inputTokens": r["usage"]["inputTokens"], "outputTokens": r["usage"]["outputTokens"]}
    blocks = r["output"]["message"]["content"]
    for b in blocks:
        if "toolUse" in b:  # one tool per iteration: take the first
            return Action(b["toolUse"]["name"], dict(b["toolUse"]["input"] or {}), usage=usage)
    text = " ".join(b.get("text", "") for b in blocks).lower()
    found = [w for w in re.findall(r"[a-z]+", text) if w in OUTCOMES]
    return Final(found[-1] if found else text.strip()[:200], usage=usage)

DEFAULT_BEDROCK_MODEL = "amazon.nova-lite-v1:0"  # in-region in A and B, no access form (docs/bedrock.md)

def call_model(history, task_id, iteration, mode="stub", seed=0, ticket=""):
    if mode == "stub":
        return stub_model(history, task_id, iteration, seed, ticket=ticket)
    if mode == "bedrock":
        return bedrock_model(history, task_id, iteration, ticket=ticket)
    raise ValueError(f"unknown model mode {mode}")

def idempotency_key(task_id, iteration, tool):
    """Never derived from model output."""
    return f"{task_id}#{iteration}#{tool}"

if __name__ == "__main__":
    for run in range(2):
        print([stub_model([], "t1", i, seed=7, ticket="Refund $45.00 for ORD-1001") for i in range(2)])
