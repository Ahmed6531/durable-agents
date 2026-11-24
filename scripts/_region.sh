#!/bin/bash
# Shared helpers for the failure scripts (#31). Sourced, not run.
# Region letter -> AWS region and name suffix, resource lookups, JSON event lines.

set -euo pipefail

: "${AWS_PROFILE:=durable}"
export AWS_PROFILE
DRY_RUN="${DRY_RUN:-0}"

region_vars() {
  case "${1:-}" in
    A|a) REGION=us-east-1; SFX=use1; LETTER=A ;;
    B|b) REGION=us-west-2; SFX=usw2; LETTER=B ;;
    *) echo "usage: $0 A|B" >&2; exit 2 ;;
  esac
  ASG="agent-asg-${SFX}"
  ALB_NAME="agent-alb-${SFX}"
  TG_NAME="agent-tg-${SFX}"
}

# Run an AWS call, or only print it with DRY_RUN=1.
run() {
  if [ "$DRY_RUN" = "1" ]; then
    echo "DRY RUN: $*" >&2
  else
    "$@"
  fi
}

aws_r() { aws --region "$REGION" --output text "$@"; }

alb_arn() { aws_r elbv2 describe-load-balancers --names "$ALB_NAME" --query 'LoadBalancers[0].LoadBalancerArn'; }
alb_dns() { aws_r elbv2 describe-load-balancers --names "$ALB_NAME" --query 'LoadBalancers[0].DNSName'; }
tg_arn() { aws_r elbv2 describe-target-groups --names "$TG_NAME" --query 'TargetGroups[0].TargetGroupArn'; }
sg_id() { aws_r ec2 describe-security-groups --filters "Name=group-name,Values=$1" --query 'SecurityGroups[0].GroupId'; }

now_ms() { python3 -c 'import time; print(int(time.time()*1000))'; }

# One JSON line per event on stdout, for the experiment runner (docs/metrics.md).
emit() {
  local event="$1"; shift
  python3 -c '
import json, sys, time
rec = {"ts": time.time(), "event": sys.argv[1]}
for kv in sys.argv[2:]:
    k, _, v = kv.partition("=")
    rec[k] = v
print(json.dumps(rec), flush=True)
' "$event" "$@"
}

# Healthy targets in this region's target group.
healthy_count() {
  aws_r elbv2 describe-target-health --target-group-arn "$(tg_arn)" \
    --query "length(TargetHealthDescriptions[?TargetHealth.State=='healthy'])"
}

# Wait until `cmd` succeeds, up to `timeout` seconds. Prints elapsed seconds.
wait_for() {
  local timeout="$1"; shift
  local start; start=$(date +%s)
  until "$@"; do
    if [ $(( $(date +%s) - start )) -ge "$timeout" ]; then
      echo "timeout after ${timeout}s waiting for: $*" >&2
      return 1
    fi
    sleep 5
  done
  echo $(( $(date +%s) - start ))
}

health_ok() { curl -sf --max-time 3 "http://$(alb_dns)/health" >/dev/null; }
health_down() { ! curl -sf --max-time 3 "http://$(alb_dns)/health" >/dev/null; }
has_healthy() { [ "$(healthy_count)" -ge "${1:-1}" ]; }  # at least n healthy targets
