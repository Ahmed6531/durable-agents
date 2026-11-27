# Frozen grid and manual controller handoff

## Confirmed freeze policy

Ahmed completed the freeze review; Hazem relayed the approved decisions in Session
3 Prompt 2 on Nov 27, 2026. This is the approval source for the configuration;
the source is the user's explicit superseding freeze instruction, not an invented
GitHub approval link. During finalization #79 merged, v1.0 was published and main
advanced to f1803ff with deployment metadata app_version=0936ca4, stub/C/2A+1B.
These repository records are not a fresh runtime probe or an apply confirmation
from this workstation. No AWS operation was performed here.

30 applicable slots; 13 credits; 17 remaining. C → B → A, S1 first.

Ram's C/S3 requirement is a 180-second slow phase at 40000 ms per iteration.
The shared grid S3 settings now use those values for new S3 runs (C and A);
historical B credits retain their original timing/provenance and are not rerun.

| Setup | Credited | Remaining |
| --- | --- | --- |
| C | C/S1 c-s1-r4 and c-s1-r5 | S1 ×3, S2 ×3, S3 ×3 = 9 |
| B | S1 s1-r2–r6; S2 s2-r1–r3; S3 s3-r2–r4 | 0 |
| A | none; S2 not applicable | S1 ×5, S3 ×3 = 8 |

Credit is an approved historical correctness/experiment count, not complete metrics.
B/S1 recovery is inferred, not directly measured; its exact app revision is not
pinned in docs/duplicates.md and remains unknown. B/S2/S3 were 9b96fca; C/r4+r5
were 2880363. Missing probes/attempt/executor/cost evidence stays unknown. Retain
original topology provenance rather than assigning the new topology to old runs.

A/S1 has four A instances and uses data/s1-a4.jsonl, exactly the original long-five
set minus v1-38. B/C S1 retain all five tickets. A/S3 keeps the base dataset and
A's batch topology of four instances. If the team intended four instances ONLY
for A/S1 and a different A/S3 capacity, confirm that before ledger creation; the
current controller has one topology per setup batch. Report workload size and
capacity with every comparison: per-task normalization does not remove different
mix/concurrency effects. Compare common tickets where appropriate; do not imply
identical-workload throughput/cost or pool older topology measurements blindly.

## Before creating the live ledger (Ahmed)

Merge/review the PR, confirm the v1.0/release SHA, coordinate deployment with Mazen
and Kamel, and confirm both regions on stub. A merged model switch is not proof
of applied mode; region-health reports version/setup, not MODEL_MODE. Kamel supplies
actual topology, queue state, pacing and a fresh authorized window. There is no
mid-iteration lease heartbeat; the documented 30-second limit remains.

No live ledger is created in this PR. Start a new directory after the freeze;
do not edit/resume old signatures. In an active Python 3.11+ development environment,
with a reviewed copy of experiments/t35.yaml whose expected release is confirmed:

```sh
export GRID_ROOT=results/ACTUAL_UNIQUE_GRID
export APP_VERSION=ACTUAL_CONFIRMED_RELEASE
# Only on the approved controller, after the operational window is authorized:
python experiments/run_experiment.py --grid experiments/t47-grid.yaml \
  --config experiments/t35.yaml --dataset data/s1-long5.jsonl \
  --expected-app-version "$APP_VERSION" --output-dir "$GRID_ROOT" --plan \
  --events "$GRID_ROOT/runs/{run_id}/worker-a.jsonl" "$GRID_ROOT/runs/{run_id}/worker-b.jsonl"
touch "$GRID_ROOT/operator.jsonl"
# Then resume; a missing batch/clean confirmation stops BEFORE submission.
python experiments/run_experiment.py --grid experiments/t47-grid.yaml \
  --config experiments/t35.yaml --dataset data/s1-long5.jsonl \
  --expected-app-version "$APP_VERSION" --output-dir "$GRID_ROOT" --resume --batch C \
  --confirmations "$GRID_ROOT/operator.jsonl" --verify-outcomes \
  --events "$GRID_ROOT/runs/{run_id}/worker-a.jsonl" "$GRID_ROOT/runs/{run_id}/worker-b.jsonl"
```

