# Setup C runs, Nov 26 (#42, #41)

Manual S1 runs on setup C (warm standby), before the T47 runner (#115). Release `2880363` in both regions, region A at 2 instances, region B at 1. Each run used the 5 long tickets of `data/s1-long5.jsonl` (#101) with its own task-ID prefix. Times are UTC.

Every run was checked with `python -m scripts.check_outcomes --prefix <prefix>`. The two valid runs were also audited with `python -m scripts.audit_run --prefix <prefix> --events-from-cloudwatch`: run 4 and run 5 each by Ahmed and Ram separately (same results; Ram's run 5 audit on Nov 27, before the reset). Ram also audited `r1`, `r1b` and `r3b`.

## Summary

| Run | Valid S1? | Failure | Outcome | Where it finished | Audit |
| --- | --- | --- | --- | --- | --- |
| `c-s1-r1-` | no: baseline | did not fire | 5/5 correct | A | clean |
| `c-s1-r1b-` | no: baseline | did not fire | 5/5 correct | A | clean |
| `c-s1-r2-` | no: B alone | fired before submission | 5/5 correct | B | — |
| `c-s1-r3b-` | no: baseline | never confirmed (no `failure_injected`) | 5/5 correct | A | clean |
| `c-s1-r4-` | **yes** | `fail-use1-1795725900` | 5/5 correct | B, all 5 resumed | clean |
| `c-s1-r5-` | **yes** | `fail-use1-1795728900` | 5/5 correct | B, all 5 resumed | clean |

There is no `c-s1-r3-`: that run was planned but never submitted.

## The two valid runs

| | `c-s1-r4-` | `c-s1-r5-` |
| --- | --- | --- |
| Slow-down in A | 20000 ms from 20:42:00 | 20000 ms from 21:32:00 |
| Submitted, to A's ALB | 20:43:00 | 21:33:00 |
| In A just before the failure | 20:44:40: all 5 RUNNING, iteration 1–2 | 21:34:40: all 5 RUNNING, iteration 1–2 |
| Failure started | 20:45:00 | 21:35:00 |
| A down (`failure_injected`) | 20:45:13 | 21:35:13 |
| Domain answers from B | 20:46:03 (50 s after A down) | 21:36:15 (62 s after A down) |
| `task_resumed` in B (resume iteration) | 20:46:40–20:47:10 (2–3), 87–117 s after A down | 21:36:41–21:37:41 (2–4), 88–148 s after A down |
| All DONE in B | 20:47:20 | by 21:37:44 (first poll that saw all 5 DONE) |
| Duplicates / skipped iterations / stale actions / versions backward | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| Money executions | 11 | 11 |

- **Durations are measured from `failure_injected`** (A confirmed down), as `docs/metrics.md` defines and `docs/t41-results/` (#118) uses. From `failure_injection_started` they are 13 s longer (resumes 100–161 s after the failure started).
- **Resume times** fall on the recovery job's 30 s scans: a task is picked up once its lease has expired and the 30 s cross-region margin has passed. All tasks were mid-run, so the quiet period for tasks between iterations (`RECOVERY_QUIET_MS`) played no part.
- **Lease epoch:** some tasks finished in B with `leaseEpoch` 0. Each message claims and releases its own lease, so a task that is between iterations when A goes down has no lease at all, and B claims it without bumping the epoch. Only a task whose lease is still recorded (stopped mid-iteration) shows epoch 1. (A's clean shutdown releases leases too, but the first reason holds even without it.) `check_outcomes` counts only epoch bumps as `leaseTakeovers` (2 in run 4, 0 in run 5). The `task_resumed` events show all 5 were taken over in both runs, so use those.
- **#41:** these are the two runs for the hand check (`docs/t41-results/`, #118). Hazem and Ram captured them, and Kamel deleted the `c-s1-r4-` and `c-s1-r5-` rows on Nov 27; the evidence is Kamel's exports and the audit reports.

## The runs that did not count

- **`c-s1-r1-`** (submitted 18:43:58, done 18:50:33) and **`c-s1-r1b-`** (18:51:40 to 18:58:09): slow-down 20000 was set, but the failure time reached Kamel after the tasks had finished, so A was never failed.
- **`c-s1-r2-`:** A was failed at 19:13:29, before the 19:19:00 submission, so B ran all 5 from the start. It still measured the setup C failover time: A down after 14 s, domain answering from B at 19:15:35, **2 min 06 s** after the failure.
- **`c-s1-r3b-`** (submitted 20:23:00 to A's ALB, done 20:29:11): 4 of 5 were RUNNING at iteration 2 in A at 20:24:40, but the scheduled 20:25:00 failure was never confirmed: `failure-id` stayed `none` and A kept its instances.

What fixed it for runs 4 and 5: fixed UTC times posted at least 10 minutes ahead, slow-down set right before submission (`restore_region.sh` and `reset_state.sh` put it back to 0), submission to A's ALB, a check from A's ALB 20 s before the failure, and both machines kept awake. The T47 runner (#115) automates the same sequence: it fires the failure once every task is RUNNING.
