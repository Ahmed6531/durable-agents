"""One durable agent iteration (T18). Plugs into the worker as session_step:

    worker = Worker(store, queue, session_step=make_step(LambdaToolClient(...)))

Order inside an iteration, with a crash hook at each point (contracts §13):
    model -> [before_intent] intent -> [after_intent] tool -> [after_tool] effect
          -> [before_checkpoint] checkpoint
On a rerun the persisted intent is reused (no new model call) and a persisted effect is
reused (no new tool call). A crash between tool and effect calls the tool again with the
same key, so the Lambda replays its outbox row instead of writing a second one.

Crash point: the crash_point argument or CRASH_POINT raises SimulatedCrash (tests, laptop). On EC2
(TOOL_CLIENT=lambda) it is read from SSM /agents/crash-point (T34) and ends the process.
Slow-down (S3, T45): on EC2 each iteration first sleeps /agents/slow-down-ms, read the same cached way.

Setup A (T37, SETUP=A): the comparison baseline without durability. One delivery runs the whole task
in memory: no intents, no effects, no progress checkpoints, only the final result is saved. A crash
loses everything, so the redelivered message (iteration 0) starts over; repeated tool calls reuse the
same keys, so the Lambdas replay them (replayed=true), which is how the repeated work is counted.
"""
import importlib
import os
import sys
import time
import uuid

from agent.events import log_event
from agent.model import STUB_TOOLS, Action, call_model, idempotency_key
from state import DONE, NEW, RUNNING, AlreadyExists, Checkpoint

CRASH_POINTS = ("before_intent", "after_intent", "after_tool", "before_checkpoint")


class SimulatedCrash(Exception):
    """Raised at the configured crash point; the worker leaves the message for retry."""


SSM_CRASH_PARAM = "/agents/crash-point"
SSM_SLOW_PARAM = "/agents/slow-down-ms"
MAX_SLOW_MS = 300_000  # a typo in the parameter must not park the worker for hours


class SsmCrashPoint:
    """T34: reads /agents/crash-point in this region, at most once per `ttl` seconds.
    Any read error counts as "none", so an SSM outage never crashes the service by accident."""

    def __init__(self, client=None, name=SSM_CRASH_PARAM, ttl=5.0, clock=time.monotonic, default="none"):
        self.client, self.name, self.ttl, self.clock, self.default = client, name, ttl, clock, default
        self.value, self.read_at = default, None

    def __call__(self):
        now = self.clock()
        if self.read_at is None or now - self.read_at >= self.ttl:
            try:
                if self.client is None:
                    import boto3
                    self.client = boto3.client("ssm", region_name=os.environ.get("AWS_REGION", "us-east-1"))
                self.value = self.client.get_parameter(Name=self.name)["Parameter"]["Value"].strip()
            except Exception:
                self.value = self.default
            self.read_at = now
        return self.value


_ssm_crash_point = SsmCrashPoint()
_ssm_slow_down = SsmCrashPoint(name=SSM_SLOW_PARAM, default="0")
SSM_FAILURE_PARAM = "/agents/failure-id"  # written by fail_region.sh in both regions, "none" after reset
_ssm_failure_id = SsmCrashPoint(name=SSM_FAILURE_PARAM, default="none")


def current_failure_id():
    """The failureId of the last injected failure, for task_resumed (metrics correlate on it).
    None off EC2, when unset ("none") or unreadable: a missing ID never stops a resume."""
    if os.environ.get("TOOL_CLIENT") != "lambda":
        return None
    value = (_ssm_failure_id() or "").strip()
    return None if value in ("", "none") else value


def parse_slow_down(value):
    """"1500" -> 1500 ms; anything malformed or negative -> 0; capped at MAX_SLOW_MS."""
    try:
        return min(max(int(float(value)), 0), MAX_SLOW_MS)
    except (TypeError, ValueError, OverflowError):
        return 0


