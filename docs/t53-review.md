# Session 4 Prompt 2 — independent review and delivery

What this change does: It aggregates saved experiment evidence into reproducible
comparison tables, charts and a T55 results file. It keeps scientific measurements,
evidence limits and official slot validity separate. Software delivery is complete;
final grid integration and experimental acceptance remain pending.

## 1–3. Independent findings and corrections

The review read the actual implementation, inputs, authoritative plan/issue #53,
T11/T20/T41/T47/T48 code, merged correctness report and generated outputs. It did not
accept the Prompt 1 report or passing tests as proof. Thirteen new regression cases
failed against the original implementation before correction; further boundary,
capture, idempotence and rendering checks were then added. Expected load is one
analyst regenerating a 30-slot experiment, not a concurrent live controller.

**Must fix — all resolved:**

1. **Snapshot outcomes appeared as deadline completion** (`experiments/aggregate.py:observations`).
   What this is: T41 has terminal snapshots, not original runner deadline events.
   Problem: `snapshot_verified` observations populated deadline `done_percent` and
   `correct_percent`. Fix: only terminal components receive them; original objects
   remain available. If left: 10 terminal outcomes would falsely appear deadline-verified.
2. **Planned tickets were treated as accepted tasks** (`Evidence.ledger`).
   What this is: T47 writes its planned manifest before submission. Problem: a rejected
   ticket made the accepted count conflict or inflated the denominator. Fix: read
   accepted IDs from original `run_started`; retain planned IDs separately, reconcile
   config/client/ledger identities and keep actual accepted counts. If left: partial
   submission packets could fail import or produce the wrong rate/cost denominator.
3. **Contradictory numeric evidence could become valid statistics** (`observations`).
   What this is: measurement containers have explicit statuses and denominators.
   Problem: unknown recovery values became measured; correct counts could exceed DONE;
   fractional iteration counts, zero-comparable divergence or inconsistent costs passed.
   Fix: reject those contradictions and unsupported shapes/versions, preserve numeric
   zero, enforce count/rate/cost consistency and billing-versus-estimate identity.
   If left: malformed evidence could produce apparently exact report numbers.
4. **Audit findings could disappear** (`observations`, `aggregate`).
   What this is: duplicate coverage and audit verdict are independent. Problem: complete
   duplicate coverage overwrote findings; ownership/unfinished findings were missed;
   complete individual components under a partial parent were marked unknown. Fix:
   keep findings, inspect the actual report fields and derive coverage per component
   using the calculator's component semantics. If left: an ownership failure could
   look like a completed clean audit, or known components could be hidden.
5. **No pooled task rates or evidence cutoff** (`task_totals`, `aggregate`).
   What this is: run medians and task-weighted ratios answer different questions.
   Problem: the original output had only run statistics and no explicit snapshot scope.
   Fix: add separate descriptive deadline/terminal task totals with denominators/run IDs,
   and declared source cutoff with `liveControllerState: not_observed`. If left:
   readers could average unequal workloads or mistake archived counts for tonight's grid.
6. **Controller exports required unnecessary restructuring and weak identity checks**
   (`Evidence.ledger`, `main`). What this is: T47 already produces a ledger plus run
   folders and can produce scoped C/A exports. Problem: a wrapper was required, scoped
   exports were rejected, and duplicate slots/config mismatches/status contradictions
   were not consistently detected. Fix: read actual full/scoped exports directly;
   retain the authoritative 30-slot plan, reject foreign/duplicate slots and conflicting
   identities/statuses, preserve attempt order and invalid calculator diagnostics.
   If left: tomorrow's legitimate export could fail, or contradictory records could count.
7. **Overlapping imports changed provenance output** (`aggregate`).
   What this is: one run may arrive through repeated indexes. Problem: source references
   could duplicate/reorder even though the numeric sample was deduplicated. Fix:
   canonicalize source/limitation lists and test full result idempotence. If left:
   duplicate imports would produce inconsistent reproducibility artifacts.
8. **Cohort notes broke Markdown tables** (`write_outputs`, `t53_charts.R`).
   What this is: different dataset/topology/protocol cohorts need separate rows.
   Problem: paragraphs inserted between rows broke the table, while plot labels did
   not identify differing conditions. Fix: put condition notes after the table, identify
   cohorts in CSV/JSON/chart labels and size plot margins from actual labels. If left:
   future grid tables/charts would be hard to read or ambiguous.
