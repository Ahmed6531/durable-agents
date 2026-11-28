# Measurements (MI — Mohammad Hazem Idilbi)

DRAFT for all five teammates to approve; technical implementation is not sign-off.
This specifies the Day 2 calculator and runner inputs, not measured results.
Failures are simulated. Group results by scenario, setup and model mode; report
median, minimum, maximum, valid sample count, missing count and invalid-run reasons.
Never turn missing observations into zero. Retain raw JSONL, probe CSV, dataset
version, configuration and per-region outbox/effect snapshots for each run.

## Shared events

`from agent.events import log_event`

```python
log_event("s1-b-001", "us-east-1", "ticket-01", 2, "tool_started",
          attemptId="call-12", key="ticket-01#2#issue_refund",
          tool="issue_refund", args={"amount": 25},
          jsonl_path="results/s1-b-001/events-a.jsonl")
log_event("s1-b-001", event="run_started", scenario="S1", setup="B", seed=7)
```

Each JSONL line is one object:

```json
{"timestamp":"2026-11-22T12:00:00+00:00","runId":"s1-b-001","region":"us-east-1","taskId":"ticket-01","iteration":2,"eventType":"checkpoint_saved","details":{"version":4},"ts":1795348800.0,"event":"checkpoint_saved"}
```

| Field | Meaning |
| --- | --- |
| timestamp | Time the event is emitted, ISO 8601 aware UTC, after the named fact unless the event says started. |
| runId | Required nonempty string; unique per repetition, shared by clients, workers and tools. |
| region | AWS region string; null for client-wide events. Map A and B in run configuration. |
| taskId | Nonempty string or null for experiment-level events. |
| iteration | Nonnegative integer or null when not applicable. Same logical iteration on retry/resume. |
| eventType | Required nonempty string; names below are recommended, other names remain allowed. |
| details | Object of event-specific keyword fields; JSON serializable, finite numbers only. |
| ts, event | Compatibility aliases: epoch seconds (float), and exactly eventType. Do not confuse ts with the store's epoch milliseconds. |

The existing five positional arguments `(run_id, region, task_id, iteration, event)`
and keyword `**details` remain valid. Omitted optional fields are present as JSON null.
`jsonl_path` is a new reserved keyword, not a detail field. It appends to that file;
otherwise `EVENT_LOG_PATH` selects the local file. Stdout is always emitted too.
Parent directories are created. Each line is serialized before writing, then
flushed. Invalid input, serialization errors, open/write/flush failures propagate.
If stdout fails after the file succeeds, the file already contains the event;
do not blindly retry. Files are UTF-8. Use separate files per process/region;
the helper serializes threads in one process, not distributed writers. Flush
preserves completed writes on Ctrl+C, not power loss; a killed process may leave
a truncated last line. A reader must flag that line and mark coverage incomplete.
The logger refuses to append to a nonempty file without a final newline, preserving
its bytes so the damaged tail can be reviewed/repaired before logging resumes.

Ordering is file order within a process; timestamps are not a distributed total
order. Synchronize host clocks; retain region, attempt IDs and lease epochs.
A missing success event is unknown, never evidence of a failed side effect.
Retain raw events without deduplicating retries. Snapshot simulator state before
reset. Do not log credentials or real payment/customer data.

### Required producer events for Day 2 integration

All task events carry runId, region, taskId; iteration events also carry iteration.
Fields below belong in details. IDs are strings, durations milliseconds, costs USD.
Log starts before the operation and successes only after confirmation. An operation
can fail between its state write and log emission; reconcile against snapshots.

