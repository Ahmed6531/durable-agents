# Failover rules and the stale-read test (T33)

Owner: Ram. Code: `state/store.py` (`margin_for`, `_takeover_allowed`), both stores'
`claim_lease` and `find_recoverable`. Tests: `tests/test_store_conformance.py` (cross-region
section, runs on every backend) and `tests/test_failover_stale_read.py`.

## The rules

1. **Same region.** A different owner may take a lease when
   `now >= leaseExpiresAt + 15 s` (unchanged).
2. **Other region.** When the claimer's region differs from the task's `ownerRegion`, it must
   wait `leaseExpiresAt + cross-region margin`. The margin is 30 s by default, set with
   `STATE_CROSS_REGION_MARGIN_MS`, and may never be shorter than the same-region margin.
   It applies in both directions (B taking from A, and A taking back from B).
3. **Why a longer margin.** Region B judges expiry from its own replica. That replica can be
   missing A's latest renewals, so B sees an *earlier* expiry than A's real one. The extra
   wait has to cover the worst replication lag plus clock skew between instances.
4. **No lease, no wait.** A task with no lease can be claimed from any region at once.
5. **Recovery lists what it can claim.** `find_recoverable(region=...)` applies the same
   margin as `claim_lease`. Without `region` it uses the same-region margin for every task;
   `claim_lease` still enforces rule 2, so the worst case is a logged `LeaseHeld` and a retry
   at the next scan.
6. **Fencing.** A takeover by a different owner bumps `leaseEpoch`. Every checkpoint, status
   change and tool call is guarded by owner, epoch and expiry in the same write.

## The margin value

T26 measured replication lag from us-east-1 to us-west-2 at a median of about 0.9 s (new
item) and 1.1 s (update), at most about 1.3 s, over 20 runs (`docs/replication.md`). The
margin stays at 30 s on purpose: 20 quiet samples say little about the tail, a failover is
when lag is most likely to be abnormal, and clock skew was not measured. The cost is
failover time; lowering it to 15 s is a team trade-off. Do not quote either value in the
report as a property of DynamoDB.

## What the stale-read tests show

Two in-memory stores stand in for the two replicas; the test decides what has replicated.
Region A completes iteration 0 (replicated), keeps working while nothing reaches B,
completes iteration 1, then dies without releasing its lease.

| Test | Outcome |
| --- | --- |
| `b_waits_for_cross_region_margin_from_its_stale_view` | With 20 s of lag, B's copy of the lease expires 20 s before A's real one. The same-region margin, counted from B's copy, would let B in while A still held a valid lease (split-brain). The cross-region margin lets B in only after A's lease really expired. |
| `lag_longer_than_the_margin_allows_split_brain` | Documented limit: with lag above the margin (35 s against 30 s), B is granted a lease while A's is still valid. The margin only works if it exceeds the lag. |
| `b_redoes_the_unreplicated_iteration_and_never_skips_one` | B's checkpoint is one version behind A's. B resumes at iteration 1 (redo), never 2 (skip). History is 0, 1, 2 with no gap; A's outbox row had replicated, so B's redo is replayed and every tool ran exactly once. |
| `unreplicated_outbox_row_is_the_duplicate_window` | If A's outbox row has not replicated when B redoes the iteration, the tool runs twice (once per region). This is risk 2 and design correction 3: the outbox key is atomic per region only. The design still redoes rather than skips. |
| `dead_regions_late_write_is_rejected_before_and_after_replication` | A's leftover session cannot call a tool or checkpoint after takeover: its own lease has expired, even before B's claim replicates to A. After it replicates, A cannot claim the task back (epoch 1, B's lease live). |

## Known limits (for the report)

- Conditional writes are atomic only in the region that receives them. All cross-region
  safety rests on the margin exceeding lag plus skew; it is not a guarantee.
- A duplicate tool execution is possible when the outbox row has not replicated before B
  redoes the iteration. Count these in the experiments; do not claim zero.
- Rule 4 has a gap the margin cannot close: if A has just claimed a free lease and that claim
  has not replicated, B also sees the task as free. The recovery job's quiet period
  (90 s since `updatedAt`) keeps recovery away from such tasks, but a worker in B that
  receives a message for the task is not stopped by it.
- Lease times come from each instance's clock, not the table's. Skew is not modelled in the
  tests (both regions share one fake clock); chrony keeps it small on EC2.
- NEW tasks are not returned by `find_recoverable`. Since T36 the recovery job also asks
  `find_stale_new(quiet_ms)`, so a ticket whose first queue message died with region A is
  enqueued at iteration 0 in B once it has been untouched for the quiet period (90 s).
