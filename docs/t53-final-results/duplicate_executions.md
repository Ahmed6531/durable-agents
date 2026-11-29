# Final duplicate executions

Money-key audit is distinct from physical effect counts; zero observed is not proof.

Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.

## tool_attempts

Unit: count/run; denominator: run; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | missing / 0936ca4 / N=4 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | missing / 0936ca4 / N=4 | unavailable | 0 / 0 | 0/1 / 0 | 1 / 0 |
| B/S1 | missing / unknown / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| B/S2 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| B/S3 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S1 | missing / 0936ca4 / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| C/S1 | missing / 2880363 / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| C/S2 | missing / 0936ca4 / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S3 | missing / 0936ca4 / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |


## outbox_records

Unit: count/run; denominator: run; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | missing / 0936ca4 / N=4 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | missing / 0936ca4 / N=4 | unavailable | 0 / 0 | 0/1 / 0 | 1 / 0 |
| B/S1 | missing / unknown / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| B/S2 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| B/S3 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S1 | missing / 0936ca4 / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| C/S1 | missing / 2880363 / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| C/S2 | missing / 0936ca4 / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S3 | missing / 0936ca4 / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |


## side_effects

Unit: count/run; denominator: run; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | missing / 0936ca4 / N=4 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | missing / 0936ca4 / N=4 | unavailable | 0 / 0 | 0/1 / 0 | 1 / 0 |
| B/S1 | missing / unknown / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| B/S2 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| B/S3 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S1 | missing / 0936ca4 / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| C/S1 | missing / 2880363 / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| C/S2 | missing / 0936ca4 / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S3 | missing / 0936ca4 / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |


## audited_money_duplicate_keys

Unit: count/run; denominator: run; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | audit_observed / 0936ca4 / N=4 / conditions b854bebd | 0 [0, 0] | 5 / 5 | 5/5 / 0 | 0 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | audit_observed / 0936ca4 / N=4 / conditions 0a0cee9e | 0 [0, 0] | 1 / 1 | 1/1 / 0 | 0 / 0 |
| B/S1 | audit_observed / unknown / N=5 | 0 [0, 0] | 5 / 5 | 5/5 / 0 | 0 / 0 |
| B/S2 | audit_observed / 9b96fca / N=5 | 0 [0, 0] | 3 / 3 | 3/3 / 0 | 0 / 0 |
| B/S3 | audit_observed / 9b96fca / N=5 | 0 [0, 0] | 3 / 3 | 3/3 / 0 | 0 / 0 |
| C/S1 | audit_observed / 0936ca4 / N=5 / conditions 4005c036 | 0 [0, 0] | 3 / 3 | 5/5 / 0 | 0 / 0 |
| C/S1 | audit_observed / 2880363 / N=5 | 0 [0, 0] | 2 / 2 | 5/5 / 0 | 0 / 0 |
| C/S2 | audit_observed / 0936ca4 / N=5 / conditions d661db0c | 0 [0, 0] | 3 / 3 | 3/3 / 0 | 0 / 0 |
| C/S3 | audit_observed / 0936ca4 / N=5 / conditions f31d4f92 | 0 [0, 0] | 3 / 3 | 3/3 / 0 | 0 / 0 |

Conditions 0a0cee9e: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions 4005c036: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions b854bebd: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions d661db0c: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_checkpoint"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions f31d4f92: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
