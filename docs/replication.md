# Global Table replication lag, us-east-1 to us-west-2 (T26)

Owner: Ram. Probe: `scripts/replication_lag_probe.py`. Raw data:
`docs/replication-lag-c48360eb.csv` (one row per run). These are **measurements from one
session, not guarantees** about DynamoDB.

## How it was measured

- Run `c48360eb`, 2026-11-23, from AWS CloudShell in us-east-1, table `agent_state`
  (replica us-west-2 ACTIVE), 20 runs, 2 s apart, 20 ms poll interval.
- Each run writes a marker in us-east-1, then polls us-west-2 until it is visible
  (**insert**), then updates the marker in us-east-1 (as a lease renewal does) and polls
  us-west-2 until the new value is visible (**update**).
- Lag is counted from the moment us-east-1 acknowledged the write to the first us-west-2
  read that returned it, on one monotonic clock, so clock skew does not enter.
- Every value is an **upper bound**: one read to us-west-2 took about 65 ms from CloudShell
  and the poll loop added 20 ms, so the resolution is about 85 ms.
- Markers (`PK = PROBE#...`, no `status` attribute) never enter `status-index`. All were
  deleted afterwards; a scan of both regions found 0 left.

Command: `python3 scripts/replication_lag_probe.py --runs 20 --csv lag.csv`

## Results (milliseconds, 20 runs, 0 timeouts)

| | median | p90 | min | max |
| --- | --- | --- | --- | --- |
| insert (new item) | 926 | 1097 | 152 | 1261 |
| update (like a lease renewal) | 1090 | 1096 | 1006 | 1102 |

Write latency in us-east-1 was about 8 ms (first write 37 ms).

Observation, not a claim: update lag sat between 1.0 and 1.1 s in every run, while insert
lag spread from 0.15 to 1.26 s. That looks like replication arriving in roughly 1 s cycles,
but 20 runs from one session cannot establish that.

## What it means for the failover rule (T33)

- The rule needs `cross-region margin > worst replication lag + clock skew`. The worst
  measured lag was about 1.3 s.
- **The margin stays at 30 s.** That is over 20 times the measured maximum, and it is
  deliberate:
  - 20 samples in a quiet hour say little about the tail;
  - a failover happens exactly when a region is unhealthy, which is when lag is most
    likely to be abnormal;
  - clock skew between instances was not measured.
- The cost is failover time: region B waits up to lease (30 s) + 30 s after A's last
  renewal before it may take over a task. Halving the margin to 15 s (the same-region
  value, the lowest allowed) would still be over 10 times the measured lag. That trade-off
  is a team decision and should show up in the S1 failover-time results.
- If lag were ever above the margin, both regions could hold a lease at once
  (`tests/test_failover_stale_read.py`, `test_lag_longer_than_the_margin_allows_split_brain`).

## Limits

- One session, one direction (us-east-1 to us-west-2), no load on the table. Lag under the
  experiment load, or from us-west-2 back to us-east-1, was not measured.
- Upper bounds with about 85 ms resolution; small differences between runs are noise.
- To re-measure (for example during an S1 run), run the same command and add a row here.
