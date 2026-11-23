"""T18 done-when: 20 tickets reach DONE with the expected outcome locally, every tool
iteration logs intent, tool and checkpoint, and a crash at each of the four points
followed by a rerun leaves no second outbox row."""
import json
from pathlib import Path

import pytest

import agent.loop as loop
from agent.loop import CRASH_POINTS, LocalSession, LocalToolClient, SimulatedCrash, run_iteration, run_task
from agent.model import Action, stub_model
from state import DONE, RUNNING, InMemoryStore

TICKETS = [json.loads(l) for l in (Path(__file__).parent.parent / "data/tickets-v0.jsonl").read_text().splitlines()]
V001 = next(t for t in TICKETS if t["taskId"] == "v0-01")  # lookup, check, issue_refund (iteration 2), notify


@pytest.fixture
def store():
    return InMemoryStore()


def events(capsys):
    return [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.startswith("{")]


def rows(store, task_id, tool):
    return [r for r in store.list_outbox() if r["taskId"] == task_id and r["tool"] == tool]


def final_answer(store, task_id):
    return store.get_checkpoint(task_id).history[-1]["answer"]


def test_all_20_tickets_done_with_expected_outcome(store, capsys):
    tools = LocalToolClient(store)
    for t in TICKETS:
        store.create_task(t["taskId"], t["ticketText"])
        run_task(store, t["taskId"], tools)
    log = events(capsys)
    for t in TICKETS:
        tid, exp = t["taskId"], t["expectedOutcome"]
        assert store.get_task(tid).status == DONE, tid
        assert final_answer(store, tid) == exp["finalAction"], tid
        refunds = rows(store, tid, "issue_refund")
        if exp["refund"]:
            assert [(r["args"]["orderId"], r["args"]["amount"]) for r in refunds] == \
                   [(exp["refund"]["orderId"], exp["refund"]["amount"])], tid
        else:
            assert refunds == [], tid
        assert len(rows(store, tid, "notify_customer")) == 1, tid
        tools_called = [h["action"]["tool"] for h in store.get_checkpoint(tid).history if h["action"]]
        assert tools_called == t["expectedTools"], tid
        for i in range(len(t["expectedTools"])):  # each tool iteration: intent, tool, checkpoint, in order
            names = [e["event"] for e in log if e["taskId"] == tid and e["iteration"] == i]
            assert [n for n in names if n in ("intent_recorded", "tool_completed", "checkpoint_saved")] == \
                   ["intent_recorded", "tool_completed", "checkpoint_saved"], (tid, i)


@pytest.mark.parametrize("point", CRASH_POINTS)
def test_crash_during_refund_then_resume(store, capsys, point):
    tools = LocalToolClient(store)
    tid, task = V001["taskId"], {"taskId": V001["taskId"], "ticketText": V001["ticketText"]}
    store.create_task(tid, V001["ticketText"])
    session = LocalSession(store, tid)
    session.version = store.set_status(tid, RUNNING, session.version)
    assert run_iteration(task, 0, session, tools) == "continue"
    assert run_iteration(task, 1, session, tools) == "continue"
    with pytest.raises(SimulatedCrash):
        run_iteration(task, 2, session, tools, crash_point=point)  # the issue_refund iteration
    events(capsys)  # drop the pre-crash log

    run_task(store, tid, tools)  # fresh session, like a new worker after the message reappears
    resumed = [e for e in events(capsys) if e["iteration"] == 2]
    names = [e["event"] for e in resumed]

    assert store.get_task(tid).status == DONE and final_answer(store, tid) == "refunded"
    assert len(rows(store, tid, "issue_refund")) == 1
    assert ("model_started" in names) == (point == "before_intent")  # a recorded intent is reused
    tool_events = [e for e in resumed if e["event"] == "tool_completed"]
    if point == "before_checkpoint":
        assert tool_events == []  # the recorded effect is reused, no second call
    else:
        assert len(tool_events) == 1
        assert tool_events[0]["details"]["replayed"] is (point == "after_tool")


