import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest

from agent.events import log_event


@pytest.fixture(autouse=True)
def no_external_log(monkeypatch):
    monkeypatch.delenv("EVENT_LOG_PATH", raising=False)


def test_original_interface_and_schema(capsys):
    record = log_event("run-1", "us-east-1", "t1", 0, "tool_completed",
                       ok=True, result={"message": "مرحبا\nworld"})
    assert json.loads(capsys.readouterr().out) == record
    assert set(record) == {"timestamp", "ts", "runId", "region", "taskId",
                           "iteration", "eventType", "event", "details"}
    assert record["runId"] == "run-1" and record["iteration"] == 0
    assert record["region"] == "us-east-1" and record["taskId"] == "t1"
    assert record["event"] == record["eventType"] == "tool_completed"
    timestamp = datetime.fromisoformat(record["timestamp"])
    assert timestamp.utcoffset() == timedelta(0)
    assert timestamp.timestamp() == record["ts"]
    assert record["details"]["ok"] is True


def test_experiment_level_nulls_and_empty_details(capsys):
    record = log_event("r", event="run_started")
    assert record["region"] is record["taskId"] is record["iteration"] is None
    assert record["details"] == {}
    assert json.loads(capsys.readouterr().out) == record


def test_consecutive_append_order_and_env_override(tmp_path, monkeypatch, capsys):
    path = tmp_path / "nested/events.jsonl"
    monkeypatch.setenv("EVENT_LOG_PATH", str(path))
    events = ["task_started", "intent_recorded", "checkpoint_saved", "task_done"]
    for iteration, event in enumerate(events):
        log_event("r", "A", "t", iteration, event)
        assert len(path.read_text().splitlines()) == iteration + 1
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["eventType"] for r in rows] == events
    assert [r["iteration"] for r in rows] == list(range(4))
    assert [json.loads(line) for line in capsys.readouterr().out.splitlines()] == rows
    explicit = tmp_path / "explicit.jsonl"
    log_event("r", event="run_finished", jsonl_path=explicit)
    assert len(path.read_text().splitlines()) == 4
    assert json.loads(explicit.read_text())["eventType"] == "run_finished"


@pytest.mark.parametrize("change", [
    {"run_id": ""}, {"run_id": None}, {"event": " "}, {"event": 3},
    {"region": 12}, {"region": ""}, {"task_id": []}, {"task_id": " "},
    {"iteration": -1}, {"iteration": 1.2}, {"iteration": True},
])
def test_invalid_envelope_writes_nothing(change, tmp_path, capsys):
    args = dict(run_id="r", event="task_started") | change
    path = tmp_path / "events.jsonl"
    with pytest.raises(ValueError):
        log_event(**args, jsonl_path=path)
    assert not path.exists()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("bad", [object(), float("nan"), float("inf"), {"nested": float("nan")}])
def test_non_json_details_write_nothing(bad, tmp_path, capsys):
    path = tmp_path / "events.jsonl"
    with pytest.raises((TypeError, ValueError)):
        log_event("r", event="failed", jsonl_path=path, bad=bad)
    assert not path.exists()
    assert capsys.readouterr().out == ""


def test_file_open_failure_propagates(tmp_path, capsys):
    with pytest.raises(OSError):
        log_event("r", event="run_started", jsonl_path=tmp_path)
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("failure", ["write", "flush", "short_write"])
def test_file_write_failures_propagate(failure, tmp_path, monkeypatch, capsys):
    class BrokenFile:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def write(self, line):
            if failure == "write":
                raise OSError("disk full")
            return 0 if failure == "short_write" else len(line)

        def flush(self):
            raise OSError("flush failed")

    monkeypatch.setattr("agent.events.Path.open", lambda *a, **kw: BrokenFile())
    with pytest.raises(OSError):
        log_event("r", event="x", jsonl_path=tmp_path / "events.jsonl")
    assert capsys.readouterr().out == ""


def test_stdout_failure_propagates(monkeypatch):
    def fail(line):
        raise BrokenPipeError("closed pipe")

    monkeypatch.setattr("agent.events.sys.stdout.write", fail)
    with pytest.raises(BrokenPipeError):
        log_event("r", event="x")


def test_threads_produce_complete_lines(tmp_path, capsys):
    path = tmp_path / "events.jsonl"
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: log_event("r", "A", "t", i, "x", jsonl_path=path), range(30)))
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert sorted(row["iteration"] for row in rows) == list(range(30))
    assert len(capsys.readouterr().out.splitlines()) == 30


def test_unterminated_existing_jsonl_is_preserved_and_rejected(tmp_path, capsys):
    path = tmp_path / "events.jsonl"
    original = b'{"runId":"crashed"'
    path.write_bytes(original)
    with pytest.raises(ValueError, match="newline"):
        log_event("r", event="run_started", jsonl_path=path)
    assert path.read_bytes() == original
    assert capsys.readouterr().out == ""
