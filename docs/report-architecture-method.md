# Report sections: Architecture and Method (T57, Ahmed)

Draft for the report. The other sections go into detail: service and recovery
(`docs/report-service-recovery.md`, Mazen), correctness and limits
(`docs/report-correctness-limits.md`, Ram), infrastructure and cost (Kamel, Day 8), results
tables and charts (Hazem, T53). This part gives the overall picture and how the experiments
were run, and points to those sections instead of repeating them.

---

## 1. Architecture

### 1.1 The question
Can a long-running AI agent survive the loss of a whole AWS region without losing its work
or repeating a payment? And what does each level of durability cost in recovery time, lost
work and money?

### 1.2 The agent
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

### 1.3 Two regions, one table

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

### 1.4 How a step stays safe
Each iteration is one queue message. The worker that receives it claims the task's lease,
records the model's intent, calls the tool with the key `taskId#iteration#tool`, records the
effect, and saves a checkpoint conditional on its lease and the task's version. A worker that
loses its lease is stopped before its next tool call. A repeated tool call with the same key
gets the stored result back instead of running again. Mazen's section 1 has the details.

### 1.5 Three setups
The experiments compare three levels of durability on the same code:

| Setup | Durable state | Standby region B | After region A fails |
| --- | --- | --- | --- |
| **A** | none: no intents, no checkpoints; one message runs the whole task | cold (0 instances) | B boots and restarts each task from iteration 0 |
| **B** | intent, effect and checkpoint every iteration | cold (0 instances) | B boots and resumes each task at its last checkpoint |
| **C** | as B | warm (1 instance) | B, already running, resumes each task at its last checkpoint |

One Terraform variable (`experiment_setup`) switches between them, and `/region-health` reports
the setup and release so every run can check both.

---

## 2. Method

### 2.1 Scenarios
| Scenario | Failure | What it tests |
| --- | --- | --- |
| **S0** | one worker process crashes at a chosen point inside an iteration (`/agents/crash-point`) | recovery inside one region; the idempotency key after a crash between payment and checkpoint |
| **S1** | region A is lost while tasks are mid-run | cross-region recovery from the table |
| **S2** | region A is lost right after a checkpoint | how much work is redone when the failure is as early as it can be |
| **S3** | region A is slowed past the 30 s lease, then lost | split-brain: a slow worker that wakes up after losing its lease |

S0 was run before the grid (10/10 crash runs, #34). The grid covers S1, S2 and S3. S2 does not
apply to setup A, which has no checkpoint to fail after.

### 2.2 How a region is failed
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

### 2.3 Dataset
Five two-order tickets from dataset v1 (`data/s1-long5.jsonl`, #101): 6 to 8 iterations each,
6 refunds and 11 money executions per run, with every outcome known in advance
(`expectedOutcome`: final action, reason per order, refunds, notification). The same five tickets
are used in every run, with a run-specific task-ID prefix.

### 2.4 What is measured
The seven metrics are defined in `docs/metrics.md`. In short:

| Metric | From |
| --- | --- |
| Failover time | the probe (one request a second to the domain): first failed answer to the first answer from B |
| Task recovery time | `failure_injected` to each task's first DONE |
| Work lost | iterations started again after `task_resumed` |
| Completion rate | DONE tasks and verified-correct tasks over the accepted tasks |
| Duplicate executions | tool attempts, outbox records and confirmed side effects per key, counted separately |
| Divergence | resumed model decisions that differ from the recorded intent (stub: none expected) |
| Cost per task | Kamel's measured rates (`docs/cost.md`) allocated to the run |

A missing input makes a metric unknown, never zero. Durations are measured from
`failure_injected` (A confirmed down).

### 2.5 How each run is checked
1. **Outcomes:** `scripts/check_outcomes.py` compares every task's final state with the dataset.
2. **Table audit:** `scripts/audit_run.py` (Ram) reads both replicas and the service events from
   CloudWatch: one execution per money key, no skipped iteration, versions only going up, no
   action by an overtaken worker. A run's rows are deleted only after this audit.
3. **Raw evidence:** both regions' service events (`export_worker_events.sh`, Kamel) and Kamel's
   failure and restore output are kept per run.
4. **By hand:** the metrics were recomputed independently on two setup C runs and matched the
   calculator (`docs/t41-results/`, Hazem).

### 2.6 The grid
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

### 2.7 Bedrock
One check on setup C (Nov 27, 5 tickets, 39 model calls) showed the pipeline works end to end
with Nova Lite: all 5 tasks DONE in about 30 s. The model's decisions were weaker than the stub's:
every policy check was right, but it never called `notify_customer` and stopped after the first
order on mixed tickets, so 0/5 outcomes matched the dataset (stub: 5/5). This is a model result
and is reported separately. No durability result depends on it.

---

## 3. Results and limits
Results: Hazem's tables (T53) and Ram's section 1.3. Limits: Mazen's section 4 and Ram's
section 2. The short version so far, before the grid: 13 takeover runs, 61 tasks taken over by
region B, 143 money executions, 0 duplicates, 0 skipped iterations; outcomes 65/65 correct.
