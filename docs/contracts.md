# Contracts (v1 for approval, 2026-11-22)

Owners write, all five approve via pull request. Changes after freeze need a `contract-change` issue.
This version fills every section from what is merged in main. Text marked **(owner confirm)** was
written by Ahmed from the code and needs its owner's OK; the open questions at the end need a decision.

Approvals: - [ ] Ahmed - [ ] Kamel - [ ] Mazen - [ ] Ram - [ ] Mohamed

## 1. Task record (Ram)
taskId, ticketText, status (NEW|RUNNING|DONE|FAILED), ownerRegion, iteration, version,
leaseOwner, leaseExpiresAt, leaseEpoch, createdAt, updatedAt.
- version starts at 0, +1 on every status change or checkpoint.
- leaseExpiresAt and all timestamps: epoch milliseconds. (See open question 1.)
- leaseEpoch: +1 each time a different owner takes over (the claim version).

## 2. DynamoDB keys (Ram)
Single table `agent_state` (Global Table, on-demand, streams on). PK (S) + SK (S); every item also has a `type` attribute.

| Item | PK | SK | Write condition |
|---|---|---|---|
| task | `TASK#<taskId>` | `META` | create: `attribute_not_exists(PK)`; status change: `version = :expected` |
| checkpoint | `TASK#<taskId>` | `CHECKPOINT` | one transaction with the task item, guarded by `version = :expected` |
| intent | `TASK#<taskId>` | `INTENT#<iter, 6 digits>` | `attribute_not_exists(PK)` (write once) |
| effect | `TASK#<taskId>` | `EFFECT#<iter, 6 digits>` | `attribute_not_exists(PK)` (write once) |
| lease | on the task item (`leaseOwner`, `leaseExpiresAt`, `leaseEpoch`) | | see section 6 |
| outbox | `OUTBOX#<idempotencyKey>` | `OUTBOX` | `attribute_not_exists(PK)` (write once) |

- Lease lives on the task item: claiming it and reading status is one item, and recovery reads only task items.
- history, intent, effect and outbox payloads are stored as JSON strings (avoids DynamoDB number/float issues).
- All reads use ConsistentRead (strongly consistent within one region only).
- Recovery: the table has a GSI `status-index` on `status` (task items only, projection ALL; `infra/data.tf`). #70 queries it for RUNNING tasks. **(owner confirm)**

## 3. Intent / effect (Ram + Ahmed)
One record per (taskId, iteration), SK `INTENT#<iter>` / `EFFECT#<iter>`. Written once: condition `attribute_not_exists(PK)`.
Payloads written by `agent/loop.py`:
- intent: `{"tool": ..., "args": {...}}` for a tool call, or `{"final": "<answer>"}`.
- effect: `{"key": "<taskId#iteration#tool>", "observation": <tool response, section 8>}`.
On a rerun a recorded intent is reused (no new model call) and a recorded effect is reused (no new tool call).

