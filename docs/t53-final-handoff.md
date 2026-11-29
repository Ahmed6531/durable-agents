# T53 final evidence snapshot — team handoff

This frozen results snapshot is ready for Ahmed and Ram's review. `final` describes the evidence cutoff and is not approval, issue closure, or a claim of complete measurements. The companion tables and figures are in `docs/t53-final-results/`; the portable derived inputs and source hashes are in `docs/t53-final-evidence/`. Raw exports remain outside Git. The 17 individually listed run prefixes in [the reset decision](t53-reset-readiness.md) are safe to clear with the documented limitations; broader resets and teardown are not cleared.

## Grid and outcomes

| Setup | S1 | S2 | S3 | Counted |
|---|---:|---:|---:|---:|
| A | 5/5 | N/A | 1/3 | 6/8 |
| B | 5/5 | 3/3 | 3/3 | 11/11 |
| C | 5/5 | 3/3 | 3/3 | 11/11 |

Of 30 originally planned slots, 28 are valid or credited, two were intentionally cut and none remain scheduled. Each A run accepted four tasks, including A/S3; B/C credits or runs used five. Terminal evidence supports 134/134 correct: A 24/24, B 55/55 and C 55/55. This combines 69/69 independently rechecked from the 15 new runs with 65/65 from historical reports and C/S1 archived records. PR #141 supplies five saved terminal META summaries for each B run, but complete historical B raw packets and individual outcome proofs were not found locally; their credits and correctness also rely on the contemporaneous report. Deadline correctness is separately observed for the 69 new tasks; no historic deadline result is inferred. B/S2 and B/S3 had four tasks that had not executed in A and began in B, so terminal completion must not be confused with a regional takeover.

## Timing

Probe failover is first failed probe start to first successful B response completion, in seconds per failure window. Final run-weighted medians [min–max]: A/S1 156.634 [149.291–179.152], n=5; A/S3 52.468 [52.468–52.468], n=1; C/S1 91.423 [91.014–94.008], n=3 (two historical credits lack probes); C/S2 92.770 [66.890–100.039], n=3; C/S3 92.562 [33.638–104.594], n=3. Historical B probe coverage is missing.

Task recovery is confirmation of A's failure to the runner's first observation of DONE, not the exact server completion instant. Task-weighted medians [min–max], with task observations clustered within runs: A/S1 156.909 [149.549–179.234], 18 tasks/5 runs; A/S3 136.904 [80.509–138.547], 4/1; C/S1 114.761 [87.851–151.115], 15/3; C/S2 95.186 [65.046–116.872], 15/3; C/S3 105.548 [91.814–172.346], 14/3. Two A/S1 task measurements lack verified qualifying regional resumes; one C/S3 task finished before failure and is excluded from post-failure statistics. Historical C/S1 grouped observations give upper bounds 126.814610 and 151.866518 s for two runs. The per-task table repeats each grouped bound for five tasks; it does not represent ten independent timings. B recovery timing is unavailable.

Ram's 87–117 s and 88–148 s for historical C/S1 are failure confirmation to task **resume**; 126.8–151.9 s are confirmation to grouped **DONE observation** upper bounds. They use different endpoints. See [timing-slide notes](t53-final-timing.md).

## Correctness, work, audits and cost

The existing calculator cannot establish complete pre-failure work-lost totals for any official cell from the supplied attempt audit coverage; unknown is not zero. No comparable resumed model-decision pairs support a divergence rate. In the 15 new official runs, an offline re-run of the existing auditor and outcome checker on both regional exports and worker logs reproduces 69/69 correct and 159 observed money executions (60 A, 99 C), zero duplicate money keys, zero stale actions, no missing records and no final replica divergence. Setup A's missing-intermediate-intent flags are expected under its disabled intermediate checkpointing; they do not themselves establish an unintended execution skip. Matching final replicas do not rule out transient divergence, and lost logs plus replication can hide physical execution duplicates.

The Q&A's 279 money executions covers 26 exported runs, including invalid and supplementary attempts: 22 supplied audits yield 236 and offline audits of four other exports yield 43. It is not the 15-run official-grid total. Adding 143 pre-grid executions gives the reported 422, but those 143 include the 11 B historical credits and two historical C credits: avoid summing 422 with those slots again. The previously cited 198 figure was not located in the current Q&A and its scope remains unverified.

The later unmerged PR #141 reports partial infrastructure estimates of A **$0.0053/task** (6 runs, 24 tasks), B **$0.0025/task** (11, 55) and C **$0.0040/task** (11, 55). Its 28 saved cost rows were independently repriced and matched. B's end is inferred from the latest saved META `updatedAt` plus 108 seconds and B is assumed up for that entire inferred window. Neither the actual A-restoration time nor B's actual running interval is established; this is a scenario estimate, not a guaranteed upper bound. For A, the B scale-down request is used as a proxy for actual stop. The previous PR #129 estimates were A $0.0046 and nine new C runs $0.0039; the earlier A script silently omitted the cold B interval because its required stop event was absent. These estimates exclude per-request/model/tool and other usage and are not billed per-task cost. A's four A instances serving four tasks and C's 2A+1B serving five, plus B's historical pacing, limit comparisons.

## Pre-failure observations

In the official C/S3 retry `s3-c-0169a718dbf1`, v1-29 resumed in B at 21:05:06.034800Z, 181.0652 s before the 21:08:07.100Z failure confirmation, after prior A execution; failureId was null. Its four other B resumes occurred after confirmation. The run remains valid, but that early task is excluded from post-failure recovery summaries. The other valid C/S3 retries and A/S3 show no earlier B resumes in the retained worker events.

In supplementary `s3-c-ffde9b1cf8fa`, v1-21 recovery started 16:50:27.937748Z, resumed in B 16:50:28.009622Z, injection began 16:52:29.918182Z, and failure was confirmed 16:52:41.306273Z. B resumed 133.296651 s before confirmation, with preceding A execution and null failureId. It is supplementary and excluded from official statistics. No later stale attempt by A for this task was observed. The supplementary first C/S3 case demonstrates same-region fencing separately. Supplementary C/S1 runs `s1-c-89ce141c4dc8` and `s1-c-42650706339e` yielded independently observed failover of 95.864846 and 97.743612 s, five A-to-B resumes and 5/5 correct outcomes each; neither is counted in the official grid. The two probe endpoint subtractions were rechecked against the retained CSVs in this review.

## Session 6.3

T55 should load `docs/t53-final-results/results.json` through the v1 schema, display `omitted` and missing coverage, and retain polling/estimate labels. The additive optional counts `omitted` and slot `omission` fields require T55 compatibility review; do not infer pending from `planned - completed`. Select the existing genuine offline replay and verify it visually, with the live display and fallback before the 18:30 Lebanon-time demo. No T55 implementation was changed here.
