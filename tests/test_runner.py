import csv
import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from experiments.config import load_config
from experiments.run_experiment import load_dataset, request_json, run_one

ROOT = Path(__file__).resolve().parents[1]


def local_config(tmp_path, **changes):
    config = load_config(ROOT / "experiments/local.yaml", output_dir=str(tmp_path))
    config.update(changes)
    return config


def test_complete_local_experiment_http_probe_artifacts_and_metrics(tmp_path):
    config = local_config(tmp_path)
    summary = run_one(config, local=True)
    assert summary["valid"] and summary["simulation"]
    output = Path(summary["output"])
    expected = {"config.json", "dataset.jsonl", "tasks.json", "status.json", "summary.json",
                "client-events.jsonl", "probe.csv", "probe-process.log", "metrics.json", "metrics.csv"}
    assert expected <= {p.name for p in output.iterdir()}
    with (output / "probe.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert any(r["success"] == "false" and r["statusCode"] == "503" for r in rows)
    assert any(r["success"] == "true" and r["region"] == "us-west-2" for r in rows)
    result = json.loads((output / "metrics.json").read_text())["runs"][summary["runId"]]["metrics"]
    assert result["completion_percent"]["value"]["done_percent"] == 100
    assert result["completion_percent"]["value"]["correct_percent"] == 50
    assert result["cost_per_task_usd"]["value"]["accepted_task"] is None
    assert result["work_lost"]["value"]["iterations"] is None
    assert result["duplicate_executions"]["value"]["side_effects"] is None
    assert json.loads((output / "config.json").read_text())["seed"] == 7
    with pytest.raises(RuntimeError):
        request_json(summary["apiUrl"], "/health", timeout=0.1)


def test_incomplete_run_preserves_results_without_claiming_completion(tmp_path):
    # A ticket that needs 10 s and a 1 s deadline: the run always times out mid-task. (A 60 ms
    # deadline also ended the run before the probe process had written probe.csv on slower
    # machines, e.g. macOS, which is a different path: an input error instead of a timeout.)
    dataset = tmp_path / "tickets.jsonl"
    dataset.write_text(json.dumps({"taskId": "slow", "ticketText": "synthetic", "completionSeconds": 10}) + "\n")
    config = local_config(tmp_path, dataset=str(dataset), task_timeout_seconds=1)
    config["failure"]["trigger"] = "none"
    config["probe"]["duration_seconds"] = 0.5
    summary = run_one(config, local=True)
    assert not summary["valid"] and any("timeout" in e for e in summary["errors"])
    output = Path(summary["output"])
    result = json.loads((output / "metrics.json").read_text())["runs"][summary["runId"]]
    assert not result["valid"]
    assert result["metrics"]["completion_percent"]["value"]["done_percent"] is None
    assert (output / "tasks.json").exists()


def test_connection_failure_saves_partial_run(tmp_path):
    config = local_config(tmp_path)
    config["failure"]["trigger"] = "none"
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        config["service_url"] = f"http://127.0.0.1:{reserved.getsockname()[1]}"
        summary = run_one(config)
    assert not summary["valid"] and summary["errors"]
    output = Path(summary["output"])
    assert (output / "summary.json").exists() and (output / "metrics.json").exists()


def test_external_script_execution_requires_explicit_flags_and_missing_dataset(tmp_path):
    config = local_config(tmp_path)
    with pytest.raises(ValueError, match="script mode requires"):
        run_one(config, failure_mode='scripts')
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(OSError):
        load_dataset(tmp_path / "missing.jsonl")


@pytest.mark.parametrize("contents", ["", "{}", '[]', '{"taskId":"t","ticketText":"x"}\n{"taskId":"t","ticketText":"x"}'])
def test_invalid_datasets(tmp_path, contents):
    path = tmp_path / "tickets.jsonl"
    path.write_text(contents)
    with pytest.raises(ValueError):
        load_dataset(path)


@pytest.mark.parametrize("change", [dict(runs=0), dict(seed=True), dict(scenario="S4"), dict(setup="D"),
    dict(probe={}), dict(failure={"trigger":"unknown"}), dict(regions={}), dict(task_timeout_seconds=float("nan")),
    dict(service_url="file:///tmp"), dict(dataset="")])
def test_config_validation(tmp_path, change):
    path = tmp_path / "config.yaml"
    config = yaml.safe_load((ROOT / "experiments/local.yaml").read_text())
    config.update(change)
    path.write_text(yaml.safe_dump(config))
    with pytest.raises((ValueError, KeyError)):
        load_config(path)


def test_runs_separated_and_cli_invalid_arguments(tmp_path):
    result = subprocess.run([sys.executable, "experiments/run_experiment.py", "--local", "--runs", "2",
                             "--output-dir", str(tmp_path)], cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    outputs = list(tmp_path.glob("*/summary.json"))
    assert len(outputs) == 2
    summaries = [json.loads(p.read_text()) for p in outputs]
    assert len({s["runId"] for s in summaries}) == 2
    assert all(s["valid"] and s["simulation"] for s in summaries)
    bad = subprocess.run([sys.executable, "experiments/run_experiment.py", "--local", "--runs", "0"],
                         cwd=ROOT, capture_output=True, timeout=5)
    assert bad.returncode == 2


@pytest.mark.parametrize("mode", ["400", "500", "malformed", "timeout", "missing_region"])
def test_real_http_negative_responses(api_server, tmp_path, mode):
    import time
    from experiments.local_api import Handler

    class BadHandler(Handler):
        def do_GET(self):
            if mode in ("400", "500"):
                self.reply(int(mode), {"error": "deliberate test failure"})
            elif mode == "malformed":
                self.send_response(200)
                self.send_header("Content-Length", "3")
                self.end_headers()
                self.wfile.write(b'bad')
            elif mode == "timeout":
                time.sleep(0.05)
                self.reply(200, {"region": "us-east-1"})
            else:
                self.reply(200, {})

    api_server.RequestHandlerClass = BadHandler
    config = local_config(tmp_path, service_url=api_server.url, request_timeout_seconds=0.01)
    config["failure"]["trigger"] = "none"
    summary = run_one(config)
    assert not summary["valid"] and summary["errors"]
    assert (Path(summary["output"]) / "summary.json").exists()
    if mode in ("400", "500"):
        assert any(mode in error for error in summary["errors"])


def test_config_invalid_yaml_and_cli_missing_events(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("probe: [\n")
    with pytest.raises(ValueError, match="invalid YAML"):
        load_config(path)
    result = subprocess.run([sys.executable, "experiments/metrics.py", "--events", str(tmp_path / "absent"),
                             "--output", str(tmp_path / "metrics.json")], capture_output=True, text=True, timeout=5)
    assert result.returncode == 1 and "No such file" in result.stdout


def test_missing_collected_events_cannot_produce_success(tmp_path):
    config = local_config(tmp_path)
    config["probe"]["duration_seconds"] = 0.7
    summary = run_one(config, local=True, event_files=[tmp_path / "missing"])
    assert not summary["valid"] and any("collection failed" in e for e in summary["errors"])


def test_external_baseline_preserves_endpoint_simulation_label(api_server, tmp_path):
    config = local_config(tmp_path, service_url=api_server.url)
    config["failure"]["trigger"] = "none"
    config["probe"]["duration_seconds"] = 0.7
    summary = run_one(config)
    assert summary["valid"] and summary["simulation"]
    result = json.loads((Path(summary["output"]) / "metrics.json").read_text())["runs"][summary["runId"]]["metrics"]
    assert result["completion_percent"]["value"]["done_percent"] == 100
    assert result["completion_percent"]["value"]["unverified"] == 2


def test_runner_ctrl_c_saves_partial_artifacts_and_closes_api(tmp_path):
    import signal
    import time
    config = yaml.safe_load((ROOT / "experiments/local.yaml").read_text())
    dataset = tmp_path / "tickets.jsonl"
    dataset.write_text(json.dumps({"taskId":"slow", "ticketText":"synthetic", "completionSeconds":10}) + "\n")
    config.update(dataset=str(dataset), output_dir=str(tmp_path / "runs"), task_timeout_seconds=10)
    config["probe"]["duration_seconds"] = 10
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config))
    process = subprocess.Popen([sys.executable, "experiments/run_experiment.py", "--local", "--config", str(config_path)],
                                cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            files = list((tmp_path / "runs").glob("*/probe.csv"))
            if files and len(files[0].read_text().splitlines()) > 1:
                break
            time.sleep(0.01)
        else:
            pytest.fail("probe did not start")
        process.send_signal(signal.SIGINT)
        stdout, stderr = process.communicate(timeout=5)
        assert process.returncode == 1, stdout + stderr
        summary_path = next((tmp_path / "runs").glob("*/summary.json"))
        summary = json.loads(summary_path.read_text())
        assert not summary["valid"] and "interrupted" in summary["errors"]
        assert (summary_path.parent / "metrics.json").exists()
        with pytest.raises(RuntimeError):
            request_json(summary["apiUrl"], "/health", timeout=0.1)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def test_server_shutdown_during_run_preserves_partial_results(api_server, tmp_path):
    from experiments.local_api import Handler

    class ShutdownHandler(Handler):
        def do_GET(self):
            super().do_GET()
            if self.path.startswith("/tasks/"):
                self.server.shutdown()
                self.server.server_close()

    api_server.RequestHandlerClass = ShutdownHandler
    config = local_config(tmp_path, service_url=api_server.url)
    config["failure"]["trigger"] = "none"
    config["probe"]["duration_seconds"] = 0.3
    summary = run_one(config)
    assert not summary["valid"] and summary["errors"]
    output = Path(summary["output"])
    assert json.loads((output / "tasks.json").read_text())
    assert (output / "metrics.json").exists() and (output / "client-events.jsonl").exists()
    with pytest.raises(RuntimeError):
        request_json(summary["apiUrl"], "/health", timeout=0.1)


def test_partial_submission_failure_keeps_accepted_manifest(api_server, tmp_path):
    from experiments.local_api import Handler

    class PartialHandler(Handler):
        def do_POST(self):
            if len(self.server.tasks) == 1:
                self.reply(409, {"error":"deliberate second submission rejection"})
            else:
                super().do_POST()

    api_server.RequestHandlerClass = PartialHandler
    config = local_config(tmp_path, service_url=api_server.url)
    config["failure"]["trigger"] = "none"
    config["probe"]["duration_seconds"] = 0.7
    summary = run_one(config)
    assert not summary["valid"] and any("409" in error for error in summary["errors"])
    output = Path(summary["output"])
    events = [json.loads(line) for line in (output / "client-events.jsonl").read_text().splitlines()]
    manifest = next(e for e in events if e["eventType"] == "run_started")
    assert manifest["details"]["taskIds"] == [summary['runId'] + '-local-01']
    assert len(json.loads((output / "tasks.json").read_text())) == 1


@pytest.mark.parametrize("change", [dict(version=True), dict(regions={"A":"same","B":"same"}),
    dict(service_url=None), dict(regions={"A":" ","B":"us-west-2"})])
def test_config_rejects_ambiguous_regions_and_missing_url(tmp_path, change):
    config = yaml.safe_load((ROOT / "experiments/local.yaml").read_text())
    config.update(change)
    path = tmp_path / "invalid.yaml"
    path.write_text(yaml.safe_dump(config))
    with pytest.raises(ValueError):
        load_config(path)


@pytest.mark.parametrize('change', [dict(script_timeout_seconds=0),dict(cleanup_timeout_seconds=float('inf')),
    dict(s0_cache_seconds=True),dict(expected_app_version=''),dict(failure={'iteration':True})])
def test_t35_config_rejects_invalid_operator_controls(tmp_path,change):
    value=yaml.safe_load((ROOT/'experiments/local.yaml').read_text());value.update(change)
    path=tmp_path/'bad-controls.yaml';path.write_text(yaml.safe_dump(value))
    with pytest.raises(ValueError):load_config(path)
