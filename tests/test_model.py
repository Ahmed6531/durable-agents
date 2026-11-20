from agent.model import stub_model, idempotency_key

def test_stub_replays_same_action():
    assert stub_model([], "t1", 2, seed=7) == stub_model([], "t1", 2, seed=7)

def test_key_format():
    assert idempotency_key("t1", 3, "issue_refund") == "t1#3#issue_refund"
