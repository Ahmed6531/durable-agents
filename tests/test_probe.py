import csv
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from experiments import probe

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def server():
    responses = []
    paths = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            status, body, delay, *length = responses.pop(0) if responses else (200, b'{"region":"us-east-1"}', 0)
            time.sleep(delay)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(length[0] if length else len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}", responses, paths
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join()


@pytest.mark.parametrize("status,body,error,region", [
    (200, b'{"region":"us-west-2","extra":true}', "", "us-west-2"),
    (503, b'{"region":"us-east-1"}', "http_503", "us-east-1"),
    (404, b'not found', "http_404;malformed_json", ""),
    (200, b'not json', "malformed_json", ""),
    (200, b'{"region":"us-east-1","value":NaN}', "malformed_json", ""),
    # Python 3.11 fails to parse this (malformed_json); 3.12+ parses it as a list (missing_region)
    (200, b'[' * 2000 + b']' * 2000, ("malformed_json", "missing_region"), ""),
    (200, b'{"region":"\\ud800"}', "invalid_region", ""),
    (200, b'\xff', "malformed_json", ""),
    (200, b'{}', "missing_region", ""),
    (200, b'[]', "missing_region", ""),
    (200, b'{"region":null}', "missing_region", ""),
    (200, b'{"region":" "}', "missing_region", ""),
    (200, b'{"region":42}', "missing_region", ""),
    (200, b'x' * 65_537, "response_too_large", ""),
])
def test_response_classification(server, status, body, error, region):
    url, responses, paths = server
    responses.append((status, body, 0))
    row = probe.probe_once(url + "/health", 1, "r1", 1)
    assert paths == ["/health"]
    assert row["statusCode"] == status
    allowed = error if isinstance(error, tuple) else (error,)
    assert row["region"] == region and row["error"] in allowed
    assert row["success"] is (allowed == ("",))
    assert row["runId"] == "r1" and row["sequence"] == 1
    start, end = (datetime.fromisoformat(row[key]) for key in ("timestamp", "completedAt"))
    assert start.utcoffset() == end.utcoffset() == timedelta(0)
    assert end >= start and row["latencyMs"] >= 0


def test_connection_refusal():
    # Bound but not listening: reserves the port without a reuse race.
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        row = probe.probe_once(f"http://127.0.0.1:{reserved.getsockname()[1]}/health", 0.2, "r", 1)
    assert row["statusCode"] == row["region"] == ""
    assert row["success"] is False and row["error"]


def test_timeout_includes_elapsed_latency(server):
    url, responses, _ = server
    responses.append((200, b'{"region":"A"}', 0.15))
    row = probe.probe_once(url + "/health", 0.03, "r", 1)
    assert not row["success"] and row["error"]
    assert row["latencyMs"] >= 20


def test_incomplete_response_is_failure(monkeypatch):
    from http.client import IncompleteRead

    class Response:
        code = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            raise IncompleteRead(b'{"region":')

    monkeypatch.setattr(probe, "urlopen", lambda *a, **kw: Response())
    row = probe.probe_once("http://local/health", 1, "r", 1)
    assert row["statusCode"] == 200 and not row["success"]
    assert row["error"].startswith("IncompleteRead")