Create operator.jsonl empty before that resume. Do not create confirmations yourself.
The controller must be Ahmed's authenticated group-account session because
--verify-outcomes invokes scripts.check_outcomes. It does not run failure scripts.
Keep the same config, event templates and cost paths on every resume.
Record controller codeRevision separately from deployed appVersion; do not use the
new runner commit as APP_VERSION unless that exact service release was deployed. If using a
cost stream/rate file, select it at creation; partial rates remain partial estimates.
The old example rate profile assumes two A instances and must not be used unchanged
for four-instance A. Obtain a sourced allocation/topology from Kamel or leave cost
unknown; do not invent billed usage or silently reuse the two-instance estimate.

After the batch gate, the next slot request persists reservedRunId. Send that ID,
slot and planned submission/failure UTC times to Kamel at least TEN MINUTES ahead.
The next clean confirmation must carry that exact runId. Only launch the resume
that submits tasks at the agreed submission time. Kamel sets 20000 ms pacing and
confirms it/cache refresh. For S1 he fails A at agreed submission +2:00 ONLY if all
accepted tickets are still RUNNING in A (4 for A; 5 for B/C). If submission slips,
coordinate updated actual times; preserve both planned and actual timestamps. Do
not inject merely because the earlier ready signal was true.

Example clean line, genuine values supplied by Kamel after this slot's request:

```json
{"eventType":"clean_start_confirmed","timestamp":"ACTUAL_UTC","operator":"Kamel","setup":"C","slotId":"C-S1-3","runId":"ACTUAL_RESERVED_RUN_ID","aHealthy":true,"bExpected":true,"queuesEmpty":true,"oldDataAbsent":true,"slowDownMs":20000,"appVersion":"ACTUAL_RELEASE","topology":{"A":2,"B":1,"maxInstances":4}}
```

oldDataAbsent means no NEW/RUNNING tasks and no existing rows under the NEXT prefix,
not an empty historical database. Kamel checks full task/outbox prefix absence;
HTTP preflight checks active counts. Retain completed rows awaiting audit. Reset
only after Hazem captures metrics and Ram confirms audit; audited prefixes may
then be reset in batches. Restore service/health without clearing run data.

Kamel alone fails/restores A, supplies actual script JSONL/stderr/status to the
run's manual-events.jsonl, and starts cold B immediately at failure start. For C,
keep warm B. Restore A without a capacity argument, verify healthy A domain traffic,
then restore B to the setup state. Append cleanup_confirmed only after the runner's
cleanup_requested event and actual restoration. Do not reset data at this point.

## Exact worker export commands (Ahmed only, read-only AWS)

The existing audit helper is NOT a complete worker exporter: its filter omits some
iteration/recovery events. experiments.export_worker_events uses the same actual
log groups (agent-service-use1/usw2), paginates full bounded responses, retains raw
pages and filters by accepted task IDs. It preserves original worker runId and
source timestamps. AWS is opt-in; it never logs in or modifies resources.

Export AFTER tasks finish and restoration is confirmed, when client-events.jsonl
contains evidence_requested. The runner waits up to evidence_timeout_seconds (600)
BEFORE final ingestion, metrics, checker and ledger result. Do not wait for the
controller command to exit: use another terminal. Select a window padded before
the earliest client event, ending at the actual export time; never use a schedule
as the measured failure boundary. Padding is not proof of synchronized clocks.

```sh
export RUN_DIR="$GRID_ROOT/runs/ACTUAL_RESERVED_RUN_ID"
export START_UTC="$(python - "$RUN_DIR/client-events.jsonl" <<'PY'
import json, sys
from datetime import datetime, timedelta, timezone
rows=[json.loads(l) for l in open(sys.argv[1]) if l.strip()]
assert any(r['eventType']=='evidence_requested' for r in rows)
start=min(datetime.fromisoformat(r['timestamp'].replace('Z','+00:00')) for r in rows)
print((start-timedelta(seconds=30)).astimezone(timezone.utc).isoformat())
PY
)"
export END_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
python -m experiments.export_worker_events --manifest "$RUN_DIR/client-events.jsonl" \
  --start "$START_UTC" --end "$END_UTC" --output "$RUN_DIR/cloudwatch-round-01" \
  --aws --passes 3 --settle-seconds 10
```

