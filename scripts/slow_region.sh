#!/bin/bash
# Scenario S3, slow then dead (#45). Usage: scripts/slow_region.sh A|B <slow_ms> <seconds>
#
# 1. Sets /agents/slow-down-ms in the region to <slow_ms> (extra delay per iteration).
# 2. Waits <seconds> while the region keeps serving slowly.
# 3. Runs fail_region.sh on it.
#
# The service reads /agents/slow-down-ms at the start of every iteration (5 s
# cache, capped at 300000 ms; T45, needs a release after c9c5a36).
# restore_region.sh sets it back to 0.
# The lease (30 s) is renewed once per iteration, before the sleep, so <slow_ms>
# of 30000 or more makes A lose its own lease: A stops making progress even
# before B takes over. Below about 25000, A is slow but still finishes.
# DRY_RUN=1 prints the AWS calls without making them. Optional env: RUN_ID, SCENARIO.

source "$(dirname "$0")/_region.sh"
region_vars "${1:-}"
SLOW_MS="${2:?usage: $0 A|B <slow_ms> <seconds>}"
WAIT_S="${3:?usage: $0 A|B <slow_ms> <seconds>}"

run aws_r ssm put-parameter --name /agents/slow-down-ms --type String --overwrite --value "$SLOW_MS" >/dev/null
emit slow_started region="$REGION" slowMs="$SLOW_MS" failAfterSeconds="$WAIT_S" \
  runId="${RUN_ID:-}" scenario="${SCENARIO:-S3}"

if [ "$DRY_RUN" = "1" ]; then
  echo "DRY RUN: would wait ${WAIT_S}s, then run fail_region.sh $LETTER" >&2
  exit 0
fi

sleep "$WAIT_S"
SCENARIO="${SCENARIO:-S3}" "$(dirname "$0")/fail_region.sh" "$LETTER"
