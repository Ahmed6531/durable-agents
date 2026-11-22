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
