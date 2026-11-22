# T28: thin end-to-end run in region A (runbook)

Goal (plan, Day 3): 10 stub tickets reach DONE with the expected outcome through the ALB, exactly one
outbox row per refund, and 3 tickets run with Bedrock. Failures, if any, understood and logged.

## Before you start
- Service v1 is deployed in A: Ram's #70 + Mazen's service PR, with `/etc/agent.env` containing
  `AWS_REGION`, `STATE_TABLE`, `TOOL_CLIENT=lambda` and `MODEL_MODE=stub`.
- `POST /tasks` keeps a client `taskId`, and `GET /tasks/{id}` returns `actualOutcome` and
  `outcomeEvidenceComplete` (contracts §9). Without these the runner rejects the submissions or
  marks every task unverified.
- The tool Lambdas are deployed from current main (`make package-tools`, then apply).
- `export AWS_PROFILE=durable`; get the ALB name: `terraform -chdir=infra output a_alb_dns`.

## 1. Stub: 10 tickets
```bash
python -m scripts.clear_tasks --prefix t28s            # must say 0 items; if not, add --yes
python -m experiments.run_experiment --config experiments/t28-stub.yaml --url http://<a_alb_dns>
```
Pass: the run summary shows 10 accepted, 10 DONE, 10 verified correct. Results are in `results/t28-stub/`.
Duplicates: `curl "http://<a_alb_dns>/outbox?taskId=t28s-01"` shows exactly one `issue_refund` row
(t28s-01 to t28s-04 are refunds; t28s-05 to t28s-10 have none). `actualOutcome` already fails the
check if a refund row is duplicated.

## 2. Bedrock: 3 tickets
Switch the instances to `MODEL_MODE=bedrock` (Kamel/Mazen: env change + instance refresh), then:
```bash
python -m scripts.clear_tasks --prefix t28b
python -m experiments.run_experiment --config experiments/t28-bedrock.yaml --url http://<a_alb_dns>
```
This also covers T27's "Bedrock from EC2 with the instance role". A wrong final label with correct
tools and refund rows is a model miss to log, not an infrastructure failure (docs/bedrock.md).
Switch back to `MODEL_MODE=stub` afterwards.

## 3. After
- Paste both summaries into the T28 issue and close T27 and T28 if they pass.
- Keep the rows for the report, or clear them: `python -m scripts.clear_tasks --prefix t28 --yes`
  (deletes in us-east-1, then checks that both regions show 0 left).
- If nothing else runs today: Auto Scaling group to 0 (Kamel).

## Tickets
| File | IDs | Covers |
|---|---|---|
| `data/t28-stub10.jsonl` | t28s-01 … t28s-10 | 4 refunds within limit, 2 above limit, 1 failed payment, 1 dispute, 2 status questions |
| `data/t28-bedrock3.jsonl` | t28b-01 … t28b-03 | refund within limit, refund above limit, status question |

All are copies of v0 tickets (`source` field) with new IDs, so they never collide with other runs.