def parse_crash_point(spec):
    """"after_tool" -> ("after_tool", None, None); "after_tool:t1:2" crashes only task t1 at iteration 2.
    Anything malformed -> ("none", None, None)."""
    parts = (spec or "none").split(":")
    try:
        if len(parts) > 3 or parts[0] not in CRASH_POINTS:
            raise ValueError(spec)
        task_id = parts[1] if len(parts) > 1 and parts[1] else None
        iteration = int(parts[2]) if len(parts) > 2 and parts[2] else None
        return parts[0], task_id, iteration
    except ValueError:
        return "none", None, None


def _die():
    """A real crash on EC2: no finally blocks, no lease release; systemd restarts the service."""
    sys.stdout.flush()
    os._exit(70)


class TransientToolError(Exception):
    """Tool answered TRANSIENT; retrying the iteration reuses the same key, so it is safe."""


class ToolClient:
    def call(self, key, tool, args):
        """Return the contracts §8 response {ok, result, replayed} (or {ok: false, error})."""
        raise NotImplementedError


class LocalToolClient(ToolClient):
    """Runs the Lambda handlers in-process against `store` (laptop and tests)."""

    def __init__(self, store):
        from tools import common
        common._store = store  # shortcut: one store per process, fine for the laptop; Lambda client is T27

    def call(self, key, tool, args):
        return importlib.import_module(f"tools.{tool}").handler({"key": key, "tool": tool, "args": args})


REGION_SUFFIX = {"us-east-1": "use1", "us-west-2": "usw2"}  # infra/lambdas.tf names


class LambdaToolClient(ToolClient):
    """Invokes agent-<tool>-<use1|usw2> in this region (T27). Retries TRANSIENT answers, Lambda
    errors and AWS call failures with the SAME key, which is safe because the tool replays its
    outbox row. Still TRANSIENT after `attempts` -> run_iteration raises and the message returns."""

    def __init__(self, region=None, client=None, attempts=3, backoff_s=0.2):
        import boto3
        region = region or os.environ.get("AWS_REGION", "us-east-1")
        self.suffix, self.attempts, self.backoff_s = REGION_SUFFIX[region], attempts, backoff_s
        self.lam = client or boto3.client("lambda", region_name=region)

    def call(self, key, tool, args):
        import json
        from botocore.exceptions import BotoCoreError, ClientError
        name = f"agent-{tool.replace('_', '-')}-{self.suffix}"
        payload = json.dumps({"key": key, "tool": tool, "args": args}).encode()
        for attempt in range(self.attempts):
            try:
                r = self.lam.invoke(FunctionName=name, Payload=payload)
                body = json.loads(r["Payload"].read() or b"{}")
                response = body if "FunctionError" not in r else _transient(f"lambda error: {body}")
            except (ClientError, BotoCoreError) as e:
                response = _transient(str(e))
            if response.get("ok") or response.get("error", {}).get("code") != "TRANSIENT":
                return response
            time.sleep(self.backoff_s * 2 ** attempt)
        return response


def _transient(message):
    return {"ok": False, "error": {"code": "TRANSIENT", "message": message[:500]}, "replayed": False}


def make_tool_client(store):
    """TOOL_CLIENT=lambda on EC2 (Lambdas in this region), local (default) runs the handlers in-process."""
    return LambdaToolClient() if os.environ.get("TOOL_CLIENT", "local") == "lambda" else LocalToolClient(store)


