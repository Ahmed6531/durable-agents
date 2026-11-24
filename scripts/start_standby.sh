#!/bin/bash
# Start the cold standby (#31). Usage: scripts/start_standby.sh B [instances]
#
# Sets the ASG's desired capacity (min stays 0, so Terraform sees no change) and
# waits until the ALB has a healthy target. Prints secondsToHealthy: the boot
# time measurement for #40 (run it 3 times and record the values).
#
# Stop it again with: scripts/restore_region.sh B   (back to 0 instances)
# DRY_RUN=1 prints the AWS calls without making them.

source "$(dirname "$0")/_region.sh"
region_vars "${1:-B}"
N="${2:-1}"

emit standby_start_requested region="$REGION" instances="$N"
run aws_r autoscaling set-desired-capacity --auto-scaling-group-name "$ASG" --desired-capacity "$N"
run aws_r autoscaling resume-processes --auto-scaling-group-name "$ASG" --scaling-processes AlarmNotification

if [ "$DRY_RUN" = "1" ]; then
  exit 0
fi

SECS=$(wait_for 600 has_healthy "$N")
emit standby_healthy region="$REGION" instances="$N" secondsToHealthy="$SECS"
