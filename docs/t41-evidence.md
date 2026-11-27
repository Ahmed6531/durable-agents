# T41 evidence collection and independent hand verification

## Prepared commands for future runs (not executed here)

Kamel operates failure/restoration, Ahmed submits tasks. Agree the run ID and
accepted task IDs first. Start the probe before failure in its own terminal:

```sh
cd ~/Desktop/durable-agents
RUN_ID=ACTUAL_NEW_RUN_ID
mkdir -p "results/$RUN_ID"
python3 experiments/probe.py --url http://durable-agents.click \
  --interval 1 --duration 900 --timeout 2 --run-id "$RUN_ID" \
  --output "results/$RUN_ID/probe.csv"
```

Leave it running through takeover and restoration. Keep the laptop lid open and
prevent sleep; a suspended probe cannot establish continuous availability. If another segment is needed, start it before the prior segment expires and
use a new output such as `probe-part-2.csv`, with the same run ID. Never overwrite
or append manually to the original. The importer preserves and combines segments.

In a separate terminal, when the dashboard's API reads are authorized:

```sh
python3 dashboard/serve.py --api http://durable-agents.click --port 8080
# Open exactly http://127.0.0.1:8080, select HTTP API, load actual task IDs.
```

Kamel exports original stdout JSONL/stderr/exit statuses from his scripts with
the actual RUN_ID/SCENARIO. He runs/checks resets and supplies the actual setup,
healthy targets, queue state and topology. Never fabricate missing log lines.
Ask Mazen/Ram to export both regions' worker events around the run and Ram's
audit/samples. The laptop's RUN_ID does not propagate to EC2; the collector joins
only the accepted unique task IDs and retains sourceRunId.

The existing outcome checker command, to be run by an authorized operator:

```sh
python -m scripts.check_outcomes --prefix c-s1-r2- --dataset data/s1-long5.jsonl
```

Retain stdout and exit status, plus Ram's existing audit report. Do not run it
against AWS in this implementation session. See [T47](t47.md) for the evidence-manifest
shape and offline `--import-run`. An incomplete packet imports as incomplete.
When that import has no parsing/scope errors, the standalone recalculation is:

```sh
python experiments/metrics.py --events IMPORT_DIRECTORY/events.jsonl \
  --probe IMPORT_DIRECTORY/probe.csv --output results/t41-calculated.json
```

Use a new analysis output directory/name. Review the import's summary/errors first;
do not discard its errors by blindly recalculating a partial stream. Do not set
auditCoverage merely because files were supplied. No real T41 calculation or hand
verification has been completed by Session 1.

## Two-run T41 evidence checklist

For **each** independently retained run:

| Required item | Why |
| --- | --- |
| Original accepted task manifest, dataset bytes/hash | Fixed denominator and expected outcomes |
| Config, appVersion in both regions, setup/topology and clean-start confirmation | Establish comparable starting state |
| Probe CSV, including continuation originals | First failed request start and first valid B response completion; retain missing coverage |
| Failure-start/confirmation, restoration stdout/stderr/exit statuses | Bound the actual failure/recovery window without retimestamping |
| Both-region iteration starts/completions, attempts/durations | Count actual repeated work, not checkpoint index guesses |
| Checkpoints, lease epochs, recovery_started and task_resumed | Distinguish discovery from actual resumed execution; explicit/inferred IDs labeled |
| Terminal snapshots and scripts.check_outcomes output | DONE and correct, not just accepted or eventually observed |
| Ram's table/duplicate/history audit and original samples | Reconcile missing logs and document remaining blind spots |
| Original cost/divergence/executor evidence where available | Missing coverage stays unknown, not zero |
| Hand worksheet, calculator JSON/CSV, independent reviewer | T41 acceptance requires two matching calculations |

For work lost, pair distinct observed attempts of the same logical iteration;
sum only their completed redo durations. For failover, do not substitute failure
launch, DNS change or dashboard refresh timestamps. C may remain available without
a failed probe; that case is unknown/not observed under the fixed metric, not 0.

Live task-monitor screenshots, a continuous ten-minute probe and an authorized
five-ticket B/no-failure pipeline run can address remaining T29 acceptance.
An actual S0 runner artifact plus honest outbox/attempt evidence can address T35.
The current C S1 probe alone does not satisfy all of either task's acceptance.
