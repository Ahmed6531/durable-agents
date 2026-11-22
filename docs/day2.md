# MI Day 2 integration notes (T20)

This is local technical implementation, not team sign-off or AWS verification.
`service/` still contains no app; Day 1 contracts are drafts. No infrastructure,
agent loop, tool, lease, checkpoint or state-store implementation is replaced.

## Provisional HTTP shapes

The contracts name `/health`, `/status`, `POST /tasks`, `GET /tasks/{id}` and
`/outbox` but do not freeze response bodies. The plan also requires `/tasks` for
the dashboard. The following assumptions are isolated in
`experiments/local_api.py`, the runner and `dashboard/data.js`; Mazen must approve
or provide the actual shapes before AWS integration.

| Request | Local response |
| --- | --- |
| GET /health | 200 `{ "region": "us-east-1", "simulation": true }`; 503 during simulated interruption |
| GET /status | 200 `{ "region": "us-east-1", "simulation": true, "total": 0, "counts": {"NEW":0,"RUNNING":0,"DONE":0,"FAILED":0} }` |
| POST /tasks | Body `{ "taskId":"t1", "ticketText":"Synthetic ticket", "runId":"optional-correlation" }`; 201 task object |
| GET /tasks/{id} | Task object with taskId, ticketText, status, iteration, ownerRegion; DONE adds actualOutcome. Unknown ID: 404. |
| GET /tasks | 200 `{ "tasks": [...], "simulation": true }`; unpaginated complete list |
| GET /outbox | 200 `{ "records": [], "simulation": true, "auditComplete": false }`; no physical-effect evidence |

Empty/malformed POST bodies or missing fields return 400, duplicate IDs 409,
unknown routes 404. The local server sends CORS headers, supports OPTIONS, binds
only to 127.0.0.1 and permits no AWS operations. Negative tests use real HTTP 500,
slow, malformed and missing-field responses from test handlers.

The standalone server simulates NEW → RUNNING → DONE based on elapsed monotonic
time. Tests/runner may pass a **local-only** `simulation` object with outcome and
completion_seconds; production requests never include it. These are synthetic
outcomes, not executions of Ahmed's stub or payment tools. The sample intentionally
has one matching and one wrong outcome. The runner's local failure endpoint
`POST /__simulation__/failure` briefly returns 503 and changes the region for
S1/S3; S0/S2 remain in A. This is an availability simulation only. A supplied API that reports simulation=true
also remains labeled as a simulation even when the runner did not create it. A/B/C are run
labels here, not implementations of durability or standby infrastructure. S0/S2
crash hooks/checkpoints and S3 slow-worker semantics remain unimplemented by the
simulator; the saved summary states these limitations. No measured local number
is an AWS failover or correctness result.

## Runner

`python experiments/run_experiment.py --local --scenario S1 --setup B --runs 1`
uses `experiments/local.yaml` and a new temporary HTTP server for each repetition.
Without `--local`, the default is `experiments/example.yaml`. CLI options override
scenario, setup, runs, service URL (`--url`), output directory and seed. Other timing
settings are in YAML. Paths resolve relative to the configuration file; CLI output
directories resolve relative to the current directory. Invalid/nonfinite timing,
invalid YAML/enums, empty/duplicate datasets and unavailable files fail explicitly.

`failure.trigger: none` is an explicit Day 2 baseline extension. Nonlocal failure
runs fail **before submission** because the repository has no approved injector.
There is no arbitrary shell-command hook. Local runs use after_seconds as the
simulation trigger time (plus slow_seconds for S3); crash-point labels do not
execute the production SSM hook. Bedrock local mode is rejected. Model/setup/seed
are recorded, not silently applied to an unimplemented external worker. A live
service must confirm and implement them before comparative experiments; running
against an API does not configure its worker or standby topology.

Each repetition gets a unique runId and directory with resolved config, revision,
base seed and repetition index, SHA-256 dataset hash and original dataset bytes,
dirty-worktree marker, client events, incremental probe CSV, probe process log, task/status snapshots,
metrics JSON/CSV, and a summary with validity/errors/simulation limits. The local
server resets by construction. External reset is the service/operator's
responsibility; duplicate task IDs are reported as rejected submissions, not
silently reused. Raw input files supplied by `--events FILE ...` and
`--cost-events FILE` are copied into the run directory after observation. Producers
must use the runId sent with each submission. Only that run's events enter its
metrics; raw copied files preserve all records. Missing requested inputs invalidate
the summary and metrics. No uncontracted events/cost API endpoint is assumed.

HTTP calls have finite socket timeouts and bounded body sizes, task polling has a
monotonic deadline, and subprocess cleanup is bounded with interrupt/kill fallback.
The Day 1 probe retains its documented per-socket timeout limitations. DNS or a
trickling response may extend a single HTTP call; this is not a hard real-time
system. Unreachable API, rejected submissions, missing trigger, timeout, interruption
or failed probe preserve partial artifacts and mark the run invalid. Task FAILED
is a measured terminal outcome, not necessarily an invalid experiment.

