# Demo script v1 (#46)

About three and a half minutes, live on AWS. Ahmed narrates and types; Kamel presses the region failure (only Kamel changes region A). Run it twice start to finish without a manual fix before calling it done (Day 6, Checkpoint 3).

**Run it on setup C (warm standby).** With setup B, B cold-starts after the failure: boot alone is about 95 s (median, docs/queue-recovery.md), and the Day 4 failover took 181 s end to end (#30), more than half the demo. With setup C, B is already running, so B's takeover depends only on the recovery job (Mazen, review of #112):

- A task that was mid-iteration when A died: lease expiry + the 30 s cross-region margin + the next 30 s scan, about **30–90 s**.
- A task between iterations has no lease and its message is stuck in A's queue: the 90 s quiet period + the scan, about **90–120 s**.

So the failover slot below is 1:30, not 0:45, and the demo runs about 3:45. Measure it in the first rehearsal. If it is too long, there are two options, decided by the team after rehearsal 1:

1. Set `RECOVERY_QUIET_MS=30000` in region B for setup C (environment only, read in `service/recovery.py`; a Terraform change, so Kamel applies it). That brings the between-iterations case down to about 30–60 s.
2. Keep the defaults and cut the narration elsewhere.

## What the audience sees

| Time | Screen | What happens | What to say |
| --- | --- | --- | --- |
| 0:00–0:30 | Architecture (dashboard, or the proposal figure) | Nothing runs yet | Two regions behind one domain. Every iteration is checkpointed in a DynamoDB Global Table, every payment goes through a Lambda with an idempotency key (`taskId#iteration#tool`). Region B is the standby. |
| 0:30–1:00 | Dashboard task cards | Submit 5 long refund tickets (6 to 8 iterations each) | These are customer-support agents: each one reads a ticket, looks up the payment, checks the policy, refunds and notifies. |
| 1:00–1:45 | Terminal, then task card | Crash test: the process dies right after a refund, then recovers | The worker died after the money moved but before it saved. Another worker took the lease, resumed from the checkpoint and replayed the refund call: the Lambda returned the first result. One outbox row, not two. |
| 1:45–3:15 | Dashboard: region and task cards | Kamel fails region A while the 5 tasks are mid-way, only after the crash test has printed its line | Region A is gone: no answers, no instances. The domain moves to B. B finds A's unfinished tasks in the table, not in A's queue, waits until their leases are safely expired, and continues each from its last checkpoint. |
| 3:15–3:45 | Results table | All 5 DONE in B | No task ran an iteration twice, no refund was paid twice. Then the comparison: setup A (no checkpoint) restarts from zero, B (cold standby) is slower to switch, C (warm standby) costs about $0.64 more a day (docs/cost.md). |

## Before the demo (15 minutes ahead)

```bash
export AWS_PROFILE=durable
aws sso login --sso-session durable --use-device-code --no-browser
curl -s http://durable-agents.click/region-health    # region us-east-1, setup C, the expected appVersion
bash scripts/reset_state.sh C demo-                  # Kamel: clean state, crash point none, slow-down 0, failure-id none
python dashboard/serve.py --api http://durable-agents.click --port 8080   # open http://localhost:8080
```

The domain serves HTTP only (the ALB listens on port 80), so pass `--api` explicitly: the dashboard's default is `https://`.

Pre-type the commands below in separate terminal tabs, one per step, so nothing is typed live.

## The commands

**Step 2: submit 5 long tickets** (data/s1-long5.jsonl, #101):

```bash
jq -c '{taskId: ("demo-" + .taskId), ticketText}' data/s1-long5.jsonl | while read -r body; do
  curl -s -X POST http://durable-agents.click/tasks -H 'content-type: application/json' -d "$body"; echo
done
```

**Step 3: crash after a refund, then recover** (one ticket of its own, so it does not touch the 5). Recovery takes 45–75 s (the lease has to expire), so start this right after step 2, at about 0:45, and narrate the architecture while it waits:

```bash
python -m scripts.crash_test --point after_tool --runs 1 --url http://durable-agents.click --prefix demo-c
```

It prints one JSON line. Show `recovered`, `noDuplicateOutbox` and `outcomeCorrect` all true, then the outbox for that task:

```bash
curl -s "http://durable-agents.click/outbox?taskId=<taskId from the line>"
```

**Step 4: Kamel fails region A** (announced in the chat 10 minutes before; with setup C, B is already up). Wait for step 3's JSON line first, so the crash test is not still recovering in A when A goes down:

```bash
bash scripts/fail_region.sh A
```

Watch the dashboard: the region switches to us-west-2 and the task cards keep moving. To show one task directly:

```bash
curl -s http://durable-agents.click/tasks/demo-v1-21    # ownerRegion us-west-2, status RUNNING then DONE
```

**Step 5: results.** Show the table from the grid (Day 7). Until it exists, use Day 5's numbers: setup B 30/30 outcomes correct with 0 duplicates (#39, #107); setup A restarted from iteration 0 with the refund replayed (#37).

## After the demo

```bash
bash scripts/restore_region.sh A          # Kamel
bash scripts/reset_state.sh C demo-       # Kamel: clears the demo rows
```

## If something fails on stage

- **A step hangs:** say what should happen, move to the next step. Steps 3 and 4 do not depend on each other.
- **AWS is unreachable:** switch to the recorded run (offline fallback, #55). Until #55 is merged, use the screen recording from the first rehearsal.
- **The domain does not switch:** show `curl -s http://durable-agents.click/region-health` and B's ALB directly. The tasks still finish in B; only the DNS is late.

## Done when

- [ ] Two full runs on setup C, start to finish, with no manual fix (Day 6).
- [ ] The failover time from both runs is written here, and the team has decided on `RECOVERY_QUIET_MS` for B.
- [ ] The offline fallback (#55) plays the same story.
