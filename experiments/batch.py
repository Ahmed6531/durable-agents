"""T47 grid planning and continuation; run_one remains the only experiment runner."""
import copy
import hashlib
import fcntl
import json
import math
import uuid
from pathlib import Path

import yaml

from experiments.config import S1_SLOW_MS
from experiments.evidence import validate_cost_rates, write_json
from experiments.metrics import canonical, read_json, timestamp
from experiments.orchestration import utc

ORDER = ('C', 'B', 'A')


def load_grid(path):
    grid = yaml.safe_load(Path(path).read_text())
    if not isinstance(grid, dict) or grid.get('version') != 1:
        raise ValueError('grid requires version 1')
    setups, counts = grid.get('setups'), grid.get('counts')
    if (not isinstance(setups, list) or not setups or len(set(setups)) != len(setups)
            or any(s not in ORDER for s in setups) or not isinstance(counts, dict) or not counts
            or any(s not in ('S0', 'S1', 'S2', 'S3') or type(n) is not int or n < 1 for s, n in counts.items())):
        raise ValueError('grid needs unique A/B/C setups and positive S0/S1/S2/S3 counts')
    grid['setups'] = [s for s in ORDER if s in setups]
    seconds, milliseconds = grid.get('slow_seconds', 90), grid.get('slow_ms', 40000)
    if (type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0
            or type(milliseconds) is not int or not 1 <= milliseconds <= 300000):
        raise ValueError('grid S3 needs positive finite slow_seconds and slow_ms from 1 to 300000')
    prior = grid.get('prior_runs', [])
    if not isinstance(prior, list):
        raise ValueError('prior_runs must be a list')
    slots, ids = set(), set()
    for record in prior:
        if (not isinstance(record, dict) or any(not isinstance(record.get(k), str) or not record[k].strip()
                for k in ('slotId', 'runId', 'reference', 'reason'))
                or record.get('decision') not in ('credited', 'proposed')
                or record['slotId'] in slots or record['runId'] in ids
                or record['decision'] == 'credited' and record.get('approvedBy') != 'Ahmed'):
            raise ValueError('prior_runs require unique slots/run IDs, reference/reason and an Ahmed credit or explicit proposal')
        parts = record['slotId'].split('-')
        if (len(parts) != 3 or parts[0] not in ORDER or parts[1] not in grid['counts']
                or not parts[2].isdigit() or not 1 <= int(parts[2]) <= grid['counts'][parts[1]]
                or (parts[0] == 'A' and parts[1] == 'S2')):
            raise ValueError('prior run must name an applicable configured grid slot')
        slots.add(record['slotId']); ids.add(record['runId'])
    if 'offline_dataset' in grid:
        grid['offline_dataset'] = str((Path(path).resolve().parent / grid['offline_dataset']).resolve())
    datasets = grid.get('datasets', {})
    if not isinstance(datasets, dict) or any(s not in ORDER or not isinstance(cells, dict)
            or any(c not in ('S0', 'S1', 'S2', 'S3') or not isinstance(p, str) or not p.strip()
                   for c, p in cells.items()) for s, cells in datasets.items()):
        raise ValueError('datasets must map setup/scenario to dataset paths')
    grid['datasets'] = {s: {c: str((Path(path).resolve().parent / p).resolve()) for c, p in cells.items()}
                        for s, cells in datasets.items()}
    return grid


def confirmation(records, kind, requested_at, *, setup, slot=None, expected_version=None, topology=None, slow_ms=None, expected_run_id=None):
    if any(not isinstance(r, dict) for r in records):
        raise ValueError('operator confirmations must be JSON objects')
    candidates = [r for r in records if r.get('eventType') == kind and r.get('setup') == setup
                  and (slot is None or r.get('slotId') == slot)]
    for record in reversed(candidates):
        details = record.get('details', record)
        if not isinstance(details, dict):
            continue
        required = ('notified', 'setupApplied', 'refreshComplete') if kind == 'batch_confirmed' else ('aHealthy', 'bExpected', 'queuesEmpty', 'oldDataAbsent')
        try:
            when = timestamp(record['timestamp'])
            if when < timestamp(requested_at) or when > timestamp(utc()):
                continue
        except (KeyError, ValueError, TypeError):
            continue
        if (record.get('operator') == 'Kamel' and all(details.get(k) is True for k in required)
                and (kind != 'batch_confirmed' or isinstance(details.get('setupPr'), str) and bool(details['setupPr'].strip()))
                and details.get('appVersion') == expected_version and details.get('topology') == topology
                and (expected_run_id is None or record.get('runId', details.get('runId')) == expected_run_id)
                and (slow_ms is None or type(details.get('slowDownMs')) is int and details['slowDownMs'] == slow_ms)):
            return record
    raise ValueError(f'fresh Kamel {kind} required for {slot or setup}; version/topology and all checks must match')


