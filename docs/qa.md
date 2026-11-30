# Question and answer sheet (T58, Ram)

The hard questions we expect after the presentation, with short answers. Every answer points
to a run, an audit or a doc in this repository, so whoever answers can open the evidence.
Numbers are from the runs up to Nov 27 plus the full grid (T48, Nov 28; ledgers `t48-grid-001`,
`t48-grid-002-a`, `t48-grid-003-c-s3`), audited by Kamel with `audit_run.py` and
`check_outcomes.py` and checked again by Ram from the exports (worker events and both regions'
rows).

Main sources: `docs/report-correctness-limits.md` (correctness and limits),
`docs/report-service-recovery.md` (service and recovery), `docs/duplicates.md` (S1),
`docs/s2-s3.md` (S2, S3), `docs/setup-c-runs.md` (setup C), `docs/failover.md` (failover
rules), `docs/replication.md` (lag).

---

## Design choices

### 1. Why a DynamoDB Global Table?

Every region needs to read the latest checkpoint of a task it takes over, without a database
of its own to fail over. A Global Table replicates every item to both regions on its own, each
replica accepts writes, and it gives us conditional writes, which carry the whole safety
design: intent and effect records are written once (`attribute_not_exists`), checkpoints only
if the version matches, leases only if the owner and expiry match. It is serverless and
on-demand, so an idle standby region costs almost nothing.
**Evidence:** item design in `docs/contracts.md` §2; recovery reads only the table (A's queue
is unreachable once A dies), `docs/report-service-recovery.md` §2.1.

### 2. What about replication lag?

Measured from us-east-1 to us-west-2, 20 runs each: inserts median 926 ms, max 1,261 ms;
updates median 1,090 ms, max 1,102 ms. B only acts on a task after A's lease (30 s) has expired
**plus** a 30 s cross-region margin, so it reads more than a minute after A's last write, far
past the measured lag. If B ever read a checkpoint one version behind, it would redo that
iteration, never skip it, and the redone tool call is replayed from the outbox.
**Evidence:** `docs/replication.md`; the margin rule in `docs/failover.md`;
`tests/test_failover_stale_read.py` (`b_redoes_the_unreplicated_iteration_and_never_skips_one`).
**Limit:** 20 samples say little about the tail; the margin must exceed lag plus clock skew
(report limit 2).

### 3. Why not strong consistency?

DynamoDB Global Tables have offered multi-Region strong consistency (MRSC) since June 2025.
We did not use it because:
- **Our checkpoint is a transaction** (task item and checkpoint item in one
  `TransactWriteItems`, `state/dynamo_store.py`), and MRSC replicas do not support
  transactions. The item design would have to change.
- It needs three regions, or two plus a witness region, and higher write latency on every
  checkpoint and lease renewal.
- A table's consistency mode is fixed at creation, so it would be a new table and a new setup
  ("setup D", T62), which the plan kept as a stretch.
The question we answer instead: how far can eventual consistency go with leases, a margin and
idempotency keys? In 13 takeover runs, 0 duplicates and 0 skips. MRSC would remove limit 2 (the
margin is a timing argument, not a guarantee).
**Evidence:** plan, "Setup D"; `docs/report-correctness-limits.md` §1.3 and limit 2.

### 4. Why does setup A restart from zero?

On purpose: setup A is the baseline with no checkpoints, so the comparison shows what durable
state buys. A task in setup A is retried from iteration 0 after a failure; setups B and C resume
at the last checkpoint. Even restarting from zero, A does not pay twice: the outbox key
`taskId#iteration#tool` is the same on the retry, so the refund comes back `replayed: true`.
The cost of setup A is lost work and time, not duplicates. In the grid's 6 counted setup A runs,
B called the refund A had already paid 24 times (once per task), and every call came back
`replayed: true`. This holds because the stub model picks the same tool at the same iteration
on the redo; a real model could choose differently, giving a new key (see 13).
**Evidence:** run `k37b` (`docs/report-service-recovery.md` §3.4): one outbox row, refund
replayed; grid runs `s1-a-*` and `s3-a-ed8205c32d34`. S2 is not applicable to setup A (no checkpoint to crash after).

