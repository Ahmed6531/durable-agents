# Multi-Region Durable AI Agents on AWS

_Final report (Nov 29), assembled from the section drafts in the order and under the rules of `docs/report.md`, then edited by hand. Results from the three grid ledgers and the T53 tables in `docs/t53-final-results/`._

## 1. The question and summary of results

**Question.** Can a long-running AI agent survive the loss of a whole AWS region without losing
its work or repeating a payment, and what does each level of durability cost in recovery time,
lost work and money?

**What we built.** A payment-operations agent (four Lambda tools, two with real side effects)
running on EC2 in two regions behind one Route 53 domain. Every iteration is leased, its intent
and effect recorded, its tool call keyed by `taskId#iteration#tool`, and its checkpoint saved
in a DynamoDB Global Table. When region A fails, region B rebuilds the work list from the table,
not from A's queue, and resumes each task at its last checkpoint (§2, §4).

**What we ran.** Three setups on the same code (§2.5): A (no checkpoint, cold standby), B
(checkpoints, cold standby) and C (checkpoints, warm standby), each failed in three ways (§5.1):
mid-run (S1), right after a checkpoint (S2), and slowed past the lease before failing (S3). The
grid holds 30 slots: setup C 11/11 valid, setup B 11/11 credited from the freeze-review runs,
setup A 6/8 valid (A-S3-2/3 cut for time), across three ledgers (§5.6, §6).

**Results.**
- **Correctness held in every run.** Every audited grid run: 0 duplicate money executions,
  0 stale actions, 0 versions backward, every task A had started taken over in region B (4 setup B
  S2/S3 tasks had not started in A and were run by B from the start, §7.3) and every outcome
  correct (§7). Over the 13 takeover runs before the grid and the 26 exported grid runs:
  **422 money executions, 0 duplicates.**
  Setup A restarts from iteration 0 as designed and still pays once, through the idempotency key.
- **Recovery time is lease time.** Route 53 moves the domain to B 19–27 s after A goes down, but
  B resumes a task only after its lease expires, a 30 s cross-region margin and the next 30 s
  recovery scan. With the warm standby (setup C) the probe sees B answer about 91–93 s after the
  failure (median per scenario) and tasks finish in B in 95–115 s; with no checkpoint and a cold
  standby (setup A) both take about 157 s, because B boots and restarts every task from zero (§6).
- **The warm standby costs $0.027 an hour** (about 23 % more than setups A and B) for a failover
  that does not wait for a 90–100 s boot (§8).
- **Two behaviours we did not plan for** (§7.5, §9): a task whose next message waits more than
  90 s in a busy queue is recovered by the quiet-period rule, in A itself (`s1-c-1b96d537a292`) or
  in B while A is still alive (`s3-c-ffde9b1cf8fa`, a supplementary S3 run). Both held with no
  duplicate.

**Limits.** No lease heartbeat, cross-region safety rests on a timing margin, a dying region keeps
working for about a minute, and all durability results use the stub model (§9).

## 2. Architecture

### 2.1 The question
Can a long-running AI agent survive the loss of a whole AWS region without losing its work
or repeating a payment? And what does each level of durability cost in recovery time, lost
work and money?

### 2.2 The agent
A payment-operations agent reads a customer-support ticket and acts on it in a ReAct loop:
the model picks one tool per iteration, the tool runs, and the result goes back into the
history. Four tools, each an AWS Lambda in both regions: `lookup_payment`,
`check_refund_policy`, `issue_refund` and `notify_customer`. Two of them have real side
effects (`issue_refund`, `notify_customer`) and are the ones that must never run twice. A
two-order ticket takes 6 to 8 iterations (`data/README.md`), long enough for a failure to land
mid-task.

