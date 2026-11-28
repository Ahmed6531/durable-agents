# PR #131 review corrections

## Review and root causes

Mazen's [review 6098056796](https://github.com/Ahmed6531/durable-agents/pull/131#pullrequestreview-6098056796)
contains two findings and no inline comments:

1. “Rule 2 (takeover = `region ≠ previousRegion`, `docs/report.md`) is not applied in code.”
   The calculator joined resume events by failure ID/time without verifying regional
   execution. A queue-starvation recovery in A could therefore move the regional replay
   boundary. Recovery-to-DONE also lacked a verified regional-resume gate.
2. “`make test` now needs R.” Four aggregation tests invoked real R chart generation
   without an availability marker and failed on Mazen's R-free Python 3.11 machine.

The PR head was `8532928`; neither issue had been addressed. Fetched main `4ff579a`
contains the report's takeover rule but no calculator/test fix. No unrelated main changes
were merged into this branch.

## Corrections

- One shared `regional_resume` predicate in `experiments/metrics.py` requires configured
  distinct A/B regions, a resume in B, consistent previous-region metadata when supplied,
  and actual preceding execution in A for the same run/task. Missing, conflicting or
  tied region evidence does not qualify. Failure-ID correlation alone is insufficient.
- Regional recovery samples and both work-lost filters use that predicate. Only redo
  starts in B count as regional replay; continuing/stale A execution does not. Qualified
  task counts and unverified task IDs are retained in the recovery metric. Explicit S0
  instance-crash measurements and same-region redo remain supported.
- Importer calls already use the shared calculator. Aggregation consumes its saved
  outputs and does not parse raw resumes or infer regional counts from the generic
  lease/ownership audit. No second calculator or importer classifier was added.
- Four actual R-dependent tests have a clear `shutil.which('Rscript')` skip marker.
  With R present they still execute. Production chart failures still propagate through
  `check=True`, with a regression test that requires that behavior even without R.
- `docs/metrics.md` explains the qualification, S0 exception and recalculation requirement
  for old affected metric files. No original experimental evidence is rewritten.

Synthetic snapshot and two-failure test cases now include actual A/B execution evidence
for their claimed takeovers rather than relying on a failure ID alone.

## Verification

- Shared calculator/resume/T41/T53 targeted tests: **143 passed**.
- Calculator, importer, producer, T41/T47 and T53 checks: **214 passed**.
- T53 with R installed: **50 passed**.
- T53 with an isolated PATH containing no Rscript: **46 passed, 4 explicitly skipped**.
- Full Python with Moto: **692 passed, 47 optional cases skipped**.
- Full JavaScript: **19 passed**.
- Regenerated the tracked-history, private-worksheet and portable workflows twice:
  **27 files per directory byte-identical** on repeat generation.
- All **59 protected archive/worksheet files** and the frozen grid remain unchanged.
  The original repository checkout remains clean; no active probe or live ledger was used.

Regressions cover genuine A→B resumes; same-region events carrying a failure ID;
missing region/mapping/prior execution; conflicting prior/previous-region evidence;
same-region events mixed with a genuine takeover; stale A execution; S0 same-region
recovery; importer forwarding; aggregation exclusion; and chart failure propagation.

## Existing results

Recalculated c-s1-r4/r5 from preserved worker events and snapshot contexts into new
ignored review files. Both have **five qualified regional takeovers**, zero unverified
completed tasks, and identical existing metric values/statuses/bounds. Their recovery
upper bounds remain **126.814610 / 151.866518 seconds**. Work lost and physical audit
coverage remain unknown where previously unknown.

No preliminary T53 measurement, table, chart, credit or pending/invalid count changed.
Only `results.json`'s source fingerprint for the amended `docs/metrics.md` changed.
Historical 65/65 remains terminal correctness, not deadline completion. No new grid
outcome, release metadata or acceptance decision was incorporated.

## Changed files and delivery

`experiments/metrics.py`, `tests/test_metrics.py`, `tests/test_resume_integration.py`,
`tests/test_t41_analysis.py`, `tests/test_aggregate.py`, `docs/metrics.md`,
`docs/t53-results/results.json`, and this focused review record.

The final response records the correction commit and review response. Corrections update
[existing PR #131](https://github.com/Ahmed6531/durable-agents/pull/131); no new PR,
merge, deployment, T55 implementation, or #41/#53 closure is performed. Session 5.1 can
use the existing results contract. Final experimental integration/acceptance remains
pending and is independent of these software corrections.
