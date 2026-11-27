# Contracts (DRAFT: approve in the Day 1 meeting, then freeze)

Owners write, all five approve via pull request. Changes after freeze need a `contract-change` issue.

## 1. Task record (Ram)
taskId, ticketText, status (NEW|RUNNING|DONE|FAILED), ownerRegion, iteration, version,
leaseOwner, leaseExpiresAt, leaseEpoch, createdAt, updatedAt.
- version starts at 0, +1 on every status change or checkpoint.
- leaseExpiresAt and all timestamps: epoch milliseconds.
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
- Recovery uses a filtered scan of task items (fine at tens of tasks); a status GSI can be added later without changing the interface.

## 3. Intent / effect (Ram)
One record per (taskId, iteration), SK `INTENT#<iter>` / `EFFECT#<iter>`. Written once: condition `attribute_not_exists(PK)`.

## 4. Checkpoint (Ram + Ahmed)
history[] (thought, action, observation), lastResult, iteration, version. Written in one transaction with the task item, valid only if the task's stored version == expected.

## 5. StateStore (Ram): see state/store.py
create_task, get_task, set_status, save_checkpoint, get_checkpoint, record_intent, get_intent,
record_effect, get_effect, claim_lease, renew_lease, release_lease, check_lease, find_recoverable,
find_stale_new, put_outbox, get_outbox, list_outbox.
Errors (all subclass StateStoreError): VersionConflict, LeaseHeld, AlreadyExists, TaskNotFound.
Implementations: InMemoryStore (state/memory_store.py), DynamoStore (state/dynamo_store.py). Both pass tests/test_store_conformance.py.

## 6. Leases (Ram)
- Lease length 30 s; renew at least every 10 s and at every iteration.
- Takeover margin 15 s: a different owner may claim only when now >= leaseExpiresAt + margin.
- Cross-region takeover (T33): when the claimer's region differs from the task's ownerRegion,
  the margin is the cross-region margin (STATE_CROSS_REGION_MARGIN_MS, default 30 s; measured
  lag was at most ~1.3 s, docs/replication.md). It must exceed the worst replication lag plus
  clock skew. Rules and test outcomes: docs/failover.md.
- find_recoverable(region=None): pass the caller's region so the list applies the same margin
  claim_lease(task_id, owner, region) will. claim_lease's signature and Lease are unchanged.
- find_stale_new(older_than_ms) (T36): NEW tasks not updated for at least older_than_ms, from
  the status index (sort key updatedAt). Discovery only; the recovery job still claims first.
- Owner calls check_lease before every tool call; if False it stops without calling the tool.
- A takeover bumps leaseEpoch. Margin must stay larger than clock skew (chrony on instances).
- Limit: conditional writes are atomic only in the region that receives them; Global Tables replicate asynchronously, so cross-region safety depends on the margin exceeding replication lag (docs/replication.md, T26). Region B may redo one iteration, never skip one (tests/test_failover_stale_read.py).

## 7. call_model (Ahmed): see agent/model.py
Input: history, taskId, iteration. Output: Action(tool,args) | Final(answer). Stub randomness from (seed, taskId, iteration).

## 8. Tool contract (Ahmed)
Request: {key, tool, args}. key = `taskId#iteration#tool`, never from model output.
Response: {ok, result, replayed}. Errors: INVALID_ARGS, NOT_ALLOWED, TRANSIENT.
Money-changing tools: issue_refund, notify_customer. Outbox row key = idempotency key, written once.

Implemented in tools/ (T19). Lambda `agent-<tool with dashes>-<use1|usw2>`, handler `tools.<tool>.handler`, zip from `make package-tools`.
- Error response: `{"ok": false, "error": {"code": "...", "message": "..."}, "replayed": false}`. Only TRANSIENT may be retried, always with the same key.
- A repeated key returns the stored result with `replayed: true`, whatever args it carries.

| Tool | args | result |
|---|---|---|
| lookup_payment | orderId | `{found, orderId, amount, currency, status, customerId}` (`{found: false}` if unknown) |
| check_refund_policy | orderId, amount | `{allowed, reason, limit}` |
| issue_refund | orderId, amount | `{refundId, orderId, amount, status: "refunded"}`; NOT_ALLOWED with the policy reason |
| notify_customer | orderId, message (1–1000 chars) | `{messageId, orderId, delivered: true}` |

Policy reasons: ok, unknown_order, payment_failed, disputed, already_refunded, exceeds_paid, above_limit (limit $100). Orders: tools/payments.py.

Outbox record (what `GET /outbox` lists, from `store.list_outbox()`):
`{idempotencyKey, key, taskId, iteration, tool, args, result, region, createdAt (epoch ms)}`.
`GET /outbox` → `200 {"count": N, "items": [record, ...]}`, optional `?taskId=` filter.
NOTE: the outbox is in the Global Table, so the key is atomic per region only (see risk 2).

## 9. HTTP API (Mazen)  [TODO: examples]
POST /tasks, GET /tasks/{id}, GET /health, GET /status, GET /outbox.

## 10. Queue message (Mazen): {taskId, iteration}, plus optional `recovered` {previousRegion, previousStatus, recoveredBy} on recovery-job messages (the worker emits task_resumed for them; older workers ignore it); DLQ after N receives [TODO N].

## 11. Packaging and deploy (Mazen + Kamel)  [TODO]
Zip layout, S3 key, bootstrap steps, systemd unit, env vars.

## 12. Resource names (Kamel)  [TODO]
`agent-<thing>-<region>`; tag everything `project=durable-agents`.

## 13. SSM parameters (Kamel + Ahmed)
`/agents/crash-point`: none | before_intent | after_intent | after_tool | before_checkpoint. Plus a slow-down parameter.

## 14. Event log (MI): see agent/events.py and docs/metrics.md
DRAFT additions for team approval: timestamp (ISO 8601 UTC), runId, region,
taskId, iteration, eventType, details. Legacy ts (epoch seconds) and event aliases
remain emitted. Existing five positional log_event arguments remain compatible;
region/taskId/iteration may be null for experiment events. jsonl_path is a new
reserved keyword; EVENT_LOG_PATH also configures local JSONL output. Stdout is
always emitted; malformed events and write errors raise. Required producer event
names, details, ordering and collection limitations are defined in metrics.md.

## 15. Metrics (MI): see docs/metrics.md (DRAFT, approval pending)
Failover time = first successful response completion served by B minus first
failed probe start in the injected outage window, never DNS switching time.
The seven definitions distinguish DONE from verified-correct completion and
attempt retries, outbox duplicates and confirmed duplicate side effects.

## 16. Experiment config + dataset format (MI, Ahmed; DRAFT)
YAML v1 is defined in docs/metrics.md with experiments/example.yaml: scenario
S0–S3, setup A–C, runs, dataset path, seed, model mode, regions, service URL,
probe timing, failure trigger, observation deadline and output directory.
Datasets and their expected outcomes are documented in data/README.md. The loader
requires unique nonempty taskId and ticketText; expectedOutcome is additionally
required for verified-correct completion. expectedTools is dataset metadata,
not a runner-enforced action check. The service returns HTTP 200 with
{"ok":true,"region":"..."}; the probe also accepts legacy region-only responses.
Config support is not live acceptance: T47 adds S2/S3 orchestration, but S2/A
is not applicable because A has no intermediate checkpoint. Live runs require
operator/deployment confirmation; Kamel switches setups and resets state.
These draft additions still require team approval; no approval is implied.

## 17. Code conventions (Ahmed)
Python 3.12+, pytest, `make test` must pass, one reviewer per PR, short-lived branches `T24-name`.
