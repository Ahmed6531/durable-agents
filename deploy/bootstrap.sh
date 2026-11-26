#!/bin/bash
# EC2 user data: turns an empty Amazon Linux 2023 instance into a running agent service.
# Runs once, as root, on first boot. Output goes to /var/log/cloud-init-output.log.
#
# Inputs (contract with infra). Terraform puts these export lines ABOVE this script in
# the launch template's user data, so the same script works in both regions:
#   APP_VERSION      git short SHA of the zip to install, e.g. 3f9c2a1   (required)
#   ARTIFACT_BUCKET  S3 bucket holding releases/app-<version>.zip in THIS region (required)
#   TABLE_NAME       DynamoDB table name             (default agent_state)
#   QUEUE_URL        SQS queue URL in this region    (required from Day 2)
#   SETUP            experiment setup A | B | C      (default B)
set -euo pipefail

: "${APP_VERSION:?APP_VERSION must be set}"
: "${ARTIFACT_BUCKET:?ARTIFACT_BUCKET must be set}"
TABLE_NAME="${TABLE_NAME:-agent_state}"
QUEUE_URL="${QUEUE_URL:-}"
SETUP="${SETUP:-B}"
APP_DIR=/opt/agent

# 1. Who and where am I (instance metadata, IMDSv2)
TOKEN=$(curl -sf -X PUT http://169.254.169.254/latest/api/token \
  -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
md() { curl -sf -H "X-aws-ec2-metadata-token: $TOKEN" "http://169.254.169.254/latest/meta-data/$1"; }
REGION=$(md placement/region)
INSTANCE_ID=$(md instance-id)

# 2. Python and tools (time sync matters for lease expiry)
dnf install -y python3.11 unzip chrony
systemctl enable --now chronyd

# 3. App code from S3, using the instance role (no keys on the machine)
mkdir -p "$APP_DIR"
cd "$APP_DIR"
aws s3 cp "s3://${ARTIFACT_BUCKET}/releases/app-${APP_VERSION}.zip" app.zip --region "$REGION"
unzip -oq app.zip

# 4. Dependencies in an isolated virtualenv
python3.11 -m venv venv
./venv/bin/pip install --quiet -r requirements.txt

# 5. Settings the app reads (kept outside the code)
cat > /etc/agent.env <<EOF
REGION=${REGION}
AWS_REGION=${REGION}
INSTANCE_ID=${INSTANCE_ID}
APP_VERSION=${APP_VERSION}
TABLE_NAME=${TABLE_NAME}
STATE_TABLE=${TABLE_NAME}
TOOL_CLIENT=lambda
MODEL_MODE=${MODEL_MODE:-stub}
QUEUE_URL=${QUEUE_URL}
SETUP=${SETUP}
EOF

# 6. Run it under systemd: start on boot, restart on crash, logs in journald
useradd --system --no-create-home agent 2>/dev/null || true
chown -R agent:agent "$APP_DIR"
cp "$APP_DIR/deploy/agent-service.service" /etc/systemd/system/agent-service.service
systemctl daemon-reload
systemctl enable --now agent-service

# 7. Wait until the service answers locally, so a broken boot is visible in the log
for _ in $(seq 1 30); do
  if curl -sf http://localhost:8000/health >/dev/null; then
    echo "bootstrap: agent-service healthy (version ${APP_VERSION}, ${REGION}, ${INSTANCE_ID})"
    exit 0
  fi
  sleep 2
done
echo "bootstrap: agent-service did not become healthy" >&2
journalctl -u agent-service --no-pager -n 50 >&2
exit 1
