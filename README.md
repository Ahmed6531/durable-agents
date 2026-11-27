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
- `docs/` contracts, metrics, plan, demo script (`docs/demo.md`)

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
The real FastAPI app is `service/app.py`; tests cover it and the local simulator.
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

# Serve the dashboard with a read-only same-origin proxy in another terminal
python dashboard/serve.py --api http://127.0.0.1:<port>
```

Open `http://127.0.0.1:8080` for mock mode. Select **HTTP API**, enter known task
IDs or load a run manifest, and refresh. The API target is configured by `--api`,
not a browser URL parameter. An empty local simulator has no tasks; to add a
synthetic task locally:

```sh
curl -i -H 'Content-Type: application/json' -d '{"taskId":"demo-1","ticketText":"Synthetic payment ticket"}' http://127.0.0.1:<port>/tasks
```

The CLI's `--local` server is temporary and stops after the run. Use the
standalone API for synthetic exploration. To monitor the real FastAPI app or AWS,
use the T29 instructions below; the simulator is isolated from the production service.

## Day 3: real service dashboard and health probe (T29)

```sh
source .venv/mi-day3-day5/bin/activate  # or your own development environment
python dashboard/serve.py --api http://durable-agents.click
# Open the printed http://127.0.0.1:8080 URL; select HTTP API.

# Ten-minute read-only probe, with a fresh output path for each run
python experiments/probe.py --url http://durable-agents.click --interval 1 --duration 600 --timeout 2 --run-id t29-001 --output results/t29-001/probe.csv
```

The dashboard monitors known IDs through `GET /tasks/{id}`, alongside global
`/status`, `/outbox` and deeper `/region-health`. No task-list endpoint or API
change is required. Load `{"taskIds":["task-1","task-2"]}`, the runner's
`client-events.jsonl`, or its `tasks.json` using **Load run manifest**. Files stay
in the browser; a maximum of 100 unique IDs is monitored. `tasks.json` includes
only observed tasks, so prefer `client-events.jsonl` for all accepted task IDs.
Switch back to **Mock demo** for synthetic data without API requests.

The loopback server proxies fixed GET routes to the command-line API target;
it forwards no browser credentials, follows no redirects, verifies HTTPS, and
requires no service CORS or infrastructure changes. Use the printed `127.0.0.1`
URL, not `localhost`; do not expose this development server publicly. See
[T29 verification and acceptance notes](docs/t29.md) for local setup, limitations,
the recorded connectivity failure, and the remaining AWS acceptance steps.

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

## Day 4: S0/S1 orchestration (T35)

```sh
python experiments/run_experiment.py --local --scenario S0 --runs 1
python experiments/run_experiment.py --local --scenario S1 --runs 1
```

Live runs use [experiments/t35.yaml](experiments/t35.yaml) and default to manual
operator coordination. They generate unique task IDs, monitor through temporary
outages, and retain events, probe CSV, outcomes, outbox observations, timelines
and seven-metric results. The dashboard now shows observed region changes and
duplicate keys in its current outbox snapshot. Missing physical-effect evidence
remains unknown.

See [T35 instructions](docs/t35.md) before any live use: only Kamel operates real
region-failure scripts. Script execution needs explicit opt-ins; dry-run performs
no submissions or SSM writes but the existing shell scripts still make AWS describe
calls. Local simulations and in-memory recovery tests do not establish AWS durability.

Post-merge T29/T35 operations and worker resume instrumentation: [integration handoff](docs/mi-integration.md). Includes audit-safe read-only probe commands and pending S1 prerequisites.

## Day 6: coordinated experiment grid (T47)

The existing runner now plans/resumes C → B → A batches and supports regional
S2/S3 orchestration. S2/A is explicitly not applicable because setup A has no
intermediate checkpoint. Live batches require fresh Kamel setup/clean-start
attestations; no automatic AWS reset or setup switch is performed.

```sh
# Fully offline synthetic one-run-per-applicable-cell acceptance grid; no AWS.
python experiments/run_experiment.py --grid experiments/t47-grid.yaml \
  --offline-grid --output-dir results/t47-offline-001
```

The ledger and JSON/Markdown summaries preserve every attempt and missing metric.
Load `batch-summary.json` in the existing dashboard's batch summary panel.
[T47 instructions](docs/t47.md) cover configurable counts, live operator gates,
independent outcome checks, cost allocations, imports and known limits.
[T41 evidence checklist](docs/t41-evidence.md) covers probe/dashboard commands,
operator handoffs and two-run hand verification. These are prepared instructions,
not authorization to run AWS operations.
