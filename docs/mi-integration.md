# T29/T35 post-merge integration handoff

All verification here is local. Do not run experiments or operator scripts during
Ram's T39 audit. No live service requests or AWS operations were made for this
change. PR #97 merged as `31e5a7c`; this branch includes main `9b96fca` (including setup A #100 and service setup routing #106).
GitHub reports no Actions workflows, and neither main nor this branch contains
`.github/workflows`. Recheck before publication/deployment; a PR is not a release.

## Changes and dependencies

- Manual mode never invokes regional scripts. Explicit authorized script mode is
  retained. It restores A using `restore_region.sh A` without an instance count,
  then polls the **failover domain** `/region-health` until HTTP 200 reports
  `region=us-east-1`, `ok=true`, worker running and recovery healthy. Only then may
  it stop B. This has a bounded cleanup timeout; failure leaves B available.
  Dry-run does not claim live A confirmation and still requires fake AWS for
  offline tests. PR #98 may change the restoration default to two instances.
- The S1 coordination plan records A's agreed `/agents/slow-down-ms` value of
  approximately **3000 ms**. Kamel verifies/sets it before the authorized run;
  this runner does not set the parameter. Existing restoration scripts clear
  slowdown as part of their authorized operator cleanup.
- This PR makes no `service/` changes. Mazen's PR #108 owns the optional
  `recovered` queue marker, actual `task_resumed` emission and failure-ID propagation.
  At review, #108 is **open/unmerged**, head `f5cf3ba`. It is tested separately in
  an isolated local checkout, not merged into this branch.
