# Demo script v2 (#46)

About three and three-quarter minutes, live on AWS. Ahmed narrates and types; Kamel presses the region failure (only Kamel changes region A). Run it twice start to finish without a manual fix before calling it done.

**Run it on setup C (warm standby).** With setup B, B cold-starts after the failure: boot alone is about 95 s (median, docs/queue-recovery.md), and the Day 4 failover took 181 s end to end (#30).

**Measured on setup C** (runs `c-s1-r4-` and `c-s1-r5-`, Nov 26, docs/setup-c-runs.md):

- The domain answers from B about 63 s after the failure starts.
- B resumes the in-flight tasks **88–148 s** after A is confirmed down (101–161 s after the failure starts), on the recovery job's 30 s scans: each task's lease has to expire, then the 30 s cross-region margin, then the next scan. All 5 tasks were mid-run, so the 90 s quiet period (`RECOVERY_QUIET_MS`, for tasks between iterations) played no part, and lowering it would not shorten this.
- The tasks only reach the middle of their run if A is slowed down: with `/agents/slow-down-ms` at 0 they finish in about 15 s, before A is failed (runs `c-s1-r1-`, `r1b`, `r3b`). With 20000 they are at iteration 1–2 two minutes after submission.

So the 5 tickets are submitted **2 minutes before the demo starts**, the failure comes at 0:30, and the 2:45 wait is filled with the crash-test result, which runs before the demo. Shortening the wait would mean changing the lease, the margin or the scan interval, which is a freeze-review decision.

## What the audience sees

| Time | Screen | What happens | What to say |
| --- | --- | --- | --- |
| −2:00 | (before the demo) | Submit the 5 long tickets | — |
| 0:00–0:30 | Architecture (dashboard, or the proposal figure), then the task cards | 5 refund agents running in A, at iteration 1–2 | Two regions behind one domain. Every iteration is checkpointed in a DynamoDB Global Table, every payment goes through a Lambda with an idempotency key (`taskId#iteration#tool`). Region B is a warm standby. |
| 0:30 | Dashboard | Kamel fails region A | Region A is gone: no answers, no instances, with 5 agents mid-task. |
| 0:30–1:30 | Terminal: the crash test's line and its outbox | (B waits for the leases to expire) | Crashes inside a region work the same way. Here a worker died right after a refund, before it saved. Another worker took the lease, resumed from the checkpoint and replayed the refund call: the Lambda returned the first result. One outbox row, not two. |
| 1:30–3:15 | Dashboard: region, then task cards | The domain answers from B; B resumes the tasks one scan at a time | B found A's unfinished tasks in the table, not in A's queue. It waits until each lease is safely expired, so A and B never work on the same task, then continues from the last checkpoint. |
| 3:15–3:45 | Results table | All 5 DONE in B | No iteration ran twice, no refund was paid twice. Then the comparison: setup A (no checkpoint) restarts from zero, B (cold standby) is slower to switch, C (warm standby) costs $0.027 an hour more (docs/cost.md). |

## Before the demo

15 minutes ahead:

```bash
export AWS_PROFILE=durable
aws sso login --sso-session durable --use-device-code --no-browser
curl -s http://durable-agents.click/region-health    # region us-east-1, setup C, the expected appVersion
bash scripts/reset_state.sh C demo-                  # Kamel: clean state, crash point none, slow-down 0, failure-id none
python dashboard/serve.py --api http://durable-agents.click --port 8080   # open http://localhost:8080
```

The domain serves HTTP only (the ALB listens on port 80), so pass `--api` explicitly: the dashboard's default is `https://`.

7 minutes ahead, the crash test (slow-down still 0). It takes about 3 minutes, 188 s in demo 1, because recovery waits for the lease to expire, so it must start before Kamel's slow-down at −3:00. Keep its JSON line on screen:

```bash
python -m scripts.crash_test --point after_tool --runs 1 --url http://durable-agents.click --prefix demo-c
```

3 minutes ahead, Kamel sets the slow-down (after the reset, which puts it back to 0):

```bash
aws ssm put-parameter --region us-east-1 --name /agents/slow-down-ms --type String --overwrite --value 20000
```

2 minutes ahead, submit the 5 tickets to A's load balancer directly, so they land in A even if DNS is moving:

```bash
A=http://$(aws elbv2 describe-load-balancers --region us-east-1 --names agent-alb-use1 --query 'LoadBalancers[0].DNSName' --output text)
jq -c '{taskId: ("demo-" + .taskId), ticketText}' data/s1-long5.jsonl | while read -r body; do
  curl -s -X POST $A/tasks -H 'content-type: application/json' -d "$body"; echo
done
```

At 0:00, check that they are mid-run in A (status RUNNING, iteration 1–2) before Kamel fails A:

```bash
for t in v1-21 v1-23 v1-29 v1-31 v1-38; do curl -s $A/tasks/demo-$t | jq -c '{taskId,status,iteration,ownerRegion}'; done
```

## During the demo

**0:30, Kamel fails region A** (announced in the chat 10 minutes before):

```bash
bash scripts/fail_region.sh A
```

**0:30–1:30, the crash test's result:** the JSON line (`recovered`, `noDuplicateOutbox`, `outcomeCorrect` all true) and its outbox row:

```bash
curl -s "http://durable-agents.click/outbox?taskId=<taskId from the line>"
```

**1:30 on, the takeover:** watch the dashboard switch to us-west-2. To show one task directly:

```bash
curl -s http://durable-agents.click/tasks/demo-v1-21    # ownerRegion us-west-2, status RUNNING then DONE
```

**3:15, results:** the table from the grid (Day 7). Until it exists, use setup C's runs 4 and 5 (10/10 correct, 0 duplicates, every task resumed in B) and Day 5's setup B runs (30/30 correct, 0 duplicates, #39, #107).

## After the demo

```bash
bash scripts/restore_region.sh A          # Kamel; also sets slow-down back to 0
bash scripts/reset_state.sh C demo-       # Kamel: clears the demo rows
```

## If something fails on stage

- **The tasks finished before the failure:** the slow-down was not set (it is 0 after the reset). Show the crash test and the recorded run instead.
- **A step hangs:** say what should happen and move on. The crash test and the failover do not depend on each other.
- **AWS is unreachable:** switch to the recorded run (offline fallback, #55). Until #55 is merged, use the screen recording from the first rehearsal.
- **The domain does not switch:** show `curl -s http://durable-agents.click/region-health` and B's ALB directly. The tasks still finish in B; only the DNS is late.

## Done when

- [ ] Two full runs on setup C, start to finish, with no manual fix.
- [ ] The resume times from both runs are written here.
- [ ] The offline fallback (#55) plays the same story.
