# T41 initial real-run validation and remaining acceptance

Session 2 is isolated on `mi-live-acceptance`, based on reviewed T47 commit
`a9047b8`. PR #115 was still open when checked; it is not silently assumed merged.
The Session 2 PR targets `mi-day6-t47` until #115 merges; it must then be retargeted
to `main` and checked against upstream. Do not merge it into the T47 feature branch.
No AWS login, SDK resource calls, task submissions or failure/reset operations
are part of the analysis below. Public application GETs were explicitly allowed.

## Reproduce without AWS

The portable [results packet](t41-results/README.md) contains the reviewed tables,
charts, calculator results, source hashes and exact archive preparation commands.
Raw AWS exports remain private and ignored; reviewers use the existing team handoff.

Keep Kamel's original ZIPs and the previously verified extraction unchanged.
Use a new output directory outside the source evidence directory:

```sh
source .venv/mi-day3-day5/bin/activate
SOURCE=results/takeover-reset-verification-20261127T130248Z-d33b62
OUTPUT=results/t41-new-analysis
python experiments/t41_analysis.py --source "$SOURCE" --output "$OUTPUT" --phase independent
# Read the independent worksheet before running the calculator comparison.
python experiments/t41_analysis.py --source "$SOURCE" --output "$OUTPUT" --phase calculator
Rscript experiments/t41_charts.R "$OUTPUT"
```

The first phase uses standard-library arithmetic directly on raw records. The
second reuses EventCollector, scripts.check_outcomes.check, scripts.audit_run.audit
and the existing seven-metric calculator through a read-only ExportStore. It does
not invoke either AWS-backed CLI. The initial charts use base R, with no additional
Python dependencies. New output files cannot replace existing analysis files.

To rerun the calculator directly for one normalized packet:

```sh
python experiments/metrics.py --events "$OUTPUT/c-s1-r4/calculator-events.jsonl" \
  --snapshot-context "$OUTPUT/c-s1-r4/snapshot-context.json" \
  --output "$OUTPUT/c-s1-r4/fresh-calculator.json"
```

`--snapshot-context` supplies an accepted manifest, sourced terminal observations,
expected/actual outcomes and provenance. It cannot replace original runner or DONE
events, overwrite existing output, manufacture exact task_done timestamps, or
promote attempt/executor audit coverage. The calculator marks this as external
snapshot analysis, not valid original runner collection. No fake run_started,
run_finished, task_done, or outcome_verified events are added to worker logs.

Load `$OUTPUT/batch-summary.json` in the existing dashboard's local summary panel.
Exact recovery values remain null; separately labeled upper bounds are visible.
Live/mock mode and global-versus-monitored counts are separate from this summary.

## Initial results and limits

Both runs are valid **takeovers from the supplied exports**: five tasks execute in
A and resume in B with the exact failure ID, then finish correctly in B. Both
replicas contain the same 88 records: 5 META, 5 checkpoints, 36 intents, 31 effects,
11 outbox rows. Five final-answer intents correctly have no tool effect. No rows,
lease state, outcomes or worker events need to be re-exported merely to repeat
these offline checks. Reset-sensitive preservation remains verified.

| Metric | Run 4 | Run 5 | Interpretation |
| --- | --- | --- | --- |
| Completion/correctness | 5/5, 100% / 100% | 5/5, 100% / 100% | Verified from manifest, checkpoints, outcomes and outbox |
| Probe-defined failover | Unavailable | Unavailable | No historical probe CSV; operator domain times are different observations |
| Exact task recovery | Unavailable | Unavailable | No original task_done events |
| Operator DONE upper bound | 126.814610 s | 151.866518 s | Grouped status observation minus failure confirmation; coarse heading/time-skew limits |
| Total work lost | Unknown | Unknown | No certified complete attempt audit; post-failure redo is supplemental |
| Observed pre-takeover replay | 2 attempts, 0.126 s redo | 0 observed | Supplemental evidence, not certified total work lost |
| Logged duplicate attempts | 0 observed | 0 observed | Not proof of complete attempt coverage |
| Duplicate surviving outbox keys | 0 observed | 0 observed | LWW and replication do not establish physical exactly-once |
| Confirmed duplicate physical effects | Unknown | Unknown | No executor effectId ledger |
| Comparable replayed model divergence | Undefined | Undefined | No paired original/resumed model decision for a replay |
| Final replica state | Equal | Equal | Not evidence of zero transient divergence |
| Full cost per task | Unavailable | Unavailable | No complete per-run usage/allocation |

Per-task conditional DONE intervals are in `per-task.csv` and `independent.json`.
The lower endpoint is the final iteration_completed timestamp; the upper endpoint
is terminal META.updatedAt. Source code at release 2880363 sets DONE, then releases
the lease, and release overwrites updatedAt. These intervals assume service clock
ordering; cross-host skew is unmeasured. Do not present META.updatedAt as an exact
DONE event, or task_resumed as task completion. Raw operator status headings supply
only a later grouped observation (20:47:20Z for r4, 21:37:45Z for r5).