## 4. Checkpoint (Ram + Ahmed)
history[], lastResult, iteration, version. Written in one transaction with the task item, valid only if the task's stored version == expected.
- history has one entry per iteration (entry i = iteration i): `{thought, action: {tool, args} | null, observation, answer?}`. Only the final entry has `answer`.
- `iteration` in the checkpoint = the next iteration to run.
- lastResult: `{"workerOutcome": "continue" | "final"}`.
- The agent step writes the checkpoint through the session (version + lease guarded). The worker must not write its own checkpoint when a `session_step` is plugged in (#70 change, see #73).

## 5. StateStore (Ram): see state/store.py
create_task, get_task, set_status, save_checkpoint, get_checkpoint, record_intent, get_intent,
record_effect, get_effect, claim_lease, renew_lease, release_lease, check_lease, find_recoverable,
find_stale_new, put_outbox, get_outbox, list_outbox.
Errors (all subclass StateStoreError): VersionConflict, LeaseHeld, AlreadyExists, TaskNotFound.
Implementations: InMemoryStore (state/memory_store.py), DynamoStore (state/dynamo_store.py). Both pass tests/test_store_conformance.py.
DynamoStore reads `STATE_TABLE` (default `agent_state`) and `AWS_REGION` (default us-east-1).

## 6. Leases (Ram)
- Lease length 30 s, renewed at the start of every iteration. There is no heartbeat inside an iteration, so an iteration must finish within 30 s; one that runs longer loses its lease and stops at its next lease check (documented limit, decided Day 7; measured iteration times in docs/report-service-recovery.md).
- Takeover margin 15 s: a different owner may claim only when now >= leaseExpiresAt + margin.
- Cross-region takeover (T33): when the claimer's region differs from the task's ownerRegion,
  the margin is the cross-region margin (STATE_CROSS_REGION_MARGIN_MS, default 30 s; measured
  lag was at most ~1.3 s, docs/replication.md). It must exceed the worst replication lag plus
  clock skew. Rules and test outcomes: docs/failover.md.
- find_recoverable(region=None): pass the caller's region so the list applies the same margin
  claim_lease(task_id, owner, region) will. claim_lease's signature and Lease are unchanged.
- find_stale_new(older_than_ms) (T36): NEW tasks not updated for at least older_than_ms, from
  the status index (sort key updatedAt). Discovery only; the recovery job still claims first.
- Owner checks its lease before every tool call (`TaskSession.call_tool` → `assert_lease`, which
  raises `LeaseHeld` if the lease is lost or expired) and stops without calling the tool.
  `check_lease` is the store-level equivalent (returns a bool; used by tests).
- A takeover bumps leaseEpoch. Margin must stay larger than clock skew (chrony on instances).
- Limit: conditional writes are atomic only in the region that receives them; Global Tables replicate asynchronously, so cross-region safety depends on the margin exceeding replication lag (docs/replication.md, T26). Region B may redo one iteration, never skip one (tests/test_failover_stale_read.py).

## 7. call_model and the agent step (Ahmed): see agent/model.py, agent/loop.py
- `call_model(history, task_id, iteration, mode, seed, ticket)` → `Action(tool, args)` | `Final(answer)`.
- `mode` from `MODEL_MODE`: `stub` (default; reads the order ids and `$` amounts from the ticket, deterministic, wording randomness from (seed, taskId, iteration)) or `bedrock`.
- Bedrock: Converse API, temperature 0, `amazon.nova-lite-v1:0` in the instance's own region (override with `BEDROCK_MODEL_ID`). Results and the model choice: docs/bedrock.md.
- An iteration cap (`MAX_ITERS` in agent/model.py) ends a runaway task with `Final("gave_up")`.
- Worker interface: `session_step(task, iteration, session) -> "continue" | "final"`, built with `make_step(make_tool_client(store))`. The session provides `store`, `call_tool(fn, *args)` (lease check first) and `checkpoint(iteration, history, last_result)`.
- Crash hooks: before_intent, after_intent, after_tool, before_checkpoint (section 13). Read from `CRASH_POINT` today; the SSM reader is T34.

## 8. Tool contract (Ahmed)
Request: {key, tool, args}. key = `taskId#iteration#tool`, never from model output.
Response: {ok, result, replayed}. Errors: INVALID_ARGS, NOT_ALLOWED, TRANSIENT.
Money-changing tools: issue_refund, notify_customer. Outbox row key = idempotency key, written once.

Implemented in tools/ (T19). Lambda `agent-<tool with dashes>-<use1|usw2>`, handler `tools.<tool>.handler`, zip from `make package-tools`.
- Error response: `{"ok": false, "error": {"code": "...", "message": "..."}, "replayed": false}`. Only TRANSIENT may be retried, always with the same key.
- A repeated key returns the stored result with `replayed: true`, whatever args it carries.
- Callers: `LambdaToolClient` (EC2, `TOOL_CLIENT=lambda`) retries TRANSIENT, Lambda errors and AWS failures with the same key; `LocalToolClient` runs the handlers in-process.

| Tool | args | result |
|---|---|---|
| lookup_payment | orderId | `{found, orderId, amount, currency, status, customerId}` (`{found: false}` if unknown) |
| check_refund_policy | orderId, amount | `{allowed, reason, limit}` |
| issue_refund | orderId, amount | `{refundId, orderId, amount, status: "refunded"}`; NOT_ALLOWED with the policy reason |
| notify_customer | orderId, message (1–1000 chars) | `{messageId, orderId, delivered: true}` |

Policy reasons: ok, unknown_order, payment_failed, disputed, already_refunded, exceeds_paid, above_limit (limit $100). Orders: tools/payments.py.

Outbox record (what `GET /outbox` lists, from `store.list_outbox()`):
`{idempotencyKey, key, taskId, iteration, tool, args, result, region, createdAt (epoch ms)}`.
NOTE: the outbox is in the Global Table, so the key is atomic per region only (see risk 2).

## 9. HTTP API (Mazen): from docs/contracts-service.md **(owner confirm)**
All bodies JSON, camelCase.

| Method & path | Request | Success | Errors |
|---|---|---|---|
| `GET /health` | – | `200 {"ok": true, "region": "us-east-1"}` | none (no answer = unhealthy) |
| `POST /tasks` | `{"ticketText": "Refund $45.00 for ORD-1001", "taskId": "v0-01"}` (`taskId` optional) | `202 {"taskId": "v0-01", "status": "NEW"}` | `422` missing or empty `ticketText` |
| `GET /tasks/{taskId}` | – | `200` task record, plus `actualOutcome` and `outcomeEvidenceComplete` once DONE | `404 {"detail": "unknown task"}` |
| `GET /status` | – | `200 {"region", "instanceId", "counts": {"NEW", "RUNNING", "DONE", "FAILED"}}` | – |
| `GET /outbox` | optional `?taskId=` | `200 {"count": N, "items": [outbox record, ...]}` | – |

- `/health` is shallow: process alive only, no DynamoDB or SQS call. It drives ALB and Route 53 failover.
- `POST /tasks` returns 202 at once; the worker does the work. With no `taskId` the server makes `t-` + 12 hex. A client `taskId` is needed by the experiment runner (open question 2); creating a task is write-once, so a resubmit cannot run it twice.
- `actualOutcome` = `agent.outcome.actual_outcome(store, taskId)`, the dataset's `expectedOutcome` shape built from the checkpoint and outbox; `outcomeEvidenceComplete` = it is not null.
- Example task record: `{"taskId": "v0-01", "ticketText": "...", "status": "DONE", "ownerRegion": "us-east-1", "iteration": 5, "createdAt": ..., "updatedAt": ..., "actualOutcome": {"finalAction": "refunded", "reason": "ok", "refund": {"orderId": "ORD-1001", "amount": 45.0}, "notified": true}, "outcomeEvidenceComplete": true}`.

## 10. Queue message (Mazen + Kamel) **(owner confirm)**
- Body `{"taskId": "...", "iteration": 3}`: a pointer only, the table is the source of truth. One message = one iteration.
- Recovery-job messages add an optional `recovered` `{previousRegion, previousStatus, recoveredBy}`; the worker emits `task_resumed` for them (T41, #108), older workers ignore it.
- The worker deletes the message only after the iteration is saved; then it sends `iteration + 1` or finishes the task.
- Queue `agent-tasks-<sfx>`: visibility 60 s (the worker extends it every 30 s while a step runs), long poll 20 s, DLQ `agent-tasks-dlq-<sfx>` after 5 receives, DLQ retention 14 days (`infra/modules/regional`).
- Queues are regional. After a region failure, work is rebuilt from the table (status-index), never from the queue.

## 11. Packaging and deploy (Mazen + Kamel) **(owner confirm)**
- App zip: `make package` → `build/app-<git short SHA>.zip` with `service/`, `agent/`, `state/`, `deploy/`, `requirements.txt` (reproducible: same commit, same bytes). `make upload` puts it at `s3://agent-artifacts-<sfx>-z1xfmf/releases/app-<sha>.zip` in both regions and never overwrites a version.
- Tools zip: `make package-tools` → `build/tools.zip` with `tools/` and `state/`; `infra/deploy.auto.tfvars` sets `tools_zip`. Rebuild from up-to-date main whenever `tools/` or `state/` change.
- Deploy: change `app_version` in `infra/deploy.auto.tfvars` by PR; Kamel applies; the new launch template rolls the ASG.
- User data = export lines from Terraform (`APP_VERSION`, `ARTIFACT_BUCKET`, `TABLE_NAME`, `STATE_TABLE`, `QUEUE_URL`, `SETUP`, `MODEL_MODE`) + `deploy/bootstrap.sh`: Amazon Linux 2023, python3.11 venv in `/opt/agent`, chrony, systemd unit `agent-service` (user `agent`, port 8000, `Restart=always`), waits for `/health`.
- `/etc/agent.env` (what the service reads): today `REGION`, `INSTANCE_ID`, `APP_VERSION`, `TABLE_NAME`, `QUEUE_URL`, `SETUP`. To add (pending Mazen's PR): `AWS_REGION` (DynamoStore and the Lambda/Bedrock clients use it; without it region B talks to us-east-1), `STATE_TABLE`, `TOOL_CLIENT=lambda`, `MODEL_MODE`.
- Logs: `journalctl -u agent-service`; boot log `/var/log/cloud-init-output.log`. Shell access with Session Manager (no SSH).

## 12. Resource names (Kamel): from infra/ **(owner confirm)**
`agent-<thing>-<sfx>`, `sfx` = `use1` (A, us-east-1) or `usw2` (B, us-west-2). IAM is global, so no suffix. Every resource is tagged `project=durable-agents`.

| Thing | Name |
|---|---|
| Terraform state | `agent-tfstate-use2-z1xfmf` (us-east-2), key `durable-agents/main.tfstate`, lockfile |
| VPC / subnets | `agent-vpc-<sfx>` (10.10.0.0/16 in A, 10.20.0.0/16 in B), `agent-public-<1,2>-<sfx>` |
| Security groups | `agent-alb-sg-<sfx>` (80 from anywhere), `agent-app-sg-<sfx>` (8000 from the ALB only) |
| Table | `agent_state` (Global Table, replica in B, `status-index`) |
| Queues | `agent-tasks-<sfx>`, `agent-tasks-dlq-<sfx>` |
| Artifact buckets | `agent-artifacts-<sfx>-z1xfmf` |
| Compute | `agent-lt-<sfx>`, `agent-asg-<sfx>`, `agent-alb-<sfx>`, `agent-tg-<sfx>` |
| Lambdas | `agent-lookup-payment-<sfx>`, `agent-check-refund-policy-<sfx>`, `agent-issue-refund-<sfx>`, `agent-notify-customer-<sfx>` |
| IAM | `agent-instance-role`, `agent-instance-profile`, `agent-tools-role` |
| SSM | `/agents/crash-point`, `/agents/slow-down-ms`, `/agents/failure-id` (each region) |

## 13. SSM parameters (Kamel + Ahmed)
- `/agents/crash-point`: none | before_intent | after_intent | after_tool | before_checkpoint (default none). Optional suffix `:<taskId>:<iteration>` crashes only that task's iteration. Read on EC2 at each point, cached 5 s; the crash ends the process and fires only before the first takeover (lease epoch 0). `scripts/crash_test.py` sets and resets it (T34, #88).
- `/agents/slow-down-ms`: extra delay per iteration in milliseconds, default 0, capped at 300000 (scenario S3).
- `/agents/failure-id`: the current failure's ID, default none; `fail_region.sh` sets it so `task_resumed` can name the failure (T41, #108).
- All three exist in each region; Terraform creates them and ignores later value changes, so experiment scripts set them.

## 14. Event log (MI): see agent/events.py and docs/metrics.md
DRAFT additions for team approval: timestamp (ISO 8601 UTC), runId, region,
taskId, iteration, eventType, details. Legacy ts (epoch seconds) and event aliases
remain emitted. Existing five positional log_event arguments remain compatible;
region/taskId/iteration may be null for experiment events. jsonl_path is a new
reserved keyword; EVENT_LOG_PATH also configures local JSONL output. Stdout is
always emitted; malformed events and write errors raise. Required producer event
names, details, ordering and collection limitations are defined in metrics.md.
The agent step emits iteration_*, model_* (with token counts in Bedrock mode), intent_recorded,
tool_*, effect_recorded, checkpoint_saved, record_conflict and failure_injected.

## 15. Metrics (MI): see docs/metrics.md (DRAFT, approval pending)
Failover time = first successful response completion served by B minus first
failed probe start in the injected outage window, never DNS switching time.
The seven definitions distinguish DONE from verified-correct completion and
attempt retries, outbox duplicates and confirmed duplicate side effects.

## 16. Experiment config + dataset format (MI, Ahmed)
YAML v1 is defined in docs/metrics.md with experiments/example.yaml: scenario
S0–S3, setup A–C, runs, dataset path, seed, model mode, regions, service URL,
probe timing, failure trigger, observation deadline and output directory.
Datasets: `data/tickets-v0.jsonl` (20 tickets), `data/tickets-v1.jsonl` (40, with 6–8 iteration
two-order tickets; #77) and `data/s1-long5.jsonl` (the 5 long S1 tickets; #101). Format: `data/README.md`.
The loader requires unique nonempty taskId and ticketText; expectedOutcome is also required for
verified-correct completion. expectedTools is dataset metadata, not a runner-enforced action check.
A task is verified correct when it is DONE and `canonical(expectedOutcome) == canonical(actualOutcome)`
(section 9).
/health for the probe: HTTP 200 with `{"ok": true, "region": "..."}` (what the service returns); the
probe also accepts legacy region-only responses.
Config support is not live acceptance: T47 (#115) runs S1, S2 and S3 for setups A, B and C, but S2 on
setup A is not applicable because setup A has no intermediate checkpoint. Live runs need Kamel's
confirmation: he switches setups and resets state; the runner never changes AWS by itself.

## 17. Code conventions (Ahmed)
- Python: code must run on 3.11 (EC2 installs python3.11) and 3.12 (Lambda runtime, laptops).
- pytest, `make test` must pass on main, one reviewer per PR, short-lived branches `T24-name`.
- Stacked PRs: retarget each to `main` before merging it, and merge with merge commits (not squash).

## Open questions for the approval meeting
1. **Timestamps.** Section 1 says epoch milliseconds; Mazen's service contract says epoch seconds (float) in the API. Proposal: store milliseconds, and the API returns what the store holds.
2. **Client taskId on POST /tasks.** The experiment runner sends the dataset taskId and requires it back. Proposal: accept an optional `taskId` (section 9).
3. **Python version.** Section 17 said 3.12+, but EC2 runs 3.11. **Decided:** 3.11+ (section 17); EC2 stays on python3.11.
4. **Lease margin vs replication lag.** Ram measured us-east-1 → us-west-2 at a 954 ms median and 1,731 ms max (20 samples, including polling time) against a 15 s margin. **Decided:** 15 s within a region, 30 s across regions (T33, `STATE_CROSS_REGION_MARGIN_MS`; docs/failover.md). The measurements are in docs/replication.md.
5. **Sections 14–16** (Hazem's drafts) need the same five approvals as the rest.
