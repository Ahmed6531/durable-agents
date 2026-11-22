"""Run draft-v1 experiments via HTTP; --local is a synthetic localhost simulation."""
import argparse
import contextlib
import hashlib
import json
import signal
import subprocess
import sys
import threading
import time
import uuid
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.events import log_event
from experiments.config import load_config
from experiments.local_api import LocalAPI
from experiments.metrics import calculate, canonical, read_events, read_json, read_probes, write_results
from experiments.probe import health_url

ROOT = Path(__file__).resolve().parents[1]


def request_json(base, path, *, method="GET", data=None, timeout=2):
    health_url(base)
    body = json.dumps(data, allow_nan=False).encode("utf-8") if data is not None else None
    request = Request(base.rstrip("/") + path, data=body, method=method,
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(1_048_577)
            if len(raw) > 1_048_576 or getattr(response, "length", 0):
                raise ValueError("oversized or incomplete API response")
            payload = read_json(raw)
            if not isinstance(payload, dict):
                raise ValueError("API response must be an object")
            return payload
    except (HTTPError, URLError, OSError, HTTPException, ValueError, RecursionError) as exc:
        raise RuntimeError(f"{method} {path}: {exc}") from exc


def stop_probe(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)


def load_dataset(path):
    data = Path(path).read_bytes()
    tickets = [read_json(line) for line in data.decode("utf-8").splitlines() if line.strip()]
    ids = set()
    for ticket in tickets:
        if not isinstance(ticket, dict) or any(not isinstance(ticket.get(k), str) or not ticket[k].strip() for k in ("taskId", "ticketText")):
            raise ValueError("dataset needs taskId and ticketText strings")
        if ticket["taskId"] in ids:
            raise ValueError("duplicate dataset taskId")
        ids.add(ticket["taskId"])
    if not tickets:
        raise ValueError("dataset is empty")
    return tickets, hashlib.sha256(data).hexdigest()


def run_one(config, *, local=False, event_files=(), cost_file=None, repetition=0):
    tickets, dataset_hash = load_dataset(config["dataset"])
    if not local and config["failure"]["trigger"] != "none":
        raise ValueError("Failure injector unavailable: use --local simulation or explicitly configure trigger: none for a baseline")
    if local and config["model_mode"] != "stub":
        raise ValueError("local simulation supports stub mode only; it does not call Bedrock")
    run_id = f"{config['scenario'].lower()}-{config['setup'].lower()}-{uuid.uuid4().hex[:12]}"
    output = Path(config["output_dir"]) / run_id
    output.mkdir(parents=True, exist_ok=False)
    event_path = output / "client-events.jsonl"
    def emit(event, task=None, region=None, **details):
        return log_event(run_id, region, task, None, event, jsonl_path=event_path, **details)
    try:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        code_dirty = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip())
    except (OSError, subprocess.CalledProcessError):
        revision, code_dirty = "unknown", True
    saved_config = dict(config, simulation=local, repetition=repetition, runId=run_id,
                        datasetHash=dataset_hash, codeRevision=revision, codeDirty=code_dirty)
    (output / "config.json").write_text(json.dumps(saved_config, indent=2) + "\n")
    (output / "dataset.jsonl").write_bytes(Path(config["dataset"]).read_bytes())
    tasks, accepted, errors = {}, [], []
    statuses, start_done, probe = [], set(), None
    failed_tasks = set()
    failure_sent, simulation = False, local
    with contextlib.ExitStack() as cleanup:
        if local:
            server = LocalAPI(regions=config["regions"])
            cleanup.callback(server.server_close)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            cleanup.callback(thread.join)
            cleanup.callback(server.shutdown)
            base = server.url
        else:
            base = config["service_url"]
        saved_config["resolved_service_url"] = base
        (output / "config.json").write_text(json.dumps(saved_config, indent=2) + "\n")
        def api(path, **kwargs):
            return request_json(base, path, timeout=config["request_timeout_seconds"], **kwargs)
        manifest_written = False
        try:
            health = api("/health")
            simulation = simulation or health.get("simulation") is True
            saved_config["simulation"] = simulation
            (output / "config.json").write_text(json.dumps(saved_config, indent=2) + "\n")
            if not isinstance(health.get("region"), str) or not health["region"]:
                raise RuntimeError("/health requires region")
            for ticket in tickets:
                payload = {k: ticket[k] for k in ("taskId", "ticketText")}
                payload["runId"] = run_id
                if local:
                    payload["simulation"] = {"outcome": ticket.get("simulatedOutcome", {"message": "simulated completion"}),
                                              "completion_seconds": ticket.get("completionSeconds", 0.5)}
                try:
                    task = api("/tasks", method="POST", data=payload)
                    if task.get("taskId") != ticket["taskId"] or task.get("status") not in ("NEW", "RUNNING", "DONE", "FAILED"):
                        raise RuntimeError("invalid task submission response")
                    accepted.append(task["taskId"])
                    emit("task_submitted", task=task["taskId"], region=health["region"])
                except RuntimeError as exc:
                    errors.append(str(exc))
                    emit("task_submission_failed", task=ticket["taskId"], error=str(exc))
            emit("run_started", taskIds=accepted, scenario=config["scenario"], setup=config["setup"],
                 seed=config["seed"], modelMode=config["model_mode"], dataset=config["dataset"], datasetHash=dataset_hash,
                 regions=config["regions"], config=saved_config, codeRevision=revision, simulation=simulation)
            manifest_written = True
            probe_log = cleanup.enter_context((output / "probe-process.log").open("w"))
            probe = subprocess.Popen([sys.executable, str(ROOT / "experiments/probe.py"), "--url", base,
                "--interval", str(config["probe"]["interval_seconds"]), "--timeout", str(config["probe"]["timeout_seconds"]),
                "--duration", str(config["probe"]["duration_seconds"]), "--run-id", run_id,
                "--output", str(output / "probe.csv")], stdout=probe_log, stderr=probe_log)
            cleanup.callback(stop_probe, probe)
            started = time.monotonic()
            deadline = started + config["task_timeout_seconds"]
            trigger_at = config["failure"].get("after_seconds", 0)
            if config["scenario"] == "S3":
                trigger_at += config["failure"].get("slow_seconds", 0)
            while time.monotonic() < deadline:
                if local and config["failure"]["trigger"] != "none" and not failure_sent and time.monotonic() - started >= trigger_at:
                    api("/__simulation__/failure", method="POST", data={"scenario": config["scenario"]})
                    emit("failure_injected", failureId="local-failure", scenario=config["scenario"],
                         mechanism="local_availability_simulation", affectedRegions=[config["regions"]["A"]],
                         affectedTaskIds=[t for t in accepted if t not in start_done])
                    failure_sent = True
                statuses.append(api("/status"))
                for task_id in accepted:
                    task = api("/tasks/" + quote(task_id, safe=""))
                    if task.get("taskId") != task_id or task.get("status") not in ("NEW", "RUNNING", "DONE", "FAILED"):
                        raise RuntimeError(f"invalid task response for {task_id}")
                    tasks[task_id] = task
                    if task["status"] == "DONE" and task_id not in start_done:
                        start_done.add(task_id)
                        emit("task_done", task=task_id, region=task.get("ownerRegion"), actualOutcome=task.get("actualOutcome"))
                        expected = next(t for t in tickets if t["taskId"] == task_id)
                        if (local or task.get("outcomeEvidenceComplete") is True) and "expectedOutcome" in expected and "actualOutcome" in task:
                            emit("outcome_verified", task=task_id, region=task.get("ownerRegion"),
                                 correct=canonical(expected["expectedOutcome"]) == canonical(task["actualOutcome"]),
                                 expectedOutcome=expected["expectedOutcome"], actualOutcome=task["actualOutcome"], datasetHash=dataset_hash)
                    if task["status"] == "FAILED" and task_id not in failed_tasks:
                        failed_tasks.add(task_id)
                        emit("task_failed", task=task_id, region=task.get("ownerRegion"), error=task.get("error", "API marked FAILED"))
                if accepted and len(tasks) == len(accepted) and all(t["status"] in ("DONE", "FAILED") for t in tasks.values()):
                    break
                if not accepted:
                    break
                time.sleep(min(config["poll_interval_seconds"], max(0, deadline - time.monotonic())))
            if not accepted or len(tasks) != len(accepted) or any(t["status"] not in ("DONE", "FAILED") for t in tasks.values()):
                errors.append("no accepted tasks or observation timeout with unfinished tasks")
            if config["failure"]["trigger"] != "none" and not failure_sent:
                errors.append("failure trigger not reached before tasks completed")
        except (RuntimeError, OSError, ValueError, KeyboardInterrupt) as exc:
            errors.append("interrupted" if isinstance(exc, KeyboardInterrupt) else str(exc))
        finally:
            observation_end = log_event_time()
            if probe is not None:
                try:
                    if errors:
                        stop_probe(probe)
                    probe.wait(timeout=config["probe"]["duration_seconds"] + config["probe"]["timeout_seconds"] + 2)
                except (subprocess.TimeoutExpired, KeyboardInterrupt):
                    stop_probe(probe)
                    errors.append("probe interrupted or exceeded bounded shutdown deadline")
                if probe.returncode != 0:
                    errors.append(f"probe exit {probe.returncode}")
            if not manifest_written:
                emit("run_started", taskIds=accepted, scenario=config["scenario"], setup=config["setup"], regions=config["regions"], simulation=simulation)
            (output / "tasks.json").write_text(json.dumps(tasks, indent=2) + "\n")
            (output / "status.json").write_text(json.dumps(statuses, indent=2) + "\n")
            emit("run_finished", valid=not errors, invalidReason="; ".join(errors) or None,
                 observationEnd=observation_end, collectionComplete=not errors,
                 auditCoverage={}, simulation=simulation)
    import shutil
    collected, collection_issues = [], []
    for index, source in enumerate([*event_files, *([cost_file] if cost_file else [])]):
        target = output / f"collected-events-{index}.jsonl"
        try:
            shutil.copyfile(source, target)
            collected.append(target)
        except OSError as exc:
            collection_issues.append(f"event collection failed: {exc}")
    all_events, issues = read_events([event_path, *collected])
    probes, probe_issues = read_probes(output / "probe.csv" if probe else None)
    issues += collection_issues
    all_events = [event for event in all_events if event["runId"] == run_id]
    result = calculate(all_events, probes, config, issues + probe_issues)
    write_results(result, output / "metrics.json")
    summary = {"runId": run_id, "simulation": simulation, "valid": not errors and not issues and not probe_issues,
               "errors": errors + issues + probe_issues, "output": str(output), "apiUrl": base,
               "limitations": ["Synthetic task timing and availability only; no real agent, crash hooks, checkpoints, tools or AWS.",
                               "Setup A/B/C and S0/S2 crash-point behavior are labels, not durability implementations.",
                               "No execution, physical-effect or cost audit is synthesized."] if simulation else []}
    if any("error" in run for run in result["runs"].values()):
        summary["valid"] = False
        summary["errors"].append("invalid metric evidence")
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def log_event_time():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--scenario", choices=("S0", "S1", "S2", "S3"))
    parser.add_argument("--setup", choices=("A", "B", "C"))
    parser.add_argument("--runs", type=int)
    parser.add_argument("--url")
    parser.add_argument("--output-dir", type=lambda p: str(Path(p).resolve()))
    parser.add_argument("--seed", type=int)
    parser.add_argument("--events", nargs="*", default=[])
    parser.add_argument("--cost-events")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config or Path(__file__).with_name("local.yaml" if args.local else "example.yaml"),
                             scenario=args.scenario, setup=args.setup, runs=args.runs, service_url=args.url,
                             output_dir=args.output_dir, seed=args.seed)
        summaries = [run_one(config, local=args.local, event_files=args.events, cost_file=args.cost_events, repetition=i)
                     for i in range(config["runs"])]
        print(json.dumps(summaries, indent=2))
        return 0 if all(s["valid"] for s in summaries) else 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