def topology_for(grid, setup):
    topology = grid.get('topology', {}).get(setup)
    if (not isinstance(topology, dict) or any(type(topology.get(k)) is not int for k in ('A', 'B', 'maxInstances'))
            or topology['A'] < 1 or topology['B'] != (1 if setup == 'C' else 0)
            or topology['maxInstances'] < max(topology['A'], topology['B'])):
        raise ValueError('declare topology for each setup: positive A, B=1 for C/0 otherwise, maxInstances >= capacity')
    return topology


def summaries(ledger, root):
    rows, totals = [], dict(planned=len(ledger['slots']), attempted=0, valid=0, invalid=0, incomplete=0, missing=0, unsupported=0, credited=0)
    attempt_counts, cells = {}, {}
    for slot in ledger['slots']:
        status = slot.get('status', 'missing')
        totals['attempted'] += len(slot['attempts'])
        totals[status] = totals.get(status, 0) + 1
        attempt = slot['attempts'][-1] if slot['attempts'] else {}
        prior = slot.get('priorRun') or {}
        for old in slot['attempts']:
            attempt_counts[old['status']] = attempt_counts.get(old['status'], 0) + 1
        cell = cells.setdefault(slot['setup'] + '/' + slot['scenario'], dict(planned=0, attempted=0))
        cell['planned'] += 1
        cell['attempted'] += len(slot['attempts'])
        cell[status] = cell.get(status, 0) + 1
        metrics, coverage = {}, {}
        allocation = None
        if attempt.get('output'):
            path = Path(attempt['output']) / 'metrics.json'
            if path.exists():
                result = read_json(path.read_text())
                runs = list(result.get('runs', {}).values())
                if len(runs) == 1:
                    metrics = runs[0].get('metrics', {})
                    coverage = {k: v.get('status', 'unknown') for k, v in metrics.items()}
            path = Path(attempt['output']) / 'cost-allocation.json'
            if path.exists():
                allocation = read_json(path.read_text())['details']
        rows.append(dict(slotId=slot['id'], setup=slot['setup'], scenario=slot['scenario'], status=status,
                         attempts=len(slot['attempts']), reason=slot.get('reason'), runId=attempt.get('runId') or prior.get('runId'),
                         priorRun=prior or None, awsVerified=False,
                         output=attempt.get('output'), metrics=metrics, coverage=coverage,
                         allocationEstimate=allocation))
    result = dict(version=1, simulation=ledger['offline'], counts=totals,
                  attemptCounts=attempt_counts, cells=cells, rows=rows,
                  notApplicable=ledger.get('notApplicable', []))
    write_json(root / 'batch-summary.json', result)
    lines = ['# Experiment batch progress', '', 'Simulation: ' + str(ledger['offline']), '',
             '| Slot | Status | Attempts | Run | Reason |', '| --- | --- | ---: | --- | --- |']
    for row in rows:
        cells = [row['slotId'], row['status'], str(row['attempts']), row['runId'] or '—', row['reason'] or '—']
        lines.append('| ' + ' | '.join(str(v).replace('|', '/').replace('\n', ' ') for v in cells) + ' |')
    lines += ['', 'Not applicable: ' + ', '.join(r['setup'] + '/' + r['scenario'] + ' (' + r['reason'] + ')' for r in result['notApplicable']),
              'Credited prior runs are planning decisions, not independently verified AWS metrics. Proposed runs still need execution or freeze approval.',
              '', 'All seven per-run metric objects and missing-coverage reasons are in batch-summary.json.',
              'Invalid/incomplete attempts remain in the ledger; history is never silently replaced.']
    for row in rows:
        if row['metrics']:
            lines += ['', '## ' + row['slotId'], '', '| Metric | Coverage | Value / reason |', '| --- | --- | --- |']
            for name, metric in row['metrics'].items():
                value = json.dumps(metric.get('value'), ensure_ascii=False) if metric.get('value') is not None else metric.get('reason', 'unknown')
                lines.append('| ' + ' | '.join(str(v).replace('|', '/').replace('\n', ' ') for v in (name, metric.get('status'), value)) + ' |')
    (root / 'batch-summary.md').write_text('\n'.join(lines) + '\n')
    return result