| Event types | Required details and purpose |
| --- | --- |
| run_started | scenario, setup, seed, modelMode, dataset, datasetHash, taskIds (fixed denominator), regions `{A,B}`, config snapshot, codeRevision. |
| run_finished | valid, invalidReason (null if valid), observationEnd, collectionComplete; fixes the reporting window. |
| task_submitted, task_started | submitted ticket ID; task_started also attemptId and leaseEpoch. Submission is successful acceptance; record rejected submissions separately as task_submission_failed with error. |
| iteration_started, iteration_completed | attemptId (unique execution, reused on its paired events), leaseEpoch; completed also durationMs covering the iteration. |
| model_started, model_completed, model_failed | attemptId per actual call, mode, modelId; completed adds durationMs, inputTokens, outputTokens, action `{tool,args}` or final answer; failed adds error and durationMs, token counts if known. Log retries separately. |
| tool_started, tool_completed, tool_failed | attemptId per actual call, key (`taskId#iteration#tool`), tool, args; completed adds replayed, ok, result, durationMs; failed adds error and durationMs. |
| intent_recorded, effect_recorded, checkpoint_saved | Confirmed writes: intent includes key and action; effect includes key and result; checkpoint includes version and last completed iteration. Writes rejected as already existing are record_conflict with recordType and key. |
| outbox_written, side_effect_applied | key and effectId (unique physical application), tool; side_effect_applied is emitted by the simulator/executor after applying the effect, not by the caller on receiving a response. outbox_written adds writerRegion. |
| failure_injected | failureId, scenario, mechanism, affectedRegions, affectedTaskIds; emit at confirmed injection, including crash point if applicable. Injection request alone is failure_injection_started; failed injection invalidates the run. |
| task_failed, lease_lost | error, attemptId, leaseEpoch when applicable. task_failed is a confirmed FAILED status. |
| recovery_started, task_resumed | failureId, leaseEpoch, checkpointVersion (null without checkpoint), resumeIteration, previousRegion; recovery_started marks discovery, task_resumed marks actual resumed execution. Producers: recovery_started by the recovery job (failureId null), task_resumed by the worker that runs the recovered message, with failureId from SSM /agents/failure-id (set by fail_region.sh, none after reset_state.sh). |
| task_done, outcome_verified | task_done after durable DONE, includes actualOutcome; outcome_verified includes correct (boolean), expectedOutcome, actualOutcome and datasetHash. Verification compares final state and side effects, not only answer text. |
| divergence_checked | failureId, iteration, originalAttemptId, resumedAttemptId, originalAction, resumedAction, diverged (boolean); compare normalized tool + args or final answer against persisted intent/pre-failure trace. |
| cost_recorded | amountUsd, source (billing or estimate), windowStart, windowEnd, allocationMethod, includedServices, coverageComplete; estimated prices require source/date, token and resource usage. |

Use these names consistently when producers are added; Day 1 does not instrument
unimplemented workers, model wrappers, tools or state stores. In particular a
write-once outbox cannot provide a complete physical side-effect audit by itself.

## Seven metrics

1. **Failover time (seconds).** From the **first failed probe** in the injected
   outage window to the **first successful response served by region B** after
   that failure: `B.completedAt - failed.timestamp`. Select the failure window
   using failure_injected and the run deadline, not unrelated pre-run failures.
   A probe succeeds only with HTTP 200, valid JSON object and nonempty region.
   Requires CSV timestamp, completedAt, success, statusCode, region, plus region
   mapping and failure window. Do not substitute DNS change time or injection
   time. No failed probe or no later B success means unavailable (with reason);
   no B success by deadline is right-censored, report the observation bound too.
   S0/local-only failure is not applicable. Resolution depends on interval, request
   latency, client DNS caching and network path; one client is not global availability.

   T35 collection detail: when a script confirms failure only after waiting for
   health to go down, `details.probeWindowStart` may contain the matching
   `failure_injection_started` timestamp. It must not follow confirmation. This
   optional bound selects outage probes; it is not the failover duration's start
   operand. Confirmation and recovery timestamps remain unchanged. Inputs without
   this detail retain the original failure-confirmation window behavior.

2. **Task recovery time (seconds).** For each task listed in
   failure_injected.affectedTaskIds and unfinished at injection,
   `first post-failure task_done.timestamp - failure_injected.timestamp`.
   Correlate by runId, taskId and failureId; use first DONE only, not duplicate
   completion messages. Also report correctness separately below. Missing
   injection or task correlation makes this unknown. No DONE by run end is
   right-censored at `observationEnd - failure timestamp`, not zero and not a
   completed-task sample. Cross-host clock skew limits precision; report negative
   durations as invalid. Multiple failures are separate windows, not pooled.

   For regional scenarios, a failure ID alone does not establish takeover. Require
   a matching in-window `task_resumed` in configured B, consistent `previousRegion`
   (A when supplied), and actual prior execution in A for that task/run. Missing or
   ambiguous region evidence leaves completed-task recovery unavailable, recorded
   in `unverified_tasks`; `regional_takeovers` counts only qualified tasks per failure.
   Unfinished affected tasks without a resume may remain censored, not confirmed
   takeovers. Explicit S0 instance-crash recovery retains same-region measurements.

3. **Work lost (iterations and seconds).** Repeated logical work after takeover:
   for each `(taskId, iteration)` attempted before failure, count new
   iteration_started attempts after task_resumed for the same iteration.
   Sum these repeated attempts (including additional redos) for iterations lost.
   Sum their iteration_completed.durationMs / 1000 for redo time. Requires
   attemptId, taskId, iteration, failureId/resume boundary, starts/completions and
   checkpoint/resume metadata. A prior partial attempt counts as attempted work;
   do not infer work solely from a checkpoint index or sum overlapping model/tool
   durations. A new iteration is not lost work. No repeats with complete logs = 0;
   missing starts make the count a lower bound, and unfinished redo durations make
   time incomplete. This measures replay overhead, not exact CPU time discarded
   before the failure. A future CPU-waste metric needs profiling.

   Regional replay uses the same qualified A-to-B resume boundary as recovery and
   counts redo execution in B, never A's local recovery or continuing/stale attempts.
   S0 same-region redo remains supported. Recalculate old affected calculator outputs
   from preserved events; aggregation consumes saved metrics, not raw resume events.

