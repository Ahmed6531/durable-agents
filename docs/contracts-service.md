# Service contracts (owner: Mazen) — DRAFT for the Day 1 contracts meeting

Paste these sections into `docs/contracts.md`. Items marked **(agree)** need a decision in the meeting.

## 1. HTTP API

Field names follow Ram's task record (camelCase). All bodies are JSON.

| Method & path | Request | Success | Errors |
|---|---|---|---|
| `GET /health` | – | `200 {"ok": true, "region": "us-east-1"}` | none (no answer = unhealthy) |
| `POST /tasks` | `{"ticketText": "refund $40 for order 123"}` | `202 {"taskId": "t-1a2b3c4d5e6f", "status": "NEW"}`. Retry with the same `taskId` and `ticketText` (in either region, T37): `200 {"taskId", "status", "ownerRegion", "alreadyExisted": true}`, nothing re-enqueued | `422` missing or empty `ticketText`; `409` same `taskId` with a different `ticketText` |
| `GET /tasks/{taskId}` | – | `200` full task record (below) | `404 {"detail": "unknown task"}` |
| `GET /status` | – | `200 {"region", "instanceId", "counts": {"NEW", "RUNNING", "DONE", "FAILED"}}` | – |
| `GET /outbox` | – | Day 3, shape agreed with Ahmed and Ram **(agree)** | – |
| `GET /region-health` | – | `200 {"ok": true, "region", "instanceId", "appVersion", "setup" (A, B or C, T37), "time", "worker": {"running"}, "recovery": {"running", "scans", "lastScanAt", "lastScanOk", "lastError", "lastRecovered", "totalRecovered", "ok"}}`. No database call; for the probe, not for ALB or Route 53 | `503` same body when the worker or recovery job is not running or the last scan failed |

Task record returned by `GET /tasks/{taskId}`:

```json
{"taskId": "t-1a2b3c4d5e6f", "ticketText": "...", "status": "RUNNING",
 "ownerRegion": "us-east-1", "iteration": 2, "createdAt": 1795000000.1, "updatedAt": 1795000004.7}
```

Rules:
- `/health` is **shallow**: process alive only, no DynamoDB or SQS call. It drives ALB and Route 53 failover; a slow dependency must not fail over a region. **(agree)**
- `POST /tasks` returns 202 immediately; the work is done by the worker.
- The server generates `taskId` (`t-` + 12 hex characters).
- Timestamps are Unix epoch seconds (float). **(agree with Ram)**

## 2. Queue message

- Body: `{"taskId": "t-1a2b3c4d5e6f", "iteration": 3}`. It is a pointer only; the table is the source of truth.
- One message = one agent iteration. After an iteration the worker sends `iteration + 1` or marks the task `DONE`.
- The message is deleted only after the iteration's results are saved.
- Visibility timeout: **60 s**, must be longer than the longest iteration (model call + tool call + checkpoint). **(agree with Ahmed: worst-case Bedrock iteration time)**
- Must be consistent with the lease length (Ram). **(agree)**
- Dead-letter queue after **5** receives.
- Long polling: 20 s wait on receive (SQS version).
- Queues are regional. Recovery after a region failure rebuilds work from the table, never from the queue.
- Worker interface to the agent: `step(task, iteration) -> "continue" | "final"` (Ahmed's `run_iteration`). **(agree with Ahmed)**
- Who writes task status: the worker sets `RUNNING` and `DONE`; the agent loop writes checkpoints. **(agree)**

## 3. Packaging and deployment (with Kamel)

- Build: `make package` → `build/app-<git short SHA>.zip`.
- Zip layout: `service/`, `agent/`, `state/`, `deploy/agent-service.service`, `deploy/bootstrap.sh`, `requirements.txt`. No tests, no secrets.
- S3 key: `s3://<artifact bucket in region>/releases/app-<version>.zip`, uploaded to **both** regions (`make upload`, Day 2).
- User data = `deploy/bootstrap.sh` with these lines placed above it by Terraform:

  ```bash
  export APP_VERSION=3f9c2a1
  export ARTIFACT_BUCKET=<bucket name for this region>
  export TABLE_NAME=agent_state
  export QUEUE_URL=<queue URL for this region>
  export SETUP=B
  ```

- `REGION` and `INSTANCE_ID` are read from instance metadata (IMDSv2), not passed in.
- AMI: Amazon Linux 2023 (provides `python3.11` through dnf). **(agree with Kamel)**
- Instance needs a public IP (no NAT gateway in the plan) to reach S3, PyPI and AWS APIs. **(agree with Kamel)**
- systemd unit: `agent-service`, runs as user `agent`, port **8000**, `Restart=always`. The ALB target group uses port 8000 and health path `/health`.
- Environment variables read by the app: `REGION`, `INSTANCE_ID`, `APP_VERSION`, `TABLE_NAME`, `QUEUE_URL`, `SETUP`.
- Instance role needs (for bootstrap): `s3:GetObject` on the artifact bucket.
- Logs: `journalctl -u agent-service`; boot log `/var/log/cloud-init-output.log`.

## Questions I need answered in the meeting

1. Ram: StateStore method names for create, get, update, count by status, and the exceptions.
2. Ram: lease length vs. 60 s visibility timeout.
3. Ahmed: signature of `run_iteration`, and the worst-case iteration time.
4. Mohamed: which events the service logs through `log_event` (proposal: `task_created`, `iteration_started`, `iteration_done`, `task_done`).
5. Kamel: final resource names (bucket, table, queue) and how `APP_VERSION` is set on deploy.