def run_grid(grid, config, root, *, offline=False, plan=False, resume=False, setup_batch=None,
             confirmations=None, retry=False, run=None, outcome_checker=False, cost_rates=None,
             event_files=(), cost_file=None):
    from experiments.run_experiment import run_one
    run = run or run_one
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if cost_rates is not None and cost_file:
        raise ValueError('use allocated cost rates OR imported cost events, never both')
    if cost_rates is not None:
        for setup in grid['setups']:
            validate_cost_rates(cost_rates, dict(config, setup=setup, expected_topology=topology_for(grid, setup)))
    # Keep the inode: unlinking a lock allows two controllers to hold different locks.
    lock = (root / '.controller.lock').open('a+')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise ValueError('another grid controller is active') from None
    try:
        engine_hash = hashlib.sha256(b''.join((Path(__file__).resolve().parents[1] / name).read_bytes() for name in
            ('experiments/run_experiment.py', 'experiments/batch.py', 'experiments/evidence.py',
             'experiments/orchestration.py', 'experiments/metrics.py', 'experiments/probe.py',
             'experiments/config.py', 'experiments/local_api.py', 'agent/events.py',
             'scripts/check_outcomes.py', 'scripts/audit_run.py'))).hexdigest()
        signature = hashlib.sha256(canonical(dict(grid=grid, config=config, costRates=cost_rates, engineHash=engine_hash,
            eventFiles=[str(Path(p).resolve()) for p in event_files],
            costFile=str(Path(cost_file).resolve()) if cost_file else None,
            datasetHash=hashlib.sha256(Path(config['dataset']).read_bytes()).hexdigest(), offline=offline)).encode()).hexdigest()
        signature = hashlib.sha256((signature + canonical({p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
            for cells in grid.get('datasets', {}).values() for p in cells.values()})).encode()).hexdigest()
        path = root / 'grid-ledger.json'
        if path.exists():
            if not resume:
                raise ValueError('ledger exists; use --resume (never overwrite an existing grid)')
            ledger = read_json(path.read_text())
            if ledger['signature'] != signature:
                raise ValueError('grid/config/dataset/topology changed; use a new grid directory')
        else:
            ledger = dict(version=1, signature=signature, engineHash=engine_hash, offline=offline, grid=grid, config=config,
                          createdAt=utc(), batches={}, slots=[], notApplicable=[])
            for setup in grid['setups']:
                for scenario in ('S1', 'S2', 'S3', 'S0'):
                    count = grid['counts'].get(scenario, 0)
                    if not count:
                        continue
                    if scenario == 'S2' and setup == 'A':
                        ledger['notApplicable'].append(dict(setup=setup, scenario=scenario,
                            reason='setup A has no intermediate checkpoint'))
                        continue
                    for repetition in range(count):
                        slot_id = f'{setup}-{scenario}-{repetition+1}'
                        prior = next((r for r in grid.get('prior_runs', []) if r['slotId'] == slot_id), None) if not offline else None
                        credited = prior is not None and prior['decision'] == 'credited'
                        ledger['slots'].append(dict(id=slot_id, setup=setup, scenario=scenario,
                            repetition=repetition, status='credited' if credited else 'missing',
                            reason=prior['reason'] if prior else None, priorRun=prior, attempts=[]))
        for slot in ledger['slots']:
            if slot['status'] == 'running':
                slot.update(status='incomplete', reason='controller interrupted; inspect prior tasks before an explicit retry')
                slot['requestedAt'] = utc()
                slot['attempts'][-1].update(status='incomplete')
        def save():
            write_json(path, ledger)
            return summaries(ledger, root)
        save()
        if plan:
            return save()
        if setup_batch is not None and setup_batch not in grid['setups']:
            raise ValueError('selected batch is not in this grid')
        records = []
        if confirmations:
            records = [read_json(line) for line in Path(confirmations).read_text().splitlines() if line.strip()]
        for setup in grid['setups']:
            if any(s['status'] in ('missing', 'incomplete') for s in ledger['slots']
                   if ORDER.index(s['setup']) < ORDER.index(setup)) and (not setup_batch or setup == setup_batch):
                raise ValueError('finish or explicitly classify the earlier C→B→A batch first')
            if setup_batch and setup != setup_batch:
                earlier = [s for s in ledger['slots'] if s['setup'] == setup]
                if ORDER.index(setup) < ORDER.index(setup_batch) and any(s['status'] in ('missing', 'incomplete') for s in earlier):
                    raise ValueError('finish or explicitly classify the earlier C→B→A batch first')
                continue
            pending = [s for s in ledger['slots'] if s['setup'] == setup and
                       (s['status'] == 'missing' or (retry and s['status'] in ('invalid', 'incomplete')))]
            if not pending:
                continue
            batch = ledger['batches'].get(setup)
            if not batch or setup != ledger.get('activeSetup') and batch.get('fromSetup') != ledger.get('activeSetup'):
                if batch:
                    ledger.setdefault('batchHistory', []).append(dict(setup=setup, **batch))
                batch = dict(requestedAt=utc(), fromSetup=ledger.get('activeSetup'))
                ledger['batches'][setup] = batch
            topology = topology_for(grid, setup) if not offline or setup in grid.get('topology', {}) else None
            if not offline:
                version = config.get('expected_app_version')
                if not version:
                    raise ValueError('live grid needs expected_app_version; historical deployment records are not defaults')
                save()
                batch['confirmation'] = confirmation(records, 'batch_confirmed', batch['requestedAt'],
                    setup=setup, expected_version=version, topology=topology)
                ledger['activeSetup'] = setup
            for slot in pending:
                slot.setdefault('requestedAt', utc())
                slot.setdefault('reservedRunId', f"{slot['scenario'].lower()}-{setup.lower()}-{uuid.uuid4().hex[:12]}")
                save()
                clean = None
                if not offline:
                    clean = confirmation(records, 'clean_start_confirmed', slot['requestedAt'], setup=setup,
                                         slot=slot['id'], expected_version=version, topology=topology,
                                         slow_ms=S1_SLOW_MS if slot['scenario'] == 'S1' else None,
                                         expected_run_id=slot['reservedRunId'])
                conf = copy.deepcopy(config)
                conf.update(setup=setup, scenario=slot['scenario'], output_dir=str(root / 'runs'),
                            expected_topology=topology, operator_preflight=clean,
                            preflight_requested_at=slot['requestedAt'], require_correct_outcomes=True)
                if not offline:
                    conf['dataset'] = grid.get('datasets', {}).get(setup, {}).get(slot['scenario'], config['dataset'])
                conf['failure']['trigger'] = 'crash_point' if slot['scenario'] == 'S0' else 'after_checkpoint' if slot['scenario'] == 'S2' else 'after_seconds'
                if slot['scenario'] == 'S0':
                    conf['failure']['crash_point'] = conf['failure'].get('crash_point') or 'after_tool'
                if slot['scenario'] == 'S3':
                    conf['failure']['slow_seconds'] = grid.get('slow_seconds', 90) if not offline else 0.02
                    conf['failure']['slow_ms'] = grid.get('slow_ms', 40000)
                if offline:
                    conf['probe']['duration_seconds'] = 1
                    conf['task_timeout_seconds'] = max(2, conf['task_timeout_seconds'])
                slot['status'] = 'running'
                run_id = slot.pop('reservedRunId')
                attempt = dict(startedAt=utc(), status='running', runId=run_id,
                               output=str(root / 'runs' / run_id))
                slot['attempts'].append(attempt)
                save()
                try:
                    result = run(conf, local=offline, operator=None if offline else 'Kamel',
                                 check_outcomes=outcome_checker, cost_rates=cost_rates, run_id=run_id,
                                 event_files=[str(p).replace('{run_id}', run_id) for p in event_files], cost_file=cost_file)
                    if result.get('runId') != run_id or result.get('output') != attempt['output']:
                        raise ValueError('runner result does not match the reserved run ID/artifact directory')
                    attempt.update(result, status='valid' if result['valid'] else 'incomplete' if any(
                        word in ' '.join(result.get('errors', [])).lower() for word in ('timeout', 'interrupted', 'missing', 'unavailable')) else 'invalid')
                    if not offline and not outcome_checker and result['valid']:
                        attempt.update(status='incomplete', errors=['missing independent scripts.check_outcomes evidence; use --verify-outcomes when authorized'])
                except (KeyboardInterrupt, OSError, ValueError, RuntimeError) as exc:
                    attempt.update(status='incomplete', errors=[str(exc) or 'interrupted'])
                    slot.update(status='incomplete', reason=attempt['errors'][0])
                    slot.pop('requestedAt', None)
                    save()
                    raise
                slot.update(status=attempt['status'], reason='; '.join(attempt.get('errors', [])) or None)
                slot.pop('requestedAt', None)  # a retry always requires a new clean-start confirmation
                save()
        return save()
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
