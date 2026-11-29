# Report sections: Service and Recovery (T54, Mazen)

Draft for the report (T57 assembles). Every number comes from a file in this repository or
from the run exports named below. The final per-setup tables (median, min, max) are
Mohamed's T53 output, in Section 6 (Results) of the assembled report.

---

## 1. Service

### 1.1 Role
The service is the part of the system that runs on EC2 in each region. It accepts tasks,
runs the agent one iteration at a time, and keeps working tasks moving when a worker or a
whole region disappears. It holds no state of its own: everything that must survive a
failure is in the DynamoDB Global Table `agent_state`, and every instance in either region
can continue any task from there.

### 1.2 Components
| Component | File | What it does |
|---|---|---|
| API | `service/app.py` | FastAPI on port 8000 behind each region's ALB. `POST /tasks`, `GET /tasks/{id}`, `GET /status`, `GET /outbox`, `GET /health` (ALB and Route 53), `GET /region-health` (probe: version, setup, worker and recovery state) |
| Worker | `service/worker.py` | Takes one message `{taskId, iteration}` from its region's SQS queue, claims the task's lease, runs exactly one agent iteration, then enqueues the next iteration |
| Recovery job | `service/recovery.py` | Every 30 s, finds abandoned tasks in the table and enqueues them into its own region's queue (Section 2) |
| Session | `service/state_runtime.py` | The lease and checkpoint version of one delivery; every tool call and checkpoint goes through it |
| Agent step | `agent/loop.py` | One ReAct iteration: model decision, intent record, tool call with an idempotency key, effect record, checkpoint |

### 1.3 One task, end to end
1. `POST /tasks` writes the task as NEW in the table and sends `{taskId, iteration: 0}` to the
   region's queue (`agent-tasks-use1` or `agent-tasks-usw2`). It returns 202 at once.
2. A worker receives the message. SQS hides it for 60 s, and the worker extends that while
   the iteration runs, so a crashed worker's message comes back by itself.
3. The worker claims the task's lease (a conditional write: 30 s, with an owner and an
   epoch), moves the task to RUNNING, and runs one iteration.
4. The iteration ends with a checkpoint. The checkpoint write is conditional on the lease
   owner, the lease epoch and the task version, so a worker that has lost its lease cannot
   overwrite newer progress.
5. The worker sends `{taskId, iteration + 1}` and deletes its message, or marks the task DONE
   after the final answer.

One message per iteration keeps every step short and makes the queue the only place a
"next step" lives. That is exactly what is lost when a region dies (Section 2).

### 1.4 Idempotent tool calls
Every tool call carries the key `taskId#iteration#tool`. The key is built by code, never by
the model. The payment Lambdas write an outbox row per key and replay the stored result if
the key already exists. A task that is redone after a failure therefore gets the old answer
back instead of paying twice (contracts §8; `docs/duplicates.md`).

### 1.5 Setups and the setup switch
| Setup | Behavior | Standby in B |
|---|---|---|
| A | No intents, no progress checkpoints. One delivery runs the whole task; after a failure the task restarts from iteration 0. Only the final result is saved. | cold (0 instances) |
| B | Intent, effect and checkpoint every iteration; a taken-over task continues from its last checkpoint | cold (0 instances) |
| C | As B | warm (1 instance) |

The setup is one Terraform variable (`experiment_setup`), passed to every instance as `SETUP`.
`/region-health` reports it, together with `appVersion`, so each run starts with a check
that both regions run the intended release and setup.

