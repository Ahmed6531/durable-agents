# Contracts (DRAFT: approve in the Day 1 meeting, then freeze)

Owners write, all five approve via pull request. Changes after freeze need a `contract-change` issue.

## 1. Task record (Ram)
taskId, ticketText, status (NEW|RUNNING|DONE|FAILED), ownerRegion, iteration, version,
leaseOwner, leaseExpiresAt, createdAt, updatedAt.

## 2. DynamoDB keys (Ram)  [TODO]
Table `agent_state`: PK = `TASK#<taskId>`, SK = `META | CKPT | INTENT#<iter> | EFFECT#<iter> | LEASE | OUTBOX#<key>`.
GSI `status-index`: PK `status`, SK `leaseExpiresAt` (recovery query, no full scans).

## 3. Intent / effect (Ram)
Key `taskId#iteration`. Written once: condition attribute_not_exists.

## 4. Checkpoint (Ram + Ahmed)
history[] (thought, action, observation), lastResult, version. Write valid only if stored version == expected.

## 5. StateStore (Ram): see state/store.py. Errors: VersionConflict, LeaseHeld, AlreadyExists.

## 6. Leases (Ram)  [TODO: lease length, renewal interval, takeover margin]
Owner checks lease before every tool call. Takeover only after expiry + margin.

## 7. call_model (Ahmed): see agent/model.py
Input: history, taskId, iteration. Output: Action(tool,args) | Final(answer). Stub randomness from (seed, taskId, iteration).

## 8. Tool contract (Ahmed)
Request: {key, tool, args}. key = `taskId#iteration#tool`, never from model output.
Response: {ok, result, replayed}. Errors: INVALID_ARGS, NOT_ALLOWED, TRANSIENT.
Money-changing tools: issue_refund, notify_customer. Outbox row key = idempotency key, written once.
NOTE: the outbox is in the Global Table, so the key is atomic per region only (see risk 2).

## 9. HTTP API (Mazen)  [TODO: examples]
POST /tasks, GET /tasks/{id}, GET /health, GET /status, GET /outbox.

## 10. Queue message (Mazen): {taskId, iteration}; DLQ after N receives [TODO N].

## 11. Packaging and deploy (Mazen + Kamel)  [TODO]
Zip layout, S3 key, bootstrap steps, systemd unit, env vars.

## 12. Resource names (Kamel)  [TODO]
`agent-<thing>-<region>`; tag everything `project=durable-agents`.

## 13. SSM parameters (Kamel + Ahmed)
`/agents/crash-point`: none | before_intent | after_intent | after_tool | before_checkpoint. Plus a slow-down parameter.

## 14. Event log (Mohamed): see agent/events.py
ts, runId, region, taskId, iteration, event, details.

## 15. Metrics (Mohamed): see docs/metrics.md [TODO]
Failover time is measured from the first successful response served by region B, not the DNS change.

## 16. Experiment config + dataset format (Mohamed, Ahmed)  [TODO]

## 17. Code conventions (Ahmed)
Python 3.12+, pytest, `make test` must pass, one reviewer per PR, short-lived branches `T24-name`.
