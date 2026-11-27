# Session 4 — Prompt 1 implementation checkpoint

This records the Prompt 1 state. The independent review found and corrected issues
in that implementation; see [the Prompt 2 review report](t53-review.md) for current
behavior, test counts, delivery and acceptance limits. In particular, snapshot-only
outcomes no longer populate original-deadline completion components.

**T53 software implementation completed for independent review. Preliminary results
generated. Final experimental results and final T53 acceptance remain pending.**
Issue #53 remains open. No commit, push or PR was created.

## 1. Authoritative requirements

Issue #53 delegates its definition of done to the 10-Day Execution Plan, Day 8:
median/minimum/maximum/count tables per metric/setup/scenario, 3–4 comparison charts,
saved evidence for every number and one-command teammate regeneration. T11's
`docs/metrics.md` governs scientific definitions. The frozen T48 grid/PR #127 governs
30 slots, 13 credits and 17 remaining runs. T55 is separate. This session deliberately
implements the software without executing the plan's live reruns.

Read the plan, backlog, issue #53, T11/T20/T41/T47/T48 sources and artifacts, datasets,
dashboard, report drafts/correctness audit and merged PRs #115/#118/#121/#122/#127.
`docs/t53.md` records their role and the complete input/output contract.

## 2. Existing functionality reused

- Existing calculator measurement JSON, status conventions and strict finite JSON reader.
- T47 approved-grid loader, actual T48 ledger/attempt/credit records and run packets.
- Existing outcome-checker, audit and cost-allocation output schemas.
- Independent T41 verified JSON, snapshot calculator results, archive hashes and worksheets.
- Base R charting pattern from `experiments/t41_charts.R`; no new dependency.

The calculator, runner, batch summary, T41 scripts and dashboard are unchanged.
Raw event calculation stays in the existing calculator/import workflow.

## 3. New functionality

Offline manifest/ledger ingestion, identity/denominator/conflict validation, persistent
attempt history in derived results, metric-component normalization, evidence-class and
cohort statistics, per-component coverage, readable Markdown/full-precision CSV tables,
four PNG/PDF charts, SHA-256 source inventory, deterministic results JSON for T55,
one-command CLI/Make target and targeted scientific-integrity tests.

Unknown model mode cannot silently default to stub. Bedrock and synthetic records are
excluded with a notice. Demo/non-grid records cannot fill official slots. Explicitly
invalid evidence takes precedence over an older/incomplete ledger classification.

## 4. File inventory

| File | Change |
| --- | --- |
| `experiments/aggregate.py` | New offline ingestion, aggregation and output CLI |
| `experiments/t53_charts.R` | New four-chart base-R generator |
| `tests/test_aggregate.py` | New targeted regressions and real committed-evidence integration |
| `docs/t53-evidence/evidence.json` | New sourced historical index and attributed invalid-attempt decision |
| `docs/t53-results.schema.json` | New structural T55 JSON Schema |
| `docs/t53.md` | New reproducibility/method/input/dashboard contract |
| `docs/t53-session4-report.md` | This review handoff |
| `Makefile` | Added `results` target and input/output overrides |

Ignored local files: two generated result directories, an extra archive-reference input
manifest, verification/test logs and an isolated Python environment. No raw experiment,
active probe, controller ledger, frozen config, deployment or original-checkout file was
changed. Original checkout remains on `mi-day7-grid` with clean Git status.

## 5. Aggregation methodology

Median/min/max/n are computed within setup/scenario/release/actual accepted task count/
model/dataset/topology/protocol/evidence-class strata. Unknown values remain null.
Bounds, censoring, partial evidence, inference, measured values, audit observations and
estimates have separate strata. No pooled estimates or invented observations fill gaps.

Observations have explicit identities (run, failure window, task/failure window).
Run IDs merge once; conflicting overlapping evidence fails. Historical summaries and
individual T41 audits reconcile without adding a second correctness sample. Original
measurement/audit/checker/independent objects remain in JSON. Coverage counts unique runs;
`n` can count multiple task/failure observations from one clustered run.

## 6. Definitions and denominators

