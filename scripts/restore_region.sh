#!/bin/bash
# Undo fail_region.sh (#31). Usage: scripts/restore_region.sh A|B [instances]
#
# Puts the ALB back on agent-alb-sg-<sfx> and the ASG back to its normal size:
# region A defaults to 2 instances, region B (cold standby) to 0. Waits for a
# healthy target when instances > 0. Afterwards `terraform plan` is clean again.
#
# Also sets /agents/slow-down-ms back to 0 (undoes slow_region.sh).
#
# DRY_RUN=1 prints the AWS calls without making them.

source "$(dirname "$0")/_region.sh"
region_vars "${1:-}"
run aws_r ssm put-parameter --name /agents/slow-down-ms --type String --overwrite --value 0 >/dev/null

if [ "$LETTER" = "A" ]; then DEFAULT=2; else DEFAULT=0; fi  # A: a_desired in infra/deploy.auto.tfvars
N="${2:-$DEFAULT}"
MIN=$(( N > 0 ? 1 : 0 ))

NORMAL_SG=$(sg_id "agent-alb-sg-${SFX}")
run aws_r elbv2 set-security-groups --load-balancer-arn "$(alb_arn)" --security-groups "$NORMAL_SG" >/dev/null
run aws_r autoscaling update-auto-scaling-group --auto-scaling-group-name "$ASG" \
  --min-size "$MIN" --desired-capacity "$N"
# Backlog scaling on only while the region runs; at 0 a stale queue must not start it.
if [ "$N" -gt 0 ]; then SCALING=resume-processes; else SCALING=suspend-processes; fi
run aws_r autoscaling "$SCALING" --auto-scaling-group-name "$ASG" --scaling-processes AlarmNotification
emit region_restore_started region="$REGION" instances="$N"

if [ "$DRY_RUN" = "1" ] || [ "$N" = "0" ]; then
  exit 0
fi

SECS=$(wait_for 600 has_healthy "$N")
emit region_restored region="$REGION" instances="$N" secondsToHealthy="$SECS"