4. **Completion rate (percent).** Fixed denominator `N` is the accepted taskIds
   recorded in run_started (emit the fixed manifest after submission, before failure).
   At the declared deadline report both `100 * unique DONE tasks / N` and
   `100 * unique DONE tasks verified correct / N`. A verifier must check expected
   outcomes and side effects using the versioned dataset. Requires task_submitted,
   task_done, outcome_verified and run_finished; reconcile terminal status with
   the collected store snapshot. Missing verification is unverified, never correct;
   list correct/incorrect/unverified and unfinished/FAILED counts. Missing manifest
   or incomplete terminal-state collection makes the rate unknown; N=0 is
   undefined. Exclude rejected submissions from N but report them separately.
   DONE alone is operational completion, not proof of correctness.

5. **Duplicate executions (counts, three separate observations).** Group within
   runId by stable tool key, across both regions:
   - Duplicate tool attempts = `sum(max(tool_started count per key - 1, 0))`.
     Requires distinct attemptIds for actual calls; transport/log duplicates are
     reconciled by attemptId. Includes safe replays and lookup retries.
   - Duplicate outbox records = `sum(max(distinct physical records per key - 1, 0))`
     over both region snapshots and outbox_written audit. Replicated copies of
     the same write/effectId count once. LWW may erase competing writes, so a
     final table snapshot alone is a lower bound, not a history.
   - Confirmed duplicate side effects = `sum(max(distinct effectIds per key - 1, 0))`
     from side_effect_applied executor audit/simulator ledger. A replayed=true
     response is not another application. Confirmed applications must have distinct
     IDs even when the idempotency key collides across regions.
   Missing call logs, physical-write IDs or executor audit makes the corresponding
   result unknown/lower-bound; never convert zero duplicate outbox rows into zero
   duplicate executions or side effects. Cross-region conditional writes are not
   globally atomic. Costs count all actual attempts, including safe replays.

6. **Divergence rate (percent).** `100 * divergent comparable resumed decisions /
   comparable resumed decisions`. Pair the first resumed model decision for each
   replayed `(taskId, iteration, failureId)` with the persisted original action
   (intent or pre-failure model_completed). Compare tool and canonical JSON args
   (object key order ignored, array order retained), or exact final answer;
   no nondeterministic fields may be discarded without a documented rule.
   Requires model_completed, intent_recorded, task_resumed and divergence_checked
   with both attemptIds/actions. Report comparable, divergent and uncomparable
   counts; missing original/resumed decisions are uncomparable. Zero comparable
   decisions is undefined, not 0%. Stub mode should replay under a fixed seed;
   Bedrock divergence may be legitimate but still counts. Recovery using an intent
   without a new model call is not a comparable model decision.

7. **Cost per task (USD/task).** Sum nonoverlapping cost_recorded allocations for
   the run, divided by N accepted tasks. Also report cost per verified-correct
   completion, undefined if that denominator is zero. Include actual model calls
   (including retries), tools, EC2 standby/runtime, ALB, DynamoDB, SQS, S3, DNS,
   logs and other measured infrastructure costs, with allocation window/method.
   Use Kamel's measured billing allocation when available; separate sourced
   estimates from billing and do not add both for the same usage. Requires run
   window, manifest, model token/usage data, correctness counts and cost coverage.
   Missing costs/coverage produce unavailable or explicitly partial totals, never
   free execution. Stub model inference has zero Bedrock usage, but infrastructure
   is not free. Credits and shared infrastructure must have a stated allocation;
   billing granularity can limit per-run precision.

## Probe CSV contract

Header order: `timestamp,completedAt,runId,sequence,url,statusCode,success,region,latencyMs,error`.
Timestamp is request start; completedAt is receipt and validation of the response
(or failure). Both are ISO 8601 UTC. latencyMs uses a monotonic clock including
body reading/validation. sequence starts at 1; success is `true` or `false`.
statusCode is blank if no HTTP response; region is blank if unavailable. HTTP
errors retain their codes and any valid region. A malformed/missing-region 200
is a failed probe. error explains failures; a valid success has blank error.
An interrupted in-flight request is recorded as failed with error `interrupted`.