9. **Capture could mix probe clients or lose useful partial observations**
   (`docs/t53-capture.md`; existing importer/calculator unchanged).
   What this is: independent and internal probes observe different client paths;
   the importer conservatively suppresses numeric results on packet-level failures.
   Problem: naively combining clients invents an interval; relying only on strict
   import results can hide a useful interval from an invalid/partial packet. Fix:
   select one client stream, retain every original, and preserve a separate existing
   calculator output alongside the stricter verdict. If left: partial evidence might
   be lost or cross-client observations misrepresented. Neither output promotes slot validity.

No competing calculator, live collector or T55 UI was added. Existing calculator,
runner, runtime, approved grid, datasets and deployment remain unchanged.

## 4. Independently verified calculations

Reconstructed C outcomes from the raw accepted manifests, checkpoint histories and
outbox arguments against `data/s1-long5.jsonl`, without aggregation/calculator/worksheet
helpers. Both regional record sets agree (88 each) and each run has 5 correct DONE tasks.
Read original failure-log timestamps and grouped DONE headings directly:

| Check | Independently calculated result |
| --- | --- |
| c-s1-r4 upper bound | 1795726040.0 − 1795725913.185390 = 126.814610 seconds |
| c-s1-r5 upper bound | 1795729065.0 − 1795728913.133482 = 151.866518 seconds |
| Bound median/min/max | 139.340564 / 126.814610 / 151.866518 seconds |
| Bound sample units | 10 task-bound observations clustered in 2 runs; not exact recovery |
| Partial reference cost/task, r4/r5 | $0.002099171777777778 / $0.002306702666666667 |
| Partial cost median | $0.002202937222222222; estimate, not billing |
| Different-workload check | 3/4 and 5/5: task-weighted 8/9 = 88.888889%; median run rate = 87.5% |

Cost was recomputed as 0.146 × (grouped DONE time − earliest accepted createdAt/1000)
/ 3600 / actual accepted count. Full coverage remains unavailable. The unequal-workload
example is an isolated test fixture, never a report measurement.

Ram's merged report independently supports the disjoint 11 B runs (55/55), while C's
two archive-backed runs support 10/10. The union is exactly the 13 approved credit IDs:
65/65 **terminal** outcomes, counted once. Demo 1 is excluded. No raw B re-audit is
claimed. No original-deadline rate follows from those terminal results.

## 5–6. Verification and reproducibility

- T53 targeted: **48 passed**.
- T41/T47/grid/metrics/probe/events/dashboard compatibility: **234 passed**.
- Full Python, with Moto enabled: **679 passed, 47 skipped**.
- Full JavaScript: **19 passed**.
- Syntax/whitespace checks pass. Review logs are retained under ignored `results/t53-review/`.

Schema validation used the actual Draft 2020-12 validator, including malformed-result
negative cases. No runtime dependency was added: the validator was available from a
local cached Python package. R uses base graphics; actual PDF pages were rendered with
macOS Quick Look and inspected, in addition to PNG checks. Earlier environment and
pre-fix failures are retained in ignored review logs rather than hidden.

Each of the three output directories regenerated twice with **all 27 files byte-identical**: tracked-history reproduction, private-worksheet integration and portable saved example. **25 input files including the frozen grid** and **59 protected archive/worksheet files** remain byte-identical. Three generated results files pass the full JSON Schema; nine malformed-result variants are rejected.

The original checkout remains clean on `mi-day7-grid`. No command wrote to an active
probe, live ledger, raw archive, deployment or application resource. Tests used local
fixtures/in-memory/Moto and fake credentials. No AWS login or live capture was performed.
The review additionally executes the documented capture snippet and existing importer/
calculator on isolated evidence with overlapping probe segments and incomplete outcomes.

## 7. Saved deliverables

[Portable example and all tables/charts](t53-results/README.md): `docs/t53-results/`.
There are eight Markdown/CSV table pairs, four PNG/PDF chart pairs, results JSON, README
and the regeneration marker (27 files). PNG/PDF stems are `failover_time_seconds`,
`work_lost`, `duplicate_executions` and `cost_per_task_usd`.

Local reproductions are `results/t53-preliminary/` and
`results/t53-with-archived-evidence/`; the latter also imports retained private worksheets
and their two partial cost references. Raw exports/private worksheets/test artifacts are
excluded from delivery. Every populated table stratum and all four rendered charts were
inspected. Missing data have no plotted point; observed money-key zeros remain labeled
observations with their blind spot. Work-loss units have separate panels.

## 8. Evidence coverage and limitations

The archived cutoff covers 30 planned slots, 13 credits/completed slots, 17 pending
slots and one invalid C-S1-3 attempt. It does **not** reflect the active controller.
C-S1-4 `s1-c-89ce141c4dc8` has no assumed final outcome. C continues tonight and A's
eight runs are scheduled tomorrow morning, per the user's handoff, not a live query.

