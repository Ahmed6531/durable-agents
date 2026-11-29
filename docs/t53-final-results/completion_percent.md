# Final completion percent

Terminal outcomes are separate from deadline rates; DONE alone is unverified.

Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.

## done_percent

Unit: percent accepted tasks; denominator: accepted tasks; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | measured / 0936ca4 / N=4 / conditions b854bebd | 100 [100, 100] | 5 / 5 | 5/5 / 5 | 0 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | measured / 0936ca4 / N=4 / conditions 0a0cee9e | 100 [100, 100] | 1 / 1 | 1/1 / 1 | 0 / 0 |
| B/S1 | missing / unknown / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| B/S2 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| B/S3 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S1 | measured / 0936ca4 / N=5 / conditions 4005c036 | 100 [100, 100] | 3 / 3 | 3/5 / 3 | 2 / 0 |
| C/S2 | measured / 0936ca4 / N=5 / conditions d661db0c | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| C/S3 | measured / 0936ca4 / N=5 / conditions f31d4f92 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |

Conditions 0a0cee9e: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions 4005c036: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions b854bebd: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions d661db0c: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_checkpoint"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions f31d4f92: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.

## correct_percent

Unit: percent accepted tasks; denominator: accepted tasks; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | measured / 0936ca4 / N=4 / conditions b854bebd | 100 [100, 100] | 5 / 5 | 5/5 / 5 | 0 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | measured / 0936ca4 / N=4 / conditions 0a0cee9e | 100 [100, 100] | 1 / 1 | 1/1 / 1 | 0 / 0 |
| B/S1 | missing / unknown / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| B/S2 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| B/S3 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S1 | measured / 0936ca4 / N=5 / conditions 4005c036 | 100 [100, 100] | 3 / 3 | 3/5 / 3 | 2 / 0 |
| C/S2 | measured / 0936ca4 / N=5 / conditions d661db0c | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| C/S3 | measured / 0936ca4 / N=5 / conditions f31d4f92 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |

Conditions 0a0cee9e: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions 4005c036: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions b854bebd: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions d661db0c: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_checkpoint"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions f31d4f92: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.

## terminal_done_percent

Unit: percent accepted tasks; denominator: accepted tasks; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | checker_terminal / 0936ca4 / N=4 / conditions b854bebd | 100 [100, 100] | 5 / 5 | 5/5 / 5 | 0 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | checker_terminal / 0936ca4 / N=4 / conditions 0a0cee9e | 100 [100, 100] | 1 / 1 | 1/1 / 1 | 0 / 0 |
| B/S1 | audited_terminal / unknown / N=5 | 100 [100, 100] | 5 / 5 | 5/5 / 5 | 0 / 0 |
| B/S2 | audited_terminal / 9b96fca / N=5 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| B/S3 | audited_terminal / 9b96fca / N=5 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| C/S1 | checker_terminal / 0936ca4 / N=5 / conditions 4005c036 | 100 [100, 100] | 3 / 3 | 5/5 / 5 | 0 / 0 |
| C/S1 | audited_terminal / 2880363 / N=5 | 100 [100, 100] | 2 / 2 | 5/5 / 5 | 0 / 0 |
| C/S2 | checker_terminal / 0936ca4 / N=5 / conditions d661db0c | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| C/S3 | checker_terminal / 0936ca4 / N=5 / conditions f31d4f92 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |

Conditions 0a0cee9e: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions 4005c036: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions b854bebd: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions d661db0c: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_checkpoint"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions f31d4f92: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.

## terminal_correct_percent

Unit: percent accepted tasks; denominator: accepted tasks; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | checker_terminal / 0936ca4 / N=4 / conditions b854bebd | 100 [100, 100] | 5 / 5 | 5/5 / 5 | 0 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | checker_terminal / 0936ca4 / N=4 / conditions 0a0cee9e | 100 [100, 100] | 1 / 1 | 1/1 / 1 | 0 / 0 |
| B/S1 | audited_terminal / unknown / N=5 | 100 [100, 100] | 5 / 5 | 5/5 / 5 | 0 / 0 |
| B/S2 | audited_terminal / 9b96fca / N=5 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| B/S3 | audited_terminal / 9b96fca / N=5 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| C/S1 | checker_terminal / 0936ca4 / N=5 / conditions 4005c036 | 100 [100, 100] | 3 / 3 | 5/5 / 5 | 0 / 0 |
| C/S1 | audited_terminal / 2880363 / N=5 | 100 [100, 100] | 2 / 2 | 5/5 / 5 | 0 / 0 |
| C/S2 | checker_terminal / 0936ca4 / N=5 / conditions d661db0c | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| C/S3 | checker_terminal / 0936ca4 / N=5 / conditions f31d4f92 | 100 [100, 100] | 3 / 3 | 3/3 / 3 | 0 / 0 |

Conditions 0a0cee9e: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions 4005c036: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions b854bebd: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions d661db0c: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_checkpoint"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions f31d4f92: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.

## Pooled task observations (not median run percentages)

Descriptive counts across the listed runs, including different workloads/releases; no causal setup comparison is implied.

| Setup/scenario | Scope | Outcome | Numerator / accepted tasks | Percent | Runs |
| --- | --- | --- | --- | --- | --- |
| A/S1 | deadline | done | 20 / 20 | 100 | 5 |
| A/S1 | deadline | correct | 20 / 20 | 100 | 5 |
| A/S1 | terminal | done | 20 / 20 | 100 | 5 |
| A/S1 | terminal | correct | 20 / 20 | 100 | 5 |
| A/S2 | deadline | done | 0 / 0 | unavailable | 0 |
| A/S2 | deadline | correct | 0 / 0 | unavailable | 0 |
| A/S2 | terminal | done | 0 / 0 | unavailable | 0 |
| A/S2 | terminal | correct | 0 / 0 | unavailable | 0 |
| A/S3 | deadline | done | 4 / 4 | 100 | 1 |
| A/S3 | deadline | correct | 4 / 4 | 100 | 1 |
| A/S3 | terminal | done | 4 / 4 | 100 | 1 |
| A/S3 | terminal | correct | 4 / 4 | 100 | 1 |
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
| C/S1 | deadline | done | 15 / 15 | 100 | 3 |
| C/S1 | deadline | correct | 15 / 15 | 100 | 3 |
| C/S1 | terminal | done | 25 / 25 | 100 | 5 |
| C/S1 | terminal | correct | 25 / 25 | 100 | 5 |
| C/S2 | deadline | done | 15 / 15 | 100 | 3 |
| C/S2 | deadline | correct | 15 / 15 | 100 | 3 |
| C/S2 | terminal | done | 15 / 15 | 100 | 3 |
| C/S2 | terminal | correct | 15 / 15 | 100 | 3 |
| C/S3 | deadline | done | 15 / 15 | 100 | 3 |
| C/S3 | deadline | correct | 15 / 15 | 100 | 3 |
| C/S3 | terminal | done | 15 / 15 | 100 | 3 |
| C/S3 | terminal | correct | 15 / 15 | 100 | 3 |
