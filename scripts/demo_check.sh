#!/bin/bash
# Pre-demo checklist (Day 9, docs/demo-checklist.md): is the system in demo state?
# Read-only: it changes nothing. Prints PASS/FAIL per item and exits 1 if any item fails.
#
#   bash scripts/demo_check.sh                 # CloudShell (default credentials)
#   AWS_PROFILE=durable bash scripts/demo_check.sh
#   EXPECT_VERSION=0936ca4 DOMAIN=durable-agents.click bash scripts/demo_check.sh
#
# Demo state: setup C, region A at 2 instances, region B warm at 1, the stub model,
# /agents/slow-down-ms 0, /agents/crash-point none, /agents/failure-id none in both regions,
# the domain answering from A, nothing in flight, empty queues, no leftover demo- rows.
set -uo pipefail
EXPECT_VERSION="${EXPECT_VERSION:-0936ca4}"
DOMAIN="${DOMAIN:-durable-agents.click}"
PREFIX="${PREFIX:-demo-}"
FAILS=0
pass() { printf 'PASS  %s\n' "$1"; }
fail() { printf 'FAIL  %s\n      fix: %s\n' "$1" "$2"; FAILS=$((FAILS + 1)); }
j() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)" 2>/dev/null; }

for L in A B; do
  if [ $L = A ]; then R=us-east-1; S=use1; WANT=2; else R=us-west-2; S=usw2; WANT=1; fi
  DNS=$(aws elbv2 describe-load-balancers --region $R --names agent-alb-$S --query 'LoadBalancers[0].DNSName' --output text 2>/dev/null)
  H=$(curl -s -m 8 "http://$DNS/region-health")
  ok=$(echo "$H" | j 'd["ok"]'); setup=$(echo "$H" | j 'd["setup"]'); ver=$(echo "$H" | j 'd["appVersion"]'); reg=$(echo "$H" | j 'd["region"]')
  if [ "$ok" = True ] && [ "$setup" = C ] && [ "$ver" = "$EXPECT_VERSION" ] && [ "$reg" = $R ]; then
    pass "$L ($R) healthy: setup C, app $ver, worker and recovery running"
  else
    fail "$L ($R) health: ok=$ok setup=$setup app=$ver region=$reg (want True, C, $EXPECT_VERSION, $R)" \
         "Kamel: restore_region.sh $L, or the setup/release PR + apply"
  fi
  D=$(aws autoscaling describe-auto-scaling-groups --region $R --auto-scaling-group-names agent-asg-$S --query 'AutoScalingGroups[0].DesiredCapacity' --output text 2>/dev/null)
  TG=$(aws elbv2 describe-target-groups --region $R --names agent-tg-$S --query 'TargetGroups[0].TargetGroupArn' --output text 2>/dev/null)
  HEALTHY=$(aws elbv2 describe-target-health --region $R --target-group-arn "$TG" --query "length(TargetHealthDescriptions[?TargetHealth.State=='healthy'])" --output text 2>/dev/null)
  if [ "$D" = "$WANT" ] && [ "$HEALTHY" = "$WANT" ]; then
    pass "$L instances: $D wanted, $HEALTHY healthy"
  else
    fail "$L instances: desired=$D healthy=$HEALTHY (want $WANT and $WANT)" \
         "Kamel: restore_region.sh $L $WANT, then wait for healthy targets (~2 min)"
  fi
  UD=$(aws ec2 describe-launch-template-versions --region $R --launch-template-name agent-lt-$S --versions '$Latest' --query 'LaunchTemplateVersions[0].LaunchTemplateData.UserData' --output text 2>/dev/null | base64 -d 2>/dev/null > /tmp/ud.$$; gunzip -c /tmp/ud.$$ 2>/dev/null || cat /tmp/ud.$$; rm -f /tmp/ud.$$)
  if echo "$UD" | grep -q 'MODEL_MODE=stub'; then
    pass "$L model: stub (launch template)"
  else
    fail "$L model: launch template does not say MODEL_MODE=stub" \
         "Kamel: model_mode = \"stub\" PR + apply (rolls both regions, ~7 min)"
  fi
  for P in slow-down-ms:0 crash-point:none failure-id:none; do
    N=${P%%:*}; W=${P#*:}
    V=$(aws ssm get-parameter --region $R --name /agents/$N --query Parameter.Value --output text 2>/dev/null)
    if [ "$V" = "$W" ]; then pass "$L /agents/$N = $V"; else
      fail "$L /agents/$N = $V (want $W)" "Kamel: bash scripts/reset_state.sh C $PREFIX"; fi
  done
  Q=$(aws sqs get-queue-url --region $R --queue-name agent-tasks-$S --query QueueUrl --output text 2>/dev/null)
  M=$(aws sqs get-queue-attributes --region $R --queue-url "$Q" --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible --query 'Attributes.[ApproximateNumberOfMessages,ApproximateNumberOfMessagesNotVisible]' --output text 2>/dev/null | tr '\t' '+')
  if [ "$M" = "0+0" ]; then pass "$L queue empty"; else
    fail "$L queue: $M messages (visible+in flight)" "Kamel: bash scripts/reset_state.sh C $PREFIX (purges the queues)"; fi
done

# Nothing in flight, and no rows left from an earlier demo.
ADNS=$(aws elbv2 describe-load-balancers --region us-east-1 --names agent-alb-use1 --query 'LoadBalancers[0].DNSName' --output text 2>/dev/null)
ST=$(curl -s -m 8 "http://$ADNS/status")
NEW=$(echo "$ST" | j 'd["counts"].get("NEW",0)'); RUN=$(echo "$ST" | j 'd["counts"].get("RUNNING",0)')
if [ "$NEW" = 0 ] && [ "$RUN" = 0 ]; then pass "nothing in flight (NEW 0, RUNNING 0)"; else
  fail "in flight: NEW=$NEW RUNNING=$RUN" "wait for them to finish, or find who is running tasks (the grid?)"; fi
ROWS=$(aws dynamodb scan --region us-east-1 --table-name agent_state --select COUNT \
  --filter-expression 'begins_with(PK, :t) OR begins_with(PK, :o)' \
  --expression-attribute-values "{\":t\":{\"S\":\"TASK#$PREFIX\"},\":o\":{\"S\":\"OUTBOX#$PREFIX\"}}" \
  --query Count --output text 2>/dev/null | tr -s '\t ' '\n' | awk '{n+=$1} END{print n+0}')
if [ "$ROWS" = 0 ]; then pass "no leftover $PREFIX rows"; else
  fail "$ROWS leftover $PREFIX rows" "after the audit and metrics are done: Kamel: bash scripts/reset_state.sh C $PREFIX"; fi

# The domain answers from region A.
DR=$(curl -s -m 8 "http://$DOMAIN/region-health" | j 'd["region"]')
if [ "$DR" = us-east-1 ]; then pass "domain $DOMAIN answers from A (us-east-1)"; else
  fail "domain $DOMAIN answers from: ${DR:-nothing}" "wait for Route 53 (A healthy for ~1 min), and check your DNS cache; restore A first if it is down"; fi

echo
if [ $FAILS = 0 ]; then echo "READY FOR THE DEMO (all checks pass)"; exit 0; fi
echo "NOT READY: $FAILS check(s) failed"; exit 1