A retried submission is safe in either region: the same `taskId` and `ticketText` returns
the existing task (200) instead of an error, so a client whose first request reached A just
before A died can retry on B (#106).

### 1.6 Release and deployment
`make package` builds `releases/app-<git sha>.zip` from the runtime code only, byte for byte
reproducible (a clean clone rebuilds the same SHA-256). `make upload` puts the same zip in the
artifact bucket of each region and never overwrites a version, because each region boots only
from its own bucket. A release is a PR that changes `app_version`; Kamel applies it and rolls
both regions. Instances install the zip with `deploy/bootstrap.sh` and run it under systemd.

---

## 2. Recovery

### 2.1 The problem
When region A dies, two things are lost: the workers, and A's queue. The messages for the next
iteration of every in-flight task sit in `agent-tasks-use1`, which region B cannot read
(queues are regional). If recovery depended on the queue, every in-flight task would stop.
So recovery is **table-driven**: B rebuilds the work list from the Global Table, which it can
read (`docs/queue-recovery.md`).

### 2.2 Leases and fencing
| Rule | Value | Why |
|---|---|---|
| Lease length | 30 s, renewed at the start of every iteration | Bounds how long a dead worker blocks its task |
| Takeover margin, same region | 15 s after expiry | Clock skew between instances |
| Takeover margin, cross-region | 30 s after expiry | B judges expiry from its own replica, which can lag A's. Measured lag was about 1 s (`docs/replication.md`); the margin must exceed lag plus skew (`docs/failover.md`) |
| Lease epoch | +1 on every takeover by a different owner | Every checkpoint and status write is conditional on the epoch, so a late write by the old owner is rejected |
| Lease check before every tool call | `session.call_tool` | A worker that lost its lease mid-iteration does not call the tool (split-brain guard, #43) |

### 2.3 The recovery job
Every instance runs the job at startup (a freshly booted standby recovers at once) and then
every 30 s. One scan:
1. **Find.** Query the `status-index` GSI (no table scan) for RUNNING tasks whose lease has
   expired past the margin for the caller's region, and for NEW tasks not updated for 90 s
   (their first message died with A's queue). The query passes the caller's region, so a task
   owned by A is listed only after the 30 s cross-region margin.
2. **Skip what is merely waiting.** A RUNNING task with no lease is normal between two
   iterations. It is recovered only after 90 s without an update, which is longer than the 60 s
   SQS visibility timeout, so an ordinary redelivery always wins first.
3. **Claim.** Take the lease with a conditional write. Taking it from another owner bumps the
   epoch and records the new `ownerRegion`.
4. **Release and enqueue.** Release the lease so the worker that receives the message can claim
   it under its own owner, and send `{taskId, iteration}`, with the iteration saved in the
   table, to the **local** queue. The message is marked `recovered`, so the worker that runs
   it logs `task_resumed` with the `failureId` of the injected failure (#108).

NEW-task discovery runs in its own error boundary. An earlier version queried the index with
a sort key it does not have, which the real table rejected; in that version one failing query
stopped all recovery. The fix moved the age check into a filter and isolated the two lists, so
a failure in one never blocks the other (#99 review).

### 2.4 What "resume" means per setup
- **Setup B and C:** B continues at the task's saved iteration. The iteration in flight when A
  died is redone; tool calls already made are replayed through their keys.
- **Setup A:** nothing was saved, so the saved iteration is still 0 and B restarts the whole
  task. Repeated tool calls are replayed, not repeated. This is the repeated work setup A is
  meant to show.

---

## 3. Evidence

### 3.1 Setup B, scenario S1 (Ram's runs, `docs/duplicates.md`)
Region A was failed with 5 tasks mid-way, B was started cold.

| Run | Iterations when A went down | Taken over by B | Money executions | Duplicates | Skips |
|---|---|---|---|---|---|
| s1-r2 | 4, 1, 1, 2, 2 | 5 / 5 | 11 | 0 | 0 |
| s1-r3 | 1, 1, 2, 3, 2 | 5 / 5 | 11 | 0 | 0 |
| s1-r4 | 2, 1, 2, 1, 2 | 5 / 5 | 11 | 0 | 0 |
| s1-r5 | 2, 2, 0, 3, 2 | 5 / 5 | 11 | 0 | 0 |
| s1-r6 | 1, 1, 2, 3, 1 | 5 / 5 | 11 | 0 | 0 |

25 of 25 in-flight tasks were finished by B, and all 25 reached the expected outcome
(`scripts/check_outcomes.py` against `data/s1-long5.jsonl`, `docs/report-correctness-limits.md` §1.3). Run s1-r1 is not
counted: its tasks finished in A before A went down. B's log shows one `recovery_started` per
task, each with `previousRegion: us-east-1` (evidence on #36).

### 3.2 Setup B, scenarios S2 and S3 (`docs/s2-s3.md`)
- **S2, crash right after a checkpoint (3 runs):** B resumed every task at the iteration A had
  checkpointed. No iteration was redone or skipped, versions only went up, and the owner region
  changed once for every task A had started (in s2-r1 one task had not started in A, so B ran it
  from the beginning and its owner never changed).
- **S3, slow then dead (3 runs):** at 40 s per iteration A's lease expires mid-iteration. The
  service log shows `LeaseHeld: lease lost or expired` twice per run (s3-r2 to s3-r4): the guard rejected
  the delivery, and no worker acted after being overtaken. Every money key ran exactly once.

### 3.3 Setup C, one run in detail (`c-s1-r5`, Kamel's export for #41)
Release `2880363`, failure `fail-use1-1795728900`, 26 Nov 2026 (UTC):

| Time | Event |
|---|---|
| 21:34:50 | Pre-check: all 5 tasks RUNNING in A, at iterations 1–2 (A's log: two tasks at 2, three at 1) |
| 21:35:00 | `fail_region.sh A` starts (`failure_injection_started`) |
| 21:35:13 | A confirmed down (`failure_injected`); times below count from here |
| 21:36:15 | The domain answers from us-west-2 (62 s) |
| 21:36:41 – 21:37:41 | B's worker logs `task_resumed` for each task, 88.4–148.7 s (resumed at iterations 2, 3, 3, 4, 4) |
| 21:37:44 | All 5 tasks DONE in us-west-2 (first poll that saw all 5) |

As in `docs/metrics.md` and #118, durations are measured from `failure_injected`, when A was
confirmed down, not from the start of the failure script.

The table after the run, checked in both replicas: 88 items each, identical; 31 effect records
with no (task, iteration) recorded twice; 11 outbox rows with 11 unique keys (6 refunds); all 5
`task_resumed` events carry the injected `failureId`, so the metrics match them to the failure
directly.

### 3.4 Setup A, one run in detail (`k37b`, Kamel, evidence on #37)
`k37b-v1-23` was RUNNING in A, holding its lease, when A was failed (slow-down 20 s so the
failure landed mid-task). B took the expired lease (epoch 0 → 1), restarted the task from
iteration 0 and ran it to iteration 7. The iteration-2 refund came back `replayed: true` under
A's key `k37b-v1-23#2#issue_refund`: one outbox row, not two. Only the final checkpoint was
written.

### 3.5 Timing
- Cold standby boot, from setting B's desired capacity to a healthy target: 89 to 102 s, median
  98 s over 4 runs (`docs/queue-recovery.md`).
- One cold failover on the domain (setup B, Checkpoint 2): the domain answered from B 181 s after
  `fail_region.sh` started; clients saw no answer for 171 s of that (from 10 s to 181 s); boot
  was 102 s of it (`docs/queue-recovery.md`).
- Warm standby (setup C), measured from `failure_injected` (`docs/setup-c-runs.md`,
  `docs/t41-results/per-task.csv`):

  | Run | Domain answers from B | B resumes the tasks (`task_resumed`) | All DONE |
  |---|---|---|---|
  | c-s1-r4 | 50 s | 87.4–117.5 s | 20:47:20 |
  | c-s1-r5 | 62 s | 88.4–148.7 s | 21:37:44 |

  Resuming takes longer than the domain switch because B waits for A's lease to expire, then
  the 30 s cross-region margin, then its next 30 s recovery scan (Section 2 and limit 5).
- Final failover time, recovery time and work lost per setup and scenario: Section 6 (Results),
  from the T53 tables (`docs/t53-results/`), which cover the whole grid.

---

## 4. Limits

1. **No lease heartbeat.** The lease (30 s) is renewed only at the start of each iteration, so an
   iteration must finish within 30 s. Measured iteration times stay under it:

   | Case | Iteration time | Source |
   |---|---|---|
   | Stub model, region A slowed to 20 s per iteration (S1 runs) | 20.1–23.2 s, median 20.2 s (14 iterations) | `c-s1-r5` export, A's log |
   | Stub model, no slow-down | 0.0–3.3 s | `c-s1-r5` export, B's log |
   | Bedrock (Nova Lite) | model call median 0.7–0.9 s, max 2.8 s | `docs/bedrock.md` |
   | S3, region A slowed to 40 s per iteration | over the lease | `docs/s2-s3.md` |

   Only S3 crosses the limit. There the worker loses its lease mid-iteration and is stopped at its
   next lease check (before the tool call, or at the guarded checkpoint when the iteration ends
   with a final answer). Another worker then takes the task over. In every S3 run the guard fired
   and no money key ran twice (#110). The cost is progress, not correctness: a region slowed past
   the lease makes almost no progress. The S1 runs' 20 s slow-down left about 7 s of headroom.
   A background heartbeat (renew every 10 s while an iteration runs) would remove the limit; the
   team decided on Day 7 to document it instead of building it before the freeze, because the
   runs had already been made without it.
2. **Cross-region safety rests on a margin, not a guarantee.** Conditional writes are atomic only
   in the region that receives them. B waits 30 s past A's lease expiry, far longer than the
   ~1 s measured lag, but this is a timing argument.
3. **One duplicate case the audit cannot see.** If A executes a payment, its log line is lost as
   the instance dies, and its outbox row has not replicated before B executes the same key, the
   duplicate leaves no trace. It needs a lost log and the ~1 s replication window at the same
   moment; it did not happen in the runs (`docs/duplicates.md`).
4. **A dying region keeps working.** After `fail_region.sh`, A's instances keep pulling messages
   until they terminate (about a minute). With short iterations A often finishes its in-flight
   work before B can take over, so runs needed a slow-down to land the failure mid-task.
5. **The quiet period must exceed the longest queue wait.** A RUNNING task with no lease is
   normally just waiting between two iterations, with its next message in the queue. The recovery
   job leaves it alone for 90 s, longer than the 60 s SQS visibility timeout, so an ordinary
   redelivery wins first; with the 30 s scan interval, recovery of such a task starts within about
   two minutes. The 90 s only works if every queued message is picked up in time. Each instance
   runs one worker that takes one message at a time, so with N tasks, W instances and iterations of
   T seconds a message waits roughly (N / W − 1) × T on average, and longer in the tail because a
   standard SQS queue is not first-in, first-out.

   This happened in the grid (C-S1-3 attempt 1, `s1-c-1b96d537a292`): 5 tasks, 2 instances, 20 s
   per iteration. Task v1-21 checkpointed at 18:30:53, its next message then waited 95 s in A's
   queue, and at 18:32:28 **A's own** recovery job re-enqueued it (`recovery_started`,
   `previousRegion: us-east-1`). The task resumed in A at 18:32:34; the original message arrived at
   18:32:55 and was rejected with `LeaseHeld`, so every iteration still ran once. Correctness held,
   but the run shows a same-region resume. Its `task_resumed` even carried a failure ID, because the
   worker reads whatever is in `/agents/failure-id` and the failure script had just written it.
   That is why the report counts a takeover only when `region ≠ previousRegion`
   (`docs/report.md`, rule 2).

   The same path also works across regions while A is still alive. In the counted C-S3-1 run
   (`s3-c-0169a718dbf1`, setup C), A's last action on v1-29 was at 21:03:34Z; after 92 s with no
   action, **B's** recovery job took the task over at 21:05:06Z, 181 s before `failure_injected`
   (21:08:07Z), while A was still active on other tasks until 21:08:15Z. A never acted on v1-29
   again. The earlier, supplementary C-S3-3 attempt (`s3-c-ffde9b1cf8fa`) shows the same thing:
   A was slowed to 40 s per iteration; v1-21 finished iteration 2 in A at 16:48:52Z, its next
   message waited in A's queue, and at 16:50:28Z B's recovery job took the task over (no lease
   held, no failure ID yet) and finished iterations 3–7 by 16:50:35Z, about two minutes before
   `failure_injected` (16:52:41Z). A never acted on v1-21 again. The 30 s cross-region margin does
   not apply to this path, because the task held no lease: safety rests on the conditional claim
   and the stale-message check, so A's late attempt would be rejected by design. That rejection was
   not observed in either run, because A never reached the queued message again.

   How often: across the 19 setup C grid runs in Kamel's exports plus `c-s1-r4` and `c-s1-r5`
   (Nov 26–28, including invalid and incomplete attempts), 73 resumes were normal failover
   takeovers and 7 came through the quiet-period path, in 6 runs:
   - **3 early takeovers by B:** v1-29 in C-S3-1 (counted, above), v1-21 in the C-S3-3 first
     attempt (supplementary, above), and v1-21 in a C-S1-3 retry that never failed A
     (`s1-c-948d3b6cca38`).
   - **4 same-region resumes in A:** v1-31 twice in C-S3-2 (counted, `s3-c-ee5b060d3d5c`, at
     20:41:31Z and 20:43:35Z); v1-21 in C-S1-3 attempt 1 (`s1-c-1b96d537a292`, no failure); and
     v1-38 in the C-S1-5 retry (`s1-c-00dc4858b00e`, supplementary), still NEW about 100 s after
     submission, so A's own recovery job re-enqueued it through the NEW-task path and A resumed it
     at 18:04:19Z, just before A was failed; B then took the task over normally.

   The counted runs with one are C-S3-1 and C-S3-2. All 7 resumes: 0 duplicates, 0 stale actions.
   Counted from `task_resumed` in both regions' worker events (`worker-a/b.jsonl`), with each run's
   own `failure_injected` from the re-exported controller logs (`kamel-logs/manual-events.jsonl`,
   Nov 29); a resume in region A is never counted as a takeover.

   When A dies mid-iteration, the quiet period plays no part: those tasks hold leases, and B waits
   for lease expiry plus the 30 s margin instead (`docs/demo.md`). A longer quiet period, or a lower
   N / W × T, avoids both the same-region and the cross-region case; a shorter one would race
   ordinary redeliveries.
6. **Duplicate messages are normal.** Recovery can enqueue a task that also has a message in
   flight. The lease, the version check and the outbox key stop a second effect, but the losing
   delivery is logged as an ERROR (`LeaseHeld`), which looks alarming and is safe.

## 5. Running the service yourself
See the README: `make run` starts the service locally (in-memory store, local queue), `make test`
runs the tests, and `make package` / `make upload` build and ship a release.
