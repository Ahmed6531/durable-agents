# Portable T53 derived evidence

This directory contains only derived calculator outputs, offline auditor results, outcome-checker outputs, cost estimates and a reconciled evidence index. It does not contain raw DynamoDB exports, CloudWatch logs, credentials or ZIP archives. `provenance.json` records SHA-256 hashes of the two supplied archives and relevant raw files by run. The original sources and the full reconciliation remain in the local evidence archive.

Reproduce with Python development requirements and base R:

```
python -m experiments.aggregate --input docs/t53-evidence --input docs/t53-final-evidence --output results/t53-final-reproduced
```

The index represents agreed omitted slots explicitly; status `final` describes the frozen snapshot, not peer approval or issue acceptance. Raw worker/event processing was recalculated through `experiments.metrics` from the archived `events.jsonl`/probe/config files; run-level audit and outcome artifacts were independently regenerated with `scripts.audit_run` and `scripts.check_outcomes` using the read-only `ExportStore` adapter. Cost records use unmerged PR #141's partial estimates and do not substitute AWS billing; B uses an inferred end and assumed standby interval, not a verified upper bound. Source and measurement limitations accompany every table.