def run_iteration(task, iteration, session, tools, *, mode=None, seed=None, crash_point=None, setup=None):
    """Run iteration `iteration` of task {taskId, ticketText}; returns "continue" or "final".

    `session` is the worker's TaskSession: .store, .call_tool(fn, *args) (checks the lease
    first), .checkpoint(iteration, history, last_result) (version + lease guarded write).
    """
    store, task_id = session.store, task["taskId"]
    mode = mode or os.environ.get("MODEL_MODE", "stub")
    seed = int(os.environ.get("MODEL_SEED", "0")) if seed is None else seed
    crash_point = crash_point or os.environ.get("CRASH_POINT")
    # On EC2 (Lambda tools) with no fixed crash point, the experiment sets it in SSM (T34).
    on_ec2 = os.environ.get("TOOL_CLIENT") == "lambda"
    from_ssm = crash_point is None and on_ec2
    attempt = uuid.uuid4().hex[:12]
    run_id = os.environ.get("RUN_ID", "local")
    region = os.environ.get("AWS_REGION") or os.environ.get("REGION", "local")
    setup = (setup or os.environ.get("SETUP") or "B").upper()  # A | B | C; C runs like B
    current = [iteration]  # setup A walks through every iteration inside this one call

    def ev(event, **details):
        log_event(run_id, region, task_id, current[0], event, attemptId=attempt, **details)

    def crash(point):
        target, target_task, target_iteration = parse_crash_point(_ssm_crash_point() if from_ssm else crash_point)
        if point != target or target_task not in (None, task_id) or target_iteration not in (None, current[0]):
            return
        # Takeovers bump the lease epoch, so after the first crash the recovered run goes through.
        if from_ssm and getattr(getattr(session, "lease", None), "epoch", 0):
            return
        ev("failure_injected", mechanism="crash_point", crashPoint=point)
        if from_ssm:
            _die()
        raise SimulatedCrash(point)

    def slow_down():
        slow_ms = parse_slow_down(_ssm_slow_down()) if on_ec2 else 0
        if slow_ms:  # S3: a slow region; the lease check before the tool call stops it if B took over meanwhile
            ev("slow_down", slowMs=slow_ms)
            time.sleep(slow_ms / 1000)

    if setup == "A":
        return _run_setup_a(task, session, tools, ev, crash, slow_down, current, mode, seed)

    cp = store.get_checkpoint(task_id)
    if cp and cp.iteration > iteration:  # redelivered message for an iteration already checkpointed
        return "final" if "answer" in cp.history[iteration] else "continue"  # one history entry per iteration
    history = list(cp.history) if cp else []
    started = time.time()
    ev("iteration_started", leaseEpoch=getattr(getattr(session, "lease", None), "epoch", None))
    slow_down()

    intent = store.get_intent(task_id, iteration)
    if intent is None:
        ev("model_started", mode=mode)
        decision = call_model(history, task_id, iteration, mode=mode, seed=seed, ticket=task["ticketText"])
        intent = ({"tool": decision.tool, "args": decision.args} if isinstance(decision, Action)
                  else {"final": decision.answer})
        ev("model_completed", mode=mode, decision=intent, **(decision.usage or {}))
        crash("before_intent")
        try:
            store.record_intent(task_id, iteration, intent)
            ev("intent_recorded", action=intent)
        except AlreadyExists:  # an earlier attempt wrote it first: follow that decision
            intent = store.get_intent(task_id, iteration)
            ev("record_conflict", recordType="intent")
        crash("after_intent")

    if "final" in intent:
        entry, outcome = {"thought": "", "action": None, "observation": None, "answer": intent["final"]}, "final"
    else:
        tool, args = intent["tool"], intent["args"]
        key = idempotency_key(task_id, iteration, tool)
        effect = store.get_effect(task_id, iteration)
        if effect is not None:
            observation = effect["observation"]
        else:
            observation = _call_tool(session, tools, key, tool, args, ev)
            crash("after_tool")
            try:
                store.record_effect(task_id, iteration, {"key": key, "observation": observation})
                ev("effect_recorded", key=key, result=observation)
            except AlreadyExists:
                observation = store.get_effect(task_id, iteration)["observation"]
                ev("record_conflict", recordType="effect", key=key)
        entry, outcome = {"thought": "", "action": {"tool": tool, "args": args}, "observation": observation}, "continue"

    crash("before_checkpoint")
    version = session.checkpoint(iteration + 1, history + [entry], {"workerOutcome": outcome})
    ev("checkpoint_saved", version=version, lastIteration=iteration)
    ev("iteration_completed", outcome=outcome, durationMs=int((time.time() - started) * 1000))
    return outcome