The runner emits task_done only from observed DONE responses. It emits verification
only when an expected outcome and actual outcome exist; local verification is
synthetic equality. External verification additionally requires the provisional
`outcomeEvidenceComplete: true` response flag: the service must have checked final
state and effects before claiming that flag. Otherwise DONE is unverified. Client
collection does not assert complete worker/executor audits. Work lost, physical
duplicates, divergence and cost remain unknown without their producer evidence.

## Calculator input, reconciliation and output

`python experiments/metrics.py --events FILE [FILE ...] --probe probe.csv --config experiments/local.yaml --output results/metrics.json`

The output path must end in .json; the companion .csv must not collide with an
input file. JSONL is validated and grouped by runId; timestamps must be timezone-aware. Legacy
numeric ts/event aliases are accepted as input. Unknown future event names are
retained without being counted. Identical deliveries are removed; per-operation
attemptId/effectId also reconcile re-delivery with a changed timestamp or regional
replicated copy. Conflicting payloads under one operation ID invalidate the run
instead of double-counting. Events are sorted by time; no cross-host ordering
stronger than synchronized UTC is claimed. Blank/truncated/malformed lines,
nonfinite JSON constants or numeric overflow, missing files, invalid probe rows and semantic conflicts
are reported. Verification must agree with any recorded DONE outcome and run
datasetHash; otherwise the run is invalid. Input errors invalidate affected calculations conservatively; JSON
null means unknown, never an assumed zero. The CLI exits nonzero on input errors.
A genuinely absent metric (such as cost) is normal and remains unknown.

Results contain `runs[runId].metrics`, seven named objects with value, status and
reason. Nested failureId/task keys retain per-task and per-failure observations.
Recovery has explicit censoring bounds at run end. Each failure's recovery time
uses its first subsequent DONE; a later injection does not erase that observation. CSV has runId, metric, status, JSON-encoded
value and reason; complex values are not flattened into misleading averages.
No aggregation across scenarios/setups is attempted in T20.

The calculator follows [metrics.md](metrics.md). The fixture notes show the manual
arithmetic. Two **provisional collection details** make evidence coverage explicit:

- `run_finished.collectionComplete` confirms accepted-task/terminal collection for
  the observation window, not a physical-effect audit.
- `run_finished.auditCoverage` has independent booleans `iterations`,
  `tool_attempts`, `outbox_records`, `side_effects`. Missing coverage produces null
  counts, including for a perfectly empty final outbox. These flags require
  complete producer audit/ledger collection, not merely a successful HTTP fetch.

Redo durations require paired iteration_completed attemptIds. A missing completion
retains a known iteration count but unknown redo time. Divergence uses the paired
actions and attempt IDs in divergence_checked; missing pairs are uncomparable.
Costs require complete source/window/allocation/service coverage; estimates also
require priceSource, priceDate and usage evidence. Overlapping
allocations or mixed billing/estimate coverage are rejected or unknown rather than
summed twice. The calculator never fetches prices or guesses missing costs.

## Dashboard

Buildless HTML/CSS/vanilla JS. Mock demo is explicit and uses synthetic data. API
mode fetches real `/status` and `/tasks` with a four-second request bound, manual
refresh and a selectable periodic refresh. An API response with simulation=true
stays visibly labeled. Switching to mock does not hide an API failure automatically.
Errors clear displayed values; loading/empty states and unknown fields are visible.
Task strings use textContent, not HTML. No credentials are stored or sent by the UI.

The data adapter accepts an unpaginated tasks array or `{tasks:[...]}` and the status
shape above. It derives counts from known statuses when no count is supplied;
unknown statuses produce unknown counts rather than zero. Optional outboxCount is
shown only when supplied. `/status` and `/tasks` are independent snapshots and can
differ during transitions; a future paginated API will need an explicit adapter.
Responsive styles and keyboard labels/focus are present. Node tests cover rendering,
refresh scheduling, errors, mock/API separation and real HTTP/CORS compatibility.
Browser visual verification depends on browser access; do not infer it from Node.

## Day 3 owners and decisions

- Ahmed: dataset/expected outcomes, actual agent/tool event producers, seed/model/
  setup application and independently auditable physical side effects.
- Mazen: final response shapes, task list endpoint, real service/CORS, outcome
  evidence and supported worker configuration; reset/isolation for repeated runs.
- Ram: worker/checkpoint/effect audits, replay IDs, snapshots and replication evidence.
- Kamel: deployed URLs/regions, safe inject/restore/reset scripts, setup topology,
  measured cost allocation and AWS permissions. No such scripts are invoked here.
- All five: approve Day 1 metric/schema additions and these provisional HTTP,
  baseline-trigger, verifier and audit-coverage fields before contract freeze.

Day 3 integration order: confirm shapes; connect dashboard/probe to A; collect real
producer events for a baseline; reconcile calculator output by hand; then wire
approved failure scripts and prove reset/restore before attempting AWS failures.
