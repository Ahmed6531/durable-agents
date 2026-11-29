# Teardown plan and billing alarm (T60)

Owner: Ram (moved from Kamel's Day 9). Kamel runs every command that changes AWS and applies
the Terraform. Scripts: `scripts/teardown.sh` (Kamel, #92), `scripts/restore_region.sh`,
`scripts/reset_state.sh`.

## What costs money (docs/cost.md)

| State | What runs | Per day |
| --- | --- | --- |
| Setup C (warm standby) | 2 instances in A, 1 in B, both ALBs | $3.51 |
| Setups A and B | 2 instances in A, both ALBs | $2.87 |
| Night (`teardown.sh night`) | both ALBs and their public IPs, Route 53 | $1.58 |
| After `teardown.sh all` | Route 53 hosted zone, state bucket | cents |

Scale-out can add instances (up to 4 per region, $0.027/h each) and never scales in by itself.

## Every night (Days 9 and 10)

1. **Only after** the last run of the day is audited (Kamel) and its metrics captured
   (Hazem), and after the rehearsals.
2. Kamel: `bash scripts/teardown.sh night` (both regions to 0 instances; table, queues,
   Lambdas, ALBs and DNS stay).
3. Check, anyone (read-only): both ASGs at 0 desired and 0 running.
   ```
   for r in us-east-1:use1 us-west-2:usw2; do aws autoscaling describe-auto-scaling-groups \
     --region ${r%%:*} --auto-scaling-group-names agent-asg-${r#*:} \
     --query 'AutoScalingGroups[0].[DesiredCapacity,length(Instances)]' --output text; done
   ```
4. Kamel posts in the chat what is still running.

Morning: `bash scripts/restore_region.sh A` (and `B 1` for setup C), then the pre-demo check
(`docs/demo-checklist.md`) before any demo.

## End of the project (after the presentation, Day 10)

`teardown.sh all` runs `terraform destroy` on the whole main stack. **That deletes the
evidence**: the `agent_state` table (every run's rows; point-in-time recovery is off, so
there is no backup) and the service log groups `agent-service-use1` / `-usw2` (the audit's
events). The log groups also expire on their own after 14 days (`retention_in_days = 14`).

So, in this order:

1. **Export the evidence first.** Every counted run must already have its export (rows from
   both replicas and its service events, as Kamel's c-s1-r4/r5 exports) and its audit report
   in the run log. Check the list in `docs/setup-c-runs.md`, the grid run log and
   `docs/t41-results/`; export any run that is missing one.
2. Make sure the final report, the deck, the backup video and the offline dashboard data are
   saved outside AWS (repo or shared drive). The dashboard's offline mode reads saved
   results, not the live table.
3. Kamel: `DRY_RUN=1 bash scripts/teardown.sh all` and check the list of resources it would
   destroy.
4. Kamel: `bash scripts/teardown.sh all` (type `all` to confirm).
5. Check: no instances, ALBs or NAT in either region; Cost Explorer the next day shows only
   Route 53 and S3.
6. Left on purpose (not in Terraform): the state bucket `agent-tfstate-use2-z1xfmf`, the
   domain and its hosted zone, the monthly budget. Delete by hand only if the team decides
   to. The domain registration renews yearly unless auto-renew is turned off.

## Billing alarm

- **Monthly, already on:** `durable-agents-spend` (console, Day 1): alerts at $20, $50 and
  $80, account-wide. The $20 alert fired on Nov 26 as expected (docs/cost.md).
- **Daily, new (`infra/budget.tf`):** `durable-agents-daily`, an alert when one day's actual
  cost passes $6 (setup C is $3.51 a day). It catches instances left running or a stuck
  scale-out within a day instead of at the next monthly threshold. Off until emails are set:

  ```hcl
  # infra/deploy.auto.tfvars
  budget_alert_emails = ["...", "..."]   # Kamel fills in the team's addresses
  ```

  Then Kamel: `terraform plan` (one resource to add: `aws_budgets_budget.daily[0]`) and
  `terraform apply`. Budgets data lags several hours, so the alert comes the same day, not
  the same hour. `teardown.sh all` destroys it with the rest of the stack.
