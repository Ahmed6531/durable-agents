#!/bin/bash
# Clean starting state before each experiment run (#49).
# Usage: scripts/reset_state.sh <setup A|B|C> [run-prefix-to-clear]
#
# 1. SSM in both regions: /agents/crash-point = none, /agents/slow-down-ms = 0, /agents/failure-id = none.
# 2. Region A: normal ALB security group, 2 instances, healthy.
# 3. Region B: normal ALB security group, 0 instances (setups A and B, cold
#    standby) or 1 healthy instance (setup C, warm standby).
# 4. With a run prefix, deletes that run's task and outbox rows with Mazen's
#    scripts/clear_tasks.py (it refuses prefixes shorter than 3 characters).
#    This comes before the purge, so the recovery job cannot re-enqueue them.
# 5. Purges all four queues (tasks + DLQ in both regions). SQS allows one purge
#    per queue per 60 s, so back-to-back resets wait.
# 6. Checks everything and prints one reset_done JSON line with the verdict;
#    exits 1 if any check failed, so the runner can mark the run invalid.
#
# DRY_RUN=1 prints the AWS calls without making them.

set -euo pipefail
SETUP="${1:?usage: $0 A|B|C [run-prefix]}"
PREFIX="${2:-}"
DIR="$(cd "$(dirname "$0")" && pwd)"
case "$SETUP" in A|B) B_N=0 ;; C) B_N=1 ;; *) echo "setup must be A, B or C" >&2; exit 2 ;; esac
: "${AWS_PROFILE:=durable}"; export AWS_PROFILE

emit() { python3 -c 'import json,sys,time; r={"ts":time.time(),"event":sys.argv[1]}; r.update(dict(a.split("=",1) for a in sys.argv[2:])); print(json.dumps(r),flush=True)' "$@"; }
run() { if [ "${DRY_RUN:-0}" = "1" ]; then echo "DRY RUN: $*" >&2; else "$@"; fi; }

emit reset_started setup="$SETUP" prefix="$PREFIX"

for R in us-east-1 us-west-2; do
  run aws ssm put-parameter --region $R --name /agents/crash-point --type String --overwrite --value none >/dev/null
  run aws ssm put-parameter --region $R --name /agents/slow-down-ms --type String --overwrite --value 0 >/dev/null
  run aws ssm put-parameter --region $R --name /agents/failure-id --type String --overwrite --value none >/dev/null
done

# Regions back to their setup state (restore_region.sh also waits for health).
"$DIR/restore_region.sh" A 2 >/dev/null
"$DIR/restore_region.sh" B "$B_N" >/dev/null

# Old run's rows first: while they exist, the recovery job (every 30 s) can
# find RUNNING tasks and re-enqueue them, refilling the queues after a purge.
if [ -n "$PREFIX" ]; then
  if [ "${DRY_RUN:-0}" = "1" ]; then
    (cd "$DIR/.." && python3 -m scripts.clear_tasks --prefix "$PREFIX") >&2
  else
    (cd "$DIR/.." && python3 -m scripts.clear_tasks --prefix "$PREFIX" --yes) >&2
  fi
fi

for R in us-east-1:use1 us-west-2:usw2; do
  REG=${R%%:*}; S=${R#*:}
  for Q in "agent-tasks-$S" "agent-tasks-dlq-$S"; do
    URL=$(aws sqs get-queue-url --region "$REG" --queue-name "$Q" --query QueueUrl --output text)
    run aws sqs purge-queue --region "$REG" --queue-url "$URL" \
      || { echo "purge of $Q refused (one purge per 60 s); waiting" >&2; sleep 61; run aws sqs purge-queue --region "$REG" --queue-url "$URL"; }
  done
done

[ "${DRY_RUN:-0}" = "1" ] && exit 0

# Verify. Purges take up to 60 s to finish, so a short wait first.
sleep 15
FAIL=""
for R in us-east-1 us-west-2; do
  [ "$(aws ssm get-parameter --region $R --name /agents/crash-point --query Parameter.Value --output text)" = none ] || FAIL="$FAIL crash-point-$R"
done
for R in us-east-1:use1 us-west-2:usw2; do
  REG=${R%%:*}; S=${R#*:}
  URL=$(aws sqs get-queue-url --region "$REG" --queue-name "agent-tasks-$S" --query QueueUrl --output text)
  N=$(aws sqs get-queue-attributes --region "$REG" --queue-url "$URL" --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible --query 'sum([Attributes.ApproximateNumberOfMessages, Attributes.ApproximateNumberOfMessagesNotVisible][].to_number(@))' --output text)
  [ "${N%.*}" = 0 ] || FAIL="$FAIL queue-$S=$N"
done
B_HEALTHY=$(aws elbv2 describe-target-health --region us-west-2 --target-group-arn "$(aws elbv2 describe-target-groups --region us-west-2 --names agent-tg-usw2 --query 'TargetGroups[0].TargetGroupArn' --output text)" --query "length(TargetHealthDescriptions[?TargetHealth.State=='healthy'])" --output text)
[ "$B_HEALTHY" = "$B_N" ] || FAIL="$FAIL regionB-healthy=$B_HEALTHY-want-$B_N"
curl -sf --max-time 5 http://durable-agents.click/health >/dev/null || FAIL="$FAIL domain-health"

if [ -z "$FAIL" ]; then
  emit reset_done setup="$SETUP" ok=true
else
  emit reset_done setup="$SETUP" ok=false failed="${FAIL# }"
  exit 1
fi