All seven existing calculator metrics/components are retained. Failover is first failed
probe to first B success; recovery is failure confirmation to DONE. Iterations and redo
seconds stay separate. Deadline DONE and verified-correct percentages are separate;
`terminal_*` components describe historical terminal audits without claiming original
deadline coverage. Duplicate attempts/outbox writes/physical effects and Ram's observed
money-key duplicates stay separate. Divergence uses comparable resumed decisions only.
Cost divides by actual accepted tasks or verified-correct completions, with undefined
zero-correct denominators retained. Partial reference budgets are not billing.

A/S1 plans four tickets (v1-38 excluded), A/S3 five, B/C five. Actual task counts come
from accepted evidence. No unrequested normalized work-loss comparison is added.
Historical topology/release/S3-delay differences and incomplete audit coverage remain
visible. `docs/t53.md` gives the full component/denominator mapping.

## 7. Historical evidence ingested

All 13 approved credits: C/S1 c-s1-r4/r5; B/S1 s1-r2…r6; B/S2 s2-r1…r3;
B/S3 s3-r2…r4. Ram's merged report supports B 55/55 plus C 10/10 terminal correctness,
143 observed money executions and zero observed money duplicate keys, with its blind
spot retained. B/S1 lacks the later history checks. No exact historical B recovery times
are invented from inferred takeover evidence.

Tracked T41 verification/calculator results are sufficient for portable regeneration.
A second integration additionally read the already-retained private T41 outcome-checker,
table/history audit and independent worksheets, including their partial cost references.
No AWS calls or new exports were needed. Demo 1 and model-capability results remain
outside the official durability aggregates.

## 8. Current measurement coverage

| Evidence | Coverage among 13 completed/credited runs |
| --- | --- |
| Terminal DONE and independently audited correctness | 13 runs, 65/65 correct; distinct from original deadline rates |
| C/S1 snapshot completion/correctness | 2 runs, 10/10; original snapshot-analysis marker retained |
| Probe-defined failover | 0 runs; no genuine C/S1 historical probe |
| Exact task recovery | 0 runs |
| Recovery upper bounds | 2 runs / 10 task observations; clustered grouped observations |
| Complete work-lost iteration/time totals | 0 runs |
| Observed money duplicate-key audits | 13 runs; zero observed, incomplete physical audit |
| Complete physical side-effect duplicate counts | 0 runs |
| Comparable resumed-model divergence | 0 runs |
| Complete cost per task / billed per-run allocations | 0 runs |
| Partial nominal-C cost estimates with private worksheets | 2 runs; estimates only |

Planning: 30 planned, 13 credited/completed, 17 pending, 0 newly completed live runs.
One known invalid attempt remains visible under C-S1-3; that slot is pending.
A valid new-ID retry completes one slot while preserving the invalid predecessor.

## 9. Generated tables and charts

Portable tracked-history output: `results/t53-preliminary/`.
Output including retained private worksheets: `results/t53-with-archived-evidence/`.
Both contain 27 files: marker, README, results JSON, eight CSV/Markdown table pairs,
and four PNG/PDF chart pairs.

Table stems: `coverage`, `failover_time_seconds`, `task_recovery_seconds`, `work_lost`,
`completion_percent`, `duplicate_executions`, `divergence_percent`, `cost_per_task_usd`.
Chart stems: `failover_time_seconds`, `work_lost`, `duplicate_executions`,
`cost_per_task_usd`. Charts were visually inspected, including the partial-cost chart.
Clipped labels were corrected; work-loss units have separate panels. Missing data have
no numeric point or zero bar. Markdown rounds to six significant digits; CSV/JSON retain
full precision. All tables were read and their populated strata/coverage inspected.

## 10. T55 schema

`results.json`, schema version `t53.results.v1`, exposes nine cells including A/S2
not-applicable; planned/credited/completed/pending/invalid counts; component statistics,
units, denominators, classification and coverage; all attempts, audit status and
limitations; retained source objects and SHA-256 provenance. Empty strata mean unavailable.
T55 reads precomputed statistics and must not pool classes or recalculate metrics.
`docs/t53-results.schema.json` defines the structure. No dashboard UI was implemented.

## 11. Exact regeneration command

With the project's development requirements and base R available, from this worktree:

```sh
python -m experiments.aggregate --input docs/t53-evidence --output results/t53-preliminary
```

Or `make results RESULTS_OUTPUT=results/t53-preliminary` in the activated environment.
Session 6, after preparing the copied export's relative-path evidence index:

```sh
python -m experiments.aggregate --input docs/t53-evidence --input results/t48-export --output results/t53-final-review
```