The model is either a seeded stub, which reads the order IDs and amounts from the ticket and is
deterministic, or Amazon Bedrock (`amazon.nova-lite-v1:0`, called in the instance's own region,
`docs/bedrock.md`). A Terraform variable picks it (`model_mode`, #116). All durability results
use the stub, so a different model decision can never be mistaken for a recovery error.

### 2.3 Two regions, one table

```mermaid
flowchart LR
  C[Clients and probe] --> R53[Route 53<br/>durable-agents.click<br/>failover A → B]
  R53 --> ALBA[ALB A]
  R53 -.->|A unhealthy| ALBB[ALB B]
  subgraph A [Region A, us-east-1]
    ALBA --> EA[EC2 Auto Scaling<br/>2 instances]
    EA <--> QA[SQS agent-tasks-use1]
    EA --> LA[Payment Lambdas]
  end
  subgraph B [Region B, us-west-2]
    ALBB --> EB[EC2 Auto Scaling<br/>0 or 1 instance]
    EB <--> QB[SQS agent-tasks-usw2]
    EB --> LB[Payment Lambdas]
  end
  EA <--> DDB[(DynamoDB Global Table<br/>agent_state<br/>replica in each region)]
  EB <--> DDB
  LA --> DDB
  LB --> DDB
```

- **Region A (us-east-1)** serves all traffic while healthy. **Region B (us-west-2)** is the
  standby. Route 53 sends `durable-agents.click` to A while A's health check passes, and to B
  when it fails (10 s checks).
- **Each region** has its own VPC, ALB, Auto Scaling group of EC2 instances running the service,
  SQS queue, artifact bucket and copy of the payment Lambdas. Nothing regional is shared, so
  losing a region loses only that region's copies.
- **The Global Table `agent_state`** is the one thing both regions share. It holds tasks,
  checkpoints, intents, effects, leases and the outbox of executed payments, with a replica in
  each region (about 1 s replication lag, `docs/replication.md`).
- **The queue holds only pointers** (`{taskId, iteration}`). Everything needed to continue a task
  is in the table, so B can rebuild A's in-flight work after A's queue is gone
  (`docs/report-service-recovery.md` §2).

### 2.4 How a step stays safe
Each iteration is one queue message. The worker that receives it claims the task's lease,
records the model's intent, calls the tool with the key `taskId#iteration#tool`, records the
effect, and saves a checkpoint conditional on its lease and the task's version. A worker that
loses its lease is stopped before its next tool call. A repeated tool call with the same key
gets the stored result back instead of running again. Section 4.1 has the details.

### 2.5 Three setups
The experiments compare three levels of durability on the same code:

| Setup | Durable state | Standby region B | After region A fails |
| --- | --- | --- | --- |
| **A** | none: no intents, no checkpoints; one message runs the whole task | cold (0 instances) | B boots and restarts each task from iteration 0 |
| **B** | intent, effect and checkpoint every iteration | cold (0 instances) | B boots and resumes each task at its last checkpoint |
| **C** | as B | warm (1 instance) | B, already running, resumes each task at its last checkpoint |

One Terraform variable (`experiment_setup`) switches between them, and `/region-health` reports
the setup and release so every run can check both.

## 3. Infrastructure

### 3.1 Shape
Two AWS regions run the same stack: **region A, us-east-1** (primary) and **region B,
us-west-2** (standby). One domain, `durable-agents.click`, sends clients to A and moves them to
B when A stops answering. All durable state is in one DynamoDB Global Table that both regions
read and write. Everything is defined in Terraform (`infra/`, **85 managed resources**) and
applied by one person (Kamel), from one remote state.

```mermaid
flowchart TB
    client([Client / probe / dashboard]) -->|HTTP| dns["Route 53: durable-agents.click<br/>failover A record<br/>PRIMARY = A, SECONDARY = B<br/>health checks: /health every 10 s, 1 failure"]
    dns -->|primary| albA
    dns -.->|when A is unhealthy| albB

    subgraph A ["Region A: us-east-1 (primary)"]
        albA["ALB agent-alb-use1 :80<br/>target group :8000, /health"] --> asgA["Auto Scaling group agent-asg-use1<br/>2 x t3.small (AL2023), max 4<br/>backlog scaling, launch-before-terminate releases"]
        asgA --> sqsA[["SQS agent-tasks-use1<br/>+ DLQ after 5 receives"]]
        asgA --> lamA["4 payment Lambdas<br/>agent-*-use1"]
        asgA --> ssmA[("SSM /agents/crash-point,<br/>slow-down-ms, failure-id")]
        s3A[("S3 agent-artifacts-use1<br/>releases/app-SHA.zip")] -.->|boot| asgA
    end

    subgraph B ["Region B: us-west-2 (standby)"]
        albB["ALB agent-alb-usw2 :80<br/>target group :8000, /health"] --> asgB["Auto Scaling group agent-asg-usw2<br/>0 (cold, setups A and B) or 1 (warm, setup C)"]
        asgB --> sqsB[["SQS agent-tasks-usw2<br/>+ DLQ"]]
        asgB --> lamB["4 payment Lambdas<br/>agent-*-usw2"]
        asgB --> ssmB[("SSM parameters")]
        s3B[("S3 agent-artifacts-usw2")] -.->|boot| asgB
    end

    ddb[("DynamoDB Global Table agent_state<br/>PK/SK, GSI status-index, streams<br/>replicas: us-east-1 and us-west-2")]
    asgA <--> ddb
    asgB <--> ddb
    lamA --> ddb
    lamB --> ddb
```

### 3.2 Resources per region
| Part | Setting | Why |
|---|---|---|
| Network (`modules/network`) | VPC 10.10.0.0/16 (A) and 10.20.0.0/16 (B), 2 public subnets in 2 AZs, internet gateway, **no NAT gateway** | Instances get public IPs to reach AWS APIs; a NAT gateway would cost more than the whole compute |
| Security groups | `agent-alb-sg` (port 80 from anywhere), `agent-app-sg` (port 8000 from the ALB only), `agent-alb-blocked-sg` (no rules) | `fail_region.sh` swaps the ALB onto the blocked group: clients and health checks lose the region at once |
| Load balancer (`modules/compute`) | ALB on port 80 → target group on 8000, health check `/health` every 10 s, 2 healthy / 2 unhealthy, deregistration delay 10 s | `/health` answers only when the service is up |
| Instances | Launch template: Amazon Linux 2023 (latest, via SSM), t3.small, IMDSv2 required, user data = `deploy/bootstrap.sh` with `APP_VERSION`, `SETUP`, `MODEL_MODE`, queue and table exported | One template per region; a release is a new template version |
| Auto Scaling group | A: 2 instances (`a_desired`), B: 0 or 1 (`b_desired`), max 4; health check type ELB, grace 300 s; instance refresh min 100 % / max 200 % | An instance that fails `/health` is replaced; releases start new instances before stopping old ones, so a region stays up |
| Backlog scaling | Target tracking on queue messages waiting per in-service instance, target 10, warm-up 180 s, scale-in off | The right signal for queue workers (CPU stays low); scripts bring the count back down |
| Queues (`modules/regional`) | SQS `agent-tasks-<sfx>`: visibility 60 s, long poll 20 s; DLQ after 5 receives, kept 14 days | Each region polls only its own queue; recovery works from the table, not the queue (`docs/queue-recovery.md`) |
| SSM parameters | `/agents/crash-point`, `/agents/slow-down-ms`, `/agents/failure-id` (Terraform ignores later value changes) | Fault injection without a redeploy |
| Artifact bucket | `agent-artifacts-<sfx>-z1xfmf`, private, `releases/app-<sha>.zip` | Each region boots only from its own bucket, so B can boot while A is down |
| Payment Lambdas (`modules/tools`) | `lookup_payment`, `check_refund_policy`, `issue_refund`, `notify_customer`; Python 3.12, 256 MB, 10 s | Each writes its outbox row under the idempotency key `taskId#iteration#tool` |
| Logs | CloudWatch `agent-service-<sfx>` (service and boot streams per instance) and one group per Lambda, 14 days | Audits and the T41 evidence read these |

Shared and global:

| Part | Setting |
|---|---|
| DynamoDB `agent_state` | On demand, `PK`/`SK`, GSI `status-index`, streams (new and old images), replica in us-west-2: one Global Table |
| Route 53 | Hosted zone from the domain registration (read, not created); 2 health checks (HTTP `/health` on each ALB, 10 s interval, failure threshold 1); failover alias records PRIMARY → A, SECONDARY → B, evaluate target health |
| IAM | Instance role (DynamoDB `agent*`, SQS `agent-*`, SSM read `/agents/*`, Lambda invoke `agent-*`, Bedrock invoke, logs, artifact read, Session Manager) and a tools role for the Lambdas |
| Terraform state | S3 bucket `agent-tfstate-use2-z1xfmf` in us-east-2 (a third region), versioned, encrypted, lock file (`infra/bootstrap`) |
| Budgets | `durable-agents-spend` alerts at $20, $50 and $80 (set in the console on Day 1, not in Terraform) |

### 3.3 Experiment setups are Terraform variables
`infra/deploy.auto.tfvars` holds what is deployed: `app_version`, `a_desired`, `experiment_setup`
(`A` no checkpoint, `B` cold standby, `C` warm standby, passed to the service as `SETUP`),
`b_desired` (0 cold, 1 warm), `model_mode` (`stub` or `bedrock`). Changing the version, setup or
model is a one-line PR plus an apply, which rolls both regions without downtime.

### 3.4 Failure injection
| Script | What it does to a region |
|---|---|
| `scripts/fail_region.sh A` | ALB onto the blocked security group, scaling paused, ASG to 0; waits until `/health` stops answering; writes `failure_injected` and the failure ID to `/agents/failure-id` in both regions |
| `scripts/start_standby.sh B` | B's ASG to 1 for cold-standby setups; prints the boot time |
| `scripts/slow_region.sh A <ms> <s>` | S3: slow-down per iteration, wait, then `fail_region.sh` |
| `scripts/restore_region.sh A` | Normal security group, ASG back to 2, waits until both are healthy |
| `scripts/reset_state.sh <setup> [prefix]` | Clean start: SSM defaults, regions to the setup's counts, queues purged, optionally a run's rows deleted (only after its audit) |
| `scripts/teardown.sh night\|all` | Night: both ASGs to 0. All: `terraform destroy` |

`fail_region.sh` stops the region the way a regional outage looks from outside (no answers, no
instances), but the instances shut down cleanly over about a minute, so A keeps working for that
minute (§9.1, limit 4).

### 3.5 Measured infrastructure behaviour
| Measurement | Value | Source |
|---|---|---|
| Cold standby boot (B from 0 to a healthy target) | 89, 101, 95, 102, 106 s | `docs/queue-recovery.md`, Nov 24 manual test |
| Region A restore (`restore_region.sh A` until 2 instances healthy) | 96–122 s: 122 (C-S1-4), 115 (C-S1-5), 114 (C-S2-1), 101 (C-S2-2), 107 (C-S2-3), 109 (C-S3-1), 108 (C-S3-3), 96 (C-S1-3 retry) | `exports/grid/<slot>/fail_restore.log` (grid, Nov 27–28) |
| Domain on B after `fail_region.sh A`, setup B (cold), Nov 24 | 181 s from failure start (boot 102 s + Route 53 44 s + local DNS cache) | `docs/queue-recovery.md` |
| DNS switch, setup C (warm): Route 53 answers with B, measured from A confirmed down (`failure_injected`) | 19–27 s: 19 (C-S1-4), 25 (C-S1-5), 27 (C-S2-1), 27 (C-S2-2), 23 (C-S2-3), 20 (C-S3-1), 25 (C-S3-3), 24 (C-S1-3 retry) | Route 53's authoritative name server queried every 2 s (no client cache), `exports/grid/<slot>/fail_restore.log` |
| A still working after `fail_region.sh` (clean shutdown) | about 60 s | k37 run, Nov 24 (`docs/setup-c-runs.md` limits) |
| Grid: failover time per setup | **from the probe only (metrics.md), after the grid**; the DNS switch above is a separate measurement and does not replace it | T53 tables |

Limits of the infrastructure, for the limits section:
- **Failover time includes client DNS caching.** Route 53 answers within about a minute; a
  client that cached the old answer keeps going to A until its cache expires.
- **A clean shutdown is not a crash.** During the ~60 s an instance takes to stop, its worker
  finishes iterations; the lease, version check and idempotency key make this safe (no duplicates
  in any audited run), but "A died" is not instantaneous.
- **Single account, two regions.** The Terraform state and the domain are single points of
  administration, not of the running system.

---

## 4. Service and recovery

### 4.1 Role
The service is the part of the system that runs on EC2 in each region. It accepts tasks,
runs the agent one iteration at a time, and keeps working tasks moving when a worker or a
whole region disappears. It holds no state of its own: everything that must survive a
failure is in the DynamoDB Global Table `agent_state`, and every instance in either region
can continue any task from there.

### 4.2 Components
| Component | File | What it does |
|---|---|---|
| API | `service/app.py` | FastAPI on port 8000 behind each region's ALB. `POST /tasks`, `GET /tasks/{id}`, `GET /status`, `GET /outbox`, `GET /health` (ALB and Route 53), `GET /region-health` (probe: version, setup, worker and recovery state) |
| Worker | `service/worker.py` | Takes one message `{taskId, iteration}` from its region's SQS queue, claims the task's lease, runs exactly one agent iteration, then enqueues the next iteration |
| Recovery job | `service/recovery.py` | Every 30 s, finds abandoned tasks in the table and enqueues them into its own region's queue (§4.7–4.9) |
| Session | `service/state_runtime.py` | The lease and checkpoint version of one delivery; every tool call and checkpoint goes through it |
| Agent step | `agent/loop.py` | One ReAct iteration: model decision, intent record, tool call with an idempotency key, effect record, checkpoint |

### 4.3 One task, end to end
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
"next step" lives. That is exactly what is lost when a region dies (§4.7–4.9).

### 4.4 Idempotent tool calls
Every tool call carries the key `taskId#iteration#tool`. The key is built by code, never by
the model. The payment Lambdas write an outbox row per key and replay the stored result if
the key already exists. A task that is redone after a failure therefore gets the old answer
back instead of paying twice (contracts §8; `docs/duplicates.md`).

### 4.5 Setups and the setup switch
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

### 4.6 Release and deployment
`make package` builds `build/app-<git sha>.zip` from the runtime code only, byte for byte
reproducible (a clean clone rebuilds the same SHA-256). `make upload` puts the same zip in the
artifact bucket of each region and never overwrites a version, because each region boots only
from its own bucket. A release is a PR that changes `app_version`; Kamel applies it and rolls
both regions. Instances install the zip with `deploy/bootstrap.sh` and run it under systemd.

### 4.7 The problem
When region A dies, two things are lost: the workers, and A's queue. The messages for the next
iteration of every in-flight task sit in `agent-tasks-use1`, which region B cannot read
(queues are regional). If recovery depended on the queue, every in-flight task would stop.
So recovery is **table-driven**: B rebuilds the work list from the Global Table, which it can
read (`docs/queue-recovery.md`).

### 4.8 Leases and fencing
| Rule | Value | Why |
|---|---|---|
| Lease length | 30 s, renewed at the start of every iteration | Bounds how long a dead worker blocks its task |
| Takeover margin, same region | 15 s after expiry | Clock skew between instances |
| Takeover margin, cross-region | 30 s after expiry | B judges expiry from its own replica, which can lag A's. Measured lag was about 1 s (`docs/replication.md`); the margin must exceed lag plus skew (`docs/failover.md`) |
| Lease epoch | +1 on every takeover by a different owner | Every checkpoint and status write is conditional on the epoch, so a late write by the old owner is rejected |
| Lease check before every tool call | `session.call_tool` | A worker that lost its lease mid-iteration does not call the tool (split-brain guard, #43) |

### 4.9 The recovery job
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

### 4.10 What "resume" means per setup
- **Setup B and C:** B continues at the task's saved iteration. The iteration in flight when A
  died is redone; tool calls already made are replayed through their keys.
- **Setup A:** nothing was saved, so the saved iteration is still 0 and B restarts the whole
  task. Repeated tool calls are replayed, not repeated. This is the repeated work setup A is
  meant to show.

### 4.11 Evidence

### 4.12 Setup B, scenario S1 (the setup B S1 runs, `docs/duplicates.md`)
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

### 4.13 Setup B, scenarios S2 and S3 (`docs/s2-s3.md`)
- **S2, crash right after a checkpoint (3 runs):** B resumed every task at the iteration A had
  checkpointed. No iteration was redone or skipped, versions only went up, and the owner region
  changed once for every task A had started (in s2-r1 one task had not started in A, so B ran it
  from the beginning and its owner never changed).
- **S3, slow then dead (3 runs):** at 40 s per iteration A's lease expires mid-iteration. The
  service log shows `LeaseHeld: lease lost or expired` twice per run (s3-r2 to s3-r4): the guard rejected
  the delivery, and no worker acted after being overtaken. Every money key ran exactly once.

### 4.14 Setup C, one run in detail (`c-s1-r5`, the operator's export for #41)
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

### 4.15 Setup A, one run in detail (`k37b`, Kamel, evidence on #37)
`k37b-v1-23` was RUNNING in A, holding its lease, when A was failed (slow-down 20 s so the
failure landed mid-task). B took the expired lease (epoch 0 → 1), restarted the task from
iteration 0 and ran it to iteration 7. The iteration-2 refund came back `replayed: true` under
A's key `k37b-v1-23#2#issue_refund`: one outbox row, not two. Only the final checkpoint was
written.

### 4.16 Timing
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
  the 30 s cross-region margin, then its next 30 s recovery scan (§4.7–4.9 and §9.1, limit 5).

## 5. Method

### 5.1 Scenarios
| Scenario | Failure | What it tests |
| --- | --- | --- |
| **S0** | one worker process crashes at a chosen point inside an iteration (`/agents/crash-point`) | recovery inside one region; the idempotency key after a crash between payment and checkpoint |
| **S1** | region A is lost while tasks are mid-run | cross-region recovery from the table |
| **S2** | region A is lost right after a checkpoint | how much work is redone when the failure is as early as it can be |
| **S3** | region A is slowed past the 30 s lease, then lost | split-brain: a slow worker that wakes up after losing its lease |

S0 was run before the grid (10/10 crash runs, #34). The grid covers S1, S2 and S3. S2 does not
apply to setup A, which has no checkpoint to fail after.

### 5.2 How a region is failed
**The outage is simulated.** AWS did not lose a region: we cut region A off ourselves, as below,
while its DynamoDB replica, Lambdas and queue kept running. A real regional outage could also
take down the replica and replication, which we did not test (§9, limit 8).

`scripts/fail_region.sh A` (Kamel) moves A's ALB to a security group with no rules, so clients
and health checks stop getting answers at once, and scales A's Auto Scaling group to 0. It
writes a failure ID to `/agents/failure-id` in both regions, so every `task_resumed` event names
the failure it recovers from. For a cold standby, `start_standby.sh B 1` then starts B.

A dying region keeps working until its instances terminate. A task that finishes in that time
is never taken over. So every counted run slowed A to **20 s per iteration**
(`/agents/slow-down-ms` = 20000, still under the 30 s lease), submitted the tickets to A's ALB,
checked that they were RUNNING in A, and failed A about 2 minutes later, at iteration 1–3 of
6–8. Runs where the failure came too late or too early are kept and listed with the reason
(`docs/setup-c-runs.md`).

### 5.3 Dataset
Five two-order tickets from dataset v1 (`data/s1-long5.jsonl`, #101): 6 to 8 iterations each,
6 refunds and 11 money executions per run, with every outcome known in advance
(`expectedOutcome`: final action, reason per order, refunds, notification). The same five tickets
are used in every run, with a run-specific task-ID prefix.

### 5.4 What is measured
The seven metrics are defined in `docs/metrics.md`. In short:

| Metric | From |
| --- | --- |
| Failover time | the probe (one request a second to the domain): first failed answer to the first answer from B |
| Task recovery time | `failure_injected` to each task's first DONE |
| Work lost | iterations started again after `task_resumed` |
| Completion rate | DONE tasks and verified-correct tasks over the accepted tasks |
| Duplicate executions | tool attempts, outbox records and confirmed side effects per key, counted separately |
| Divergence | resumed model decisions that differ from the recorded intent (stub: none expected) |
| Cost per task | Measured rates (`docs/cost.md`) allocated to the run |

A missing input makes a metric unknown, never zero. Durations are measured from
`failure_injected` (A confirmed down).

### 5.5 How each run is checked
1. **Outcomes:** `scripts/check_outcomes.py` compares every task's final state with the dataset.
2. **Table audit:** `scripts/audit_run.py` (Ram) reads both replicas and the service events from
   CloudWatch: one execution per money key, no skipped iteration, versions only going up, no
   action by an overtaken worker. A run's rows are deleted only after this audit.
3. **Raw evidence:** both regions' service events (`export_worker_events.sh`) and the operator's
   failure and restore output are kept per run.
4. **By hand:** the metrics were recomputed independently on two setup C runs and matched the
   calculator (`docs/t41-results/`, Hazem).

### 5.6 The grid
The T47 runner (`experiments/batch.py`, `docs/t47.md`, Hazem) runs the grid in the order C, B, A,
with S1 first in each setup. Before each batch Kamel confirms the setup and release. Before each
run he confirms A is healthy, B is in its setup state, the queues are empty and the slow-down is
set, and he fails A at a time agreed at least 10 minutes ahead. Every run is logged as valid or
invalid with a reason, never dropped.

| Setup | S1 | S2 | S3 |
| --- | --- | --- | --- |
| C | 5 | 3 | 3 |
| B | 5 | 3 | 3 |
| A | 5 | not applicable | 3 |

The freeze review (Nov 27) credited runs made earlier on the same design: setup C S1 runs
`c-s1-r4` and `c-s1-r5` (release 2880363), and setup B S1 `s1-r2`…`s1-r6` (release fcbdd4d),
S2 `s2-r1`…`s2-r3` and S3 `s3-r2`…`s3-r4` (release 9b96fca) for correctness. Neither fcbdd4d nor
9b96fca logs `task_resumed`, so recovery times from those runs are inferred, not measured. The grid runs on
release v1.0 (`0936ca4`), whose shipped code differs from 2880363 only in a docstring and the
`MODEL_MODE` default.

### 5.7 Bedrock
One check on setup C (Nov 27, 5 tickets, 39 model calls) showed the pipeline works end to end
with Nova Lite: all 5 tasks DONE in about 30 s. The model's decisions were weaker than the stub's:
every policy check was right, but it never called `notify_customer` and stopped after the first
order on mixed tickets, so 0/5 outcomes matched the dataset (stub: 5/5). This is a model result
and is reported separately. No durability result depends on it.

## 6. Results

The grid is complete (Nov 28–29). Valid or credited run per slot, from the three ledgers:

| Slots | Runs | Ledger |
| --- | --- | --- |
| C-S1-1…5 | `c-s1-r4`, `c-s1-r5` (credits), `s1-c-f4b4a623d936`, `s1-c-3d43bd9f15e0`, `s1-c-45445618f151` | `t48-grid-001` |
| C-S2-1…3 | `s2-c-684908badc98`, `s2-c-670bce91b1e4`, `s2-c-5434fa0660df` | `t48-grid-001` |
| C-S3-1…3 | `s3-c-0169a718dbf1`, `s3-c-ee5b060d3d5c`, `s3-c-2fb74d001552` | `t48-grid-003-c-s3` |
| B-S1/S2/S3 (11) | freeze credits `s1-r2`…`s1-r6`, `s2-r1`…`s2-r3`, `s3-r2`…`s3-r4` | `t48-grid-001` |
| A-S1-1…5 | `s1-a-f5217ab2e963`, `s1-a-699ec7f9de68`, `s1-a-281922e061fa`, `s1-a-1a8474da622c`, `s1-a-ed6bc1a8c847` | `t48-grid-002-a` |
| A-S3-1 | `s3-a-ed8205c32d34` (A-S3-2/3 cut) | `t48-grid-002-a` |

Invalid and incomplete attempts stay in the ledgers with their reasons and are listed in the run
logs; none is in the tables below.

**Tables (T53, Hazem).** From `docs/t53-final-results/` (one command, #142; full tables with
evidence class, coverage and missing runs per cell in each `.md`, raw values in `.csv`/`results.json`).
Median [min, max]; seconds from `failure_injected`. Failover is the probe's first answer from B;
task recovery is failure confirmation to the runner's first observation of DONE. Takeovers before
`failure_injected` are left out of the recovery medians (limit 5).

| Setup / scenario | Failover (s), runs | Task recovery (s), tasks / runs | Cost per task (USD) | Completion |
| --- | --- | --- | --- | --- |
| C / S1 (warm) | 91.4 [91.0, 94.0], 3 | 114.8 [87.9, 151.1], 15 / 3 | 0.0044 | 100 % |
| C / S2 (warm) | 92.8 [66.9, 100.0], 3 | 95.2 [65.0, 116.9], 15 / 3 | 0.0031 | 100 % |
| C / S3 (warm) | 92.6 [33.6, 104.6], 3 | 105.5 [91.8, 172.3], 14 / 3 | 0.0045 | 100 % |
| A / S1 (cold, no checkpoint) | 156.6 [149.3, 179.2], 5 | 156.9 [149.5, 179.2], 18 / 5 | 0.0047 | 100 % |
| A / S3 (cold, no checkpoint) | 52.5, 1 | 136.9 [80.5, 138.5], 4 / 1 | 0.0076 | 100 % |
| B / S1–S3 (cold) | missing: freeze-credit runs had no probe | missing | 0.0023–0.0029 | — |

- **Duplicates: 0 in every cell** (`duplicate_executions.md`, audit-observed for the 28 completed or credited slots; A-S3-2/3 were cut).
- C/S1 failover has 3 runs: the two credited runs (`c-s1-r4`/`r5`, release 2880363) predate the
  probe; their recovery times are listed separately as upper bounds (139.3 [126.8, 151.9]).
- Cost per task is a partial infrastructure estimate, not billing (`cost_per_task_usd.md`).

Charts: `failover_time_seconds.png`, `task_recovery_seconds.png`, `work_lost.png`,
`duplicate_executions.png`, `cost_per_task_usd.png` in `docs/t53-final-results/`.

## 7. Correctness

### 7.1 What "correct" means

A run is correct when all of the following hold, checked per task in both replicas:

| # | Property | Why it matters |
| --- | --- | --- |
| C1 | **No money tool runs twice** for one idempotency key `taskId#iteration#tool` (`issue_refund`, `notify_customer`) | a second refund is real money |
| C2 | **No iteration is skipped.** Redoing one iteration after a failover is allowed; skipping one is not | a skipped step loses work silently |
| C3 | **Checkpoint versions never go backward** | a stale checkpoint would undo progress |
| C4 | **Ownership moves at most once per failure, and no worker acts after it was overtaken** | two regions acting on one task is split-brain |
| C5 | **The outcome is right** against the dataset (`scripts/check_outcomes.py`, Ahmed) | durable but wrong is still wrong |
| C6 | **Both replicas end identical** | the Global Table converged |

### 7.2 How it was checked

`scripts/audit_run.py` (T39, T44) reads the run's tasks from both replicas and the service's
events from CloudWatch. It never writes.

- **Why the table alone is not enough.** Tool results are derived from the key, so if A and B
  both execute one key they write identical outbox rows and the Global Table keeps one. After
  replication the table shows one row even if the refund ran twice. Duplicates (C1) are
  therefore counted from `tool_completed` events with `replayed: false`, plus the region that
  wrote each outbox row (see 7.5, lost logs). Without events the audit reports duplicates as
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

### 7.3 Results

Every run below was a real takeover: region A failed with tasks in flight, B finished them.
Five long tickets per run (`data/s1-long5.jsonl`), stub model.

| Setup / scenario | Runs | Tasks taken over by B | Money executions | Duplicates | Skips | Versions back | Stale actions | Source |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B / S1 (A slowed 5 s) | s1-r2 … s1-r6 | 25 / 25 | 55 | 0 | 0 | — | — | `docs/duplicates.md` |
| B / S2 (fail right after a checkpoint) | s2-r1 … s2-r3 | 14 / 15 ¹ | 33 | 0 | 0 | 0 | 0 | `docs/s2-s3.md` |
| B / S3 (40 s per iteration for 90 s, then fail) | s3-r2 … s3-r4 | 12 / 15 ¹ | 33 | 0 | 0 | 0 | 0 | `docs/s2-s3.md` |
| C / S1 (A slowed 20 s) | c-s1-r4, c-s1-r5 | 10 / 10 | 22 | 0 | 0 | 0 | 0 | `docs/setup-c-runs.md` |
| **Total** | **13** | **61 / 65** | **143** | **0** | **0** | **0** | **0** | |

**Grid (T48, v1.0 `0936ca4`), counted runs**, from the three ledgers and Ram's check of the
exports (raw worker events and both regions' table rows, independent of the audit script):

- **Setup C**, 9 grid runs: C/S1 `s1-c-f4b4a623d936`, `s1-c-3d43bd9f15e0`, `s1-c-45445618f151`
  (with the credits `c-s1-r4`/`r5` on 2880363); C/S2 `s2-c-684908badc98`, `s2-c-670bce91b1e4`,
  `s2-c-5434fa0660df`; C/S3 `s3-c-0169a718dbf1`, `s3-c-ee5b060d3d5c`, `s3-c-2fb74d001552`.
  45/45 tasks taken over by B, 99 money executions, 0 duplicates, 0 skips, 0 stale actions,
  0 checkpoint versions backward, 45/45 outcomes correct.
- **Setup A**, 6 runs with 4 tickets each: A/S1 `s1-a-f5217ab2e963`, `s1-a-1a8474da622c`,
  `s1-a-281922e061fa`, `s1-a-699ec7f9de68`, `s1-a-ed6bc1a8c847`; A/S3 `s3-a-ed8205c32d34`.
  24/24 tasks restarted in B from iteration 0 and finished, 60 money executions, 0 duplicates,
  0 stale actions. The audit's skipped iterations are expected: setup A records no intents. On
  restart B called the refund A had already paid 24 times (once per task); the payment Lambda
  returned the stored result every time (`replayed: true`), so no refund was paid twice.
- **Setup B**: the 11 freeze credits above.
- **Supplementary** (audited, not counted): with a takeover by B, `s1-c-89ce141c4dc8`,
  `s1-c-42650706339e`, `s1-c-00dc4858b00e`, `s3-c-ad59d42b54ae`, `s3-c-ffde9b1cf8fa`,
  `s3-c-eefe4fcedd84`; no failure, finished in A, `s1-c-1b96d537a292`, `s1-c-948d3b6cca38`,
  `s1-c-85d0fed7d181`, `s3-c-130969feaf73`, `s1-a-6b93daf9d8ff`.
- **All 26 exported grid runs** (counted and supplementary): 279 money keys, 0 duplicates, every
  outbox result identical in both regions. With the 143 before the grid: **422 money
  executions, 0 duplicates.**

Not in the totals: **demo 1** (Nov 27, setup C, `demo-` prefix, failure
`fail-use1-1795799730`). Its table rows were reset before the audit, so it was audited from
the service logs only (the operator's export): B took over 5/5 (`task_resumed`), 11 money executions,
0 duplicates, 0 stale actions, 0 versions backward, no skipped iteration, 5/5 outcomes correct
(checked before the reset). One log gap: `demo-v1-38` iteration 3 started in A 9 s after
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

Setup A has no intermediate checkpoints, so it is checked differently (§4.15): in
`k37b` B restarted the task from iteration 0 and the iteration-2 refund came back
`replayed: true` under A's key. Restarting from zero still paid once.

### 7.4 What held

- **The idempotency key stopped every repeat.** 143 money executions over 13 takeover runs
  and 279 more in the 26 exported grid runs, 422 in all, with 0 duplicates. Redone tool calls were replayed from the outbox, not executed again.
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

### 7.5 What did not go as expected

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

## 8. Cost

### 8.1 Method
`scripts/cost_report.py` reads Cost Explorer (`get_cost_and_usage`, record type Usage, i.e.
gross usage before credits, daily, by service and usage type) and writes
`docs/cost-data/cost-<date>.json`. Unit rates are billed cost divided by billed quantity. The
`project` tag is not activated for cost allocation, so two usage types that are not this project
are left out by name ($0.17: a t3.micro that ran 10 h in us-west-2 on Nov 22, and an EBS volume
in eu-west-2 until Nov 22; neither exists any more). The AWS credits cover all usage; the only
real charge is the domain ($3.00).

### 8.2 Spend, Nov 20–28 (`docs/cost-data/cost-2026-11-28.json`)
| Service | USD |
|---|---:|
| Elastic Load Balancing | 6.73 |
| EC2 compute (t3.small) | 3.37 |
| VPC (public IPv4 addresses) | 3.12 |
| Route 53 (zone + health checks) | 0.84 |
| DynamoDB | 0.18 |
| Cost Explorer API | 0.16 |
| EC2 other (EBS) | 0.15 |
| Bedrock | 0.02 |
| **Total** | **14.57** |

Nov 20–27 alone was $9.93 (`cost-2026-11-27.json`). Nov 28, the main grid day, is still partial
($1.57 so far; Cost Explorer lags up to a day), so the final total needs one more rerun after the
last teardown. The domain ($3.00) is billed outside these usage lines.

### 8.3 Cost per setup per hour (measured rates)
| Part | USD per hour | From |
|---|---:|---|
| Always on: 2 ALBs ($0.0225/h each + LCU about $0.0005) and their 4 public IPs ($0.005 each) | 0.066 | 210 ALB-hours, 13.6 LCU-hours, 426 IP-hours billed |
| Per running instance: t3.small $0.0208 + public IP $0.005 + 8 GB gp3 disk $0.0009 | 0.027 | 95 instance-hours, 1.07 GB-months billed |

| Setup | Instances | USD per hour | USD per day |
|---|---|---:|---:|
| A (no checkpoint) or B (cold standby) | 2 in A | 0.119 | 2.87 |
| A, grid batch (A at 4 instances, B cold) | 4 in A | 0.173 | 4.15 |
| C (warm standby) | 2 in A, 1 in B | 0.146 | 3.51 |
| Night (`teardown.sh night`) | none | 0.066 | 1.58 |

The grid ran setup A with 4 instances in A (5 tasks of whole-task deliveries need the workers): 0.066 +
4 × 0.0267 = $0.173 per hour from the same saved rates (Ahmed's $0.174 uses the rounded $0.027).
Setup C costs one instance more ($0.027 per hour, about 23 % more than A or B) for a failover that
does not wait for a boot. A cold-standby failover adds B's instance only while it runs (about
$0.005 for a 10-minute failure).

### 8.4 Cost per task
A run's cost = its setup's cost per hour × the run's duration (submission until region A is
healthy again), plus B's instance for cold setups; per task = that divided by the tasks in the
run. Per-request services (DynamoDB, SQS, Lambda, the stub model) are cents for the whole period,
so they are reported as a total, not per task.

| Run | Setup | Duration | Tasks | Per run | Per task |
|---|---|---:|---:|---:|---:|
| c-s1-r4- | C | 10.2 min | 5 | $0.025 | $0.0050 |
| c-s1-r5- | C | 6.6 min | 5 | $0.016 | $0.0032 |
| Grid, setup A (6 runs: A-S1 ×5, A-S3-1; 4 instances in A, B cold) | A | 6.4 min avg | 24 | $0.127 total | **$0.0053** |
| Grid, setup B (11 runs credited from the freeze review: s1-r2…r6, s2-r1…r3, s3-r2…r4) | B | 5.1 min avg | 55 | $0.136 total | **$0.0025** |
| Grid, setup C (11 runs: c-s1-r4/r5 credits, C-S1-3..5, C-S2 ×3, C-S3 ×3) | C | 8.1 min avg | 55 | $0.218 total | **$0.0040** |

These are pooled per setup (total cost / total tasks over all its runs); §6 of the report gives
Hazem's per-scenario medians from the same rates, so the two differ slightly (e.g. A/S1 vs A/S3).
All 28 counted grid runs are in `docs/cost-data/runs-grid.json` (built by `scripts/grid_cost.py`
from the run exports) and priced by `scripts/cost_report.py --runs` (per run in
`cost-2026-11-28.json`): setup A $0.019–0.030 per run, B $0.011–0.014, C $0.015–0.025.
Setup A is priced at $0.173 per hour (4 instances in A) plus B's instance from the standby start
until B is set back to 0. The setup B runs (Nov 24–25) kept no restore lines: their end is the last
task DONE plus 108 s (the median A restore, §3.5) and B is counted up for the whole run, so they are a
slight upper bound. They are also not like-for-like: they ran before the grid's 20 s pacing (the S1 runs at 5 s),
so tasks finished sooner. Setup A comes out highest per task because it ran 4 instances for 4 tasks,
not because a cold standby costs more per hour.

Bedrock: the setup C check (5 tasks, 39 Nova Lite calls on Nov 27) is inside the $0.02 Bedrock
line; real model calls cost cents per task at this scale, the stub costs nothing.

### 8.5 Against the forecast and budget
The Nov 20 forecast (`aws-cost-forecast.md`) expected about $10.60 by Day 4 including a $5
domain. Actual by Day 4 was $1.12 plus the $3 domain, because the ALBs started on Day 3 and
instances were off most of the time; since then the project runs at about $2–3.50 a day. The
`durable-agents-spend` budget counts the whole account (about $8 of November usage before this
project, plus the domain), and stood at $19.27 on Nov 26, so its $20 alert is expected around Nov 26–27; the $50
and $80 alerts are not reached at this rate.

## 9. Limits

### 9.1 Service and recovery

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
   (Nov 26–28, including invalid and incomplete attempts), 83 resumes were normal failover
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

### 9.2 Correctness

**To limit 1 (no heartbeat).** Measured in S3: at 40 s per iteration region A
advanced one iteration in 90 s (s3-r2) and the lease guard fired 2 to 3 times per run. The
cost of crossing the lease is progress, never a duplicate.

**To limit 2 (a margin, not a guarantee).** The numbers behind it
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

**To limit 3 (the audit's blind spot).** It needs two things at once: A's log line
lost (seen 5 times in 25 setup B tasks) and A's outbox row not yet replicated when B executes
the same key (a window of about 1 s, while B acts more than a minute after the failure). The
combination was not observed. Closing it needs a record outside the dying region, for
example the payment Lambdas logging each key they execute; that was not built.

Limits not covered elsewhere:

7. **Zero observed is not a proof.** 0 duplicates in 422 money executions, with identical
   final replicas, shows the mechanisms worked in these runs. It does not prove exactly-once
   execution, and transient divergence between replicas during a run was not measured.
8. **What was not tested.**
   - A network partition where A stays alive but cannot replicate to B. Every failure here
     stopped A's instances.
   - Two regions active on one task at the same time. In the counted C/S3 runs A was slowed for
     3 min before the failure. In C-S3-1 (`s3-c-0169a718dbf1`) B's recovery took v1-29 at
     21:05:06Z, 181 s before `failure_injected` (21:08:07Z), while A was still working on other
     tasks (until 21:08:15Z). v1-29 had been quiet for 92 s (its next message waiting in A's
     slowed queue) and held no lease, so the 30 s cross-region margin did not apply. A never
     acted on v1-29 again; 0 duplicates. The same happened in the supplementary
     `s3-c-ffde9b1cf8fa` (v1-21). In C-S3-2 (`s3-c-ee5b060d3d5c`) A's own recovery resumed v1-31
     twice inside A before the failure; in the supplementary `s3-c-ad59d42b54ae` A's two
     instances rejected each other's expired-lease writes 9 times (`LeaseHeld`), 0 stale.
     **Not observed:** A's late attempt on a task B had taken (rejected by design: conditional
     claim), and A losing a lease to B in the middle of an iteration. These early takeovers are
     excluded from the recovery-time medians (their times are negative).
   - Durability with the real model. All correctness runs used the stub; the Bedrock check
     (#46) only showed the pipeline works with Nova Lite (its 0/5 outcomes are a model
     limitation, not a durability result).
   - Load: 5 tasks per run (4 in the setup A grid runs), at most 4 instances per region.
   - Real clock skew between regions.
9. **Small samples.** 1 to 5 runs per cell (A/S3 has 1). The results show the design holds in the cases
   run, not failure rates.
10. **Two releases.** The setup B S2/S3 runs were on 9b96fca with 1 instance in A; the
    setup C S1 runs on 2880363 and the grid on v1.0 (`0936ca4`), with 2 instances in A (4 for
    setup A). The app changes between them only add the `task_resumed` event; the freeze review
    (Nov 27) counted the setup B runs for correctness.
11. **Setup A is safe only because the stub repeats itself.** A restart produces the same
    idempotency keys (`taskId#iteration#tool`) because the stub model picks the same tool at the
    same iteration. A real model could choose differently on the redo, giving a new key and a
    second refund. Setups B and C avoid this by replaying the recorded intent (Appendix A, Q7).
12. **"A confirmed down" is not the instant A stops.** A's workers log their last actions 8–14 s
    after `failure_injected` (the ALB is blocked first, the instances terminate a few seconds
    later): `s3-c-eefe4fcedd84` +12 s, `s3-c-ee5b060d3d5c` +14 s, `s3-c-2fb74d001552` +10 s,
    `s3-c-0169a718dbf1` +8 s. Harmless (0 stale actions), but recovery times measured from
    `failure_injected` include those seconds.

## 10. Future work

- **Lease heartbeat** (limit 1): renew the lease every 10 s while an iteration runs, so slow
  iterations no longer stall a region.
- **Replay the recorded intent in setup A too**, or require it, so a real model cannot pick a
  different tool on the redo (limit 11).
- **Test the cases we could not:** a network partition with A alive but cut off from the table,
  real clock skew, and durability with Amazon Bedrock instead of the stub.
- **Shorter warm failover:** lower the lease, margin and scan interval together, with a safety
  argument for the new margin against measured replication lag.
- **Larger runs** (more tasks, instances and repetitions) to report rates, not only "held in the
  cases run".

## 11. Team and contributions

| Person | Role | Main work |
| --- | --- | --- |
| Ahmed Faleh | Lead | Plan and contracts, agent and stub model, payment tools, report assembly and deck, grid controller host, submission |
| Kamel Sasso | Infrastructure and AWS operator | Terraform in both regions, Route 53 failover, failure and restore scripts, every grid failure and audit, batch A, cost |
| Mazen Hachem | Service | FastAPI service, worker, recovery job, leases and fencing, repo and README |
| Ram Haidar | State and correctness | Table design and store, idempotency and outbox, correctness audits, limits, Q&A, demo checklist and teardown plan |
| Hazem Idilbi (Mohamed) | Runner and metrics | Experiment runner and probe, metrics, T53 tables and charts, dashboard |

## 12. Reproduction

From a clean checkout, by one operator with admin access to an AWS account. Steps 1–4 are once
per account; 5–8 once per release; 9–10 per experiment.

**Prerequisites:** Terraform ≥ 1.10 (for the S3 state lock file; used: 1.16.4), AWS CLI v2 with an SSO profile
(`export AWS_PROFILE=durable`, `aws sso login`), Python 3.11 with
`pip install -r requirements-dev.txt`, Bedrock model access for Amazon Nova Lite in both regions
(only for `model_mode = "bedrock"`).

1. **Names that must be unique to your account.** S3 bucket names are global: replace the
   suffix `z1xfmf` in `infra/bootstrap/main.tf`, `infra/providers.tf` (backend bucket) and
   `infra/modules/regional/main.tf` (`bucket_id`). Register a domain in Route 53 and replace
   `durable-agents.click` in `infra/dns.tf`; registration creates the hosted zone Terraform reads.
2. **State bucket:** `cd infra/bootstrap && terraform init && terraform apply` (us-east-2,
   local state, kept out of Git).
3. **Budget alerts** (console): a cost budget with alerts at $20, $50 and $80.
4. **Lambda package:** `make package-tools` (writes `build/tools.zip`, read by `tools_zip`).
5. **Release zip:** commit, then `make upload` with
   `ARTIFACT_BUCKETS=us-east-1=agent-artifacts-use1-<suffix>,us-west-2=agent-artifacts-usw2-<suffix>`.
   It refuses uncommitted code, uploads `releases/app-<sha>.zip` to both regions and prints the
   version. **On the very first apply the buckets do not exist yet**, and the ASGs refuse to
   start instances without an uploaded `app_version` (a Terraform precondition): run step 6 with
   `-target=module.regional_a -target=module.regional_b` first, then upload, then the full apply.
6. **Main stack:** set `app_version` to that SHA in `infra/deploy.auto.tfvars`, then
   `cd infra && terraform init && terraform plan -out=main.tfplan`. Check the plan (a release
   changes only the 2 launch templates and 2 ASGs; nothing should be destroyed), then
   `terraform apply main.tfplan`. A release rolls both regions on its own (instance refresh,
   about 7 minutes).
7. **Start region A:** `scripts/restore_region.sh A`. Terraform sets only the ASG minimum; this
   brings A to 2 healthy instances. For setup C, B starts by itself (`b_desired = 1`).
8. **Check:** `curl http://durable-agents.click/region-health` shows the region (us-east-1), the
   `appVersion`, `setup` and `recovery.lastScanOk: true`. `terraform output` lists ALB names,
   queue URLs and the domain.
9. **Before each run:** `scripts/reset_state.sh <setup>` (no prefix), then set
   `/agents/slow-down-ms` (20000 for the grid's runs) after the reset, never before it.
10. **Failures:** `fail_region.sh A` (plus `start_standby.sh B` for cold setups), then
    `restore_region.sh A`; wait until the domain answers from A before `restore_region.sh B 0`.
11. **Stop spending:** `scripts/teardown.sh night` every night; `scripts/teardown.sh all` at the
    end (destroys the 85 resources; the state bucket, domain and budget stay).

Never create launch template versions from the CLI: the next apply would roll them back.

### 10.1 Running the service locally

See the README: `make run` starts the service locally (in-memory store, local queue), `make test`
runs the tests, and `make package` / `make upload` build and ship a release.

## Appendix A. Questions and answers

### Design choices

#### 1. Why a DynamoDB Global Table?

Every region needs to read the latest checkpoint of a task it takes over, without a database
of its own to fail over. A Global Table replicates every item to both regions on its own, each
replica accepts writes, and it gives us conditional writes, which carry the whole safety
design: intent and effect records are written once (`attribute_not_exists`), checkpoints only
if the version matches, leases only if the owner and expiry match. It is serverless and
on-demand, so an idle standby region costs almost nothing.
**Evidence:** item design in `docs/contracts.md` §2; recovery reads only the table (A's queue
is unreachable once A dies), `docs/report-service-recovery.md` §2.1.

#### 2. What about replication lag?

Measured from us-east-1 to us-west-2, 20 runs each: inserts median 926 ms, max 1,261 ms;
updates median 1,090 ms, max 1,102 ms. B only acts on a task after A's lease (30 s) has expired
**plus** a 30 s cross-region margin, so it reads more than a minute after A's last write, far
past the measured lag. If B ever read a checkpoint one version behind, it would redo that
iteration, never skip it, and the redone tool call is replayed from the outbox.
**Evidence:** `docs/replication.md`; the margin rule in `docs/failover.md`;
`tests/test_failover_stale_read.py` (`b_redoes_the_unreplicated_iteration_and_never_skips_one`).
**Limit:** 20 samples say little about the tail; the margin must exceed lag plus clock skew
(report limit 2).

#### 3. Why not strong consistency?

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

#### 4. Why does setup A restart from zero?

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

### Failure cases

#### 5. What if region A dies in the middle of a payment?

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

#### 6. What happens in a split-brain, when A is slow but still alive?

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

#### 7. What if the model answers differently after recovery?

It is not asked again. The intent of an iteration (which tool, which arguments) is recorded
before the tool runs; on a redo the recorded intent is reused, and the recorded effect too if
there is one. Only an iteration with no recorded intent calls the model again, and that
iteration has not touched anything yet.
**Evidence:** `docs/contracts.md` §3; `agent/loop.py`.

#### 8. Why does failover take about two minutes even with a warm standby?

Because B waits on purpose. In the setup C runs the domain answered from B 50 to 62 s after A
went down, but B resumed the tasks 87 to 148 s after: it takes a task only once A's lease has
expired, plus the 30 s cross-region margin, then on its next 30 s recovery scan. Taking over
sooner would risk two regions acting at once. With a cold standby (setup B) the boot adds about
100 s. One path is faster: a task with no lease that has been quiet for 90 s is taken without the
cross-region margin, even if A is still alive. In the counted C-S3-1 that happened 181 s before
A failed, so that task's recovery time measured from the failure is negative and is reported
separately, not averaged in.
**Evidence:** `docs/setup-c-runs.md`; `docs/report-service-recovery.md` §3.5.

#### 9. How much work is lost?

At most the iteration A was in when it died. In S2 (failure right after a checkpoint) B resumed
every task at exactly the checkpointed iteration. In setup C, B resumed at or one past the
iteration last seen in A. Setup A loses everything done so far (restart from 0).
**Evidence:** `docs/s2-s3.md`; `docs/setup-c-runs.md`; T53 tables for the grid.

---

### Evidence and method

#### 10. How do you know there were no duplicates, if the table keeps one row per key?

The table alone cannot show it: both regions would write the identical row and the Global
Table keeps one. The audit counts real executions from the service's events
(`tool_completed`, `replayed: false`) and from which region wrote each outbox row, and
reports "unknown", not zero, when events are missing. It was tested on deliberately
constructed duplicates before being trusted.
**Evidence:** `scripts/audit_run.py`, `tests/test_audit_run.py`; report §1.2.

#### 11. So is it exactly-once?

No claim of that. The design gives at-most-once per idempotency key inside one region, and
across regions it relies on the margin. What we show is 0 duplicates in 422 money executions:
143 in the runs before the grid and 279 in the 26 exported grid runs (counted and supplementary
alike), with every outbox result identical in both regions, and the one case the audit cannot
see named as a limit.
**Evidence:** report limits 3 and 7.

#### 12. What about clock skew?

Lease expiry uses each instance's clock. Skew between the regions was not measured; the
instances run chrony, and the 30 s cross-region margin must cover lag plus skew. The tests use
one shared clock, so they do not model skew.
**Evidence:** `docs/failover.md` (known limits); report limit 2.

#### 13. What did you not test?

A network partition with A alive but cut off from B; A losing its lease to B in the middle of
an iteration, and A's late attempt on a task B had already taken (see 6); durability
with the real model (all correctness runs used the stub; the Bedrock check only showed the
pipeline works), which matters most for setup A, where a redo that picks a different tool gets a
new idempotency key (see 4); load beyond 5 tasks per run; clock skew. And 1 to 5 runs per cell show that the
design held, not a failure rate.
**Evidence:** report limits 8 and 9.

#### 14. Why did some runs not count?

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

#### 15. What does the warm standby cost?

Setup C keeps one instance running in region B: $0.146 an hour against $0.119 for setups A and
B, so $0.027 an hour more, about $0.64 a day ($3.51 against $2.87). What it buys: B is already
running when A fails, so the domain answers from B 50 to 62 s after A is down and B resumes the
tasks 87 to 148 s after A is down, instead of first booting for about 100 s as in setup B. The DynamoDB replica, the queues and the
Lambdas are per request and cost cents per run in every setup.
**Evidence:** `docs/cost.md` (#114, measured with Cost Explorer); `docs/setup-c-runs.md`;
boot time in `docs/queue-recovery.md`.

## Appendix B. Run logs

- Setup C runs before the grid: `docs/setup-c-runs.md`
- Setup B S2 and S3: `docs/s2-s3.md`; setup B S1: `docs/duplicates.md`
- Grid ledger and per-run evidence: `results/t48-grid-001/` (kept outside Git; raw exports archived per run)
- Metrics checked by hand: `docs/t41-results/`