---

## Failure cases

### 5. What if region A dies in the middle of a payment?

Three cases, all seen in the runs:
1. **A paid and its outbox row replicated** (the normal case). B redoes the iteration at most,
   finds the row, and the payment Lambda returns the recorded result: replayed, not paid again.
2. **A paid but its log line was lost** as the instance died (5 times in the setup B S1 runs).
   The outbox row still records which region paid; the audit counts it, and B did not pay
   again in any of them.
3. **A paid, its log line was lost and its row had not replicated when B paid the same key.**
   That would be a duplicate the audit cannot see. It needs a lost log and the ~1 s replication
   window at the same moment, while B acts more than a minute after the failure. Not observed;
   reported as a limit.
Across all runs: 422 money executions (143 in the 13 takeover runs before the grid, 279 in the
26 exported grid runs), 0 duplicates.
**Evidence:** `docs/duplicates.md` (finding and blind spot); report limits 3 and 7.

### 6. What happens in a split-brain, when A is slow but still alive?

A worker checks its lease before every tool call, and every checkpoint is conditional on the
lease owner and version. If A's worker loses its lease (it expired, or another worker took the
task), it is rejected before it can pay or write. We forced this in S3: A slowed to 40 s per
iteration, longer than the 30 s lease. A's log shows `LeaseHeld: lease lost or expired` 2 to 3
times per run, and the audit found no action by any worker after it was overtaken, and no
duplicate.
**Evidence:** `docs/s2-s3.md` (S3); report §1.4.
**With a warm B (setup C grid):** in the counted C-S3-1 (`s3-c-0169a718dbf1`), B's recovery took
one task (v1-29) from a live, slowed A at 21:05:06Z, 181 s before A was confirmed down
(21:08:07Z), while A kept working on its other tasks until 21:08:15Z. v1-29 had been quiet for
92 s (its next message was waiting in A's slowed queue) and held no lease. A never acted on it
again, so two regions never acted on the same task; 0 duplicates. The supplementary first C-S3-3
attempt (`s3-c-ffde9b1cf8fa`) shows the same on v1-21. Inside A, the supplementary first
attempts had A's two instances reject each other's expired-lease writes (9 and 8 `LeaseHeld`,
0 stale), and in the counted C-S3-2 A's own recovery resumed one task twice.
**Limit:** A's late attempt on a task B had taken would be rejected by the conditional claim,
but it was not observed (A failed first). A losing its lease to B in the middle of an iteration
was not observed either.

### 7. What if the model answers differently after recovery?

It is not asked again. The intent of an iteration (which tool, which arguments) is recorded
before the tool runs; on a redo the recorded intent is reused, and the recorded effect too if
there is one. Only an iteration with no recorded intent calls the model again, and that
iteration has not touched anything yet.
**Evidence:** `docs/contracts.md` §3; `agent/loop.py`.

### 8. Why does failover take about two minutes even with a warm standby?

Because B waits on purpose. In the setup C runs the domain answered from B 50 to 62 s after A
went down, but B resumed the tasks 87 to 148 s after: it takes a task only once A's lease has
expired, plus the 30 s cross-region margin, then on its next 30 s recovery scan. Taking over
sooner would risk two regions acting at once. With a cold standby (setup B) the boot adds about
100 s. One path is faster: a task with no lease that has been quiet for 90 s is taken without the
cross-region margin, even if A is still alive. In the counted C-S3-1 that happened 181 s before
A failed, so that task's recovery time measured from the failure is negative and is reported
separately, not averaged in.
**Evidence:** `docs/setup-c-runs.md`; `docs/report-service-recovery.md` §3.5.

### 9. How much work is lost?

At most the iteration A was in when it died. In S2 (failure right after a checkpoint) B resumed
every task at exactly the checkpointed iteration. In setup C, B resumed at or one past the
iteration last seen in A. Setup A loses everything done so far (restart from 0).
**Evidence:** `docs/s2-s3.md`; `docs/setup-c-runs.md`; T53 tables for the grid.

---

## Evidence and method

### 10. How do you know there were no duplicates, if the table keeps one row per key?

The table alone cannot show it: both regions would write the identical row and the Global
Table keeps one. The audit counts real executions from the service's events
(`tool_completed`, `replayed: false`) and from which region wrote each outbox row, and
reports "unknown", not zero, when events are missing. It was tested on deliberately
constructed duplicates before being trusted.
**Evidence:** `scripts/audit_run.py`, `tests/test_audit_run.py`; report §1.2.

### 11. So is it exactly-once?

No claim of that. The design gives at-most-once per idempotency key inside one region, and
across regions it relies on the margin. What we show is 0 duplicates in 422 money executions:
143 in the runs before the grid and 279 in the 26 exported grid runs (counted and supplementary
alike), with every outbox result identical in both regions, and the one case the audit cannot
see named as a limit.
**Evidence:** report limits 3 and 7.

### 12. What about clock skew?

Lease expiry uses each instance's clock. Skew between the regions was not measured; the
instances run chrony, and the 30 s cross-region margin must cover lag plus skew. The tests use
one shared clock, so they do not model skew.
**Evidence:** `docs/failover.md` (known limits); report limit 2.

### 13. What did you not test?

A network partition with A alive but cut off from B; A losing its lease to B in the middle of
an iteration, and A's late attempt on a task B had already taken (see 6); durability
with the real model (all correctness runs used the stub; the Bedrock check only showed the
pipeline works), which matters most for setup A, where a redo that picks a different tool gets a
new idempotency key (see 4); load beyond 5 tasks per run; clock skew. And 1 to 5 runs per cell show that the
design held, not a failure rate.
**Evidence:** report limits 8 and 9.

### 14. Why did some runs not count?

Because A had finished its tasks before the failure took effect, so B took over nothing
(`fail_region.sh` lets A keep working until its instances terminate). They are listed with the
reason, not dropped: s1-r1, c-s1-r1, c-s1-r1b, c-s1-r3b, and the slow-only s3-r1. One run
failed for the opposite reason: in c-s1-r2, A was failed at 19:13:29 UTC, before the tickets
were submitted at 19:19:00, so B ran all 5 from the start and there was nothing to take over.
It still measured the setup C failover: the domain answered from B 2 min 06 s after the
failure started.
In the grid, by run ID: `s1-c-1b96d537a292`, `s1-c-948d3b6cca38`, `s1-c-85d0fed7d181`,
`s3-c-130969feaf73` and `s1-a-6b93daf9d8ff` had no failure and finished in A;
`s1-c-89ce141c4dc8`, `s1-c-42650706339e`, `s1-c-00dc4858b00e`, `s3-c-ad59d42b54ae`,
`s3-c-ffde9b1cf8fa` and `s3-c-eefe4fcedd84` had clean takeovers by B but are invalid on the
controller's paperwork or probe, or were replaced by a retry. They are kept and reported as
supplementary; all of them have 0 duplicates and all tasks DONE.
**Evidence:** `docs/duplicates.md`, `docs/setup-c-runs.md`, `docs/s2-s3.md`; Kamel's grid audits.

### 15. What does the warm standby cost?

Setup C keeps one instance running in region B: $0.146 an hour against $0.119 for setups A and
B, so $0.027 an hour more, about $0.64 a day ($3.51 against $2.87). What it buys: B is already
running when A fails, so the domain answers from B 50 to 62 s after A is down and B resumes the
tasks 87 to 148 s after A is down, instead of first booting for about 100 s as in setup B. The DynamoDB replica, the queues and the
Lambdas are per request and cost cents per run in every setup.
**Evidence:** `docs/cost.md` (#114, measured with Cost Explorer); `docs/setup-c-runs.md`;
boot time in `docs/queue-recovery.md`.
