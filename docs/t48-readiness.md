# T48 readiness — finalized freeze policy

Session 3 Prompt 2 supersedes the earlier pending-credit/setup-A decisions.
Ahmed hosts the authenticated controller; Hazem needs no AWS login. #79's MI
sections and heartbeat/Q3/Q4 corrections were approved at b0e3bb3. #47 is closed
for implementation/offline acceptance; #48 and #41 remain open.

The frozen plan is 30 slots, 13 historical credits, 17 remaining (C=9/B=0/A=8).
Setup A/S1 uses four instances and four tickets (exclude v1-38); B/C use five.
All accepted S1 tasks must currently be RUNNING in A. No weaker minimum is used.

See [final controller/export instructions](t48-finalization.md) for exact commands,
credit provenance, oldDataAbsent, data-retention rules and evidence handoff.
The old results/session3-preparation-20261127T170142Z-6c122b draft ledger is historical
preparation only; do not resume it under the new source/policy. Its artifacts remain
unchanged. Ahmed creates the final live ledger only after merging/reviewing this PR
and publishing/confirming the release, deployment/topology/model mode and windows.

No live ledger, task, AWS login/read/mutation, deployment, reset or failure was
performed in finalization. Offline plans/simulations are not live results.
