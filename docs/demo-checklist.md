# Pre-demo checklist (Day 9)

Owner: Ram (moved from Kamel's Day 9). Goal: put the system in demo state and prove it in
**under 10 minutes**, before every demo run and both Checkpoint 5 rehearsals. The demo flow
itself is `docs/demo.md`. Only Kamel changes region A or applies Terraform; everyone can run
the check.

## Demo state

| # | Item | Want |
| --- | --- | --- |
| 1 | Region A (us-east-1) | healthy, setup C, app `0936ca4` (v1.0), worker and recovery running |
| 2 | Region A instances | 2 desired, 2 healthy targets |
| 3 | Region B (us-west-2) | healthy (warm), setup C, app `0936ca4` |
| 4 | Region B instances | 1 desired, 1 healthy target |
| 5 | Model | `MODEL_MODE=stub` in both launch templates |
| 6 | SSM, both regions | `/agents/slow-down-ms` 0, `/agents/crash-point` none, `/agents/failure-id` none |
| 7 | Queues, both regions | empty (visible and in flight) |
| 8 | Tasks | nothing NEW or RUNNING, no leftover `demo-` rows |
| 9 | Domain | `durable-agents.click` answers from region A |

The slow-down stays at 0 here on purpose: Kamel sets 20000 at −3:00, after the crash test
(`docs/demo.md`).

## Steps (about 10 minutes)

| Time | Who | Step |
| --- | --- | --- |
| −15:00 | anyone | Make sure the grid (or any other run) is finished: they share the same AWS setup. |
| −15:00 | anyone | `bash scripts/demo_check.sh` (CloudShell), or `AWS_PROFILE=durable bash scripts/demo_check.sh`. Read-only. |
| −14:00 | Kamel | For each FAIL, the fix the script prints. Usually: `bash scripts/reset_state.sh C demo-` (SSM back to defaults, queues purged, demo rows deleted). Only after Kamel's audit and Hazem's metrics if those rows belong to a counted run. |
| −13:00 | Kamel | If an instance count or health check fails: `bash scripts/restore_region.sh A` (or `B 1`) and wait for healthy targets (about 2 minutes). |
| −8:00 | anyone | `bash scripts/demo_check.sh` again: it must end with `READY FOR THE DEMO`. |
| −8:00 | Ahmed | Dashboard with `--api http://durable-agents.click` (HTTP only). |
| −5:00 | Ahmed | The crash test, then the flow in `docs/demo.md` from −3:00. |

If the domain still answers from B after A is healthy, wait about a minute for Route 53, and
check the presenting laptop's DNS cache. Submissions go to A's ALB directly, so a late domain
switch only affects the dashboard.

## After each run

Kamel: `bash scripts/restore_region.sh A` (also sets the slow-down back to 0), then, after the
run is audited, `bash scripts/reset_state.sh C demo-`. Then run the check again before the
next demo.
