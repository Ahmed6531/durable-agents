# State and service integration

Based on Mazen's open PR #63, branch T08-T15-service, commit
822fab32509adf934ff7bff4c91201b32e4a7eb8, retrieved 2026-11-22.
Ram's previously AWS-validated StateStore is overlaid on that source.
This package is a candidate integration for review; no remote branch was merged.

## Behavior

- HTTP creates/read tasks through StateStoreView, backed by Ram's StateStore.
- Local development defaults to memory. A non-local REGION defaults to DynamoDB.
  STATE_BACKEND explicitly selects memory/dynamo. STATE_TABLE or TABLE_NAME selects
  the table. AWS_REGION or REGION selects the DynamoDB region. No keys are embedded.
- Worker claims a unique lease per delivery, renews before each iteration and
  writes the checkpoint with version/lease-owner/lease-epoch guards.
- The saved task iteration is authoritative. A stale message re-enqueues the
  current iteration without running the completed iteration again.
- A persisted final checkpoint is finalized after a crash without rerunning it.
- The message is acknowledged after checkpoint, completion or next-message send.
  Lease contention, version conflicts, invalid results and send failures leave
  the delivery available for retry. Queue visibility extension is retained.
- /status aggregates durable task rows. Its dashboard scan is separate from
  recovery discovery, which continues to query status-index.

## Agent hook

Existing two-argument step(task, iteration) continues to work for the placeholder.
For an external tool handler, supply session_step(task, iteration, session) to
create_app or Worker, and route every external invocation through
session.call_tool(tool_client.call, request). It returns continue/final.
When session_step is configured, the agent handler owns its checkpoint and
history writes. The worker skips its placeholder checkpoint so it cannot
overwrite the agent history. The worker still owns terminal status writes.
Without session_step, the placeholder continues to save worker progress.

## Executed validation

CloudShell Oregon, 2026-11-22; isolated virtualenv with the PR's requirements-dev.

| Check | Result |
|---|---|
| Integrated pytest suite | 61 passed, 48 skipped; 11.14 s |
| New worker retry/lease tests | All 7 passed, included above |
| Live FastAPI + worker + DynamoDB | POST 202, three iterations, DONE, iteration 3, version 5 |
| Independent DynamoDB client | Verified persisted DONE after service context stopped |
| Cleanup | Exact task partition removed; both regional table counts returned zero |

Evidence: docs/integration-tests.log, docs/integration-live-worker.log, and docs/integration-cleanup.json. The 48 skipped cases are optional shared
AWS/Moto/Local conformance backends not enabled for this suite. The separate
live script exercised DynamoDB us-east-1, a LocalQueue and a placeholder step.
The preceding state package separately recorded all 16 AWS conformance cases
passing in each region. Those results are not recounted as new tests here.

The new tests cover final checkpoint ordering, failed next-message send,
crash after final checkpoint, competing lease, future messages, invalid step
results, guarded tool calls and duplicate delivery after DONE.

## Apply for review

Use integration.patch on a clean checkout of Mazen's exact source commit:

```sh
git apply --check integration.patch
git apply integration.patch
STATE_BACKEND=memory REGION=local python -m pytest tests -q
```

Stop on conflicts. If integrating onto main instead, first incorporate the
reviewed service PR and reconcile teammates' state changes. The full integrated
source is included as a reference. Do not overwrite a team checkout wholesale.

## Remaining limits

This is not an EC2/ALB/SQS deployment or a payment-Lambda/Bedrock demonstration.
It does not complete Ahmed's agent loop, background recovery, a lease heartbeat
for slow iterations or cross-region failover experiments. A step that exceeds
the lease cannot commit. The default remains the explicitly labeled placeholder.
MREC cross-region duplication and the check-to-call gap remain possible.
The existing API-create then queue-send gap also remains: a failed send can
leave a NEW task requiring reconciliation. No global exactly-once claim is made.
The planned EC2 Python 3.11 runtime still needs validation.

## Checkpoint-skip follow-up requested in PR #73

The three placeholder-checkpoint lines now run only when session_step is absent.
Nine worker regression tests passed locally against a candidate combining current
main with this integration, including a real stub-agent refund completing in
five iterations with one refund and one notification outbox row. This follow-up
is separate from the earlier 61-test CloudShell run.
