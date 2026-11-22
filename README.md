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
for Day 2; there is no experiment runner or metrics calculator yet. Team approval
of metric definitions, event/config additions and the health response is pending.
