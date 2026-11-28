# Per-run metrics capture before reset (offline)

This procedure consumes a **finished copy** of a run packet. It never submits tasks,
contacts the application, reads AWS or changes a controller ledger. External probes
are operated in a separate session: obtain preserved CSV copies there. Do not point
these commands at a still-growing controller directory or an active probe file.

## What Ahmed sends after each run

Send a copy of the whole `runs/<runId>/` directory and its matching saved
`grid-ledger.json`/slot ID. Preserve invalid and interrupted attempts too. At minimum:

- `client-events.jsonl`: original `run_started` accepted task IDs and `run_finished`
  validity, collection status and observation deadline. `task-manifest.json` is the
  **planned** ticket list; it is not authoritative for accepted submissions.
- `config.json`, immutable `dataset.jsonl`, planned manifest, `summary.json`, original
  `events.jsonl`/metrics JSON/CSV and source mappings. Keep controller revision separate
  from the deployed application release and topology attestations.
- `worker-a.jsonl`, `worker-b.jsonl`, original CloudWatch export pages/report and rounds.
  Both streams must be scoped to the accepted tasks/window. File presence does not prove
  complete logs. Missing worker evidence leaves replay, physical effects and model
  decisions unknown even when tasks completed.
- `manual-events.jsonl`, original failure/restoration/slowdown logs and stderr/exit
  statuses, actual failure ID/confirmation and observation times, preflight/coordination
  and topology evidence. Failed injection or nonzero commands cannot become valid runs.
- Original `outcome-check.stdout.jsonl`, stderr, exit status, `outcome-check.json` and
  task/outbox observations. Ram supplies both regional table exports, `audit.json`,
  checkpoint/owner samples and the audit verdict before reset. A final snapshot is not
  a complete physical-execution or transient-history audit.
- Original cost-event JSONL or `cost-allocation.json`, windows, services, usage, rate
  provenance, coverage and allocation assumptions, if available. Otherwise cost is unknown.

Also preserve both regions' task/checkpoint/intent/effect/outbox exports, typed and plain
when supplied, under a `snapshots/` subdirectory. These are reset-sensitive raw evidence,
not inputs that need to be renamed or fabricated to satisfy the calculator.

## Attach the correct external probe copies

Put preserved segments under the **copied** packet's `external-probes/` directory. Keep
all original filenames/bytes, including overlaps and interruption rows. Every CSV row's
`runId` must match the original client run ID. Do not relabel another run's CSV or assign
a newly started probe to a historical run. Genuine matching internal `probe.csv` is also
retained separately. Choose external segments when supplied, otherwise the internal
stream. Never pool different clients: the first failure from one client and the first
B success from another do not define a measured failover interval.
The command below validates each supplied segment with the existing probe reader.

C-S1-3 `s1-c-1b96d537a292` remains invalid despite having a preserved probe. C-S1-4
`s1-c-89ce141c4dc8` is not assigned an outcome here. Its running probe must remain with
its owning session. Two independently accepted C takeovers with genuine matching
external traces can later address T41's failover checks; this capture alone does not
close T41 or establish that those two takeovers have occurred.

## Exact commands

From the repository root, with its development environment activated, choose a new
review directory each time. `PACKET` is an offline received copy, not a live location.

```sh
export PACKET=results/incoming/ACTUAL_RUN_ID
export CAPTURE=results/captures/ACTUAL_RUN_ID-review-01
mkdir -p "$CAPTURE"
```

Generate the existing importer's manifest from actual accepted IDs. This snippet adds
no events, timestamps, validity flags or measurements. Missing optional sources remain
missing. Pretty-printed cost-allocation JSON is converted only to a derived JSONL copy;
its original is retained among raw logs.

<!-- capture-manifest-python -->
```sh
python - "$PACKET" "$CAPTURE" <<'PY'
import json, sys
from pathlib import Path
from experiments.metrics import read_events, read_probes
packet, capture = (Path(p).resolve() for p in sys.argv[1:])
events, issues = read_events([packet / 'client-events.jsonl'])
starts = [e for e in events if e['eventType'] == 'run_started']
assert not issues and len(starts) == 1, 'need the original accepted run manifest'
run = starts[0]['runId']; meta = starts[0]['details']; ids = meta['taskIds']
assert ids and len(set(ids)) == len(ids), 'need unique accepted task IDs'
assert all(e['runId'] == run for e in events), 'mixed client run IDs'
for name in ('config.json', 'dataset.jsonl'):
    assert (packet / name).is_file(), 'missing ' + name
probes = sorted((packet / 'external-probes').glob('*.csv'))
if not probes and (packet / 'probe.csv').exists():
    probes.append(packet / 'probe.csv')
for path in probes:
    rows, errors = read_probes(path)
    assert not errors and rows and all(r['runId'] == run for r in rows), 'invalid/mismatched probe ' + str(path)
manifest = dict(runId=run, taskIds=ids, regions=meta['regions'],
    clientEvents=str(packet / 'client-events.jsonl'),
    events=[str(packet / p) for p in ('worker-a.jsonl', 'worker-b.jsonl') if (packet / p).exists()],
    probe=[str(p) for p in probes], config=str(packet / 'config.json'), dataset=str(packet / 'dataset.jsonl'))
for key, name in [('operatorEvents','manual-events.jsonl'), ('outcomes','outcome-check.stdout.jsonl'),
                  ('audit','audit.json'), ('samples','samples.jsonl'), ('outbox','outbox.json')]:
    if (packet / name).exists(): manifest[key] = str(packet / name)
if (packet / 'cost-allocation.json').exists():
    allocation = json.loads((packet / 'cost-allocation.json').read_text())
    with (capture / 'cost-events.jsonl').open('x') as f: f.write(json.dumps(allocation) + '\n')
    manifest['costEvents'] = str(capture / 'cost-events.jsonl')
manifest['rawLogs'] = [str(p) for p in sorted(packet.rglob('*')) if p.is_file()]
with (capture / 'import-manifest.json').open('x') as f: json.dump(manifest, f, indent=2)
print('Captured manifest for', run, 'accepted tasks:', len(ids), 'probe segments:', len(probes))
PY
```
<!-- /capture-manifest-python -->

