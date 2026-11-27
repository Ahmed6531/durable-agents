# Preliminary completion percent

Terminal outcomes are separate from deadline rates; DONE alone is unverified.

Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.

## done_percent

Unit: percent accepted tasks; denominator: accepted tasks; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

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


## correct_percent

Unit: percent accepted tasks; denominator: accepted tasks; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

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


## terminal_done_percent

Unit: percent accepted tasks; denominator: accepted tasks; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 5 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| B/S1 | audited_terminal / unknown / N=5 | 100 [100, 100] | 5 / 5 | 5/5 / 5 | 0 / 0 |
| B/S2 | audited_terminal / 9b96fca / N=5 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| B/S3 | audited_terminal / 9b96fca / N=5 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| C/S1 | audited_terminal / 2880363 / N=5 | 100 [100, 100] | 2 / 2 | 2/2 / 2 | 0 / 3 |
| C/S2 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| C/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |


## terminal_correct_percent

Unit: percent accepted tasks; denominator: accepted tasks; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 5 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| B/S1 | audited_terminal / unknown / N=5 | 100 [100, 100] | 5 / 5 | 5/5 / 5 | 0 / 0 |
| B/S2 | audited_terminal / 9b96fca / N=5 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| B/S3 | audited_terminal / 9b96fca / N=5 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| C/S1 | audited_terminal / 2880363 / N=5 | 100 [100, 100] | 2 / 2 | 2/2 / 2 | 0 / 3 |
| C/S2 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |
| C/S3 | pending / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 3 |


## Pooled task observations (not median run percentages)

Descriptive counts across the listed runs, including different workloads/releases; no causal setup comparison is implied.

| Setup/scenario | Scope | Outcome | Numerator / accepted tasks | Percent | Runs |
| --- | --- | --- | --- | --- | --- |
| A/S1 | deadline | done | 0 / 0 | unavailable | 0 |
| A/S1 | deadline | correct | 0 / 0 | unavailable | 0 |
| A/S1 | terminal | done | 0 / 0 | unavailable | 0 |
| A/S1 | terminal | correct | 0 / 0 | unavailable | 0 |
| A/S2 | deadline | done | 0 / 0 | unavailable | 0 |
| A/S2 | deadline | correct | 0 / 0 | unavailable | 0 |
| A/S2 | terminal | done | 0 / 0 | unavailable | 0 |
| A/S2 | terminal | correct | 0 / 0 | unavailable | 0 |
| A/S3 | deadline | done | 0 / 0 | unavailable | 0 |
| A/S3 | deadline | correct | 0 / 0 | unavailable | 0 |
| A/S3 | terminal | done | 0 / 0 | unavailable | 0 |
| A/S3 | terminal | correct | 0 / 0 | unavailable | 0 |
| B/S1 | deadline | done | 0 / 0 | unavailable | 0 |
| B/S1 | deadline | correct | 0 / 0 | unavailable | 0 |
| B/S1 | terminal | done | 25 / 25 | 100 | 5 |
| B/S1 | terminal | correct | 25 / 25 | 100 | 5 |
| B/S2 | deadline | done | 0 / 0 | unavailable | 0 |
| B/S2 | deadline | correct | 0 / 0 | unavailable | 0 |
| B/S2 | terminal | done | 15 / 15 | 100 | 3 |
| B/S2 | terminal | correct | 15 / 15 | 100 | 3 |
| B/S3 | deadline | done | 0 / 0 | unavailable | 0 |
| B/S3 | deadline | correct | 0 / 0 | unavailable | 0 |
| B/S3 | terminal | done | 15 / 15 | 100 | 3 |
| B/S3 | terminal | correct | 15 / 15 | 100 | 3 |
| C/S1 | deadline | done | 0 / 0 | unavailable | 0 |
| C/S1 | deadline | correct | 0 / 0 | unavailable | 0 |
| C/S1 | terminal | done | 10 / 10 | 100 | 2 |
| C/S1 | terminal | correct | 10 / 10 | 100 | 2 |
| C/S2 | deadline | done | 0 / 0 | unavailable | 0 |
| C/S2 | deadline | correct | 0 / 0 | unavailable | 0 |
| C/S2 | terminal | done | 0 / 0 | unavailable | 0 |
| C/S2 | terminal | correct | 0 / 0 | unavailable | 0 |
| C/S3 | deadline | done | 0 / 0 | unavailable | 0 |
| C/S3 | deadline | correct | 0 / 0 | unavailable | 0 |
| C/S3 | terminal | done | 0 / 0 | unavailable | 0 |
| C/S3 | terminal | correct | 0 / 0 | unavailable | 0 |
