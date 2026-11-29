# Final failover time seconds

Probe-defined; historical C/S1 probes unavailable.

Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.

## seconds

Unit: seconds; denominator: failure_window; observation level: failure_window. Display rounds to six significant digits; CSV/JSON retain full precision.

| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |
| --- | --- | --- | --- | --- | --- |
| A/S1 | measured / 0936ca4 / N=4 / conditions b854bebd | 156.634 [149.291, 179.152] | 5 / 5 | 5/5 / 5 | 0 / 0 |
| A/S2 | not_applicable / unknown / N=? | unavailable | 0 / 0 | 0/0 / 0 | 0 / 0 |
| A/S3 | measured / 0936ca4 / N=4 / conditions 0a0cee9e | 52.4682 [52.4682, 52.4682] | 1 / 1 | 1/1 / 1 | 0 / 0 |
| B/S1 | missing / unknown / N=5 | unavailable | 0 / 0 | 0/5 / 0 | 5 / 0 |
| B/S2 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| B/S3 | missing / 9b96fca / N=5 | unavailable | 0 / 0 | 0/3 / 0 | 3 / 0 |
| C/S1 | measured / 0936ca4 / N=5 / conditions 4005c036 | 91.4232 [91.0137, 94.0076] | 3 / 3 | 3/5 / 3 | 2 / 0 |
| C/S2 | measured / 0936ca4 / N=5 / conditions d661db0c | 92.7702 [66.8896, 100.039] | 3 / 3 | 3/3 / 3 | 0 / 0 |
| C/S3 | measured / 0936ca4 / N=5 / conditions f31d4f92 | 92.5619 [33.6378, 104.594] | 3 / 3 | 3/3 / 3 | 0 / 0 |

Conditions 0a0cee9e: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions 4005c036: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions b854bebd: `{"datasetHash":"09e23ce7ec22b7c2fb76d10e90bdfe55afc005da925c3a789b28b6b46ab1febe","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_seconds"},"topology":{"A":4,"B":0,"maxInstances":4}}`.
Conditions d661db0c: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_seconds":0,"trigger":"after_checkpoint"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
Conditions f31d4f92: `{"datasetHash":"273de111e52be9b646fbf7fa6984fc52f3997c11703de4aef9255b51bc95b3aa","protocol":{"after_seconds":0,"crash_point":null,"iteration":2,"s1_slow_ms":20000,"slow_ms":40000,"slow_seconds":180,"trigger":"after_seconds"},"topology":{"A":2,"B":1,"maxInstances":4}}`.
