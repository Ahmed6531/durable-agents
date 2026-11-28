# Preliminary failover time seconds

Probe-defined; historical C/S1 probes unavailable.

Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.

## seconds

Unit: seconds; denominator: failure_window; observation level: failure_window. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 5 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| B/S1 | missing / unknown / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| B/S2 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| B/S3 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S1 | missing / 2880363 / N=5 | unavailable | 0 / 0 | 0/2 / 0 | 2 / 3 |
| C/S2 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| C/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
