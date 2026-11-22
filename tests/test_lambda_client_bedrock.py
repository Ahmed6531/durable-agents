"""T27: Lambda ToolClient retries with the same key; Bedrock mode builds Converse turns."""
import io
import json

import pytest
from botocore.exceptions import ClientError

from agent.loop import LambdaToolClient, LocalToolClient, make_tool_client
from agent.model import Action, Final, bedrock_messages, bedrock_model
from state import InMemoryStore


class FakeLambda:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def invoke(self, FunctionName, Payload):
        self.calls.append((FunctionName, json.loads(Payload)))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        body, err = r
        out = {"Payload": io.BytesIO(json.dumps(body).encode())}
        if err:
            out["FunctionError"] = "Unhandled"
        return out


OK = ({"ok": True, "result": {"refundId": "rf-1"}, "replayed": False}, False)
TRANSIENT = ({"ok": False, "error": {"code": "TRANSIENT", "message": "throttled"}, "replayed": False}, False)
THROTTLE = ClientError({"Error": {"Code": "TooManyRequestsException", "Message": "slow"}}, "Invoke")


def client(*replies, region="us-west-2"):
    fake = FakeLambda(*replies)
    return LambdaToolClient(region=region, client=fake, backoff_s=0), fake


def test_invokes_region_function_with_contract_payload():
    c, fake = client(OK)
    assert c.call("t1#2#issue_refund", "issue_refund", {"orderId": "ORD-1001", "amount": 45.0})["ok"]
    assert fake.calls == [("agent-issue-refund-usw2",
                           {"key": "t1#2#issue_refund", "tool": "issue_refund",
                            "args": {"orderId": "ORD-1001", "amount": 45.0}})]


@pytest.mark.parametrize("first", [TRANSIENT, THROTTLE, ({"errorMessage": "boom"}, True)])
def test_retries_same_key_until_ok(first):
    c, fake = client(first, OK)
    assert c.call("t1#2#issue_refund", "issue_refund", {})["ok"]
    assert [p["key"] for _, p in fake.calls] == ["t1#2#issue_refund"] * 2


def test_gives_up_as_transient_and_does_not_retry_real_errors():
    c, fake = client(TRANSIENT, TRANSIENT, TRANSIENT)
    assert c.call("k#0#lookup_payment", "lookup_payment", {})["error"]["code"] == "TRANSIENT"
    assert len(fake.calls) == 3
    refused = ({"ok": False, "error": {"code": "NOT_ALLOWED", "message": "above_limit"}, "replayed": False}, False)
    c, fake = client(refused)
    assert c.call("k#0#issue_refund", "issue_refund", {})["error"]["code"] == "NOT_ALLOWED"
    assert len(fake.calls) == 1


def test_make_tool_client_switch(monkeypatch):
    monkeypatch.delenv("TOOL_CLIENT", raising=False)
    assert isinstance(make_tool_client(InMemoryStore()), LocalToolClient)
    monkeypatch.setenv("TOOL_CLIENT", "lambda")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    assert make_tool_client(InMemoryStore()).suffix == "use1"


def test_bedrock_messages_pair_tool_use_and_result():
    history = [{"thought": "", "action": {"tool": "lookup_payment", "args": {"orderId": "ORD-1001"}},
                "observation": {"ok": True, "result": {"found": True}, "replayed": False}}]
    msgs = bedrock_messages("Refund $45.00 for ORD-1001", history)
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[1]["content"][0]["toolUse"] == {"toolUseId": "it0", "name": "lookup_payment",
                                                "input": {"orderId": "ORD-1001"}}
    assert msgs[2]["content"][0]["toolResult"]["toolUseId"] == "it0"


class FakeBedrock:
    def __init__(self, content):
        self.content, self.kwargs = content, None

    def converse(self, **kw):
        self.kwargs = kw
        return {"output": {"message": {"content": self.content}}, "usage": {"inputTokens": 900, "outputTokens": 30}}


def test_bedrock_tool_use_becomes_action_with_usage():
    fake = FakeBedrock([{"text": "Let me check."},
                        {"toolUse": {"toolUseId": "x", "name": "lookup_payment", "input": {"orderId": "ORD-1001"}}}])
    a = bedrock_model([], "t1", 0, ticket="Refund $45.00 for ORD-1001", client=fake, model_id="m")
    assert a == Action("lookup_payment", {"orderId": "ORD-1001"})
    assert a.usage == {"modelId": "m", "inputTokens": 900, "outputTokens": 30}
    assert len(fake.kwargs["toolConfig"]["tools"]) == 4 and fake.kwargs["inferenceConfig"]["temperature"] == 0


@pytest.mark.parametrize("text,answer", [("Denied.", "denied"), ("The refund is now refunded", "refunded"),
                                         ("I am not sure", "i am not sure")])
def test_bedrock_text_becomes_final(text, answer):
    assert bedrock_model([], "t1", 4, client=FakeBedrock([{"text": text}]), model_id="m") == Final(answer)
