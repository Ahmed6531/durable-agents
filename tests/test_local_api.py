import csv
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from experiments.probe import run_probe
from experiments.run_experiment import request_json



def test_real_health_status_probe_and_cors(api_server, tmp_path):
    url = api_server.url
    with urlopen(url + "/health", timeout=1) as response:
        assert response.status == 200
        assert response.headers["Access-Control-Allow-Origin"] == "*"
        assert json.load(response) == {"region": "us-east-1", "simulation": True}
    status = request_json(url, "/status")
    assert status["counts"] == {"NEW": 0, "RUNNING": 0, "DONE": 0, "FAILED": 0}
    assert request_json(url, "/tasks")["tasks"] == []
    with urlopen(Request(url, method="OPTIONS"), timeout=1) as response:
        assert response.status == 200 and "POST" in response.headers["Access-Control-Allow-Methods"]
    path = tmp_path / "probe.csv"
    assert run_probe(url, path, count=2, interval=0.01) == 2
    with path.open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2 and all(r["success"] == "true" and r["region"] == "us-east-1" for r in rows)


def test_actual_submission_transition_retrieval_and_multiple_tasks(api_server):
    url = api_server.url
    task = request_json(url, "/tasks", method="POST", data={"taskId": "t1", "ticketText": "synthetic"})
    assert task["taskId"] == "t1" and task["status"] == "NEW"
    time.sleep(0.03)
    assert request_json(url, "/tasks/t1")["status"] == "RUNNING"
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = list(pool.map(lambda i: request_json(url, "/tasks", method="POST",
                         data={"taskId": f"t{i}", "ticketText": "synthetic"}), range(2, 6)))
    assert len(tasks) == 4
    with api_server.lock:
        for task in api_server.tasks.values():
            task["_created"] -= 1
    done = request_json(url, "/tasks/t1")
    assert done["status"] == "DONE" and done["iteration"] == 2
    assert done["actualOutcome"] == {"message": "simulated completion"}
    assert len(request_json(url, "/tasks")["tasks"]) == 5
    assert request_json(url, "/status")["counts"]["DONE"] == 5


@pytest.mark.parametrize("body", [b'bad JSON', b'[]', b'{}', b'{"taskId":"x"}',
    b'{"taskId":"x","ticketText":"x","simulation":{"completion_seconds":-1}}'])
def test_invalid_post_real_400(api_server, body):
    with pytest.raises(HTTPError) as error:
        urlopen(Request(api_server.url + "/tasks", data=body, headers={"Content-Type": "application/json"}), timeout=1)
    assert error.value.code == 400 and "error" in json.load(error.value)


def test_missing_unknown_duplicate_and_failure(api_server):
    url = api_server.url
    for path in ("/tasks/missing", "/unknown", "/tasks/"):
        with pytest.raises(RuntimeError, match="404"):
            request_json(url, path)
    request_json(url, "/tasks", method="POST", data={"taskId": "t", "ticketText": "x"})
    with pytest.raises(RuntimeError, match="409"):
        request_json(url, "/tasks", method="POST", data={"taskId": "t", "ticketText": "x"})
    assert request_json(url, "/__simulation__/failure", method="POST", data={"scenario": "S1"})["simulation"]
    with pytest.raises(RuntimeError, match="503"):
        request_json(url, "/health")
    with api_server.lock:
        api_server.fail_until = 0
    assert request_json(url, "/health")["region"] == "us-west-2"


def test_numeric_overflow_cannot_poison_task_collection(api_server):
    request = Request(api_server.url + "/tasks", data=b'{"taskId":"overflow","ticketText":"x","simulation":{"outcome":1e999}}',
                      headers={"Content-Type":"application/json"})
    with pytest.raises(HTTPError) as error:
        urlopen(request, timeout=1)
    assert error.value.code == 400
    assert request_json(api_server.url, "/tasks")["tasks"] == []
