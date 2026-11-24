# Cross-region duplicates in S1 (T39)

Owner: Ram. Tool: `scripts/audit_run.py`. Status: **method ready, no S1 runs yet** (waiting on
T36 / #99 and a redeploy that includes #90).

## What counts as a duplicate

A **duplicate** is a money tool (`issue_refund`, `notify_customer`) that really ran more than
once for one idempotency key `taskId#iteration#tool`: two `tool_completed` events with
`replayed: false` for the same key, in any regions. A replayed call (the outbox row was
already there) is not a duplicate. A non-money tool run twice (`lookup_payment`,
`check_refund_policy`) is a **repeated read**: reported, harmless.

A **skip** is an iteration that never ran: a gap in the checkpoint history, or an iteration
checkpointed without its intent or, for a tool call, without its effect. The design allows
redoing one iteration after a failover, never skipping one.

## Why the table alone cannot count duplicates

Tool results are derived from the key (`stable_id` in `tools/common.py`), so when region A
and region B both execute the same key, both write an identical outbox row, and the Global
Table keeps one (last writer wins). After replication there is one row per key on both
replicas even when the refund ran twice. The audit therefore counts duplicates from the
events and uses the table for skips, missing records and replica divergence. Without events
it reports duplicates as unknown, never as zero.

## The expected window

From `tests/test_failover_stale_read.py` (T33): a duplicate needs all of

1. region A executed the tool, then died before its outbox row replicated to B;
2. region B took over (after lease expiry + 30 s cross-region margin) and redid that
   iteration;
3. B's conditional outbox write found no row, so B executed the tool again.

Measured lag (T26, `docs/replication.md`) is about 1 s, so the window is roughly the last
second of A's life before the failure. With A stopped in the middle of tasks, a duplicate is
possible but should be rare. Any that happen are counted and explained here, not hidden.

## How to run the audit after an S1 run

```
# task IDs of the run share a prefix, e.g. s1-r1-
python -m scripts.audit_run --prefix s1-r1- --events-from-cloudwatch --since-min 30 \
    --out results/s1-r1-audit.json
```

Run it from the repo root. It reads both replicas (us-east-1, us-west-2) and the service log groups
(`agent-service-use1`, `agent-service-usw2`), never writes, and exits 1 on any duplicate or
skip. Wait a few seconds after the run so the replicas converge; divergence that persists is
itself a finding. Event files from the runner work too: `--events run.jsonl`.

## Validation on real data

Run from CloudShell on 2026-11-24 against `agent_state`, read-only, on the 13 tasks of the
T28 end-to-end runs (`--prefix t28`): 13 tasks, all DONE in us-east-1, no skipped
iterations, no missing effect or outbox rows, both replicas identical. Their events predate
the CloudWatch service logs (#86), so the duplicate count could not be exercised there; the
tests in `tests/test_audit_run.py` cover it (the duplicate window from the stale-read tests
is reported as one duplicate, from events, while the table shows one row).

## Results

| Run | Setup | Tasks | Finished | Money keys | Duplicates | Skips | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| | | | | | | | |

For every duplicate: the key, both regions and timestamps (`duplicateDetail` in the report),
and whether it fits the window above.

## Mitigations

- **In place:** the idempotency key is built from `taskId#iteration#tool`, never from model
  output, and passed to the payment Lambdas, which replay any key whose outbox row they can
  see (contracts §8). The cross-region takeover margin (T33) keeps B away until A's lease
  has expired by more than the measured lag.
- **Limit:** the outbox key is atomic only inside one region. A remaining duplicate after a
  failover is a property of the design (risk 2), reported with its count.
