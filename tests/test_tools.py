"""T19: payment tool handlers (contracts §8) against the in-memory store."""
import subprocess
import sys
import zipfile

import pytest
from botocore.exceptions import ClientError

from scripts.package import TOOLS_PATHS, build_zip
from state import InMemoryStore
from tools import check_refund_policy, common, issue_refund, lookup_payment, notify_customer


@pytest.fixture
def store(monkeypatch):
    s = InMemoryStore()
    monkeypatch.setattr(common, "_store", s)
    return s


def req(tool, args, task="t-abc", it=2):
    return {"key": f"{task}#{it}#{tool}", "tool": tool, "args": args}


def test_refund_written_once_and_replayed(store):
    r1 = issue_refund.handler(req("issue_refund", {"orderId": "ORD-1001", "amount": 45.0}))
    r2 = issue_refund.handler(req("issue_refund", {"orderId": "ORD-1001", "amount": 45.0}))
    assert r1["ok"] and r1["replayed"] is False and r1["result"]["status"] == "refunded"
    assert r2 == dict(r1, replayed=True)
    rows = store.list_outbox()
    assert len(rows) == 1
    assert rows[0]["key"] == "t-abc#2#issue_refund" and rows[0]["taskId"] == "t-abc"
    assert rows[0]["iteration"] == 2 and rows[0]["args"] == {"orderId": "ORD-1001", "amount": 45.0}


def test_replay_returns_stored_result_even_if_args_change(store):
    issue_refund.handler(req("issue_refund", {"orderId": "ORD-1001", "amount": 45.0}))
    r = issue_refund.handler(req("issue_refund", {"orderId": "ORD-1002", "amount": 5.0}))
    assert r["replayed"] and r["result"]["orderId"] == "ORD-1001"
    assert len(store.list_outbox()) == 1


def test_new_iteration_is_a_new_key(store):
    issue_refund.handler(req("issue_refund", {"orderId": "ORD-1001", "amount": 10.0}, it=1))
    issue_refund.handler(req("issue_refund", {"orderId": "ORD-1001", "amount": 10.0}, it=2))
    assert len(store.list_outbox()) == 2


@pytest.mark.parametrize("order,amount,reason", [
    ("ORD-1007", 150.0, "above_limit"), ("ORD-1011", 10.0, "payment_failed"),
    ("ORD-1014", 10.0, "disputed"), ("ORD-1018", 10.0, "already_refunded"),
    ("ORD-1001", 50.0, "exceeds_paid"), ("ORD-9999", 10.0, "unknown_order")])
def test_refund_refused_writes_nothing(store, order, amount, reason):
    r = issue_refund.handler(req("issue_refund", {"orderId": order, "amount": amount}))
    assert r == {"ok": False, "error": {"code": "NOT_ALLOWED", "message": reason}, "replayed": False}
    assert check_refund_policy.handler(req("check_refund_policy", {"orderId": order, "amount": amount}))[
        "result"] == {"allowed": False, "reason": reason, "limit": 100.0}
    assert store.list_outbox() == []


@pytest.mark.parametrize("event", [
    {"key": "t-abc#2#lookup_payment", "args": {"orderId": "ORD-1001", "amount": 1}},  # key for another tool
    {"key": "t-abc#x#issue_refund", "args": {"orderId": "ORD-1001", "amount": 1}},
    {"key": "#2#issue_refund", "args": {"orderId": "ORD-1001", "amount": 1}},
    {"key": "t-abc#2#issue_refund", "tool": "notify_customer", "args": {"orderId": "ORD-1001", "amount": 1}},
    {"key": "t-abc#2#issue_refund", "args": {"orderId": "ORD-1001", "amount": True}},
    {"key": "t-abc#2#issue_refund", "args": {"orderId": "ORD-1001", "amount": -5}},
    {"key": "t-abc#2#issue_refund", "args": {"orderId": "ORD-1001", "amount": 1.005}},
    {"key": "t-abc#2#issue_refund", "args": ["ORD-1001"]},
    "not a dict",
])
def test_invalid_requests(store, event):
    r = issue_refund.handler(event)
    assert r["ok"] is False and r["error"]["code"] == "INVALID_ARGS"
    assert store.list_outbox() == []


def test_concurrent_winner_is_returned(store, monkeypatch):
    # The other call wrote the row between our read and our conditional put.
    winner = {"result": {"refundId": "rf-winner"}}
    reads = iter([None, winner])
    monkeypatch.setattr(store, "get_outbox", lambda key: next(reads))
    monkeypatch.setattr(store, "put_outbox", lambda key, rec: (_ for _ in ()).throw(common.AlreadyExists(key)))
    r = issue_refund.handler(req("issue_refund", {"orderId": "ORD-1001", "amount": 1.0}))
    assert r == {"ok": True, "result": {"refundId": "rf-winner"}, "replayed": True}


def test_aws_error_is_transient(store, monkeypatch):
    err = ClientError({"Error": {"Code": "ProvisionedThroughputExceededException", "Message": "slow"}}, "GetItem")
    monkeypatch.setattr(store, "get_outbox", lambda key: (_ for _ in ()).throw(err))
    r = issue_refund.handler(req("issue_refund", {"orderId": "ORD-1001", "amount": 1.0}))
    assert r["ok"] is False and r["error"]["code"] == "TRANSIENT"


def test_read_only_tools_write_no_outbox(store):
    found = lookup_payment.handler(req("lookup_payment", {"orderId": "ORD-1011"}))
    assert found["result"]["status"] == "failed" and found["result"]["found"] is True
    assert lookup_payment.handler(req("lookup_payment", {"orderId": "ORD-0"}))["result"] == {"found": False}
    ok = check_refund_policy.handler(req("check_refund_policy", {"orderId": "ORD-1001", "amount": 20}))
    assert ok["result"]["allowed"] is True
    assert store.list_outbox() == []


def test_notify_customer_once(store):
    e = req("notify_customer", {"orderId": "ORD-1001", "message": "Your refund is on its way."})
    assert notify_customer.handler(e)["replayed"] is False
    assert notify_customer.handler(e)["replayed"] is True
    assert notify_customer.handler(req("notify_customer", {"orderId": "ORD-1001", "message": " "}, it=3))[
        "error"]["code"] == "INVALID_ARGS"
    assert len(store.list_outbox()) == 1


def test_tools_zip_is_self_contained_and_reproducible(tmp_path):
    a = build_zip(str(tmp_path / "a.zip"), paths=TOOLS_PATHS)
    b = build_zip(str(tmp_path / "b.zip"), paths=TOOLS_PATHS)
    assert open(a, "rb").read() == open(b, "rb").read()
    names = zipfile.ZipFile(a).namelist()
    assert "tools/issue_refund.py" in names and "state/dynamo_store.py" in names
    assert not any(n.startswith(("tests/", "service/", "agent/")) or "__pycache__" in n for n in names)
    out = tmp_path / "unzipped"
    zipfile.ZipFile(a).extractall(out)
    # -I: only the unzipped folder is importable, like the Lambda runtime
    code = ("import sys; sys.path.insert(0, sys.argv[1]); "
            "import tools.lookup_payment as m; "
            "print(m.handler({'key': 't#0#lookup_payment', 'args': {'orderId': 'ORD-1001'}})['ok'])")
    run = subprocess.run([sys.executable, "-I", "-c", code, str(out)], capture_output=True, text=True)
    assert run.stdout.strip() == "True", run.stderr
