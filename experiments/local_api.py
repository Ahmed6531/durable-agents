"""Isolated synthetic API, NOT Mazen's service or an AWS/agent implementation."""
import argparse
import json
import math
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class LocalAPI(ThreadingHTTPServer):
    def __init__(self, address=("127.0.0.1", 0), *, regions=None):
        super().__init__(address, Handler)
        self.regions = regions or {"A": "us-east-1", "B": "us-west-2"}
        self.region = self.regions["A"]
        self.tasks = {}
        self.fail_until = 0
        self.lock = threading.Lock()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    def snapshot(self, task):
        task = dict(task)
        elapsed = time.monotonic() - task.pop("_created")
        delay = task.pop("_delay")
        outcome = task.pop("_outcome")
        if elapsed < 0.02:
            task.update(status="NEW", iteration=0)
        elif elapsed < delay:
            task.update(status="RUNNING", iteration=1)
        else:
            task.update(status="DONE", iteration=2, actualOutcome=outcome)
        if getattr(self, 'progress_checkpoints', False) and task['status'] == 'RUNNING':
            task['iteration'] = min(3, max(1, int(elapsed / delay * 4)))
        task['version'] = task['iteration'] + 1
        task["ownerRegion"] = self.region
        return task


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, payload):
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_OPTIONS(self):
        self.reply(200, {})

    def do_GET(self):
        path = urlsplit(self.path).path
        with self.server.lock:
            tasks = [self.server.snapshot(t) for t in self.server.tasks.values()]
            if path == "/health":
                self.reply(503 if time.monotonic() < self.server.fail_until else 200,
                           {"region": self.server.region, "simulation": True})
            elif path == "/status":
                self.reply(200, {"region": self.server.region, "simulation": True,
                                 "counts": {status: sum(t["status"] == status for t in tasks)
                                            for status in ("NEW", "RUNNING", "DONE", "FAILED")},
                                 "total": len(tasks)})
            elif path == "/tasks":
                self.reply(200, {"tasks": tasks, "simulation": True})
            elif path.startswith("/tasks/"):
                task_id = unquote(path[len("/tasks/"):])
                task = next((t for t in tasks if t["taskId"] == task_id), None)
                self.reply(200 if task else 404, task or {"error": "task not found"})
            elif path == "/outbox":
                self.reply(200, {"records": [], "simulation": True, "auditComplete": False})
            else:
                self.reply(404, {"error": "unknown endpoint"})

    def do_POST(self):
        self.connection.settimeout(2)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65_536:
                raise ValueError("body must be 1–65536 bytes")
            from experiments.metrics import read_json
            data = read_json(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("body must be an object")
            path = urlsplit(self.path).path
            with self.server.lock:
                if path == "/tasks":
                    if any(not isinstance(data.get(k), str) or not data[k].strip() for k in ("taskId", "ticketText")):
                        raise ValueError("taskId and ticketText required")
                    if data["taskId"] in self.server.tasks:
                        self.reply(409, {"error": "task already exists"})
                        return
                    simulation = data.get("simulation", {})
                    delay = simulation.get("completion_seconds", 0.5)
                    if type(delay) not in (int, float) or not math.isfinite(delay) or delay < 0.03:
                        raise ValueError("completion_seconds must be finite and >= 0.03")
                    task = {"taskId": data["taskId"], "ticketText": data["ticketText"],
                            "_created": time.monotonic(), "_delay": delay,
                            "_outcome": simulation.get("outcome", {"message": "simulated completion"})}
                    self.server.tasks[data["taskId"]] = task
                    self.reply(201, self.server.snapshot(task))
                elif path == "/__simulation__/failure":
                    scenario = data.get("scenario")
                    if scenario not in ("S0", "S1", "S2", "S3"):
                        raise ValueError("invalid scenario")
                    # This only changes synthetic availability; it never stops infrastructure.
                    self.server.fail_until = time.monotonic() + 0.12
                    if scenario in ("S1", "S2", "S3"):
                        self.server.region = self.server.regions["B"]
                    self.reply(200, {"simulation": True, "scenario": scenario, "region": self.server.region})
                else:
                    self.reply(404, {"error": "unknown endpoint"})
        except (ValueError, TypeError, AttributeError, RecursionError, OSError) as exc:
            self.reply(400, {"error": str(exc)})

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    with LocalAPI(("127.0.0.1", args.port)) as server:
        print(f"LOCAL SIMULATION API: {server.url}", flush=True)
        try:
            server.serve_forever(poll_interval=0.05)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
