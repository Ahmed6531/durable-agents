# infra

Only Kamel runs `terraform apply`. Everyone else opens a PR with the `terraform plan` output.

## First time (once per account)

```bash
cd infra/bootstrap
terraform init
terraform apply        # creates the state bucket agent-tfstate-use2-z1xfmf in us-east-2
```

## Main stack

```bash
make package-tools     # build/tools.zip, read by deploy.auto.tfvars
cd infra
terraform init
terraform plan -out=main.tfplan
terraform apply main.tfplan
terraform output       # IDs, queue URLs, ALB names, domain
```

All commands use the AWS profile in `AWS_PROFILE` (e.g. `export AWS_PROFILE=durable`).

## Deploying a new app version

1. Upload the zip to both regions (`make upload`).
2. Change `app_version` in `deploy.auto.tfvars` by PR; Kamel applies. That creates a new launch template version in each region.
3. `make deploy-app` (Mazen) checks the pinned version exports that SHA and starts the instance refresh in region A.

Never create launch template versions from the CLI: the next apply would roll them back.

## Layout

| File | What |
| --- | --- |
| `bootstrap/` | State bucket (versioned, encrypted, private). Own local state. |
| `providers.tf` | S3 backend with `use_lockfile`, providers `aws.a` (us-east-1) and `aws.b` (us-west-2), default tag `project=durable-agents` |
| `network.tf`, `modules/network/` | #5: VPC, 2 public subnets in 2 AZs, internet gateway, route table, ALB, app and blocked security groups, in each region. No NAT gateway. |
| `iam.tf` | EC2 instance role + instance profile (DynamoDB, SQS, SSM read, Lambda invoke, Bedrock invoke, logs, artifact read, Session Manager) |
| `data.tf`, `modules/regional/` | #13: Global Table `agent_state` (replica in B, `status-index`), SQS + DLQ, SSM parameters, artifact bucket per region |
| `compute.tf`, `modules/compute/` | #14 / #23: launch template, ALB, target group, ASG. A runs `a_desired` instances (2), B is a cold standby at 0. |
| `lambdas.tf`, `modules/tools/` | #22: the four payment tool Lambdas in each region, from `tools_zip` |
| `dns.tf` | #4: reads the `durable-agents.click` hosted zone created by the domain registration |
| `failover.tf` | #30: Route 53 health check per ALB (10 s, 1 failure) and PRIMARY (A) / SECONDARY (B) alias records |
| `deploy.auto.tfvars` | What is deployed: `app_version`, `a_desired`, `tools_zip` |

## Failure scripts (#31)

In `scripts/`, run from the repo root with `AWS_PROFILE=durable`. Each prints JSON event lines for the experiment runner. `DRY_RUN=1` prints the AWS calls without making them.

| Script | Does | Leaves |
| --- | --- | --- |
| `fail_region.sh A\|B` | ALB onto `agent-alb-blocked-sg-<sfx>`, ASG to 0, waits until `/health` stops answering, emits `failure_injected` | ALB blocked, ASG 0/0 |
| `restore_region.sh A\|B [n]` | ALB back on `agent-alb-sg-<sfx>`, ASG to n (A default 2, B default 0), waits until n targets are healthy | Normal state, `terraform plan` clean |
| `start_standby.sh B [n]` | Sets B's desired capacity, waits for a healthy target, prints `secondsToHealthy` (boot time for #40) | B running n instances |
| `slow_region.sh A\|B <ms> <s>` | S3: sets `/agents/slow-down-ms`, waits `<s>` seconds, then `fail_region.sh`. The service sleeps that long at the start of each iteration (5 s cache, max 300000 ms; needs a release after `c9c5a36`). At 30000 ms or more A loses its own 30 s lease (renewed once per iteration, before the sleep), so it stops progressing even without a takeover. | Same as `fail_region.sh` |
| `reset_state.sh A\|B\|C [prefix]` | Before each run: crash point `none`, slow-down 0, A at 2, B at 0 (or 1 for C), optional run rows cleared, then all queues purged; prints `reset_done` with `ok` | Clean start, exit 1 if a check failed |
| `teardown.sh night\|all` | `night`: both ASGs to 0, ALBs stay. `all`: `terraform destroy` (81 resources). Asks to type the mode. | Night: nothing running. All: only the state bucket, domain and budgets left. |

`restore_region.sh` also sets `/agents/slow-down-ms` back to 0.

## Experiment setups (#42)

In `deploy.auto.tfvars`: `experiment_setup` ("A", "B" or "C", passed to the service as `SETUP`) and `b_desired` (0 cold, 1 warm). Setup C is `experiment_setup = "C"` and `b_desired = 1`, which rolls both regions. Running costs per setup: `docs/cost.md`.

`model_mode` (`"stub"` or `"bedrock"`, passed as `MODEL_MODE`) picks the agent's model in both regions. `bedrock` calls `amazon.nova-lite-v1:0` in each instance's own region (docs/bedrock.md). Like a setup change, it rolls both regions.

While a region is failed, `terraform plan` shows the ALB security group and the ASG min size as changed. Restore before applying. (The suspended `AlarmNotification` process is ignored by Terraform, so it never shows.)

## Scaling

- **Instances:** region A runs 2 instances (`a_desired`) behind its ALB, spread over two availability zones, so one instance can crash or restart while the other serves.
- **Scale-out:** each region's ASG has a target-tracking policy `agent-backlog-<sfx>` on the queue backlog per instance (`ApproximateNumberOfMessagesVisible` / `GroupInServiceInstances`). It adds instances when more than 10 messages wait per instance, up to `max_instances` = 4 (`deploy.auto.tfvars`; set it to 2 during the Day 7 grid so every run has the same instance count). Instances take about 95 s to become healthy, so the policy assumes 180 s of warm-up.
- **No automatic scale-in:** otherwise the policy would also stop a standby that `start_standby.sh` started. `restore_region.sh`, `reset_state.sh` and `teardown.sh` bring the count back down.
- **During failures:** `fail_region.sh` and `teardown.sh night` suspend `AlarmNotification`, so messages stuck in a failed region's queue cannot restart it. `restore_region.sh` (with n > 0) and `start_standby.sh` resume it.
- **Releases:** the instance refresh starts new instances before stopping old ones (min 100%, max 200% healthy), so a release does not take a region down.

Route 53 keeps answering with the primary when both regions are unhealthy. With B as a cold standby, run `start_standby.sh B` after `fail_region.sh A`, or traffic cannot move.

## Names

`agent-<thing>-<region>`, region suffix `use1` (A) or `usw2` (B). IAM is global, so it has no suffix.
