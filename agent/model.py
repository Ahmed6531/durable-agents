"""call_model(): Bedrock or a deterministic stub.
The stub derives its randomness from (seed, task_id, iteration), so a resumed
iteration picks the same action after a crash."""
import hashlib, random
from dataclasses import dataclass, field

@dataclass
class Action:
    tool: str
    args: dict = field(default_factory=dict)

@dataclass
class Final:
    answer: str

STUB_TOOLS = ["lookup_payment", "check_refund_policy", "issue_refund", "notify_customer"]

def _rng(seed, task_id, iteration):
    h = hashlib.sha256(f"{seed}|{task_id}|{iteration}".encode()).digest()
    return random.Random(int.from_bytes(h[:8], "big"))

def stub_model(history, task_id, iteration, seed=0, max_iters=4):
    if iteration >= max_iters:
        return Final("done")
    r = _rng(seed, task_id, iteration)
    # fixed order keeps tickets realistic; randomness only varies arguments/early finish
    tool = STUB_TOOLS[min(iteration, len(STUB_TOOLS) - 1)]
    return Action(tool, {"amount": r.randint(5, 200)})

def call_model(history, task_id, iteration, mode="stub", seed=0):
    if mode == "stub":
        return stub_model(history, task_id, iteration, seed)
    raise NotImplementedError("Bedrock mode: AF implements on Day 3 (T27)")

def idempotency_key(task_id, iteration, tool):
    """Never derived from model output."""
    return f"{task_id}#{iteration}#{tool}"

if __name__ == "__main__":
    for run in range(2):
        print([stub_model([], "t1", i) for i in range(5)])
