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
    pip install -r requirements.txt
    make test
    make demo

## Rules
One owner per issue. Interfaces live in `docs/contracts.md`; changes need a `contract-change` issue approved by all five. main always deploys.