Failure confirmations are 20:45:13.185390Z / 21:35:13.133482Z on Nov 26 UTC.
Injection starts are 20:45:00.265036Z / 21:35:00.133895Z. The confirmation is the
agreed task-recovery origin; the earlier start only selects the availability
window. Domain observations (63 s / about 75 s after launch) are not the metric's
first-failed-probe to B-response-completion interval.

The partial cost worksheet uses PR #114's measured nominal-C rate, $0.146/h:
`rate * (earliest META.createdAt to grouped DONE observation) / 3600 / 5`.
Its reference allocations are about $0.00209917 / $0.00230670 per accepted task.
This assumes nominal 2A+1B capacity even during failure and excludes cleanup,
actual scale/termination history and several service allocations. It is a
reference-budget estimate, NOT actual experiment cost or a complete metric.

### Discrepancies to keep explicit

- Raw A events are not in chronological order. Derived timelines sort copies;
  originals retain their original order and source line references.
- Run 5 lacks lookup_payment completion events for v1-23 iteration 3 and v1-31
  iteration 3; effects/checkpoints are preserved. Do not invent those events.
- In Run 4, A starts v1-31 iteration 3 at 20:45:23.104069Z and v1-38 iteration 2 at
  20:45:26.423018Z, after failure confirmation. B redoes them in 52 ms and 74 ms.
  docs/metrics.md describes work attempted **before failure**. The counter previously
  admitted older-epoch attempts begun after failure but before takeover; it is now
  corrected to use the failure-confirmation cutoff, not probeWindowStart or epoch
  metadata, for prior-work eligibility. The strict observed count is zero; the
  broader supplemental replay count is two. Totals stay unknown without complete
  attempt coverage. A before-takeover metric would require an explicit contract
  change; the existing definition is not silently changed here.
- PR #117's narrative all-DONE times differ from the raw grouped observations by
  seconds. Worksheets use the original logs and preserve their coarse resolution.
  Its “no iteration ran twice” wording should distinguish interrupted attempts
  from duplicate completed/committed work. This branch does not edit that PR.
- The strict event-only calculator correctly rejects missing original runner
  boundaries. Explicit snapshot context permits supported counts/bounds without
  pretending that teammate-run experiments were orchestrated by our runner.

## Acceptance matrix

Authoritative source: docs/10-Day-Execution-Plan.md Days 1, 3, 4, 5 and backlog
T11/T29/T35/T41. Closed issues/merged code are not substituted for live evidence.

| Task / criterion | Classification | Evidence or remaining requirement |
| --- | --- | --- |
| T11 definitions/helper/config and local probe CSV | Completed and verified | Existing implementation, golden fixtures, local FastAPI/probe tests |
| T11 all-five metric sign-off | Blocked by missing evidence | PR #79 head c1cd805 unchanged; five/six signature, dataset validation/orchestration/reset wording remain as already reviewed; §15 broadly matches |
| Issue #3 group CLI identity | Blocked by missing evidence | No group authentication; no login or STS attempted in Session 2 |
| T29 API/proxy and known-task data | Completed and verified | Authorized HTTP reads and loopback-proxy data check: 10 real tasks DONE, global 113 DONE, outbox 238 at observation time; release 2880363/setup C |
| T29 mock, polling, partial failures, local FastAPI | Completed and verified | Local integration/JS suites; no service endpoint changes |
| T29 continuous >=10-minute probe | Completed and verified | Existing r2 original: 897 successes across 899.402436 s; maximum start gap 1.005115 s; not r4/r5 evidence |
| T29 visual browser and live completion transitions | Partially verified | Node DOM/data render works; browser host unavailable; no new task submissions/transitions observed |
| T29 setup B no-failure, 5-ticket runner CSV | Implemented but awaiting live acceptance | Manual setup C baseline runs are not this pipeline; use coordinated B window, not unapproved submissions |
| T35 local orchestration/recovery/timeline/outbox counters | Completed and verified | Existing local/fake-AWS tests and real export normalization |
| T35 real Run4/5 ingestion | Completed and verified | External teammate experiments, explicit failures/resumes, offline outcome/audit checks; not live runner orchestration |
| T35 live S0 runner output/CSV | Implemented but awaiting live acceptance | Reuse next approved T48/demo crash window with this runner, not another failure solely for evidence |
| T35 S0 failover metric | Not applicable | Local-only S0 has no A-to-B failover metric |
| T41 two real takeover candidates/correctness | Completed and verified | r4/r5 supplied archives and cross-checks; PR #117 corroborates validity |
| T41 supported values versus independent worksheet | Partially verified | Completion and recovery bounds agree; unknown metrics remain unknown |
| T41 probe-defined failover | Blocked by missing evidence | Historical probe absent locally/archives/GitHub; do not substitute r2 or a new probe |
| T41 exact DONE/recovery and total work lost | Partially verified | Bounds/observed attempts retained; exact DONE absent; work-lost cutoff corrected but complete attempt coverage unavailable |
| T41 physical duplicates/divergence/full cost | Blocked by missing evidence | No complete executor/paired-decision/per-run cost evidence; final snapshot equality is a separate fact |
| T41 initial tables/charts/dashboard summary | Completed and verified | Reproducible initial two-run outputs; no full T53/T55 implementation |

