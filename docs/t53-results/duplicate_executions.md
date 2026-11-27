# Preliminary duplicate executions

Money-key audit is distinct from physical effect counts; zero observed is not proof.

Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.

## tool_attempts

Unit: count/run; denominator: run; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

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


## outbox_records

Unit: count/run; denominator: run; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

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


## side_effects

Unit: count/run; denominator: run; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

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


## audited_money_duplicate_keys

Unit: count/run; denominator: run; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 5 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| B/S1 | audit_observed / unknown / N=5 | 0 [0, 0] | 5 / 5 | 5/5 / 0 | 0 / 0 |
| B/S2 | audit_observed / 9b96fca / N=5 | 0 [0, 0] | 3 / 3 | 3/3 / 0 | 0 / 0 |
| B/S3 | audit_observed / 9b96fca / N=5 | 0 [0, 0] | 3 / 3 | 3/3 / 0 | 0 / 0 |
| C/S1 | audit_observed / 2880363 / N=5 | 0 [0, 0] | 2 / 2 | 2/2 / 0 | 0 / 3 |
| C/S2 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| C/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
