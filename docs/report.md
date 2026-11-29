# Multi-Region Durable AI Agents on AWS: report (assembly, T57)

The report is assembled from the section drafts below. This file fixes the order, the rules every
section follows, and what is still missing. Day 8 turns it into one document; Checkpoint 4 reads
it together and lists the gaps. **Assembled draft: `docs/report-v1.md`** (v1, Nov 28).

## Order and sources

| # | Section | Source draft | Owner | State (Nov 27, evening) |
|---|---|---|---|---|
| 1 | The question and summary of results | written last, from 6–8 | Ahmed | after the grid |
| 2 | Architecture | `docs/report-architecture-method.md` §1 (#124) | Ahmed | draft |
| 3 | Infrastructure | `docs/report-infrastructure-cost.md` §1 (#129) | Kamel | draft, 3 fixes noted on #129 |
| 4 | Service and recovery | `docs/report-service-recovery.md` (#120, #126) | Mazen | merged |
| 5 | Method: setups, scenarios, metrics, how runs are checked | `docs/report-architecture-method.md` §2 (#124) | Ahmed | draft |
| 6 | Results: tables and charts | T53 (`docs/t41-results/` shows the format) | Hazem | after the grid |
| 7 | Correctness | `docs/report-correctness-limits.md` §1 (#121, #123) | Ram | merged; grid row after audits |
| 8 | Cost | `docs/report-infrastructure-cost.md` §3 (#129) | Kamel | draft; grid costs after Cost Explorer catches up |
| 9 | Limits | Mazen §4 + Ram §2 | Mazen, Ram | merged |
| 10 | Reproduction | `docs/report-infrastructure-cost.md` §2 (#129) + `README.md` | Kamel, Mazen | draft |
| A | Appendix: questions and answers | `docs/qa.md` (#122, #123) | Ram | merged |
| B | Appendix: run logs | `docs/setup-c-runs.md`, `docs/s2-s3.md`, `docs/duplicates.md`, the grid ledger | all | grid adds `results/t48-grid-001/` |

## Rules every section follows
These were settled during the runs; a number that breaks one of them is a mistake, not a
different view.

1. **Time is measured from `failure_injected`** (region A confirmed down), as `docs/metrics.md`
   defines. Where a number is from `failure_injection_started`, say so. Setup C: the domain
   answered from B 50 s (r4) and 62 s (r5) after A was down, and B resumed the tasks 87.4–148.7 s
   after (`docs/t41-results/per-task.csv`).
2. **A takeover is a `task_resumed` in region B** (or with `previousRegion` different from the
   event's region). Region A's own recovery job can resume a task that waited more than 90 s in
   A's queue (seen in C-S1-3 attempt 1, v1-21); that is starvation, not failover, even when the
   event carries the failure ID. The lease epoch is not a takeover counter (Ram §1.5.4).
3. **Failover time comes only from the probe** (first failed probe to first answer from B). A
   run without a probe has no failover time, and that is reported as unknown.
4. **Unknown is never zero.** Missing logs, probes or audits make a metric unknown or a lower
   bound, never 0 (`docs/metrics.md`).
5. **Every run is reported, valid or not, with its reason.** Invalid grid runs so far:
   C-S1-3 attempt 1 (the failure script was killed before blocking A) and C-S1-4
   (`s1-c-89ce141c4dc8`: a clean takeover, invalid because the operator's failure and cleanup
   records reached the controller after its windows; re-imported offline for its metrics).
6. **Releases and topology are named per run.** Grid runs: v1.0 (`0936ca4`). Credited runs:
   setup C r4/r5 on 2880363, setup B S2/S3 on 9b96fca, setup B S1 on fcbdd4d (served by A from
   18:01Z Nov 24; the runs were 18:13–18:40Z; 9b96fca was built at 18:50Z). Setup A runs with 4 instances in A and 4 tickets per S1 run; setups B and
   C with 2 instances and 5 tickets. Compare per task, and say so.
7. **Durability results use the stub model.** The Bedrock check is reported on its own
   (`docs/report-architecture-method.md` §2.7).

## What is still missing
- [ ] Grid runs: setup C (in progress tonight), setup A (tomorrow morning), with Ram's or Kamel's audit per run.
- [ ] T53 tables (median, min, max, count per metric, setup and scenario) and 3–4 charts, from one command.
- [ ] Failover time per setup from the probes.
- [ ] Grid cost per task (setup A at 4 instances: $0.174/h, not $0.119).
- [ ] Section 1, written last.
- [ ] Deck updated to the payments and EC2 design (T57), first rehearsal outline.
