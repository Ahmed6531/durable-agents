# Report sections: Infrastructure, Reproduction and Cost (T54, Kamel)

Draft for the report (T57 assembles). Every number comes from a file in this repository: the
Terraform in `infra/`, the run logs named below, or the saved Cost Explorer output in
`docs/cost-data/` (made by `scripts/cost_report.py`). Grid (T48) numbers go where marked once
the grid has run and Cost Explorer has caught up (it lags up to a day).

---

## 1. Infrastructure

### 1.1 Shape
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

### 1.2 Resources per region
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

### 1.3 Experiment setups are Terraform variables
`infra/deploy.auto.tfvars` holds what is deployed: `app_version`, `a_desired`, `experiment_setup`
(`A` no checkpoint, `B` cold standby, `C` warm standby, passed to the service as `SETUP`),
`b_desired` (0 cold, 1 warm), `model_mode` (`stub` or `bedrock`). Changing the version, setup or
model is a one-line PR plus an apply, which rolls both regions without downtime.

### 1.4 Failure injection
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
minute (limit in Section 1.5).

### 1.5 Measured infrastructure behaviour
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

## 2. Reproduction (infrastructure)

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

---

## 3. Cost

### 3.1 Method
`scripts/cost_report.py` reads Cost Explorer (`get_cost_and_usage`, record type Usage, i.e.
gross usage before credits, daily, by service and usage type) and writes
`docs/cost-data/cost-<date>.json`. Unit rates are billed cost divided by billed quantity. The
`project` tag is not activated for cost allocation, so two usage types that are not this project
are left out by name ($0.17: a t3.micro that ran 10 h in us-west-2 on Nov 22, and an EBS volume
in eu-west-2 until Nov 22; neither exists any more). The AWS credits cover all usage; the only
real charge is the domain ($3.00).

### 3.2 Spend, Nov 20–28 (`docs/cost-data/cost-2026-11-28.json`)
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

### 3.3 Cost per setup per hour (measured rates)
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

### 3.4 Cost per task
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
task DONE plus 108 s (the median A restore, §1 here, §3.5 in the report) and B is counted up for the whole run, so they are a
slight upper bound. They are also not like-for-like: they ran before the grid's 20 s pacing (the S1 runs at 5 s),
so tasks finished sooner. Setup A comes out highest per task because it ran 4 instances for 4 tasks,
not because a cold standby costs more per hour.

Bedrock: the setup C check (5 tasks, 39 Nova Lite calls on Nov 27) is inside the $0.02 Bedrock
line; real model calls cost cents per task at this scale, the stub costs nothing.

### 3.5 Against the forecast and budget
The Nov 20 forecast (`aws-cost-forecast.md`) expected about $10.60 by Day 4 including a $5
domain. Actual by Day 4 was $1.12 plus the $3 domain, because the ALBs started on Day 3 and
instances were off most of the time; since then the project runs at about $2–3.50 a day. The
`durable-agents-spend` budget counts the whole account (about $8 of November usage before this
project, plus the domain), and stood at $19.27 on Nov 26, so its $20 alert is expected around Nov 26–27; the $50
and $80 alerts are not reached at this rate.
