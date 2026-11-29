# Multi-Region Durable AI Agents on AWS

A payment-operations ReAct agent that saves every step to a DynamoDB Global Table.
If region A (us-east-1) dies mid-task, region B (us-west-2) rebuilds the work from the
table, not from A's queue, and finishes each task without repeating a payment.

## Results
- **Report:** [docs/report-v1.md](docs/report-v1.md) (assembly order and rules: [docs/report.md](docs/report.md)).
- **Grid:** setups A, B and C under scenarios S1–S3, from three ledgers: `t48-grid-001`
  (C-S1/S2 and the setup B credits), `t48-grid-002-a` (setup A) and `t48-grid-003-c-s3` (C-S3 retries).
  The ledgers and run folders are not in the repository (`results/` is gitignored); they are in
  the submission's export zips: `t48-grid-001.zip`, and `grid-export-full.zip` for the other two.
  Run logs: [docs/setup-c-runs.md](docs/setup-c-runs.md), [docs/s2-s3.md](docs/s2-s3.md).
- **Tables and charts:** [docs/t53-final-results/](docs/t53-final-results/README.md) (median, min,
  max and count per metric, setup and scenario, and five charts), from one command:
  `python -m experiments.aggregate --input docs/t53-evidence --input docs/t53-final-evidence --output results/t53-final-reproduced`
  ([docs/t53-final-evidence/](docs/t53-final-evidence/README.md), review: [docs/t53-final-review.md](docs/t53-final-review.md)).
  Metric definitions: [docs/metrics.md](docs/metrics.md).
- **Demo:** [docs/demo.md](docs/demo.md). Cost: [docs/cost.md](docs/cost.md).

## How it works
- **Service** (`service/`): FastAPI on EC2 behind an ALB per region, Route 53 failover on
  `durable-agents.click`. A worker takes one `{taskId, iteration}` message from its region's
  SQS queue, runs one agent iteration and enqueues the next.
- **State** (`state/`): one Global Table for tasks, checkpoints, intents, effects and the
  outbox. Leases (30 s) with a takeover margin (15 s, 30 s across regions) and a lease epoch
  that fences off a dead worker's late writes.
- **Recovery** (`service/recovery.py`): every 30 s each instance lists RUNNING tasks with an
  expired lease, and NEW tasks whose first message was lost, from the `status-index` GSI. It
  claims them and enqueues them into its **own** region's queue.
- **Agent** (`agent/`): ReAct loop with Bedrock or a seeded stub model. Every tool call goes
  through an idempotency key `taskId#iteration#tool`, so a repeated call is replayed from the
  outbox instead of paying twice.
- **Tools** (`tools/`): the four payment Lambdas. **Infra** (`infra/`): Terraform, one module
  applied per region.

## Experiment setups
| Setup | What it is | Set by |
|---|---|---|
| A | No durability: no intents or checkpoints; a recovered task restarts from iteration 0 | `experiment_setup = "A"` |
| B | Checkpoint every iteration, cold standby (B at 0 instances) | `experiment_setup = "B"` |
| C | Same as B with a warm standby (B at 1 instance) | `experiment_setup = "C"`, `b_desired = 1` |

