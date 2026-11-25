#!/bin/bash
# Simulated region outage (#31). Usage: scripts/fail_region.sh A|B
#
# 1. Swap the region's ALB to agent-alb-blocked-sg-<sfx> (no rules): clients and
#    Route 53 health checks stop getting answers at once.
# 2. Pause the backlog scaling policy (AlarmNotification), so the messages left
#    in this region's queue cannot start instances again, then scale the ASG
#    to 0: the instances terminate, so in-flight work stops.
# 3. Wait until /health no longer answers, then emit failure_injected.
#
# State left behind: ALB on the blocked SG, ASG min 0 / desired 0. Undo with
# scripts/restore_region.sh. Until then `terraform plan` shows the ALB security
# group and ASG min size as changed; that is expected during an experiment.
#
# DRY_RUN=1 prints the AWS calls without making them.
# Optional env for the event line: RUN_ID, SCENARIO.

source "$(dirname "$0")/_region.sh"
region_vars "${1:-}"

FAILURE_ID="fail-${SFX}-$(date +%s)"
emit failure_injection_started failureId="$FAILURE_ID" region="$REGION" \
  runId="${RUN_ID:-}" scenario="${SCENARIO:-}" mechanism="alb-sg-block+asg-zero"

# The service puts this ID on task_resumed (metrics correlate work lost on it). Both
# regions: the standby reads its own region's copy. reset_state.sh sets it back to none.
for R in us-east-1 us-west-2; do
  run aws ssm put-parameter --region "$R" --name /agents/failure-id --type String \
    --overwrite --value "$FAILURE_ID" >/dev/null
done

BLOCKED_SG=$(sg_id "agent-alb-blocked-sg-${SFX}")
run aws_r elbv2 set-security-groups --load-balancer-arn "$(alb_arn)" --security-groups "$BLOCKED_SG" >/dev/null
run aws_r autoscaling suspend-processes --auto-scaling-group-name "$ASG" --scaling-processes AlarmNotification
run aws_r autoscaling update-auto-scaling-group --auto-scaling-group-name "$ASG" \
  --min-size 0 --desired-capacity 0

if [ "$DRY_RUN" = "1" ]; then
  echo "DRY RUN: would wait for http://$(alb_dns)/health to stop answering" >&2
  exit 0
fi

wait_for 120 health_down >/dev/null
emit failure_injected failureId="$FAILURE_ID" region="$REGION" affectedRegions="$REGION" \
  runId="${RUN_ID:-}" scenario="${SCENARIO:-}" mechanism="alb-sg-block+asg-zero"