def test_cli_mock_service_to_csv(server, tmp_path):
    url, responses, paths = server
    responses.extend([(200, b'{"region":"us-east-1"}', 0),
                      (503, b'{"region":"us-east-1"}', 0),
                      (200, b'{"region":"us-west-2"}', 0)])
    output = tmp_path / "nested/probe.csv"
    result = subprocess.run([sys.executable, "experiments/probe.py", "--url", url,
                             "--count", "3", "--interval", "0.01", "--run-id", "integration",
                             "--output", str(output)], cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    with output.open(newline="") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == list(probe.COLUMNS)
        rows = list(reader)
    assert [r["success"] for r in rows] == ["true", "false", "true"]
    assert [r["statusCode"] for r in rows] == ["200", "503", "200"]
    assert [r["sequence"] for r in rows] == ["1", "2", "3"]
    assert rows[-1]["region"] == "us-west-2"
    assert all(r["runId"] == "integration" for r in rows)
    assert paths == ["/health"] * 3
    # Exercise the real CSV-to-calculator boundary, including the failure window.
    from experiments.metrics import calculate, normalize_event, read_probes
    parsed, issues = read_probes(output)
    assert not issues and parsed == rows
    def event(kind, when, **details):
        return normalize_event(dict(timestamp=when, runId='integration', eventType=kind, details=details))
    events = [event('run_started', rows[0]['timestamp'], taskIds=[], scenario='S1', regions={'B': 'us-west-2'}),
              event('failure_injected', rows[1]['timestamp'], failureId='f1', affectedTaskIds=[]),
              event('run_finished', rows[2]['completedAt'], collectionComplete=True, valid=True)]
    metric = calculate(events, parsed)['runs']['integration']['metrics']['failover_time_seconds']['value']['f1']
    expected = (datetime.fromisoformat(rows[2]['completedAt']) - datetime.fromisoformat(rows[1]['timestamp'])).total_seconds()
    assert metric['status'] == 'complete' and metric['value'] == pytest.approx(expected)


class Clock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.mark.parametrize("interval,duration,count,request_time,expected", [
    (1, None, 3, 0.2, [0, 1, 2]),
    (0.5, 1.1, None, 0.1, [0, 0.5, 1]),
    (1, 1, 5, 0, [0]),
    (1, 10, 2, 0, [0, 1]),
    (1, 3, None, 1.5, [0, 1.5]),
])
def test_timing_without_wall_clock_flakiness(monkeypatch, tmp_path, interval, duration,
                                           count, request_time, expected):
    clock = Clock()
    starts = []
    output = tmp_path / "probe.csv"

    def request(url, timeout, run_id, sequence):
        # Previously written rows must be visible before starting the next call.
        with output.open() as stream:
            assert len(list(csv.DictReader(stream))) == sequence - 1
        starts.append(clock.now)
        clock.now += request_time
        return dict.fromkeys(probe.COLUMNS, "") | {"success": True}

    monkeypatch.setattr(probe.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(probe.time, "sleep", clock.sleep)
    monkeypatch.setattr(probe, "probe_once", request)
    assert probe.run_probe("http://local", output, interval=interval, duration=duration,
                           count=count) == len(expected)
    assert starts == pytest.approx(expected)


def test_latency_uses_monotonic_not_wall_clock(monkeypatch):
    ticks = iter([20, 20.125])
    monkeypatch.setattr(probe.time, "monotonic", lambda: next(ticks))

    def fail(*args, **kwargs):
        raise TimeoutError("timeout")

    monkeypatch.setattr(probe, "urlopen", fail)
    row = probe.probe_once("http://local/health", 1, "r", 1)
    assert row["latencyMs"] == 125 and not row["success"]


@pytest.mark.parametrize("kwargs", [
    {}, {"count": 0}, {"count": -1}, {"count": True}, {"count": 1.5},
    {"duration": 0}, {"duration": -1}, {"duration": float("nan")},
    {"count": 1, "interval": 0}, {"count": 1, "interval": float("inf")},
    {"count": 1, "timeout": -1}, {"count": 1, "run_id": ""},
    {"count": 1, "timeout": None}, {"count": 1, "interval": None},
    {"count": 1, "timeout": True}, {"count": 1, "duration": "1"},
])
def test_invalid_settings_do_not_create_output(tmp_path, kwargs):
    output = tmp_path / "probe.csv"
    with pytest.raises(ValueError):
        probe.run_probe("http://local", output, **kwargs)
    assert not output.exists()


@pytest.mark.parametrize("url", ["ftp://host", "http:///health", "http://x:bad",
                                      "http://user:pass@host", "http://x?q=1", "http://x#fragment"])
def test_invalid_urls(url):
    with pytest.raises(ValueError):
        probe.health_url(url)


@pytest.mark.parametrize("url,expected", [("http://local/", "http://local/health"),
                                             ("https://local/health/", "https://local/health"),
                                             ("http://local/api", "http://local/api/health")])
def test_url_normalization(url, expected):
    assert probe.health_url(url) == expected


def test_existing_csv_preserved(tmp_path):
    output = tmp_path / "probe.csv"
    output.write_text("existing evidence")
    with pytest.raises(FileExistsError):
        probe.run_probe("http://local", output, count=1)
    assert output.read_text() == "existing evidence"


def test_interrupt_in_flight_records_failure_and_returns_130(tmp_path, monkeypatch):
    def interrupt(*args, **kw):
        raise KeyboardInterrupt

    monkeypatch.setattr(probe, "urlopen", interrupt)
    output = tmp_path / "probe.csv"
    assert probe.main(["--url", "http://local", "--count", "5", "--output", str(output)]) == 130
    with output.open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 1
    assert rows[0]["success"] == "false" and rows[0]["error"] == "interrupted"


def test_ctrl_c_subprocess_preserves_flushed_rows(server, tmp_path):
    url, _, _ = server
    output = tmp_path / "probe.csv"
    process = subprocess.Popen([sys.executable, "experiments/probe.py", "--url", url,
                                "--count", "20", "--interval", "10", "--output", str(output)],
                               cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if output.exists() and len(output.read_text().splitlines()) >= 2:
                break
            if process.poll() is not None:
                pytest.fail(f"probe exited early: {process.communicate()}")
            time.sleep(0.01)
        else:
            pytest.fail("probe did not flush the first row")
        process.send_signal(signal.SIGINT)
        _, error = process.communicate(timeout=5)
        assert process.returncode == 130 and "preserved" in error
        with output.open() as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == 1 and rows[0]["success"] == "true"
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def test_cli_output_failure(tmp_path, capsys):
    output = tmp_path / "exists.csv"
    output.touch()
    assert probe.main(["--url", "http://local", "--count", "1", "--output", str(output)]) == 1
    assert "output failed" in capsys.readouterr().err


def test_cli_requires_limit(tmp_path):
    with pytest.raises(SystemExit) as exc:
        probe.main(["--url", "http://local", "--output", str(tmp_path / "x.csv")])
    assert exc.value.code == 2


def test_connection_failure_saved_to_csv(tmp_path):
    output = tmp_path / "refused.csv"
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{reserved.getsockname()[1]}"
        assert probe.run_probe(url, output, count=2, interval=0.001, timeout=0.1) == 2
    with output.open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2
    assert all(r["success"] == "false" and r["error"] and r["statusCode"] == "" for r in rows)


def test_csv_flush_failure_not_silenced(tmp_path, monkeypatch, capsys):
    class BrokenFile:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def write(self, line):
            return len(line)

        def flush(self):
            raise OSError("disk full")

    monkeypatch.setattr(probe.Path, "open", lambda *a, **kw: BrokenFile())
    assert probe.main(["--url", "http://local", "--count", "1",
                       "--output", str(tmp_path / "probe.csv")]) == 1
    assert "disk full" in capsys.readouterr().err


def test_truncated_http_body_saved_as_failure(server, tmp_path):
    url, responses, _ = server
    body = b'{"region":"us-east-1"}'
    responses.append((200, body, 0, len(body) + 10))
    output = tmp_path / "truncated.csv"
    assert probe.run_probe(url, output, count=1) == 1
    with output.open() as stream:
        row, = csv.DictReader(stream)
    assert row["statusCode"] == "200"
    assert row["success"] == "false"
    assert row["error"] == "incomplete_response"


@pytest.mark.parametrize("body", [
    b'{"region":"us-east-1","value":NaN}',
    b'[' * 2000 + b']' * 2000,
    b'{"region":"\\ud800"}',
])
def test_invalid_body_does_not_stop_csv_collection(server, tmp_path, body):
    url, responses, _ = server
    responses.append((200, body, 0))
    output = tmp_path / "invalid-then-valid.csv"
    assert probe.run_probe(url, output, count=2, interval=0.001) == 2
    with output.open() as stream:
        rows = list(csv.DictReader(stream))
    assert [row["success"] for row in rows] == ["false", "true"]
    assert rows[0]["error"] and rows[1]["region"] == "us-east-1"
