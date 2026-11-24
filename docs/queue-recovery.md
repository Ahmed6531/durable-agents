# Queue recovery after a region failure (#40)

**Recovery never depends on the queue.** When region A dies, the messages in its queue are stuck there, and region B rebuilds the work from the Global Table instead.

## What happens to A's queue

- Queues are regional: `agent-tasks-use1` lives only in us-east-1. Region B's workers poll `agent-tasks-usw2` and never see A's messages.
- `fail_region.sh A` scales A to 0 and blocks its ALB. The queue itself keeps existing, so in-flight messages stay in it, invisible to B:
  - a message a worker was processing becomes visible again after the 60 s visibility timeout
  - messages waiting between two iterations just sit there
  - SQS keeps them up to the default 4 days (the DLQ keeps 14)
- Nothing in region B reads that queue, so those messages are not "lost work". The table holds the truth.

## How region B finds the work

The recovery job (`service/recovery.py`, #32) runs at startup and every 30 s on every instance:

1. Queries `status-index` for tasks with status RUNNING, passing its own region so a task owned by A is listed only after A's lease expired plus the 30 s cross-region margin (#33). Since #36 it also queries NEW tasks not updated for 90 s: their first message died with A's queue. No table scan, and never another region's queue.
2. Skips tasks still under a valid lease, and tasks updated in the last 90 s (longer than the 60 s visibility timeout, so a normal redelivery wins first).
3. Claims the lease with a conditional write. Taking over from another owner bumps `leaseEpoch` and sets `ownerRegion`, so a late write from the dead worker is rejected.
4. Sends `{taskId, iteration}` to its **own** region's queue, with the iteration saved in the table (0 if the task crashed before its first checkpoint).
5. Prints a `recovery_started` event (`previousRegion`, `previousStatus`, `resumeIteration`, `leaseEpoch`) next to the `recovered …` log line. In the S1 rehearsal, `aws logs tail agent-service-usw2 --follow --region us-west-2 | grep -E 'recover'` shows each of A's tasks being taken over.

Because `agent_state` is a Global Table, B sees A's tasks, subject to replication lag (docs/replication.md).

## When A comes back

`restore_region.sh A` starts a fresh instance, whose worker reads `agent-tasks-use1` again and finds the old messages. They are safe:

- the worker drops a message whose iteration is behind the task's saved iteration (#89, "dropping stale message")
- the lease check, the version-conditional checkpoint and the outbox key stop a second effect
- a message that keeps failing goes to `agent-tasks-dlq-use1` after 5 receives

Between experiment runs, `scripts/reset_state.sh` purges all four queues so no run starts with leftovers.

## Standby boot time (cold, region B)

`start_standby.sh B`: from setting desired capacity to the first healthy target in `agent-tg-usw2`.

| Run | Seconds | Notes |
| --- | --- | --- |
| 1 | 101 | Nov 22, first test of the scripts |
| 2 | 89 | Nov 22, `restore_region.sh B 1` after a failure |
| 3 | 95 | Nov 23, app `c9c5a36` |

Median 95 s, range 89–101 s over 3 runs. This is the time an S1 run waits for B before traffic can move, plus Route 53 detection (10 s interval, 1 failure) and up to 60 s of DNS caching. Warm standby (setup C) removes the boot part.
