# Prefix reset decision — 29 November 2026

Safe to clear task and outbox rows with documented evidence limitations, exact task-ID prefixes only (including each trailing hyphen):

- `c-s1-r4-` (C-S1-1 historical credit)
- `c-s1-r5-` (C-S1-2 historical credit)
- `s1-a-f5217ab2e963-` (A-S1-1)
- `s1-a-699ec7f9de68-` (A-S1-2)
- `s1-a-281922e061fa-` (A-S1-3)
- `s1-a-1a8474da622c-` (A-S1-4)
- `s1-a-ed6bc1a8c847-` (A-S1-5)
- `s3-a-ed8205c32d34-` (A-S3-1)
- `s1-c-f4b4a623d936-` (C-S1-3)
- `s1-c-3d43bd9f15e0-` (C-S1-4)
- `s1-c-45445618f151-` (C-S1-5)
- `s2-c-684908badc98-` (C-S2-1)
- `s2-c-670bce91b1e4-` (C-S2-2)
- `s2-c-5434fa0660df-` (C-S2-3)
- `s3-c-0169a718dbf1-` (C-S3-1)
- `s3-c-ee5b060d3d5c-` (C-S3-2)
- `s3-c-2fb74d001552-` (C-S3-3)

For the 15 new runs, accepted-task, client, manual failure and A-restoration, both regional worker, probe, outcome, two-region table and audit evidence is retained; offline outcome and audit checks were rerun. The two historical C/S1 runs have both replica exports, worker and failure/restoration logs and independently verified outcomes/audits, but no retained probe or original client runner events. Their earlier preservation-only reset verdicts were reviewed and 481 files in the historical verification packets matched their recorded hashes. Resetting rows cannot recreate their absent probe measurements. This does not prove physical exactly-once execution or complete transient replication history. Confirm the reset command matches these exact run IDs and no broader prefix.

Historical Setup B, invalid and supplementary attempts are not cleared by this list; assess separately. Full teardown remains conditional on preserving all required table and CloudWatch evidence.

This is a preservation decision for the listed rows, not clearance for unrelated queue or infrastructure changes. `reset_state.sh` also purges all four queues and changes regional settings and instance counts; those broader effects require separate operational coordination.
