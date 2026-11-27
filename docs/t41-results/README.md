# Initial real takeover results — T41 remains open

These are derived summaries of Kamel's November 26 setup-C S1 exports, not new
experiments. Both runs are genuine A-to-B takeovers with five correct DONE tasks.
They were coordinated by teammates, not directly orchestrated by our runner.

| Observation | c-s1-r4 | c-s1-r5 |
| --- | ---: | ---: |
| Accepted / DONE / correct | 5 / 5 / 5 | 5 / 5 / 5 |
| Records in each identical regional replica | 88 | 88 |
| META / checkpoint / intent / effect / outbox | 5 / 5 / 36 / 31 / 11 | 5 / 5 / 36 / 31 / 11 |
| Failure confirmation (UTC, Nov 26) | 20:45:13.185390 | 21:35:13.133482 |
| Grouped DONE observation (UTC) | 20:47:20 | 21:37:45 |
| Recovery upper bound from that observation | 126.814610 s | 151.866518 s |
| Supplemental post-confirmation/pre-takeover replay | 2 attempts, 0.126 s redo | 0 observed |

The grouped observation is not an individual task_done timestamp. Per-task
conditional intervals in [per-task.csv](per-task.csv) use final iteration completion
and terminal META.updatedAt, assuming service-clock/code ordering. The latter is
overwritten by lease release, so neither endpoint is an exact task_done event.
Cross-host clock skew was not measured.

Probe-defined failover is unavailable: neither archive contains a historical probe.
Total work lost, complete physical duplicate counts, paired-decision divergence and
full cost/task remain unknown. The two Run 4 replays began after confirmation;
they are supplemental, not the defined pre-failure work-lost total. Zero observed
duplicate attempts/outbox keys and equal final replicas do not prove physical
exactly-once execution or absence of transient divergence. Run 5 lacks two
lookup_payment completion events (v1-23 and v1-31, iteration 3); effects are present.

The optional nominal-C reference allocation uses docs/cost.md's $0.146/hour:
`rate × (earliest createdAt to grouped DONE observation) / 3600 / 5`.
It gives $0.00209917 / $0.00230670 per accepted task, assuming fixed 2A+1B even
during failure. Actual instance history, cleanup and full service allocation are
missing. This is a partial reference budget, not actual billed experiment cost.

## What is retained in Git

- [Verified raw-evidence recalculation](verified-results.json): counts, task IDs,
  archive hashes, bounds, replay observations and independent Run 2 probe check.
- [Calculator results](calculator-metrics.json) and [comparison](calculator-comparison.json).
  `valid: false` means external snapshot analysis is not original runner collection;
  it does not contradict the independently verified takeover.
- [Source hashes](source-inventory.json), per-task worksheet and two initial charts.
- [Acceptance matrix and remaining procedures](../t41-session2.md).

![Recovery evidence](recovery-evidence.png)
![Completion and coverage](completion-and-coverage.png)

Raw DynamoDB exports, worker logs, ZIPs, host/account details and full generated
analysis remain outside Git under ignored `results/`. On Hazem's workstation the
original packet is `results/takeover-reset-verification-20261127T130248Z-d33b62`;
the reviewed analysis is `results/t41-session2-reviewed-20261127T140632Z-f65f30`.
Teammates can use the same already-provided c-s1-r4.zip and c-s1-r5.zip via the
team's existing private evidence handoff. No new export or reset is required.

## Reproduce on another checkout, offline

Install the repository's development requirements in an isolated environment.
R is optional and needed only for PNG/PDF charts; no R packages are required.
The analysis imports the outcome checker/audit functions with a read-only export
adapter, never their AWS-backed CLIs. Run from the repository root.

First prepare a **new** evidence directory from the unchanged original archives:

```sh
export ARCHIVE_DIR=/path/to/the/already-provided/archives
export SOURCE=results/t41-evidence-copy
export OUTPUT=results/t41-reproduction
python - <<'PY'
import hashlib, json, os, shutil, zipfile
from pathlib import Path
manifest = Path('docs/t41-results/source-inventory.json')
inventory = json.loads(manifest.read_text())
source = Path(os.environ['SOURCE'])
source.mkdir(parents=True, exist_ok=False)
for archive, expected in inventory['archives'].items():
    path = Path(os.environ['ARCHIVE_DIR']) / archive
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected, archive
    run = archive.removesuffix('.zip')
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        for record in inventory['files']:
            relative = Path(record['path'])
            if relative.parts[:2] != ('raw', run):
                continue
            assert '..' not in relative.parts
            data = z.read(str(relative.relative_to('raw')))
            assert hashlib.sha256(data).hexdigest() == record['sha256']
            target = source / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as stream:
                stream.write(data)
shutil.copyfile(manifest, source / 'inventory.json')
PY
python experiments/t41_analysis.py --source "$SOURCE" --output "$OUTPUT" --phase independent
# Inspect the independent worksheet before comparison.
python experiments/t41_analysis.py --source "$SOURCE" --output "$OUTPUT" --phase calculator
Rscript experiments/t41_charts.R "$OUTPUT"   # optional
```

The source inventory omits macOS resource-fork metadata; original archives remain
intact. New output names preserve earlier analyses. Generated paths differ between
machines, so compare calculations/counts rather than absolute source-path strings.
Load the generated `batch-summary.json` into the existing dashboard to inspect the
two incomplete-evidence rows, including explicitly labeled recovery upper bounds.

Independent arithmetic precedes calculator comparison. It reconstructs correctness
from history/outbox against data/s1-long5.jsonl and counts attempts directly from
raw events. The comparison separately reuses the existing checker/audit/calculator.
No fake run_started, task_done or outcome_verified events are generated.
