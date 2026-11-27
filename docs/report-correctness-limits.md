# Report sections: Correctness and Limits (T54, Ram)

Draft for the report (T57 assembles). Every number comes from a file in this repository or
from the run exports named below. Grid (T48) runs go where marked once they are audited
(T50). Numbering of the limits follows Mazen's Section 4 in `docs/report-service-recovery.md`;
this section adds the measurements behind his limits 1 to 3 and the limits he does not cover.

---

## 1. Correctness

### 1.1 What "correct" means

A run is correct when all of the following hold, checked per task in both replicas:

| # | Property | Why it matters |
| --- | --- | --- |
| C1 | **No money tool runs twice** for one idempotency key `taskId#iteration#tool` (`issue_refund`, `notify_customer`) | a second refund is real money |
| C2 | **No iteration is skipped.** Redoing one iteration after a failover is allowed; skipping one is not | a skipped step loses work silently |
| C3 | **Checkpoint versions never go backward** | a stale checkpoint would undo progress |
| C4 | **Ownership moves at most once per failure, and no worker acts after it was overtaken** | two regions acting on one task is split-brain |
| C5 | **The outcome is right** against the dataset (`scripts/check_outcomes.py`, Ahmed) | durable but wrong is still wrong |
| C6 | **Both replicas end identical** | the Global Table converged |

### 1.2 How it was checked

`scripts/audit_run.py` (T39, T44) reads the run's tasks from both replicas and the service's
events from CloudWatch. It never writes.

- **Why the table alone is not enough.** Tool results are derived from the key, so if A and B
  both execute one key they write identical outbox rows and the Global Table keeps one. After
  replication the table shows one row even if the refund ran twice. Duplicates (C1) are
  therefore counted from `tool_completed` events with `replayed: false`, plus the region that
  wrote each outbox row (see 1.5, lost logs). Without events the audit reports duplicates as
  unknown, never as zero.
- **Skips (C2)** come from the table: every checkpointed iteration must have its intent and,
  for a tool call, its effect, with no gap in the history.
- **History (C3, C4).** The table keeps only each task's latest state, so the audit uses
  `checkpoint_saved` events (versions must only go up), `task_resumed` events (who took over,
  at which iteration), and for S2/S3 the run script's once-a-second samples of both replicas.
  A *stale action* is an intent, tool call, effect or checkpoint by a delivery after another
  delivery already acted on the same or a later iteration of that task.
- The audit exits non-zero on any duplicate, skip, version going backward, stale action or
  second owner change. Its checks have unit tests (`tests/test_audit_run.py`,
  `tests/test_audit_history.py`) and were run on real runs before being trusted.

### 1.3 Results

Every run below was a real takeover: region A failed with tasks in flight, B finished them.
Five long tickets per run (`data/s1-long5.jsonl`), stub model.

| Setup / scenario | Runs | Tasks taken over by B | Money executions | Duplicates | Skips | Versions back | Stale actions | Source |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B / S1 (A slowed 5 s) | s1-r2 … s1-r6 | 25 / 25 | 55 | 0 | 0 | — | — | `docs/duplicates.md` |
| B / S2 (fail right after a checkpoint) | s2-r1 … s2-r3 | 14 / 15 ¹ | 33 | 0 | 0 | 0 | 0 | `docs/s2-s3.md` |
| B / S3 (40 s per iteration for 90 s, then fail) | s3-r2 … s3-r4 | 12 / 15 ¹ | 33 | 0 | 0 | 0 | 0 | `docs/s2-s3.md` |
| C / S1 (A slowed 20 s) | c-s1-r4, c-s1-r5 | 10 / 10 | 22 | 0 | 0 | 0 | 0 | `docs/setup-c-runs.md` |
| **Total** | **13** | **61 / 65** | **143** | **0** | **0** | **0** | **0** | |
| Grid (T48), C → B → A | [T50 audits go here] | | | | | | | |