Target is a base URL or URL ending /health. Proposed health response for Mazen:
`{"region":"us-east-1"}` with status 200 (other fields are ignored). Region is
required to attribute failover; do not guess it from the URL. The service now returns `{"ok": true, "region": "..."}`; the probe also accepts
the legacy region-only shape.

Requests run sequentially, scheduled start-to-start every interval (default 1 s).
Slow calls delay the next start; no overlap or catch-up bursts. Timeout defaults
to 2 s per socket operation (urllib), not a hard whole-request deadline; redirects
follow urllib's default behavior. DNS and trickling bodies can extend a call.
Bodies over 64 KiB, truncated Content-Length responses, nonstandard JSON constants
(NaN/Infinity), excessively nested JSON and region strings that cannot be encoded
as UTF-8 are recorded as failures. duration limits request **starts**: a request
started before deadline may finish afterward. count and duration together stop at
the earliest limit. The CSV is created exclusively (existing files are preserved),
headers and each row flush immediately; Ctrl+C exits 130. A stop during sleep
starts no request, while a stop during a request preserves an interrupted row.
Output failures exit nonzero; do not run concurrent writers on one output file.

## YAML experiment configuration (format v1, Day 2 runner input)

See [example.yaml](../experiments/example.yaml). This is a single scenario/setup
cell repeated `runs` times, not a runner implementation. Required top-level keys:
`version` (1), `scenario` (S0/S1/S2/S3), `setup` (A/B/C), `runs` (positive integer),
`dataset` (path), `seed` (integer), `model_mode` (stub/bedrock), `regions` (A/B),
`service_url`, `probe`, `output_dir`, `task_timeout_seconds`, `failure`.
Paths resolve relative to the YAML file; datasetHash is SHA-256 of original bytes.
Dataset ownership stays with Ahmed: proposed JSONL records have unique taskId,
ticketText, expectedTools and expectedOutcome. The datasets now exist; see data/README.md. load_dataset enforces unique nonempty
taskId and ticketText. expectedOutcome is needed for correctness verification;
expectedTools documents the expected path and is not enforced by the runner.

- S0: local process crash at one of before_intent, after_intent, after_tool,
  before_checkpoint. No cross-region failover metric.
- S1: stop/block region A mid-task, recover in B.
- S2: crash immediately after a confirmed checkpoint (failure trigger
  after_checkpoint, not a new SSM crash-point value).
- S3: slow A then stop it; slow_seconds controls the delay period (P1).
- A: no checkpoints or intents, restart at iteration 0.
- B: durable state, cold B standby. C: same durable state, warm B standby (P1).

`failure` has trigger (after_seconds, crash_point, after_checkpoint),
after_seconds (nonnegative), crash_point (existing SSM values or null), and
slow_seconds (positive for S3, otherwise 0). Actual injectors and reset/restore
hooks are Kamel's future implementation; a trigger that cannot be confirmed
invalidates the run. `probe` holds interval_seconds, timeout_seconds and
duration_seconds (positive finite numbers). Seed is reused across setups for
paired comparisons; the runner will record the base seed and repetition index,
generate a unique runId/output subdirectory for each repetition, save resolved
config/dataset hash/code revision, and require Kamel to confirm clean state between live runs. The runner never
automatically resets AWS state. task_timeout_seconds
is the observation deadline, not a claim that every task completes.

No schema validator or runner is added on Day 1. Agree the response shape, producer
events, dataset and config with the owners before freezing contracts. Day 2 can
start with hand-checked event fixtures/calculator, then a mock-backed runner and
mock-backed dashboard; live runs wait for the service, agent, tools and injectors.

## Day 2 implementation

The calculator and local runner are now implemented. See [day2.md](day2.md) for
CLI/output details, explicit per-kind audit coverage, baseline configuration,
provisional HTTP shapes and simulator limitations. The independently calculated
reference fixtures are documented in [tests/fixtures/README.md](../tests/fixtures/README.md).
All additions remain subject to team sign-off; local runs are not AWS measurements.

## Worker resume collection (post-merge integration)

`task_resumed` production belongs to PR #108 (not this integration PR): its worker emits failureId (nullable), leaseEpoch, checkpointVersion, resumeIteration, previousRegion, previousStatus, recoveredBy and setup. resumeId and checkpointIteration are optional; neither is required from #108. A restarts at zero with no intermediate checkpoint; B resumes the saved pointer. Raw events remain unchanged. In the combined stream, a null failureId is inferred only from one matching manifest/task/region/failure window and marked with sourceFailureId and failureCorrelation. Ambiguous or missing resume/checkpoint/execution evidence stays unknown, even if timestamps happen to align. See [integration handoff](mi-integration.md) for dependencies and T41 prerequisites.
