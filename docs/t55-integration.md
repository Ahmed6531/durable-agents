# Session 5: consume T53 results

Use `docs/t53-results/results.json` as the portable offline example. Generate a new
file for incoming evidence with the command in `docs/t53.md`. Validate against
`docs/t53-results.schema.json`. This review retains `t53.results.v1`; additive fields
`evidenceCutoff`, `taskTotals` and stratum `cohortId` are now part of its reviewed,
pre-consumer contract. Snapshot outcomes now populate terminal components only.

1. Read `schemaVersion`, `status`, `evidenceCutoff` and `limitations` first. The producer
   currently emits `preliminary`; `final` is reserved for independently accepted future
   results. A saved file does not show the active controller or running probe state.
2. Use `cells` (A/B/C × S1/S2/S3) for coverage. A/S2 has `applicable:false` and zero
   executable slots. `completed` includes historical `credited`; `validLive` is new
   valid slots. `invalid`/`incomplete`/`attempts` count attempts, not distinct slots.
3. Each `metrics[metric][component]` provides units, denominator, observation level,
   coverage and precomputed `strata` median/minimum/maximum/n/runCount. Empty strata
   mean unavailable. Use the evidence classification, release, workload and cohort ID
   in labels; never combine strata in the dashboard. `cohort` supplies exact conditions.
4. `n` counts the labeled observation unit (run, failure window or task/failure window).
   `coverage` counts distinct runs. Several task bounds in one run are clustered,
   not independent experiments. `observedRuns` includes bounds/inference/partial evidence;
   `exactRuns` covers exact components. Neither count certifies the whole run's audit.
5. `taskTotals` supplies **already calculated** descriptive pooled task counts/rates,
   separately for `deadline` and `terminal`, with run IDs and denominators. A missing
   rate is null even though numerator/denominator counters initialize at 0/0. The
   pooled rate weights tasks; median run percentages weight runs. It is not a causal
   comparison across mixed releases/workloads. Do not recalculate either rate.
6. Preserve separate components: DONE versus correct; deadline versus eventual terminal;
   iterations versus redo seconds; tool attempts versus physical writes/effects versus
   observed money-key audits; accepted-task versus correct-task cost. Bounds, inference,
   partial estimates and billing must remain explicitly labeled. Observed zero is a
   valid point, never proof of impossible duplicates or transient consistency.
7. For drill-down, use `slots[].attempts`, `runs[].included/status`, `auditStatus`,
   `auditCoverage`, original metric/checker/audit objects and source keys. An audit
   finding remains a finding even when duplicate component coverage is complete.
   `sources` maps keys to paths and full SHA-256. Raw AWS exports are not needed by UI.

Existing dashboard/T41/T47 interfaces remain unchanged. T55's UI, playback and live
monitoring are Session 5 work; this change implements none of them.