@pytest.mark.parametrize("point", CRASH_POINTS)
def test_crash_mid_long_ticket_then_resume(store, capsys, point):
    """T38: v1-21 refunds two orders; crash at iteration 5 (the second issue_refund)."""
    t = json.loads((Path(__file__).parent.parent / "data/tickets-v1.jsonl").read_text().splitlines()[20])
    assert t["taskId"] == "v1-21"
    tools, task = LocalToolClient(store), {"taskId": "L", "ticketText": t["ticketText"]}
    store.create_task("L", t["ticketText"])
    session = LocalSession(store, "L")
    session.version = store.set_status("L", RUNNING, session.version)
    for i in range(5):
        run_iteration(task, i, session, tools)
    with pytest.raises(SimulatedCrash):
        run_iteration(task, 5, session, tools, crash_point=point)
    run_task(store, "L", tools)
    capsys.readouterr()
    assert store.get_task("L").status == DONE and final_answer(store, "L") == "refunded"
    assert sorted(r["args"]["orderId"] for r in rows(store, "L", "issue_refund")) == ["ORD-1001", "ORD-1006"]
    assert len(store.get_checkpoint("L").history) == 8


def test_redelivered_iteration_does_nothing(store, capsys):
    tools = LocalToolClient(store)
    store.create_task("t1", V001["ticketText"])
    run_task(store, "t1", tools)
    events(capsys)
    session = LocalSession(store, "t1")
    assert run_iteration({"taskId": "t1", "ticketText": V001["ticketText"]}, 2, session, tools) == "continue"
    assert events(capsys) == [] and len(rows(store, "t1", "issue_refund")) == 1


def test_unknown_tool_from_model_is_not_imported(store, monkeypatch, capsys):
    monkeypatch.setattr(loop, "call_model", lambda *a, **k: Action("os", {}))
    store.create_task("t1", "anything")
    session = LocalSession(store, "t1")
    run_iteration({"taskId": "t1", "ticketText": "anything"}, 0, session, LocalToolClient(store))
    assert store.get_effect("t1", 0)["observation"]["error"]["code"] == "INVALID_ARGS"


def test_transient_tool_error_is_retried_with_same_key(store, capsys):
    calls = []

    class Flaky:
        def call(self, key, tool, args):
            calls.append(key)
            if len(calls) == 1:
                return {"ok": False, "error": {"code": "TRANSIENT", "message": "throttled"}, "replayed": False}
            return {"ok": True, "result": {"found": True}, "replayed": False}

    store.create_task("t1", V001["ticketText"])
    session, task = LocalSession(store, "t1"), {"taskId": "t1", "ticketText": V001["ticketText"]}
    with pytest.raises(loop.TransientToolError):
        run_iteration(task, 0, session, Flaky())
    assert store.get_effect("t1", 0) is None
    run_iteration(task, 0, session, Flaky())
    assert calls == ["t1#0#lookup_payment"] * 2 and store.get_effect("t1", 0)["observation"]["ok"]


def test_stub_is_deterministic_for_a_ticket():
    hist = [{"action": {"tool": "lookup_payment", "args": {"orderId": "ORD-1001"}},
             "observation": {"result": {"found": True}}}]
    a = stub_model(hist, "t1", 1, seed=3, ticket=V001["ticketText"])
    assert a == stub_model(hist, "t1", 1, seed=3, ticket=V001["ticketText"])
    assert a == Action("check_refund_policy", {"orderId": "ORD-1001", "amount": 45.0})


# ---------- T34: crash point from SSM on EC2 ----------
class FakeSsm:
    def __init__(self, value):
        self.value, self.calls = value, 0

    def get_parameter(self, Name):
        self.calls += 1
        if isinstance(self.value, Exception):
            raise self.value
        return {"Parameter": {"Name": Name, "Value": self.value}}


def test_ssm_crash_point_is_cached_for_5_seconds_and_fails_safe():
    now, ssm = [0.0], FakeSsm("after_tool")
    read = loop.SsmCrashPoint(ssm, ttl=5, clock=lambda: now[0])
    assert read() == "after_tool"
    ssm.value, now[0] = "none", 4.9
    assert read() == "after_tool" and ssm.calls == 1  # still cached
    now[0] = 5.0
    assert read() == "none" and ssm.calls == 2
    ssm.value, now[0] = RuntimeError("ssm unreachable"), 10.0
    assert read() == "none"  # an SSM error never crashes the service


NONE = ("none", None, None)