**T41 is not ready to close.** A safe reset verdict remains valid; it is unrelated
to this missing metrics coverage. No additional raw table exports are requested.

## Prepared procedures and minimal handoffs (not executed)

- Ahmed: confirm whether r5 is credited as C/S1 run 2. PR #117 documents a valid
  takeover but still leaves grid counting to freeze; do not auto-edit T47 credits.
  Review the cutoff correction against the existing definition; the two explicit
  later attempt pairs remain supplemental, not official pre-failure work lost.
- Kamel/Ahmed: locate any existing original r4/r5 probe CSVs. If none exist, retain
  the missing value; collect the normal pre-failure A/failed/B probe trace during
  upcoming authorized T48 runs. Do not rerun merely to replace an inconvenient gap.
- Mazen/Ram: provide any already-existing complete attempt/executor/paired-decision
  audit only if retained. The supplied state is sufficient for offline correctness;
  do not repeat exports. Future T48 runner observations provide task_done timing.
- Kamel: use existing run-specific usage/allocation if available; otherwise keep
  full cost unknown and collect the planned T48 cost inputs. Do not query billing
  from this workstation.

For the still-required B/no-failure pipeline, Kamel first confirms setup B,
version/topology, idle/clean state and an authorized window. Copy t35.yaml to a
new local config, set `failure.trigger: none`, keep `data/s1-long5.jsonl`, and run
one existing-runner repetition with a new output directory and the required fresh
operator confirmation. For a required S0 run, use the existing targeted crash hook
(`--scenario S0 --crash-point after_tool --crash-iteration 2`) during the team's
already-approved crash window. These commands submit tasks; NONE were executed.

Prompt 1 left these changes uncommitted. Prompt 2 independently reviews the code,
schema boundaries, calculations and acceptance claims before delivery. Neither
prompt approves PRs, closes incomplete issues, runs T48, or implements T53/T55.

### Prompt 2 independent review

The second review recalculated both runs directly from the ZIP/table/history/log
records without importing the worksheet or calculator. Counts, outcomes, failure
IDs, DONE bounds, two supplemental Run 4 replays (52 + 74 ms) and Run 5's missing
completion lines agree. Both SAFE TO RESET verdicts remain valid.

Additional corrections use each task's actual observation for its recovery upper
bound, reject stale nonterminal snapshots and affected tasks already observed DONE
before failure, classify mixed bounded/censored recovery as partial, reject unused
snapshot run contexts, flag unverified outcome coverage as partial, reject duplicate
export keys and derive the observed snapshot duplicate count instead of fixing it
at zero. None of these corrections changes the two real-run numerical results.

Full regression: 616 Python passed, 47 skipped; targeted metrics/snapshot/resume:
82 passed. JavaScript: 19 passed, including real-summary DOM rendering. The offline CLI grid passed all eight applicable cells; A/S2 remains not
applicable. A second analysis with SDK/network/subprocess calls blocked reproduced
independent and calculator JSON byte-for-byte. Browser-host access remains
unavailable; DOM/model tests are not visual acceptance.

### Exact baseline preparation (local file creation only; live command deferred)

After Kamel supplies the non-secret version/topology and authorizes the setup-B
window, the following prepares an isolated config. Replace the example topology
with Kamel's actual confirmed values; it is not a live observation or a capacity
change. Do not execute the last runner command before coordination.

```sh
export APP_VERSION=VERSION_CONFIRMED_BY_KAMEL
export CONFIRMED_TOPOLOGY_JSON='{"A":2,"B":0,"maxInstances":4}'
export BASELINE_CONFIG="results/t29-baseline-$(date -u +%Y%m%dT%H%M%SZ)/config.yaml"
python - <<'PY'
import json, os
from pathlib import Path
import yaml
from experiments.config import load_config
path = Path(os.environ['BASELINE_CONFIG']).resolve()
path.parent.mkdir(parents=True, exist_ok=False)
config = load_config('experiments/t35.yaml')
config.update(setup='B', runs=1, dataset=str(Path('data/s1-long5.jsonl').resolve()),
              output_dir=str(path.parent / 'runs'),
              expected_app_version=os.environ['APP_VERSION'],
              expected_topology=json.loads(os.environ['CONFIRMED_TOPOLOGY_JSON']))
config['failure']['trigger'] = 'none'
with path.open('x') as stream:
    yaml.safe_dump(config, stream)
PY
# DEFERRED LIVE SUBMISSION: only in the approved window, with fresh Kamel
# clean_start_confirmed (setup B/version/topology/slowDownMs 20000) in the
# manual-events.jsonl path printed for this unique run.
python experiments/run_experiment.py --config "$BASELINE_CONFIG" --operator Kamel
```

This baseline never injects a failure and does not switch setups or reset data.
For S0 in an approved crash window, prepare another unique config with the agreed
setup/version/topology and use the existing `--scenario S0 --crash-point after_tool
--crash-iteration 2` options. The named operator performs/records arming, reset and
cleanup; this workstation does not execute AWS-changing commands.
