#!/bin/bash
# Stop spending (#60). Usage: scripts/teardown.sh night|all [--yes]
#
#   night  End of day: both ASGs to 0 instances. Load balancers, table, queues,
#          Lambdas and DNS stay, so the morning only needs
#          `scripts/restore_region.sh A`. Cost overnight: the two ALBs and their
#          public IPs, about $0.80 a day each, plus Route 53.
#   all    End of project: scales both regions to 0, then `terraform destroy` of
#          the whole main stack (network, table, queues, buckets with the release
#          zips, Lambdas, ALBs, health checks, DNS records, IAM).
#          Kept, because Terraform does not manage them here: the state bucket
#          (infra/bootstrap), the domain registration and its hosted zone
#          (Route 53 console), the budgets. Delete those by hand if wanted.
#
# Asks you to type the mode name to confirm, unless --yes.
# DRY_RUN=1 shows what would happen (for `all`: terraform plan -destroy).

set -euo pipefail
MODE="${1:?usage: $0 night|all [--yes]}"
YES="${2:-}"
DIR="$(cd "$(dirname "$0")" && pwd)"
: "${AWS_PROFILE:=durable}"; export AWS_PROFILE
run() { if [ "${DRY_RUN:-0}" = "1" ]; then echo "DRY RUN: $*" >&2; else "$@"; fi; }

case "$MODE" in night|all) ;; *) echo "mode must be night or all" >&2; exit 2 ;; esac

confirm() {
  [ "$YES" = "--yes" ] || [ "${DRY_RUN:-0}" = "1" ] && return 0
  read -r -p "Type '$MODE' to $1: " answer
  [ "$answer" = "$MODE" ] || { echo "Cancelled." >&2; exit 1; }
}

scale_zero() {
  for R in us-east-1:use1 us-west-2:usw2; do
    REG=${R%%:*}; S=${R#*:}
    run aws autoscaling suspend-processes --region "$REG" --auto-scaling-group-name "agent-asg-$S" \
      --scaling-processes AlarmNotification  # restore_region.sh resumes it
    run aws autoscaling update-auto-scaling-group --region "$REG" \
      --auto-scaling-group-name "agent-asg-$S" --min-size 0 --desired-capacity 0
    echo "agent-asg-$S → 0 instances" >&2
  done
}

if [ "$MODE" = "night" ]; then
  confirm "scale both regions to 0 instances"
  scale_zero
  echo "Done. Morning: scripts/restore_region.sh A (and B for setup C). Until then terraform plan shows region A's ASG minimum as changed." >&2
  exit 0
fi

cd "$DIR/../infra"
[ -f ../build/tools.zip ] || (cd .. && python3 -m scripts.package tools >/dev/null)
if [ "${DRY_RUN:-0}" = "1" ]; then
  terraform plan -destroy -no-color -input=false | grep -E 'Plan:|will be destroyed' | sed 's/^ *# //'
  exit 0
fi
confirm "DESTROY the whole main stack in both regions"
scale_zero
terraform destroy -auto-approve -input=false
echo "Destroyed. Still there on purpose: state bucket agent-tfstate-use2-z1xfmf, domain durable-agents.click and its hosted zone, budgets." >&2