Not in the totals: **demo 1** (Nov 27, setup C, `demo-` prefix, failure
`fail-use1-1795799730`). Its table rows were reset before the audit, so it was audited from
the service logs only (Kamel's export): B took over 5/5 (`task_resumed`), 11 money executions,
0 duplicates, 0 stale actions, 0 versions backward, no skipped iteration, 5/5 outcomes correct
(Ahmed's check before the reset). One log gap: `demo-v1-38` iteration 3 started in A 9 s after
A was confirmed down and its lines were lost, but it was saved (B resumed at iteration 4, after
checkpoint versions 4 → 6) and it was a policy check, not a payment. Replica agreement could
not be checked without the rows.

¹ Tasks that had not started in A when it failed were run by B from the start; they are
counted as run by B, not taken over (s2-r1: 1; s3-r3: 2; s3-r4: 1). "—": the S1 setup B runs predate the
history checks (they were audited for C1, C2, C6 only).

In every run all tasks ended DONE, every money key appears exactly once in the outbox, and the
two replicas agreed at the end. Outcomes (C5), with `scripts/check_outcomes.py` against
`data/s1-long5.jsonl`: 55/55 correct for the 11 setup B runs (s1-r2 … s1-r6, s2-r1 … s2-r3,
s3-r2 … s3-r4; checked on Nov 27 while their rows were still in the table) and 10/10 for the
setup C runs (`docs/setup-c-runs.md`, `docs/t41-results/`).

Setup A has no intermediate checkpoints, so it is checked differently (Mazen's 3.4): in
`k37b` B restarted the task from iteration 0 and the iteration-2 refund came back
`replayed: true` under A's key. Restarting from zero still paid once.

### 1.4 What held

- **The idempotency key stopped every repeat.** 143 money executions over 13 takeover runs,
  0 duplicates. Redone tool calls were replayed from the outbox, not executed again.
- **Recovery resumes at the last checkpoint.** In all 3 S2 runs every task A had started was
  resumed by B at the iteration A had checkpointed: nothing redone, nothing skipped. In the
  setup C runs B resumed at iterations 2–4, at or one past the iteration last seen in A before
  the failure, again without a gap.
- **The lease guard stops a worker that lost its lease** (split-brain guard, C4). In the S3
  runs A's iterations took 40 s, longer than the 30 s lease. A's service log shows
  `LeaseHeld: lease lost or expired` 2 times in each of s3-r2, s3-r3, s3-r4 (3 in the
  slow-only s3-r1): the woken worker was rejected before its tool call, its message was left
  for retry, and the audit found no action by an overtaken worker.
- **No stale read was seen in practice.** B only reads a task well over a minute after the
  failure (lease expiry + 30 s cross-region margin + the next 30 s scan), against a measured
  replication lag of about 1 s. The case the design must survive, B seeing a checkpoint one
  version behind, is covered by `tests/test_failover_stale_read.py`: B redoes that iteration
  and never skips one (`docs/failover.md`).

### 1.5 What did not go as expected

These are reported, not hidden; none of them broke a property above.

1. **A dying region loses its last log lines.** In the setup B S1 runs, 5 money executions by
   A (in s1-r2, r3, r4, r6) left an outbox row but no `tool_completed` event: the instance was
   terminated before its log agent shipped them. In c-s1-r5, two `lookup_payment` completion
   events are missing the same way (`docs/t41-results/`). The audit now counts an execution
   from the outbox row's region when that region logged nothing for the key, so all of them
   are accounted for, and none was repeated by B.
2. **`fail_region.sh` does not stop work in flight.** A keeps pulling messages until its
   instances terminate (about a minute). Without a slow-down, tasks finished in A before the
   failure took effect: s1-r1, c-s1-r1, c-s1-r1b and c-s1-r3b are reported as not counting
   (no takeover). Every counted run used a slow-down in A (5 s setup B, 20 s setup C).
3. **The S2 failure point is approximate.** The run script fails A within 0.25 s of seeing a
   checkpoint, but the agent caches the slow-down setting for 5 s and the failure script takes
   15–17 s, so in s2-r3 A finished one more iteration first. B resumed from it; correctness
   held, but "crash right after a checkpoint" means "within one iteration after".
4. **The lease epoch is not a takeover counter.** Each message claims and releases its own
   lease, so a task between iterations has no lease when A dies and B claims it without
   bumping the epoch. Only tasks stopped mid-iteration end with epoch 1. Takeovers are counted
   from `task_resumed`, which is why `check_outcomes`' `leaseTakeovers` (epoch bumps) shows
   fewer (2 in c-s1-r4, 0 in c-s1-r5) than the 5 that happened in each.
5. **One S3 run lost its failure step.** In s3-r1 the copy of `fail_region.sh` had lost its
   executable bit, so A was slowed but never failed. It is kept as a slow-only data point and
   replaced by s3-r4; the run script now refuses to start in that state.

---

## 2. Limits (additions to Mazen's Section 4)

**To Mazen's limit 1 (no heartbeat).** Measured in S3: at 40 s per iteration region A
advanced one iteration in 90 s (s3-r2) and the lease guard fired 2 to 3 times per run. The
cost of crossing the lease is progress, never a duplicate.

**To Mazen's limit 2 (a margin, not a guarantee).** The numbers behind it
(`docs/replication.md`, 20 runs each, us-east-1 → us-west-2):

| Write | median | max |
| --- | --- | --- |
| insert (new item) | 926 ms | 1,261 ms |
| update (like a lease renewal) | 1,090 ms | 1,102 ms |

The cross-region margin is 30 s, the same-region margin 15 s. If lag ever exceeded the
margin, both regions could hold the lease (`test_lag_longer_than_the_margin_allows_split_brain`
shows it). 20 samples in one quiet hour say little about the tail, and clock skew between
the two regions' instances was not measured (chrony keeps it small, but the margin must cover
lag plus skew).

**To Mazen's limit 3 (the audit's blind spot).** It needs two things at once: A's log line
lost (seen 5 times in 25 setup B tasks) and A's outbox row not yet replicated when B executes
the same key (a window of about 1 s, while B acts more than a minute after the failure). The
combination was not observed. Closing it needs a record outside the dying region, for
example the payment Lambdas logging each key they execute; that was not built.

Limits not covered elsewhere:

7. **Zero observed is not a proof.** 0 duplicates in 143 money executions, with identical
   final replicas, shows the mechanisms worked in these runs. It does not prove exactly-once
   execution, and transient divergence between replicas during a run was not measured.
8. **What was not tested.**
   - A network partition where A stays alive but cannot replicate to B. Every failure here
     stopped A's instances.
   - Two regions active on one task at the same time in setup B: with a cold standby, A's
     instances are gone before B boots. Setup C (warm B) S3 runs in the grid are the test for
     that; until they are audited this is untested.
   - Durability with the real model. All correctness runs used the stub; the Bedrock check
     (#46) only showed the pipeline works with Nova Lite (its 0/5 outcomes are a model
     limitation, not a durability result).
   - Load: 5 tasks per run, 2 instances in A at most.
   - Real clock skew between regions.
9. **Small samples.** 3 to 5 runs per cell. The results show the design holds in the cases
   run, not failure rates.
10. **Two releases.** The setup B S2/S3 runs were on app 9b96fca with 1 instance in A; the
    setup C runs and the grid on 2880363 with 2 instances in A (#98). The app changes between
    them only add the `task_resumed` event; whether the B runs count as grid slots is the
    freeze review's decision.

---

## 3. Cross-check of the other report sections (Day 9, step 1)

Checked on Nov 27 against the audits above, Kamel's c-s1-r4 export and the table.

**Supported:** every number in Mazen's Section 3.1 table and Section 3.3 table counts (88 items
per replica, 31 effects, 11 outbox rows of which 6 refunds, 5 `task_resumed` with the
failure ID), Section 3.2, and Section 4's limits. Hazem's `docs/t41-results/`: record counts,
failure-confirmation times, DONE bounds (126.8 s and 151.9 s), Run 5's two missing
`lookup_payment` events (non-money, effects present) and Run 4's two supplemental replays
(iterations A started after it was confirmed down; neither recorded an intent or called a
tool, and B redid them).

**To fix in `docs/report-service-recovery.md`:**

1. **3.1, "all with the expected outcome":** had no source. Now verified: 25/25 correct
   (`check_outcomes`, above); cite it.
2. **3.3, "21:34:50, all 5 at iteration 2"** disagrees with `docs/setup-c-runs.md` ("21:34:40,
   iteration 1–2"). Use one source.
3. **3.5, "87–118 s" and "88–149 s"** vs "87–117" and "88–148" in `docs/setup-c-runs.md`
   (rounding). Use one, ideally `docs/t41-results/per-task.csv`.
4. **3.5, "171 s"** vs "181 s" in `docs/demo.md`: both come from `docs/queue-recovery.md`
   (171 s without an answer, 181 s from the start of the failure); say which one is meant.
5. **3.2, "the owner region changed once":** true for every task A had started; in s2-r1 one
   task had not started in A and B ran it from the start (0 changes).
