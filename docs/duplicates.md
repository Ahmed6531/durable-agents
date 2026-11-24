# Cross-region duplicates in S1 (T39)

Owner: Ram. Tool: `scripts/audit_run.py`. Status: **done**. Six S1 runs on 2026-11-24, five of
them real takeovers, **0 duplicates and 0 skips** (results below).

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

## How the S1 runs were done

Each run submits the same 5 tickets from Ahmed's long set (#101: v1-21, v1-23, v1-29, v1-31,
v1-38) to region A, waits until every task is past its first iteration, then runs
`fail_region.sh A` (ALB blocked, ASG to 0) and `start_standby.sh B`. It waits for all 5 to
reach DONE and always ends with `restore_region.sh` for both regions. Task IDs carry the run
prefix (`s1-r2-...`), which is how the audit tells the runs apart.

**Run 1 did not count.** All 5 tasks finished in A about 13 s after submit, before A was
down: the worker reads SQS directly, so blocking the ALB stops nothing, and the instance
takes tens of seconds to terminate. From run 2 on, `/agents/slow-down-ms` in region A was set
to 5000 (the #94 knob: a sleep at the start of each iteration, before intent and tool), so
tasks were still mid-run when A died. `restore_region.sh` puts it back to 0. The delay sits
between iterations, so it changes how far tasks get, not the checkpoint, lease or outbox
logic under test.

## Results

| Run | Setup | Iterations when A was down | Taken over by B | Money executions | Duplicates | Skips | Executions with no log |
| --- | --- | --- | --- | --- | --- | --- | --- |
| s1-r1 | no slow-down | all DONE in A | 0 / 5 | 11 | 0 | 0 | 0 (baseline, not a takeover) |
| s1-r2 | A slowed 5 s | 4, 1, 1, 2, 2 | 5 / 5 | 11 | 0 | 0 | 1: `v1-31#2#issue_refund` (A) |
| s1-r3 | A slowed 5 s | 1, 1, 2, 3, 2 | 5 / 5 | 11 | 0 | 0 | 1: `v1-31#5#notify_customer` (A) |
| s1-r4 | A slowed 5 s | 2, 1, 2, 1, 2 | 5 / 5 | 11 | 0 | 0 | 2: `v1-21#2#issue_refund`, `v1-31#2#issue_refund` (A) |
| s1-r5 | A slowed 5 s | 2, 2, 0, 3, 2 | 5 / 5 | 11 | 0 | 0 | 0 |
| s1-r6 | A slowed 5 s | 1, 1, 2, 3, 1 | 5 / 5 | 11 | 0 | 0 | 1: `v1-23#2#issue_refund` (A) |

"Iterations when A was down" is each task's checkpointed iteration (v1-21, v1-23, v1-29,
v1-31, v1-38) when A's health check failed. Every task ended DONE with `ownerRegion`
us-west-2. Each money key appears once in the outbox and was executed exactly once.

Done-when for T39: five takeover runs (r2 to r6) with **0 duplicates**. Nothing to explain.

## Finding: a dying region loses its last log lines

In runs 2, 3, 4 and 6 (5 executions in all) the event log alone missed money executions: a key had an outbox row written by
us-east-1, but no `tool_completed` event from A in CloudWatch. In run 2, A executed
`s1-r2-v1-31#2#issue_refund` 27 s after `fail_region.sh` started and 14 s after A's health
check went down; the DynamoDB write landed, the log line never reached CloudWatch (the
instance was terminated before the agent shipped it). B saw the row and replayed it, so
there was no duplicate, but the event count alone said 10 executions instead of 11.

The audit now reads the `region` field of every outbox row. A row written by a region that
has no event for that key is counted as an execution with source `outbox row only` and
listed under `unloggedExecutions`. With that, every run above is fully accounted for, and a
duplicate where the dying region's log is lost is still caught: B's event plus A's row
(tests in `tests/test_audit_run.py`).

**Blind spot left:** if A executes, loses its log line, and its row has not replicated
before B executes and overwrites it (last writer wins, identical content but `region` B),
the duplicate leaves no trace in our logs or the table. That needs both the ~1 s replication
window and a lost log at the same moment. It did not happen in these runs and cannot be
ruled out by this audit. Closing it needs a record outside the dying region, e.g. the
payment Lambdas logging each key they execute (Ahmed's tools).

## Notes for the team

- `fail_region.sh` does not stop work already in flight: the worker keeps pulling from SQS
  until the instance is gone (Kamel).
- `failure_injected` is logged after the scripts return, tens of seconds after A really
  stopped serving, so timelines that use it start the outage late (Mohamed).

## Mitigations

- **In place:** the idempotency key is built from `taskId#iteration#tool`, never from model
  output, and passed to the payment Lambdas, which replay any key whose outbox row they can
  see (contracts §8). The cross-region takeover margin (T33) keeps B away until A's lease
  has expired by more than the measured lag.
- **Limit:** the outbox key is atomic only inside one region. A remaining duplicate after a
  failover is a property of the design (risk 2), reported with its count.