The model is a second Terraform variable, `model_mode = "stub" | "bedrock"` (#116); changing
either variable rolls both regions. `GET /region-health` reports `appVersion` and `setup`, so
check both before a run.

## Quick start (Python 3.11)
    python3.11 -m venv .venv && . .venv/bin/activate
    pip install -r requirements-dev.txt
    make test                          # all Python tests (in-memory + local)
    STATE_TEST_MOTO=1 make test        # also the DynamoDB tests on moto
    node --test tests/dashboard.test.cjs
    TOOL_CLIENT=local make run         # service on localhost:8000 running the real agent (stub model,
                                       # local tools, in-memory store); without TOOL_CLIENT a placeholder
                                       # step finishes every task in one iteration
    make demo                          # one agent run with the stub model

The tests run on macOS and Linux. On Windows, use WSL: `experiments/batch.py` locks the grid
with `fcntl` (POSIX only), so its tests cannot load there, and the Ctrl-C and subprocess tests
of the runner and probe also fail. `.\make.ps1 run | package | upload` still works on Windows.

## Configuration
Environment variables read by the service. On EC2, `deploy/bootstrap.sh` writes the "EC2" ones into
`/etc/agent.env` from Terraform; on a laptop the defaults give an in-memory store and a local queue.

| Variable | Default | Set by / purpose |
|---|---|---|
| `REGION`, `AWS_REGION` | `local` | EC2: the instance's region |
| `INSTANCE_ID`, `APP_VERSION` | `laptop`, `dev` | EC2; shown in `/region-health` |
| `SETUP` | `B` | EC2, from `experiment_setup`: `A`, `B` or `C` |
| `MODEL_MODE`, `BEDROCK_MODEL_ID` | `stub`, Nova Lite | EC2, from `model_mode`; the Bedrock model ID ([docs/bedrock.md](docs/bedrock.md)) |
| `TOOL_CLIENT` | unset (placeholder step) | EC2: `lambda`; laptop: `local` runs the real agent with local tools |
| `QUEUE_URL` | unset (local queue) | EC2: the region's SQS queue |
| `STATE_BACKEND` | `memory` on a laptop, `dynamo` on EC2 | `memory` or `dynamo` |
| `STATE_TABLE` (`TABLE_NAME`) | `agent_state` | EC2 sets both to the same table; `STATE_TABLE` wins |
| `STATE_STATUS_INDEX` | `status-index` | The GSI the recovery job queries |
| `DYNAMODB_ENDPOINT` | unset | DynamoDB Local for tests |
| `STATE_CROSS_REGION_MARGIN_MS` | `30000` | Cross-region takeover margin ([docs/failover.md](docs/failover.md)) |
| `RECOVERY_ENABLED` | `1` | `0` turns the recovery job off |
| `RECOVERY_INTERVAL_SECONDS` | `30` | Time between recovery scans |
| `RECOVERY_QUIET_MS` | `90000` | How long a task between iterations is left alone (report limit 5) |
| `RUN_ID`, `EVENT_LOG_PATH` | `local`, unset | Event `runId`; optional local JSONL copy of the events |
| `MODEL_SEED`, `CRASH_POINT` | `0`, unset | Stub model seed; a fixed crash point for tests (on EC2 the crash point comes from SSM) |
| `PLACEHOLDER_STEPS`, `PLACEHOLDER_STEP_SECONDS` | `1`, `0.2` | Only the placeholder step used without `TOOL_CLIENT` |
| `LOG_LEVEL` | `INFO` | Service log level |

Experiment knobs live in SSM, not in the environment: `/agents/crash-point`, `/agents/slow-down-ms`
and `/agents/failure-id` ([infra/README.md](infra/README.md)).

## API
| Endpoint | Purpose |
|---|---|
| `POST /tasks` | Submit `{taskId?, ticketText}` → 202. A retry with the same ID and text returns the existing task (200) on either region |
| `GET /tasks/{id}` | Task record, with `actualOutcome` when DONE |
| `GET /status` | Counts by status |
| `GET /outbox` | Outbox rows (payments made) |
| `GET /health` | ALB and Route 53 check |
| `GET /region-health` | Region, `appVersion`, `setup`, worker and recovery job state (for the probe) |

Full contracts: [docs/contracts.md](docs/contracts.md) and [docs/contracts-service.md](docs/contracts-service.md).

## Releasing
1. `make package`: reproducible `build/app-<git sha>.zip` (a clean clone rebuilds it byte for byte).
2. `make upload` with `ARTIFACT_BUCKETS=us-east-1=<bucket A>,us-west-2=<bucket B>` and
   `AWS_PROFILE=durable`: the same zip in both regions, never overwritten.
3. Set `app_version` in `infra/deploy.auto.tfvars` by PR; Kamel applies and rolls both regions.

EC2 boot: `deploy/bootstrap.sh` (user data) and `deploy/agent-service.service` (systemd, port 8000).
Details: [infra/README.md](infra/README.md).

## Running experiments
- Scenarios S0–S3, the failure and restore scripts (`fail_region.sh`, `start_standby.sh`,
  `restore_region.sh`, `slow_region.sh`, `reset_state.sh`): [infra/README.md](infra/README.md).
  Only Kamel runs the failure scripts and `terraform apply`.
- Runner and metrics: `python experiments/run_experiment.py --local --scenario S1 --runs 1`
  (synthetic, no AWS); live runs with `experiments/t35.yaml`, see [docs/t35.md](docs/t35.md).
  Metric definitions: [docs/metrics.md](docs/metrics.md).
- Experiment grid (C → B → A, #115): `python experiments/run_experiment.py --grid
  experiments/t47-grid.yaml --offline-grid --output-dir results/<dir>` runs it offline (no AWS);
  live batches (`--batch C|B|A`, planned by `experiments/batch.py`) need Kamel's clean-start
  confirmations, see [docs/t47.md](docs/t47.md).
- Dashboard: `python dashboard/serve.py --api http://durable-agents.click`, see [docs/t29.md](docs/t29.md).
- After a run: table audit `python -m scripts.audit_run --prefix <run-prefix>` and outcome check
  `python -m scripts.check_outcomes --prefix <run-prefix>` (against the dataset).
- Each run uses its own task-ID prefix; clear it with `python -m scripts.clear_tasks --prefix <prefix>`.

## Results and design notes
| Topic | Document |
|---|---|
| Failover rules and cross-region margin | [docs/failover.md](docs/failover.md) |
| Queue recovery after a region failure, standby boot time | [docs/queue-recovery.md](docs/queue-recovery.md) |
| Duplicate analysis (S1) | [docs/duplicates.md](docs/duplicates.md) |
| S2 and S3 runs | [docs/s2-s3.md](docs/s2-s3.md) |
| Metrics checked by hand on two setup C runs (T41) | [docs/t41-results/](docs/t41-results/README.md) |
| Replication lag | [docs/replication.md](docs/replication.md) |
| Cost per setup | [docs/cost.md](docs/cost.md) |
| Report (assembly, order and rules) | [docs/report.md](docs/report.md) |
| Demo script | [docs/demo.md](docs/demo.md) |
| Setup C runs (Nov 26): which count, timings, audits | [docs/setup-c-runs.md](docs/setup-c-runs.md) |
| Bedrock | [docs/bedrock.md](docs/bedrock.md) |
| Plan | [docs/10-Day-Execution-Plan.md](docs/10-Day-Execution-Plan.md) |

## Known limits
- **No lease heartbeat.** The lease (30 s) is renewed once per iteration. An iteration slower
  than 30 s (for example `slow-down-ms` ≥ 30000) loses its lease, so a slowed region makes no
  progress until another worker takes over.
- **Cross-region safety rests on the margin.** Conditional writes are atomic only in the region
  that receives them; the 30 s margin must exceed replication lag plus clock skew.
- **Duplicate messages are expected.** Recovery can enqueue a task that also has a message in
  flight. The lease, the version check and the outbox key stop a second effect; the worker
  logs the losing delivery as an ERROR (`LeaseHeld`), which is safe.

## Rules
One owner per issue. Interfaces live in [docs/contracts.md](docs/contracts.md); a contract change
needs a PR approved by both sides. `main` always deploys; merge commits only.

## License
MIT, see [LICENSE](LICENSE).
