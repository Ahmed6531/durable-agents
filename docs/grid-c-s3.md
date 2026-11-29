# Grid C/S3 retries run log (ledger `t48-grid-003-c-s3`, Nov 28)

Setup C (A 2, B 1 warm). Controller T47 at 4e2b8f5, `--setups C --scenarios S3`, manual failure
mode, run from Kamel's Mac. Dataset `data/s1-long5.jsonl` (5 tickets). Times UTC, Nov 28.
Per run: reset (no prefix), checks, slow-down 20000, `clean_start_confirmed`; at last submit +
2:00, if at least 4 of 5 tasks are RUNNING in A, `slow_region.sh A 40000 180`, which fails A
when the slow phase ends (`failure_injected` about 3 min after `slow_started`). Recovery is
measured from `failure_injected`.

| Slot | Run | Status | Submit | `slow_started` | `failure_injected` | A restored |
|---|---|---|---|---|---|---|
| C-S3-1 | s3-c-eefe4fcedd84 | invalid (probe exit -9) | 19:25:22 | 19:27:24 | 19:30:36 | 19:34:48 |
| C-S3-1 | s3-c-0169a718dbf1 | **valid** (retry) | 21:02:53 | 21:04:55 | 21:08:07 | 21:11:39 |
| C-S3-2 | s3-c-ee5b060d3d5c | **valid** | 20:38:49 | 20:40:50 | 20:44:01 | 20:48:06 |
| C-S3-3 | s3-c-2fb74d001552 | **valid** | 20:50:37 | 20:52:38 | 20:55:49 | 21:00:38 |

Notes
- s3-c-eefe4fcedd84: the controller's probe was killed (exit -9) because the background launch
  ignored SIGINT; fixed with a wrapper that restores the default SIGINT handler. Audit clean,
  not counted.
- Pre-failure takeovers (Ram's audit): in C-S3-3, v1-21; in C-S3-1 (0169a718dbf1), v1-29 was
  resumed by B 181 s before `failure_injected` while A was slowed. A did not touch the task again,
  0 duplicates. Reported separately from the takeovers after the failure.
- Earlier C/S3 attempts (16:2x–16:5x, s3-c-ad59d42b54ae, s3-c-130969feaf73, s3-c-ffde9b1cf8fa)
  belong to the first ledger's attempts, not to this one.
- Exports: `exports/runs/<run>/` with the run's own fail/restore log and controller manual
  events (re-exported Nov 29; the first export had copied the 16:2x attempts' logs).