Terminal correctness covers 13 runs/65 tasks; original deadline outcome coverage is
unavailable for these historical runs. Recovery has 10 upper-bound observations in two
runs, zero exact durations. Probe-defined historical failover, complete work loss,
physical effect counts, comparable resumed-model divergence and full per-run cost remain
unavailable. All 13 money-key audits report zero observed duplicate keys, with the audit
blind spot retained. Private worksheets add two partial reference estimates only.

A/S2 is not applicable. A/S1 plans four tickets, A/S3 and B/C five; actual accepted
counts govern denominators. Historical releases/topologies/S3 pacing differ and are
not pooled as performance evidence. Post-confirmation replays are not total work lost.
Snapshot agreement is not transient consistency; zero observed is not impossibility.
Bedrock model-capability results are excluded from stub durability aggregates.

## 9. Exact final regeneration command

After receiving the copied complete or scoped controller exports:

```sh
python -m experiments.aggregate --input docs/t53-evidence --input results/t48-export --output results/t53-final-review
```

`results/t48-export/` can directly contain `grid-ledger.json` and `runs/<runId>/`.
For separately copied C/A scopes, repeat `--input` with each export directory. No
manual reshaping is required. Conflicting snapshots/validity decisions require review.
The output remains preliminary until independent final experimental acceptance.

Portable example reproduction:

```sh
python -m experiments.aggregate --input docs/t53-evidence --output docs/t53-results
```

The Make equivalent is `make results RESULTS_OUTPUT=docs/t53-results` in the activated
project environment. Both require Rscript; no new R packages.

## 10–11. Before-reset capture and required evidence

Follow [the exact verified offline procedure](t53-capture.md). Ahmed supplies the entire
finished run folder, matching ledger/slot, original accepted IDs/boundaries, config and
dataset, both worker streams/export provenance, failure/restoration logs and exit states,
checker output, task/outbox observations, both replica exports and Ram's audit/samples.
Attach preserved matching external CSV segments from their separate owner; do not touch
an active file. Retain cost allocations/usage/coverage if available.

The guide generates the existing import manifest, runs `experiments.run_experiment
--import-run`, preserves a separate `experiments.metrics` output and explains incomplete/
invalid diagnostics. It neither repairs evidence nor promotes a slot based on calculator
flags. Confirm actual run/slot/failure IDs, accepted N, saved hashes, coverage gaps and
Ram's preservation/audit verdict before Kamel's reset decision. A capture confirmation
is not certification that all metrics are exact. Missing reset-sensitive evidence must
be reported before reset. No live capture or reset was executed in this review.

## 12. T55 readiness

[Session 5 integration guide](t55-integration.md) specifies the reviewed
`t53.results.v1` contract. T55 directly consumes precomputed cell/stratum statistics,
separate task totals, units/denominators, cutoff/status, audit coverage, limitations and
source hashes. No scientific recalculation or pooling belongs in the UI. The schema now
strictly checks actual component shapes/types; additive cutoff/task-total/cohort fields
and the terminal-only snapshot correction are documented before any T55 consumer exists.
T55 itself is not implemented.

## 13. Issue #11

[Issue #11](https://github.com/Ahmed6531/durable-agents/issues/11) is closed as completed
with Ahmed's explicit authorization. [The acceptance comment](https://github.com/Ahmed6531/durable-agents/issues/11#issuecomment-7226592007)
references merged #66/#79, four peer approvals and the fresh local FastAPI/probe test.
Old unchecked draft boxes do not erase the actual merged PR approvals. This closes the
T11 contract/local-tooling scope, not T41/T53/T55 experimental acceptance. No other issue
was closed by this work.

## 14. Delivery

Branch/worktree: `mi-day8-t53`, sibling `durable-agents-mi-day8-t53`, based on fetched
main `4e2b8f5`. Relevant code/tests/docs and portable derived evidence are committed and
pushed; the final response supplies the exact commit and main-targeting PR URL. No
merge or deployment is performed. PR wording references #53 without an automatic issue
closure directive. The original checkout branch was never switched.

## 15–16. Remaining dependencies and Session 5

Ready for T55 development against the validated saved contract. Ahmed's completed grid,
matching genuine probes, Ram's audits, missing metric coverage/cost allocations and final
independent regeneration/validation remain Session 6 dependencies. Two accepted C
external traces can address the separate T41 failover checks; their existence/outcomes
are not assumed here. T53 software delivery is complete; final results and acceptance
are pending.

Verdict: Ship.

Not checked: No active AWS/controller/probe state or live grid acceptance was inspected.
