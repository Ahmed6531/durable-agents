# Final cost per task usd

Partial infrastructure estimates are not billing; B uses an inferred end and assumed standby interval.

Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.

## accepted_task

Unit: USD/accepted task; denominator: accepted tasks; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | partial_estimate / 0936ca4 / N=4 / conditions b854bebd | 0.004725 [0.00465, 0.005075] | 5 / 5 | 5/5 / 0 | 0 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | partial_estimate / 0936ca4 / N=4 / conditions 0a0cee9e | 0.007625 [0.007625, 0.007625] | 1 / 1 | 1/1 / 0 | 0 / 0 |
| B/S1 | partial_estimate / unknown / N=5 | 0.0023 [0.0022, 0.00248] | 5 / 5 | 5/5 / 0 | 0 / 0 |
| B/S2 | partial_estimate / 9b96fca / N=5 | 0.00238 [0.00224, 0.00242] | 3 / 3 | 3/3 / 0 | 0 / 0 |
| B/S3 | partial_estimate / 9b96fca / N=5 | 0.00288 [0.00278, 0.00288] | 3 / 3 | 3/3 / 0 | 0 / 0 |
| C/S1 | partial_estimate / 0936ca4 / N=5 / conditions 4005c036 | 0.0044 [0.00344, 0.0046] | 3 / 3 | 5/5 / 0 | 0 / 0 |
| C/S1 | partial_estimate / 2880363 / N=5 | 0.00409 [0.00322, 0.00496] | 2 / 2 | 5/5 / 0 | 0 / 0 |
| C/S2 | partial_estimate / 0936ca4 / N=5 / conditions d661db0c | 0.00312 [0.00294, 0.00318] | 3 / 3 | 3/3 / 0 | 0 / 0 |
| C/S3 | partial_estimate / 0936ca4 / N=5 / conditions f31d4f92 | 0.00452 [0.00426, 0.00488] | 3 / 3 | 3/3 / 0 | 0 / 0 |

Conditions 0a0cee9e: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions 4005c036: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions b854bebd: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions d661db0c: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_checkpoint"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions f31d4f92: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.

## verified_correct_task

Unit: USD/verified correct task; denominator: verified correct completions; observation level: run. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | partial_estimate / 0936ca4 / N=4 / conditions b854bebd | 0.004725 [0.00465, 0.005075] | 5 / 5 | 5/5 / 0 | 0 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | partial_estimate / 0936ca4 / N=4 / conditions 0a0cee9e | 0.007625 [0.007625, 0.007625] | 1 / 1 | 1/1 / 0 | 0 / 0 |
| B/S1 | missing / unknown / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| B/S2 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| B/S3 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S1 | partial_estimate / 0936ca4 / N=5 / conditions 4005c036 | 0.0044 [0.00344, 0.0046] | 3 / 3 | 5/5 / 0 | 0 / 0 |
| C/S1 | partial_estimate / 2880363 / N=5 | 0.00409 [0.00322, 0.00496] | 2 / 2 | 5/5 / 0 | 0 / 0 |
| C/S2 | partial_estimate / 0936ca4 / N=5 / conditions d661db0c | 0.00312 [0.00294, 0.00318] | 3 / 3 | 3/3 / 0 | 0 / 0 |
| C/S3 | partial_estimate / 0936ca4 / N=5 / conditions f31d4f92 | 0.00452 [0.00426, 0.00488] | 3 / 3 | 3/3 / 0 | 0 / 0 |

Conditions 0a0cee9e: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions 4005c036: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions b854bebd: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions d661db0c: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_checkpoint"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions f31d4f92: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
