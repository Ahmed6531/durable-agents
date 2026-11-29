# Timing slide — source and endpoint labels

- Probe-defined failover, per run: first failed request start → first completed successful response from B. A/S1 median 156.634 s (5 runs); C/S1 91.423 s (3), C/S2 92.770 s (3), C/S3 92.562 s (3); A/S3 52.468 s (1). Historical B probes and historical C/S1 probes are missing.
- Task recovery, per task: confirmed failure → first runner poll reporting DONE. This is an observed endpoint and may lag server completion. C/S1 median 114.761 s (15 observations, 3 runs); C/S2 95.186 s (15/3); C/S3 105.548 s (14/3). A/S1 156.909 s (18/5), A/S3 136.904 s (4/1). Tasks in one run are not independent experiments.
- Historical C/S1: 87–117 s and 88–148 s describe confirmed failure → task resume. 126.814610 s and 151.866518 s are confirmed failure → grouped observation of all five DONE, each an upper bound on task completion, not a resume measurement.
- Early B takeovers are not post-failure recovery: official C/S3-1 v1-29 resumed 181.0652 s before failure confirmation; supplementary C/S3-3 v1-21 resumed 133.296651 s before confirmation. Neither duration is averaged or clamped to zero.
- The attached final snapshot remains subject to Ahmed and Ram's review. Missing data and incomplete work-lost or duplicate-execution coverage are not zeros.