def _run_setup_a(task, session, tools, ev, crash, slow_down, current, mode, seed):
    """Setup A: the whole task from iteration 0 in this delivery, nothing saved until the end."""
    store, task_id = session.store, task["taskId"]
    cp = store.get_checkpoint(task_id)
    if cp and cp.last_result == {"workerOutcome": "final"}:  # already finished, message redelivered
        return "final"
    history, iteration = [], 0
    while True:
        current[0] = iteration
        if iteration and hasattr(session, "begin_iteration"):
            session.begin_iteration()  # renew the lease each iteration, like setup B's one message per iteration
        started = time.time()
        ev("iteration_started", setup="A", leaseEpoch=getattr(getattr(session, "lease", None), "epoch", None))
        slow_down()
        ev("model_started", mode=mode)
        decision = call_model(history, task_id, iteration, mode=mode, seed=seed, ticket=task["ticketText"])
        ev("model_completed", mode=mode, decision=({"tool": decision.tool, "args": decision.args}
           if isinstance(decision, Action) else {"final": decision.answer}), **(decision.usage or {}))
        crash("before_intent")  # same four hook points as setup B, but nothing is recorded at them
        crash("after_intent")
        if isinstance(decision, Action):
            key = idempotency_key(task_id, iteration, decision.tool)
            observation = _call_tool(session, tools, key, decision.tool, decision.args, ev)
            crash("after_tool")
            entry, outcome = ({"thought": "", "action": {"tool": decision.tool, "args": decision.args},
                               "observation": observation}, "continue")
        else:
            entry, outcome = {"thought": "", "action": None, "observation": None, "answer": decision.answer}, "final"
        history.append(entry)
        crash("before_checkpoint")
        ev("iteration_completed", setup="A", outcome=outcome, durationMs=int((time.time() - started) * 1000))
        if outcome == "final":
            # Only the result is stored (the service and actual_outcome read it); no progress was saved.
            version = session.checkpoint(len(history), history, {"workerOutcome": "final"})
            ev("checkpoint_saved", setup="A", version=version, lastIteration=iteration, finalOnly=True)
            return "final"
        iteration += 1


def _call_tool(session, tools, key, tool, args, ev):
    if tool not in STUB_TOOLS:  # model output is untrusted: never import an arbitrary module
        return {"ok": False, "error": {"code": "INVALID_ARGS", "message": f"unknown tool {tool}"}, "replayed": False}
    ev("tool_started", key=key, tool=tool, args=args)
    t0 = time.time()
    response = session.call_tool(tools.call, key, tool, args)
    ms = int((time.time() - t0) * 1000)
    if not response.get("ok") and response.get("error", {}).get("code") == "TRANSIENT":
        ev("tool_failed", key=key, tool=tool, error=response["error"], durationMs=ms)
        raise TransientToolError(response["error"].get("message", ""))
    ev("tool_completed", key=key, tool=tool, ok=response.get("ok"), replayed=response.get("replayed"),
       result=response.get("result", response.get("error")), durationMs=ms)
    return response


def make_step(tools, **kw):
    """The worker's session_step: step(task, iteration, session) -> "continue" | "final"."""
    return lambda task, iteration, session: run_iteration(task, iteration, session, tools, **kw)


class LocalSession:
    """Laptop stand-in for Ram's TaskSession (service/state_runtime.py): same methods, no lease."""

    def __init__(self, store, task_id):
        self.store, self.task_id = store, task_id
        self.version = store.get_task(task_id).version

    def call_tool(self, fn, *args):
        return fn(*args)

    def checkpoint(self, iteration, history, last_result=None):
        self.version = self.store.save_checkpoint(Checkpoint(self.task_id, iteration, history, last_result),
                                                  self.version)
        return self.version


def run_task(store, task_id, tools, **kw):
    """Drive a task to DONE on a laptop, one iteration at a time like the worker; resumes from the checkpoint."""
    task = store.get_task(task_id)
    session = LocalSession(store, task_id)
    if task.status == NEW:
        session.version = store.set_status(task_id, RUNNING, session.version)
    iteration = task.iteration
    while run_iteration({"taskId": task_id, "ticketText": task.ticket_text}, iteration, session, tools, **kw) != "final":
        iteration += 1
    store.set_status(task_id, DONE, session.version)