- Setup A (#100), service setup routing (#106), and the five-ticket dataset (#101)
  are merged on main. Setup A restarts unfinished work from zero without progress
  checkpoints; B resumes its saved checkpoint. Do not switch setup on existing tasks.
- Reported release `fcbdd4d` includes table recovery and slowdown, but **does not
  contain this new task_resumed instrumentation**. After this PR and the needed
  teammate PRs merge, the deployment owner must deploy a descendant and verify
  `/region-health.appVersion` in both regions. This task performs no deployment.

## Actual resumed execution event (owned by PR #108)

PR #108's recovery queue message is:

```json
{"taskId":"run-ticket","iteration":2,"recovered":{"previousRegion":"us-east-1","previousStatus":"RUNNING","recoveredBy":"i-b"}}
```

Its worker emits immediately before executing a valid recovered message:

```json
{"timestamp":"UTC ISO 8601","runId":"worker-process-run","region":"us-west-2","taskId":"run-ticket","iteration":2,"eventType":"task_resumed","details":{"failureId":"fail-use1-example","leaseEpoch":1,"checkpointVersion":4,"resumeIteration":2,"previousRegion":"us-east-1","previousStatus":"RUNNING","recoveredBy":"i-b","setup":"B"}}
```

`resumeId` and `checkpointIteration` are optional consumer fields, absent from
#108. `resumeIteration` equals the event's iteration: zero with no checkpoint
for unfinished setup A, the saved checkpoint pointer for B. A missing checkpoint
at a nonzero pointer is insufficient evidence. `recovery_started` remains
only discovery evidence, never proof of resumed execution.

#108 reads `/agents/failure-id` through its existing cached SSM reader; its
`fail_region.sh` writes the same ID in both regions, and `reset_state.sh` clears
it. This PR does not duplicate those changes. Kamel must review/provision that
parameter and coordinate the updated scripts and service release after #108
merges. Required order: **merge #108 → Kamel applies its Terraform parameter →
only then use the updated failure script**. Otherwise `put-parameter` can create
the parameter first and a later Terraform apply fails with ParameterAlreadyExists.
The operator must reset between runs: restoration alone does not clear the SSM
failure ID, so a later S0 could inherit a stale S1 ID. The runner never resets
AWS data or parameters automatically. S0 or missing/unreadable SSM may produce null IDs; the calculator only
infers an association when the manifest, task, region and window are unambiguous.
No SSM access occurs in our local tests.

The marker represents a recovered delivery, not distributed exactly-once logging.
Unmarked deliveries or missing logs can leave incomplete coverage. Confirm actual
iteration/checkpoint traces before interpreting any recovered NEW task as lost work.
Logging failures must not prevent recovery.

## Correlation and work lost (preparation for T41, not T41 completion)

Raw inputs and source-normalized events retain original timestamps and null IDs.
The combined `events.jsonl` separately annotates inferred associations using:
unique manifest task ID, same run, affected task list, previous/affected region,
and one unambiguous failure window bounded by the next failure/run end. Explicit
IDs remain explicit. Inferred records have `sourceFailureId: null` and
`failureCorrelation: inferred_task_region_window`; ambiguous/unmatched records
remain unassociated. Optional repeated resume IDs are reconciled when present. Missing region evidence
or contradictory checkpoint boundaries cannot establish a reliable replay.

Work lost counts actual distinct iteration attempts repeated after a correlated
resume, only where an earlier attempt of that logical iteration was observed.
Setup A can repeat several iterations from zero; B repeats only observed replayed
work. The resume/checkpoint index itself is not a redo count. Attempts begun after the injection request but before takeover additionally
require older/newer lease-epoch evidence; otherwise their redo count is unknown.
Paired completion attempt IDs provide duration; missing durations remain unknown. Missing or
ambiguous resume evidence does not become zero. The runner still does **not**
assert complete iteration/tool/physical-effect/cost audits merely because files
were collected. Seven metric names, probe CSV and metric definitions are retained.
`auditCoverage.iterations` must be independently established during T41; the
normal runner deliberately leaves it unset. Do not enable it by guesswork.

## Prepared terminal commands — do not run live experiments during T39

Activate your isolated environment from the repository root:

```sh
source .venv/mi-day3-day5/bin/activate
```

**Independent read-only shallow probe.** This submits no tasks, changes no state
and needs no AWS credentials. It can observe the domain during Ram's audit without
running the experiment runner. Agree client-side observations with Ram; they are
not his experiment's authoritative trace. Use its own run ID and directory:

```sh
PROBE_ID="readonly-$(date -u +%Y%m%dT%H%M%SZ)"
python experiments/probe.py --url https://durable-agents.click --interval 1 --duration 600 --timeout 2 --run-id "$PROBE_ID" --output "results/$PROBE_ID/probe.csv"
```

**Dashboard, after coordination.** Starts in mock mode; select HTTP API for reads:

```sh
python dashboard/serve.py --api https://durable-agents.click --port 8080
```

Open `http://127.0.0.1:8080`. Default is one second **after the preceding cycle
finishes**, configurable to five seconds/manual. No periodic overlap; manual
refresh aborts the old request and generation checks reject late responses.
Use only the five known task IDs or the run's task-manifest.json. API mode reads
status/outbox (database aggregates) as well as health/tasks; during T39 prefer the
shallow probe alone rather than adding dashboard read load. No T55 redesign.

**Coordinated manual S1, only after T39 and explicit team authorization:**

```sh
test -f data/s1-long5.jsonl || { echo 'Update from main to obtain the reviewed dataset'; exit 1; }
EVIDENCE_DIR="$PWD/results/s1-evidence-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$EVIDENCE_DIR"
touch "$EVIDENCE_DIR/worker-a.jsonl" "$EVIDENCE_DIR/worker-b.jsonl"
# Replace with the actual deployment containing this PR and the chosen setup.
EXPECTED_APP_VERSION=REPLACE_WITH_VERIFIED_RELEASE
python experiments/run_experiment.py --config experiments/t35.yaml --dataset "$PWD/data/s1-long5.jsonl" --scenario S1 --setup B --runs 1 --operator Kamel --failure-mode manual --expected-app-version "$EXPECTED_APP_VERSION" --events "$EVIDENCE_DIR/worker-a.jsonl" "$EVIDENCE_DIR/worker-b.jsonl"
```

Before starting: Kamel confirms topology, healthy A/B deployment, A slowdown about
3000 ms, and the agreed setup/model/seed. The runner labels these settings, not
configures remote workers. Setup A requires a separately verified A deployment;
changing `--setup A` alone does not activate it.

Mazen/Ahmed export the **original JSON event messages** from each region to the
corresponding worker file during collection. Keep original CloudWatch/journal
exports too; journal prefixes are not JSONL and should not be fed to the runner.
Do not change an EC2 process RUN_ID mid-audit. Task IDs provide the join. Retain
all original attempt IDs, iteration completions/durations, checkpoint/lease data,
recovery_started/task_resumed and failure records. Missing/incomplete files remain
unknown; an empty export is not a complete audit.

Kamel follows the per-run coordination.json, captures script stdout, stderr and
exit statuses, fails A and starts B immediately when ready. At cleanup he restores
A using the script default, waits for **healthy A through the failover domain**,
then stops/restores B to its agreed setup and appends cleanup_confirmed after the
runner's request. If A cannot be confirmed, keep B available and report the blocker.
See docs/t35.md for the operator event format and authorized script-mode flags.
Do not use an old hardcoded `restore_region.sh A 1` command.

The runner retains config/revision, original dataset/hash, scoped task manifest,
client/raw/normalized/correlated events, script evidence, task/status/outbox
snapshots, probe CSV, timeline and metrics. Copy the complete run directory and
original exports together, not only metrics.csv. For T41, add region-specific
outbox/effect snapshots and coverage attestations from their owners, paired
iteration audits and any cost allocation/usage evidence being validated.
T41 then hand-checks two retained real runs; it does not block teammate deployment
or preparation of these coordinated experiments. No live result is claimed here.

### Operator's bounded read-only A confirmation (prepared, not executed)

After Kamel's `restore_region.sh A` has returned, run the following on his
coordinator terminal. Only if it exits successfully should Kamel stop B using the
agreed restoration command. A timeout means **leave B available**, not retry a
stop command. It does not modify any AWS resource:

```sh
python - <<'PY'
import time
from experiments.run_experiment import request_json
end = time.monotonic() + 660
while time.monotonic() < end:
    try:
        h = request_json('https://durable-agents.click', '/region-health', timeout=2)
        if (h.get('ok') is True and h.get('region') == 'us-east-1'
                and isinstance(h.get('worker'), dict) and h['worker'].get('running') is True
                and isinstance(h.get('recovery'), dict) and h['recovery'].get('ok') is True):
            print('Healthy A confirmed through the failover domain; Kamel may restore B now.')
            break
    except RuntimeError:
        pass
    time.sleep(min(1, max(0, end-time.monotonic())))
else:
    raise SystemExit('A not confirmed: leave B running and report the cleanup blocker.')
PY
```

These are per-socket HTTP timeouts, not a hard real-time DNS deadline; stalled DNS
can extend a call. The automated runner records the cleanup blocker on timeout.
No claim of browser rendering or live AWS verification is made by the local tests.

## Local verification and review

Final branch suite: **506 Python passed, 47 skipped; 14 JavaScript passed**.
The isolated #108 combination passed **516 Python tests, 47 skipped**, after
updating only its obsolete null-ID expectation in that disposable checkout
(the unmodified combination had 515 passes and that one assertion failure).
Its actual worker output with captured iteration traces proved three repeated
iterations for A and one for B in the local crash fixture. Tests use
Moto, in-memory state, loopback HTTP and fake AWS/curl commands; real AWS settings,
credentials and metadata access are disabled. The Setup A queue-shape regression
was reproduced before removing this PR's service changes, then passed unchanged.
The real FastAPI recovery test covers A/B outcomes; B also passes the T34 checker.
The isolated #108 check covers its actual producer with this calculator.

Instrumentation remains evidence, not a complete audit guarantee. Missing resume,
iteration, duration or physical-effect evidence stays unknown. In particular,
#108's old test expecting zero work lost with a null ID must be updated when
combined with this PR: unambiguous null IDs are correlated, so that fixture proves
two redone iterations. Ambiguous null IDs remain unknown rather than zero.

No live AWS operations, live probes, experiments, deployments or parameter changes
were performed. T41 hand verification and T55 are not implemented by this change.
