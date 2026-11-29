# Final T53 comparisons

Evidence cutoff (not live controller state):

```json
{
  "liveControllerState": "not_observed",
  "inputs": [
    {
      "source": "docs/t53-evidence/evidence.json#614a76c0bd41",
      "asOf": "2026-11-27",
      "scope": "13 approved historical credits and the invalid C-S1-3 attempt s1-c-1b96d537a292, as supplied in Session 4 Prompt 1. This is not the current controller ledger. C-S1-4 s1-c-89ce141c4dc8 has a separate running probe; no final outcome is included."
    },
    {
      "source": "docs/t53-final-evidence/evidence.json#66221532d205",
      "asOf": "2026-11-29",
      "scope": "Report \u00a76 slot map reconciled against three controller ledgers. Derived calculator, checker and audit outputs; raw exports remain private."
    }
  ]
}
```

Final evidence snapshot; peer review and issue acceptance remain pending. Missing measurements remain missing.

Credits are completed planning slots, not complete metric coverage. Pending measurements are null.

Statistics are separated by release, workload, model and evidence class; unknown releases are not assumed equal.

The final A/S1 and A/S3 runs accepted four tickets; B/C use five. Absolute work totals differ in workload/capacity.

Measured task recovery ends at the runner’s first DONE observation after polling, not an exact server completion timestamp. Historical grouped DONE times are upper bounds; takeover inference is not measured recovery.

Historical terminal correctness does not establish completion by a runner deadline.

Zero observed money duplicates and equal final replicas do not prove physical exactly-once execution or no transient divergence.

Cost allocations are estimates unless explicitly supported as billing; partial estimates exclude unallocated services.

Each metric has CSV and Markdown tables. results.json is the T55 contract. n counts observations at the stated level; runs counts unique source runs. Coverage is observed/credited-or-valid completed slots, including partial/bounded observations; exactRuns counts runs with at least one measured observation, not complete per-task coverage. Stratum statistics describe only that evidence class, never estimates of missing exact observations. Run statistics are not pooled across A/B/C or incompatible cohorts. Separate taskTotals describe task-weighted populations, not causal comparisons. Missing and pending have no numeric value.

- completion_percent/correct_percent: 13 completed slots lack observations; see per-class coverage
- divergence_percent/percent: 28 completed slots lack observations; see per-class coverage
- duplicate_executions/side_effects: 28 completed slots lack observations; see per-class coverage
- failover_time_seconds/seconds: 13 completed slots lack observations; see per-class coverage
- s1-a-6b93daf9d8ff: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.
- s1-c-00dc4858b00e: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.
- s1-c-1b96d537a292: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.; User Session 4 Prompt 1: Kamel declared invalid; A never went down; failure script interrupted. Retry must use a new runId.
- s1-c-42650706339e: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.
- s1-c-85d0fed7d181: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.
- s1-c-89ce141c4dc8: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.
- s1-c-948d3b6cca38: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.
- s3-c-ad59d42b54ae: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.
- s3-c-eefe4fcedd84: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.
- s3-c-ffde9b1cf8fa: invalid attempt excluded: Excluded by controller ledger; original attempt and reasons are retained in the archived ledger.
- task_recovery_seconds/seconds: 11 completed slots lack observations; see per-class coverage
- work_lost/iterations: 28 completed slots lack observations; see per-class coverage