@pytest.mark.parametrize("spec, parsed", [
    ("after_tool", ("after_tool", None, None)),
    ("after_tool:t1:2", ("after_tool", "t1", 2)),
    ("before_intent::3", ("before_intent", None, 3)),
    ("before_checkpoint:t1", ("before_checkpoint", "t1", None)),
    (None, NONE), ("", NONE), ("none", NONE), ("bogus", NONE),
    ("after_tool:t1:x", NONE), ("after_tool:t1:2:9", NONE),
])
def test_parse_crash_point(spec, parsed):
    assert loop.parse_crash_point(spec) == parsed


class Died(BaseException):
    """Stands in for os._exit in tests."""


@pytest.mark.parametrize("epoch, target, dies", [
    (0, "v0-01", True),    # first attempt of the targeted task: crash
    (1, "v0-01", False),   # after a takeover (recovery bumped the epoch): run through
    (0, "v0-02", False),   # another task: untouched
])
def test_ssm_crash_point_hits_one_task_iteration_once(store, capsys, monkeypatch, epoch, target, dies):
    monkeypatch.setenv("TOOL_CLIENT", "lambda")
    monkeypatch.delenv("CRASH_POINT", raising=False)
    monkeypatch.setattr(loop, "_ssm_crash_point", lambda: f"after_tool:{target}:2")
    monkeypatch.setattr(loop, "_die", lambda: (_ for _ in ()).throw(Died()))
    tools = LocalToolClient(store)
    tid, task = V001["taskId"], {"taskId": V001["taskId"], "ticketText": V001["ticketText"]}
    store.create_task(tid, V001["ticketText"])
    session = LocalSession(store, tid)
    session.lease = type("Lease", (), {"epoch": epoch})()
    session.version = store.set_status(tid, RUNNING, session.version)
    assert run_iteration(task, 0, session, tools) == "continue"  # untargeted iterations run
    assert run_iteration(task, 1, session, tools) == "continue"
    if dies:
        with pytest.raises(Died):
            run_iteration(task, 2, session, tools)
        assert [e["details"]["crashPoint"] for e in events(capsys) if e["event"] == "failure_injected"] == ["after_tool"]
        assert len(rows(store, tid, "issue_refund")) == 1 and store.get_effect(tid, 2) is None  # died after the tool
    else:
        assert run_iteration(task, 2, session, tools) == "continue"
        assert not [e for e in events(capsys) if e["event"] == "failure_injected"]


# ---------- T45: slow-down from SSM on EC2 (scenario S3) ----------
@pytest.mark.parametrize("value, ms", [
    ("0", 0), ("1500", 1500), ("2.5", 2), (" 40 ", 40), ("-5", 0), ("x", 0), ("", 0), (None, 0),
    ("9999999", loop.MAX_SLOW_MS), ("inf", 0),
])
def test_parse_slow_down(value, ms):
    assert loop.parse_slow_down(value) == ms


def test_ssm_slow_down_read_fails_safe_to_zero():
    read = loop.SsmCrashPoint(FakeSsm(RuntimeError("ssm unreachable")), name=loop.SSM_SLOW_PARAM, default="0")
    assert read() == "0"


@pytest.mark.parametrize("tool_client, slow, slept", [("lambda", "1500", [1.5]), ("lambda", "0", []), ("local", "1500", [])])
def test_slow_down_sleeps_once_per_iteration_on_ec2_only(store, capsys, monkeypatch, tool_client, slow, slept):
    monkeypatch.setenv("TOOL_CLIENT", tool_client)
    monkeypatch.delenv("CRASH_POINT", raising=False)
    monkeypatch.setattr(loop, "_ssm_crash_point", lambda: "none")
    monkeypatch.setattr(loop, "_ssm_slow_down", lambda: slow)
    sleeps = []
    monkeypatch.setattr(loop.time, "sleep", sleeps.append)
    tid, task = V001["taskId"], {"taskId": V001["taskId"], "ticketText": V001["ticketText"]}
    store.create_task(tid, V001["ticketText"])
    session = LocalSession(store, tid)
    session.version = store.set_status(tid, RUNNING, session.version)
    assert run_iteration(task, 0, session, LocalToolClient(store)) == "continue"
    assert sleeps == slept
    assert [e["details"]["slowMs"] for e in events(capsys) if e["event"] == "slow_down"] == [int(s * 1000) for s in slept]