See `docs/t53.md` for the two-line export manifest, packet filenames, path mappings and
explicit-input examples. Outputs remain labeled preliminary until independent acceptance.

## 12. Verification

- Targeted T53: **25 passed** (`results/t53-targeted-tests.log`).
- Full Python with Moto: **656 passed, 47 skipped** (`results/t53-python-final-regression.log`).
- JavaScript: **19 passed** (`results/t53-javascript-tests.log`).
- Make/CLI both work. Both preliminary input workflows generated all deliverables.
- **27 output files byte-identical** on regeneration; **24 referenced source files unchanged**.
- Syntax compilation and `git diff --check` pass. Original checkout Git status is clean.

No dependency versions were changed. The original top-level environment initially
failed test collection because Moto was absent and Starlette was incompatible. A separate
Python 3.12 worktree environment reads the already-installed pinned development packages
through local symlinks; no installs, package downloads or original-environment changes
were performed. Moto uses fake credentials; no configured AWS backend was exercised.

Latest targeted tests include statistics, empty/single groups, invalid/retry history,
missing credits, overlapping/duplicate records, measured/inferred/bounded/censored data,
observed zero, A/S2, different task counts, cost/zero-correct denominators, pending slots,
partial/complete component audit coverage, malformed JSON/shapes, unknown model mode,
determinism, dashboard schema and existing calculator/ledger formats. Existing T41/T47
and JavaScript regressions are included. No JSON-Schema validator dependency was installed; structural contract assertions run
with the standard library.

## 13. Independently checked calculations

Checked against the retained raw accepted manifests, terminal rows, original operator
events and grouped-DONE log headings, separately from the aggregation functions:

- c-s1-r4: 1795726040.0 − 1795725913.185390 = **126.814610 s upper bound**.
- c-s1-r5: 1795729065.0 − 1795728913.133482 = **151.866518 s upper bound**.
- Median of the upper-bound observations: (126.814610 + 151.866518) / 2 =
  **139.340564 s**. Ten task-bound observations, two independent runs; not median exact recovery.
- Each raw accepted manifest has five tasks, each replica has five DONE META records,
  and regional record sets agree. Historical report total: 11×5 + 2×5 = **65 correct
  terminal outcomes**, and 13×11 = **143 observed money executions**. B outcomes are
  sourced from Ram's independent report; no new raw B audit is claimed.
- Independent nominal-C reference formula: 0.146 × (grouped DONE epoch − earliest
  accepted createdAt/1000) / 3600 / 5. Results **$0.002099171777777778** and
  **$0.002306702666666667** per accepted task. Median **$0.002202937222222222**;
  these remain partial fixed-topology estimates, never actual run bills.
- 30 − 13 = **17 pending slots**. The invalid attempt does not reduce this number.

Arithmetic/source check record: `results/t53-independent-checks.json`.
Regeneration/source protection record: `results/t53-verification.json`.

## 14. Limits and dependencies

Ahmed's completed ledger/export and remaining live results are pending. Historical C/S1
has no genuine probe; B recovery/takeover evidence is inferred with no supplied numeric
recovery duration. Full attempt/executor/paired-decision/cost evidence remains missing.
Terminal correctness, zero observed duplicates and final replica agreement do not prove
deadline correctness, impossibility of duplicates or absence of transient divergence.
Historical and frozen releases/topologies/workloads differ. Final comparisons require
Session 6 import, regeneration and independent validation. No final scientific acceptance
is claimed. The known invalidity decision is attributed to the Session 4 user handoff.

## 15. Worktree and branch

Worktree: `../durable-agents-mi-day8-t53` (sibling of original checkout).
Branch: `mi-day8-t53`, created from fetched `origin/main` at **4e2b8f5** (PR #127 merged).
All implementation changes remain uncommitted. Original checkout branch was never
switched. No active probe, controller run, task submission, failure/restoration/reset,
AWS authentication, deployment, issue closure, commit, push or PR operation occurred.

## 16. Readiness for Prompt 2

Ready for Session 4 Prompt 2's independent code/evidence review, corrections and delivery.
Review the small set of new files, source classifications/denominators, generated
artifacts and test logs. The software is ready to import a completed portable grid export;
preliminary outputs are available now. Final grid evidence and T53 acceptance remain
pending Session 6. T55 remains Session 5 work.