The output directory MUST be new; failure never overwrites earlier captures. Inspect
export-report.json: errors/empty regions are not success. Three paginated passes
handle ingestion delay but do not prove complete CloudWatch delivery. If expected
resume/iteration events are absent, repeat with a NEW round-02 directory, wait or
widen the real window, preserve both rounds and report gaps. Do not send evidence_ready
while known required events are still missing. After a successful inspected export:

```sh
# APPEND only; repeated CloudWatch records are deduplicated by the collector.
cat "$RUN_DIR/cloudwatch-round-01/worker-a.jsonl" >> "$RUN_DIR/worker-a.jsonl"
cat "$RUN_DIR/cloudwatch-round-01/worker-b.jsonl" >> "$RUN_DIR/worker-b.jsonl"
python - "$RUN_DIR" <<'PY'
import json, sys
from pathlib import Path
from datetime import datetime, timezone
p=Path(sys.argv[1]); events=[json.loads(l) for l in (p/'client-events.jsonl').read_text().splitlines()]
assert any(e['eventType']=='evidence_requested' for e in events)
run=next(e['runId'] for e in events if e['eventType']=='run_started')
for name in ('worker-a.jsonl','worker-b.jsonl'):
    assert (p/name).stat().st_size > 0
rec=dict(timestamp=datetime.now(timezone.utc).isoformat(),runId=run,region=None,taskId=None,
         iteration=None,eventType='evidence_ready',details={'operator':'Ahmed','exportRound':'cloudwatch-round-01'})
with (p/'manual-events.jsonl').open('a') as f: f.write(json.dumps(rec)+'\n')
PY
```

Only acknowledge after export validation, not by copying a stale line. The signal
is a collection handoff, NOT certification of complete iteration/executor audit.
Source runId=local is expected; accepted unique task IDs are the join. Late events
are ingested before final combined events.jsonl/metrics.json and attempt status.
If collection times out or is interrupted, the run is incomplete; preserve all
files, do not automatically retry real tasks. An export arriving after finalization
needs a NEW offline import/recalculation; there is no silent ledger rewrite.

## Probe, audit and reset boundary

Hazem starts an independent probe as soon as the reserved run ID is known, before
failure, and verifies healthy A samples. Keep it through restoration (the internal
runner probe stops before cleanup). Never substitute a new probe for old evidence:

```sh
caffeinate -i python experiments/probe.py --url http://durable-agents.click \
  --interval 1 --duration 1800 --timeout 2 --run-id ACTUAL_RESERVED_RUN_ID \
  --output results/ACTUAL_RESERVED_RUN_ID/probe-external.csv
python dashboard/serve.py --api http://durable-agents.click --port 8080
# Open the printed http://127.0.0.1:8080; monitor the actual task manifest.
```

Use a new directory/output; keep the lid open. For continuation use a new overlapping
CSV segment. Retain start/end, sampling gaps and UTC clock checks. Keep external
probe segments alongside internal CSV; importer accepts multiple original segments.

Ahmed retains checker stdout/stderr/exit and the per-run dataset snapshot. Hazem
captures combined events/metrics, probe, manifests, outcome evidence, raw pages and
hashes. Ram audits both regions (explicit task IDs, worker streams, original lease
samples) and retains typed/plain task, checkpoint, intent/effect and outbox exports.
Record failure IDs, lease transitions, paired model decisions when available, cost
inputs/window/coverage and validity reasons. Missing evidence stays unknown.

Only after metrics capture AND Ram's audit verdict does Kamel reset approved
prefixes, possibly in a batch. A fresh confirmation is still required before each
new run. Resume skips credits/valid slots, never reuses a prefix, and preserves
invalid/interrupted attempts. Retries require explicit --retry-incomplete after
Kamel reconciles real state. Complete/classify C before A; B has zero new runs.
The full grid remains C→B→A, with no synthetic results in a live ledger.

Two complete new takeover traces can satisfy T41's independent metric checks while
providing T29 dashboard transitions and T35 direct runner S1 evidence. A failure
run does not satisfy the B/no-failure baseline; use a minimal approved B window if
still required. Demo crash output is direct S0 runner evidence only if its actual
controller artifacts establish that. No T48 execution, T53 or T55 work occurs here.
