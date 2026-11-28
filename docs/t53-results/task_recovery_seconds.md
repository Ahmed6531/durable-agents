# Preliminary task recovery seconds

Bounds and inference are separate; task samples cluster within runs.

Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.

## seconds

Unit: seconds; denominator: task_failure_window; observation level: task_failure_window. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 5 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| B/S1 | missing / unknown / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| B/S2 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| B/S3 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S1 | upper_bound / 2880363 / N=5 | 139.341 [126.815, 151.867] | 10 / 2 | 2/2 / 0 | 0 / 3 |
| C/S2 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| C/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
