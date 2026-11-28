# Preliminary T53 comparisons

Evidence cutoff (not live controller state):

```json
{
  "liveControllerState": "not_observed",
  "inputs": [
    {
      "source": "docs/t53-evidence/evidence.json#614a76c0bd41",
      "asOf": "2026-11-27",
      "scope": "13 approved historical credits and the invalid C-S1-3 attempt s1-c-1b96d537a292, as supplied in Session 4 Prompt 1. This is not the current controller ledger. C-S1-4 s1-c-89ce141c4dc8 has a separate running probe; no final outcome is included."
    }
  ]
}
```

Preliminary evidence; final grid import, independent validation and T53 acceptance pending.

Credits are completed planning slots, not complete metric coverage. Pending measurements are null.

Statistics are separated by release, workload, model and evidence class; unknown releases are not assumed equal.

A/S1 uses four tickets (excludes v1-38); A/S3 and B/C use five. Absolute work totals differ in workload/capacity.

Recovery bounds are not exact durations; historical takeover inference is not measured task recovery.

Historical terminal correctness does not establish completion by a runner deadline.

Zero observed money duplicates and equal final replicas do not prove physical exactly-once execution or no transient divergence.

Cost allocations are estimates unless explicitly supported as billing; partial estimates exclude unallocated services.

Each metric has CSV and Markdown tables. results.json is the T55 contract. n counts observations at the stated level; runs counts unique source runs. Coverage is observed/credited-or-valid completed slots, including partial/bounded observations; exactRuns is separate. Stratum statistics describe only that evidence class, never estimates of missing exact observations. Run statistics are not pooled across A/B/C or incompatible cohorts. Separate taskTotals describe task-weighted populations, not causal comparisons. Missing and pending have no numeric value.

- 17 experiment slots pending; no numeric results substituted
- completion_percent/correct_percent: 13 completed slots lack observations; see per-class coverage
- cost_per_task_usd/accepted_task: 13 completed slots lack observations; see per-class coverage
- divergence_percent/percent: 13 completed slots lack observations; see per-class coverage
- duplicate_executions/side_effects: 13 completed slots lack observations; see per-class coverage
- failover_time_seconds/seconds: 13 completed slots lack observations; see per-class coverage
- s1-c-1b96d537a292: invalid attempt excluded: User Session 4 Prompt 1: Kamel declared invalid; A never went down; failure script interrupted. Retry must use a new runId.
- task_recovery_seconds/seconds: 11 completed slots lack observations; see per-class coverage
- work_lost/iterations: 13 completed slots lack observations; see per-class coverage
