# Grid batch A run log (ledger `t48-grid-002-a`, Nov 28)

Setup A (no durability: no intents or checkpoints, a recovered task restarts from iteration 0),
4 instances in A, B cold (0). Controller: T47 `experiments/run_experiment.py` at 4e2b8f5, manual
failure mode, run from Kamel's Mac (operator lines written directly, no chat relay).
Dataset `data/s1-a4.jsonl` (4 tickets). All times UTC, Nov 28.

Per run: reset (no prefix), checks, slow-down 20000, `clean_start_confirmed`; failure at last
submit + 1:00 if at least 3 of 4 tasks are RUNNING in A (per-task consistent read); S1:
`fail_region.sh A`; S3: `slow_region.sh A 40000 180` (it fails A at the end); cold B started
with `start_standby.sh B 1` at the failure (S1) or with the slow-down (S3). Cleanup only after
the controller's `cleanup_requested`: A back to 4, Route 53 on A, B back to 0.

| Slot | Run | Status | Submit | Slow-down | `failure_injected` | B start | A restored |
|---|---|---|---|---|---|---|---|
| A-S1-1 | s1-a-6b93daf9d8ff | invalid | 21:28:26 | – | – (not fired) | – | – (A untouched) |
| A-S1-1 | s1-a-f5217ab2e963 | **valid** (retry) | 22:59:35 | – | 23:00:48 | 23:00:48 | 23:05:25 |
| A-S1-2 | s1-a-699ec7f9de68 | **valid** | 21:48:28 | – | 21:49:47 | 21:49:47 | 21:54:44 |
| A-S1-3 | s1-a-281922e061fa | **valid** | 21:58:20 | – | 21:59:33 | 21:59:33 | 22:04:30 |
| A-S1-4 | s1-a-1a8474da622c | **valid** | 22:07:57 | – | 22:09:08 | 22:09:08 | 22:13:47 |
| A-S1-5 | s1-a-ed6bc1a8c847 | **valid** | 22:17:34 | – | 22:18:45 | 22:18:45 | 22:23:16 |
| A-S3-1 | s3-a-ed8205c32d34 | **valid** | 22:39:52 | 22:40:53 | 22:44:04 | 22:40:53 | 22:48:25 |
| A-S3-2 | (s3-a-d51ab877e5ea reserved) | cut | – | – | – | – | – |
| A-S3-3 | – | cut | – | – | – | – | – |

Notes
- A-S1-1 first attempt: the pre-check (a table scan, about 1 min) ran after the 4 tasks had
  already finished in A, so the failure was not fired; the controller closed the run invalid.
  The pre-check became one consistent read per task (about 3 s) and the failure moved to
  submit + 1:00 for setup A. Retried with `--retry-incomplete`.
- A-S3-1: the first clean-start check failed on a network error (one SQS read), so no clean
  start was written and nothing was submitted; the slot was re-run on the same run ID.
- A-S3-2: the controller auto-reserves the next missing slot when a run closes. The reservation
  was left in place (Ahmed); no clean start, no controller run, no failure.
- Audits (`results/audits/<run>.json`): 0 duplicates, 0 stale actions, 0 missing records, 0
  replica divergence, 4/4 tasks taken over in B, 4/4 correct outcomes in every valid run.
  `skippedIterations` is expected for setup A (no intents).
- Exports: `exports/runs/<run>/` (rows both regions, worker events, audit, Kamel's logs and the
  controller's manual events); ledger and run folders in `t48-grid-002-a`.