Then run the **existing offline import CLI**:

```sh
python -m experiments.run_experiment --import-run "$CAPTURE/import-manifest.json" --output-dir "$CAPTURE/imports"
```

Every invocation creates a new `imports/import-<id>/`. Preserve its complete contents.
The command returns 0 only for importer-valid evidence; incomplete/invalid returns 1
and still saves diagnostics. It combines actual logs and probe segments, reconciles
identical overlaps, reports gaps/conflicts, checks dataset identity, calculates the
existing seven metrics and saves original source copies and SHA-256 digests. Different
client clocks are not assumed synchronized. Do not change audit coverage flags to get
complete metrics.

The importer conservatively suppresses numeric metrics when its packet-level checks
fail, even if some original observations remain useful. Preserve a **separate**
calculator output to capture those observations, using the existing calculator:

```sh
export IMPORT="$(python - "$CAPTURE/imports" <<'PY'
import sys
from pathlib import Path
paths = list(Path(sys.argv[1]).glob('import-*'))
assert len(paths) == 1, 'use a new capture directory for each review round'
print(paths[0])
PY
)"
python -m experiments.metrics --events "$IMPORT/events.jsonl" --probe "$IMPORT/probe.csv" --output "$CAPTURE/per-run-calculator.json"
```

This reuses original accepted IDs, boundaries and measurements; it does not repair or
invent missing evidence. Malformed source data still produces calculator errors.
The calculator's `valid` flag is **not** a replacement for the import/ledger verdict:
retain both, and do not promote invalid/incomplete slots based on this file. For example,
an interrupted/incorrect run can retain a measured probe interval while remaining
excluded from valid T53 aggregates. Missing measurements still remain null.

Inspect `summary.json`, `metrics.json`/CSV, `probe-coverage.json`, `history-audit.json`,
`duplicate-evidence.json`, copied outcome/audit evidence and `source-sha256.json`.
A missing original run boundary or unfinished collection cannot be reconstructed by
inventing events. Preserve such evidence as incomplete. Historical T41 snapshot-only
archives use `docs/t41-results/README.md`'s explicit snapshot workflow instead.

## Before confirming capture to Ahmed

Confirm the actual run/slot/failure IDs and accepted count, declared deadline, original
validity and any importer errors. Check the matching genuine probe window and retain all
segments even for invalid attempts. Confirm both workers/region exports and original
outcomes/samples/cost inputs are safely copied with hashes; list every missing item.
Check that an invalid attempt remains excluded and a retry has its own unique ID.

Send a factual handoff such as: "Run … / slot … captured at …; accepted N=…;
metrics/import verdict …; missing coverage …; original logs, probes, outcomes and both
replicas preserved; Ram audit verdict … / still pending." This is a template to use
manually; no message is sent by this tooling.

Kamel resets only after the metrics preservation confirmation **and Ram's audit/
preservation verdict** for the prefixes he approves. Capture completion is a data
preservation statement, not proof that all seven metrics are exact or acceptance of an
invalid experiment. If a reset-sensitive source is missing, report it before reset;
never promise it can be reconstructed afterward. Do not close #41 based on this step.

Ram's audit is still required for physical/observed money duplicates, skipped iterations,
version/ownership history, stale actions and replica checks. Partial or absent executor
logs cannot establish complete physical duplicate coverage. Paired resumed decisions and
full per-run cost allocations require their own source evidence too. Task DONE alone
establishes neither correctness nor the audit verdict.

## Feed the saved capture into T53

For the complete batch, copy the unchanged controller ledger and whole run folders into
`results/t48-export/`, preserving `runs/<runId>/`. No new wrapper index is required:

```sh
python -m experiments.aggregate --input docs/t53-evidence --input results/t48-export --output results/t53-final-review
```

This uses saved per-run calculator outputs. The controller ledger remains authoritative
for accepted slot validity; an offline import does not silently promote an incomplete
controller attempt. For a separately reviewed recalculation, an explicit T53 index may
reference the preserved `imports/import-<id>/metrics.json` plus original run identity,
accepted model mode, slot/status and supporting audit/outcome files. Conflicting values
or validity decisions require review, not overwriting the original ledger or packet.
Final results and T53 acceptance remain pending independent validation after the grid.
