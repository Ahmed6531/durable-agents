# Multi-Region Durable AI Agents on AWS

A payment-operations ReAct agent that checkpoints every step to a DynamoDB Global Table.
If region A dies mid-task, region B resumes from the last saved step without repeating an action.

## Layout
- `agent/` ReAct loop, `call_model()` (Bedrock + seeded stub)
- `state/` `StateStore` interface, in-memory and DynamoDB implementations
- `service/` FastAPI service, queue, recovery job (runs on EC2)
- `tools/` the four payment Lambda handlers
- `infra/` Terraform (module applied once per region)
- `experiments/` runner, scenarios, metrics, failure scripts
- `dashboard/` status page
- `docs/` contracts, metrics, plan

## Quick start
    python -m venv .venv && . .venv/bin/activate
    pip install -r requirements-dev.txt   # runtime deps + test tools
    make test
    make demo

## Service (Mazen)
    make run        # API on localhost:8000: GET /health, POST /tasks, GET /tasks/{id}, GET /status
    make package    # build/app-<git sha>.zip, reproducible
    make upload     # same zip to the artifact bucket in every region (needs ARTIFACT_BUCKETS, AWS_PROFILE)
On Windows without make: `.\make.ps1 test | run | package | upload`.
EC2 boot: `deploy/bootstrap.sh` (user data) + `deploy/agent-service.service` (systemd, port 8000).
Proposed contract text for sections 9-11: `docs/contracts-service.md`.

## Rules
One owner per issue. Interfaces live in `docs/contracts.md`; changes need a `contract-change` issue approved by all five. main always deploys.

## Day 1 measurement tools (Python 3.11 compatible)

After installing the existing requirements and activating `.venv`:

```sh
python experiments/probe.py --url http://localhost:8000 --duration 30 --interval 1 --output results/probe.csv
python experiments/probe.py --url http://localhost:8000/health --count 5 --timeout 2 --run-id local-001 --output results/local-001/probe.csv
python -m pytest -q tests/test_events.py tests/test_probe.py tests/test_experiment_config.py
make test
```

The health endpoint should return HTTP 200 JSON with a nonempty `region` string.
`service/` currently contains no app; the automated tests use a local mock server.
Connection failures are recorded too. Use a fresh output filename each time;
existing CSVs are never overwritten. Ctrl+C preserves flushed rows and exits 130.

Import `log_event` from `agent.events`; the original positional API still works.
Set `EVENT_LOG_PATH=results/<run>/events-<region>.jsonl` or pass `jsonl_path=` to
append locally as well as emit JSON to stdout. Use separate files per process.
See [metrics and event contracts](docs/metrics.md) and the draft
[experiment configuration](experiments/example.yaml). Configuration is documented
for the Day 2 runner described below. Team approval of metric definitions,
event/config additions and the health response is pending.

## Day 2: local measurement workflow

Activate `.venv` first. All outputs under `results/` are ignored by Git.

```sh
# Two hand-calculated inputs: JSON plus companion CSV output
python experiments/metrics.py --events tests/fixtures/normal.jsonl --output results/normal.json
python experiments/metrics.py --events tests/fixtures/recovery.jsonl --probe tests/fixtures/recovery-probe.csv --output results/recovery.json

# Real localhost HTTP requests; synthetic service and failure, no AWS calls
python experiments/run_experiment.py --local --scenario S1 --setup B --runs 1

# Standalone local API: prints its assigned port; Ctrl+C stops it
python -m experiments.local_api --port 0

# Serve the static dashboard in another terminal
python -m http.server 8080 --bind 127.0.0.1 --directory dashboard
```

Open `http://127.0.0.1:8080` for mock mode. Select **HTTP API**, paste the
printed local API URL, and refresh (or use `?api=http://127.0.0.1:<port>`).
An empty API has no tasks; submit one to populate the dashboard:

```sh
curl -i -H 'Content-Type: application/json' -d '{"taskId":"demo-1","ticketText":"Synthetic payment ticket"}' http://127.0.0.1:<port>/tasks
```

The CLI's `--local` server is temporary and stops after the run. Use the
standalone API for dashboard exploration. Its response shapes are provisional;
this simulator is isolated from Mazen's future production service.

Run checks with Python 3.11 and Node (no npm packages or frontend build):

```sh
python -m pytest -q tests/test_metrics.py tests/test_local_api.py tests/test_runner.py tests/test_dashboard.py
node --test tests/dashboard.test.cjs
make test
python -m compileall -q agent experiments service state tests
python -m pip check
```

See [Day 2 integration notes](docs/day2.md) for supported inputs, output meanings,
local-simulation limits and remaining team dependencies. Independent calculations
for both fixtures are in [tests/fixtures/README.md](tests/fixtures/README.md).
