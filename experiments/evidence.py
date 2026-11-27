"""Offline evidence import, outcome verification and explicit cost allocations."""
import csv
import hashlib
import json
import math
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from datetime import date

from experiments.metrics import calculate, read_events, read_json, read_probes, timestamp, write_results
from experiments.probe import COLUMNS
from experiments.orchestration import EventCollector, duplicate_evidence, timeline, utc


def write_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    temporary.replace(path)


def outcome_check(output, dataset, prefix, *, execute=False, region='us-east-1'):
    """Retain the real checker's output. AWS access requires an explicit CLI opt-in."""
    output = Path(output)
    command = [sys.executable, '-m', 'scripts.check_outcomes', '--prefix', prefix,
               '--dataset', str(dataset), '--region', region]
    report = dict(command=command, status='unknown', reason='checker not executed; import operator output or explicitly enable it')
    if execute:
        try:
            with (output / 'outcome-check.stdout.jsonl').open('x') as stdout, (output / 'outcome-check.stderr').open('x') as stderr:
                result = subprocess.run(command, stdout=stdout, stderr=stderr, timeout=120,
                                        cwd=Path(__file__).resolve().parents[1])
            rows = [read_json(line) for line in (output / 'outcome-check.stdout.jsonl').read_text().splitlines() if line.strip()]
            report.update(returncode=result.returncode, **checker_result(rows))
            if result.returncode:
                report.update(status='invalid', reason='outcome checker exited nonzero')
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            report.update(status='incomplete', reason=str(exc))
    write_json(output / 'outcome-check.json', report)
    return report


def checker_result(rows):
    summaries = [r['summary'] for r in rows if isinstance(r, dict) and 'summary' in r]
    tasks = [r for r in rows if isinstance(r, dict) and 'taskId' in r]
    if (len(summaries) != 1 or not tasks
            or any(not isinstance(r['taskId'], str) or not r['taskId'].strip() for r in tasks)
            or len({r['taskId'] for r in tasks}) != len(tasks)):
        return dict(status='incomplete', reason='missing/ambiguous checker task rows or summary')
    summary = summaries[0]
    if not isinstance(summary, dict):
        return dict(status='incomplete', reason='checker summary must be an object')
    expected = len(tasks)
    valid = all(r.get('status') == 'DONE' and r.get('correct') is True for r in tasks)
    valid &= all(type(summary.get(k)) is int and summary[k] == expected for k in ('tasks', 'done', 'correct'))
    return dict(status='valid' if valid else 'invalid', summary=summary,
                taskIds=[r['taskId'] for r in tasks], reason=None if valid else 'unfinished/incorrect outcomes or inconsistent summary')


def validate_cost_rates(rates, config):
    if not isinstance(rates, dict):
        raise ValueError('cost rates must be an object')
    if any(not isinstance(rates.get(k), dict) for k in ('hourly_by_setup', 'topology_by_setup')):
        raise ValueError('cost setup rates and topologies must be objects')
    rate = rates['hourly_by_setup'].get(config['setup'])
    if type(rate) not in (int, float) or not math.isfinite(rate) or rate < 0:
        raise ValueError('cost needs a finite nonnegative hourly setup rate')
    if any(not isinstance(rates.get(k), str) or not rates[k].strip() for k in ('source', 'date')):
        raise ValueError('cost rates require source, date and allocation assumptions')
    assumptions = rates.get('assumptions')
    if not (isinstance(assumptions, str) and assumptions.strip() or isinstance(assumptions, list)
            and assumptions and all(isinstance(a, str) and a.strip() for a in assumptions)):
        raise ValueError('cost rates require nonempty allocation assumptions')
    if not isinstance(rates.get('included_services', []), list) or any(not isinstance(s, str) or not s.strip() for s in rates.get('included_services', [])):
        raise ValueError('included_services must be service names')
    date.fromisoformat(rates['date'])
    if 'coverage_complete' in rates and type(rates['coverage_complete']) is not bool:
        raise ValueError('cost coverage_complete must be boolean')
    topology = config.get('expected_topology')
    if rates.get('topology_by_setup', {}).get(config['setup']) != topology or not topology:
        raise ValueError('cost rate topology does not match configured topology')
    return rate


def allocated_cost(rates, config, run_id, start, end):
    """An allocation is an estimate even when its unit rates came from a bill."""
    rate = validate_cost_rates(rates, config)
    seconds = (timestamp(end) - timestamp(start)).total_seconds()
    if seconds <= 0:
        raise ValueError('cost needs a positive measurement window')
    topology = config['expected_topology']
    return dict(timestamp=end, runId=run_id, region=None, taskId=None, iteration=None, eventType='cost_recorded',
                details=dict(amountUsd=rate * seconds / 3600, source='estimate', windowStart=start, windowEnd=end,
                             allocationMethod='elapsed run window times declared setup hourly rate',
                             priceSource=rates['source'], priceDate=rates['date'],
                             usage=dict(seconds=seconds, hourlyRate=rate, topology=topology, assumptions=rates['assumptions']),
                             includedServices=rates.get('included_services', []),
                             coverageComplete=rates.get('coverage_complete') is True))


def import_run(manifest_path, output_dir):
    """Copy a real run packet and analyze it without API, AWS, or fabricated events."""
    manifest_path = Path(manifest_path).resolve()
    manifest = read_json(manifest_path.read_text())
    run_id, task_ids = manifest['runId'], manifest['taskIds']
    if not isinstance(run_id, str) or not run_id.strip() or not isinstance(task_ids, list) or not task_ids:
        raise ValueError('import needs runId and accepted taskIds')
    if any(not isinstance(t, str) or not t for t in task_ids) or len(set(task_ids)) != len(task_ids):
        raise ValueError('accepted taskIds must be unique nonempty strings')
    source_keys = ('clientEvents', 'events', 'operatorEvents', 'probe', 'audit', 'outcomes', 'samples', 'costEvents', 'config', 'dataset', 'outbox', 'rawLogs')
    for key in source_keys:
        sources = manifest.get(key, [])
        sources = sources if isinstance(sources, list) else [sources]
        if any(not isinstance(source, str) or not source.strip() for source in sources):
            raise ValueError(f'{key}: source paths must be nonempty strings')
    output = Path(output_dir) / ('import-' + uuid.uuid4().hex[:12])
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(manifest_path, output / 'import-manifest.json')
    errors, paths, copied, source_hashes = [], {}, {}, {}
    for key in source_keys:
        sources = manifest.get(key, [])
        sources = sources if isinstance(sources, list) else [sources]
        paths[key] = []
        for i, source in enumerate(sources):
            source = (manifest_path.parent / source).resolve()
            target = output / f'{key}-{i}{source.suffix}'
            try:
                shutil.copyfile(source, target)
                paths[key].append(target)
                copied[str(source)] = str(target)
                source_hashes[str(target)] = hashlib.sha256(target.read_bytes()).hexdigest()
            except OSError as exc:
                errors.append(f'{key}: {exc}')
    write_json(output / 'sources.json', copied)
    write_json(output / 'source-sha256.json', source_hashes)
    client, issues = read_events(paths['clientEvents']) if paths['clientEvents'] else ([], ['missing client run boundary events'])
    errors.extend(issues)
    if any(e['runId'] != run_id for e in client):
        errors.append('client events reference a different run')
    collector = EventCollector(run_id, task_ids, output, manifest.get('regions', {}))
    collector.poll(paths['events'] + paths['operatorEvents'] + paths['costEvents'], final=True,
                   scoped_paths=paths['operatorEvents'])
    from experiments.metrics import correlate_recoveries
    events = correlate_recoveries(client + collector.failures(task_ids) +
                                 [e for e in collector.events if e['eventType'] != 'failure_injected'])
    starts = [e for e in events if e['eventType'] == 'run_started']
    declared_ids = starts[0]['details'].get('taskIds') if len(starts) == 1 else None
    if (not isinstance(declared_ids, list) or any(not isinstance(t, str) for t in declared_ids)
            or set(declared_ids) != set(task_ids)):
        errors.append('accepted manifest differs from run_started or run_started is missing')
    if len([e for e in events if e['eventType'] == 'run_finished']) != 1:
        errors.append('missing/ambiguous original run_finished boundary')
    probes = []
    coverage_gaps = []
    if not paths['probe']:
        coverage_gaps.append('missing historical probe CSV; failover stays unavailable')
    for path in paths['probe']:
        rows, issues = read_probes(path)
        probes.extend(rows)
        errors.extend(issues)
    # Segment sequence numbers restart at 1. Reindex only the derived copy;
    # original CSVs and timestamps remain byte-for-byte retained above.
    unique, duplicates = {}, 0
    for row in probes:
        key = (row['runId'], row['timestamp'])
        if key in unique:
            if any(row[k] != unique[key][k] for k in COLUMNS if k != 'sequence'):
                errors.append('conflicting probe observations at the same timestamp')
            else:
                duplicates += 1
        else:
            unique[key] = row
    probes = sorted(unique.values(), key=lambda r: timestamp(r['timestamp']))
    gaps = [dict(start=a['timestamp'], end=b['timestamp'],
                 seconds=(timestamp(b['timestamp']) - timestamp(a['timestamp'])).total_seconds())
            for a, b in zip(probes, probes[1:])]
    interval = manifest.get('probeIntervalSeconds')
    if interval is not None and (type(interval) not in (int, float) or not math.isfinite(interval) or interval <= 0):
        errors.append('probeIntervalSeconds must be positive and finite')
        interval = None
    clock_issues = [r['timestamp'] for r in probes if abs(
        (timestamp(r['completedAt']) - timestamp(r['timestamp'])).total_seconds() - float(r['latencyMs']) / 1000) > 0.1]
    if clock_issues:
        errors.append('probe wall-clock durations disagree with measured monotonic latency')
    write_json(output / 'probe-coverage.json', dict(rows=len(probes), duplicateRowsRemoved=duplicates,
        expectedIntervalSeconds=interval, largestGap=max(gaps, key=lambda g: g['seconds'], default=None),
        gaps=[g for g in gaps if interval is not None and g['seconds'] > interval * 2],
        clockDisagreements=clock_issues,
        limitation='Sampled observations only; gaps do not establish availability or zero failover.'))
    with (output / 'probe.csv').open('x', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS)
        writer.writeheader()
        for number, row in enumerate(probes, 1):
            row['sequence'] = str(number)
            writer.writerow(row)
    errors.extend(collector.issues)
    command_failed = any(e['eventType'] == 'operation_finished' and type(e['details'].get('exitStatus')) is int
                         and e['details']['exitStatus'] != 0 for e in collector.events)
    if command_failed:
        errors.append('operator command reported nonzero exit status')
    if any(p['runId'] != run_id for p in probes):
        errors.append('probe runId differs from import runId')
    saved_config = starts[0]['details'].get('config') if starts else None
    failure_config = saved_config.get('failure') if isinstance(saved_config, dict) else None
    trigger = failure_config.get('trigger') if isinstance(failure_config, dict) else None
    if starts and trigger != 'none' and starts[0]['details'].get('scenario') in ('S0', 'S1', 'S2', 'S3') and not any(e['eventType'] == 'failure_injected' for e in events):
        errors.append('missing correlated failure confirmation')
    (output / 'events.jsonl').write_text(''.join(json.dumps(e, allow_nan=False) + '\n' for e in events))
    result = calculate(events, probes, issues=errors)
    write_results(result, output / 'metrics.json')
    write_json(output / 'timeline.json', timeline(probes, events, manifest.get('regions', {}).get('B')))
    def optional_json(key, default=None, jsonl=False):
        if not paths[key]:
            return default
        if len(paths[key]) != 1:
            errors.append(f'{key}: expected one source')
            return default
        try:
            text = paths[key][0].read_text()
            return [read_json(l) for l in text.splitlines() if l.strip()] if jsonl else read_json(text)
        except (OSError, ValueError) as exc:
            errors.append(f'{key}: {exc}')
            return default
    imported_config = optional_json('config')
    if imported_config is not None:
        if (not isinstance(imported_config, dict) or imported_config.get('runId', run_id) != run_id
                or starts and any(imported_config.get(k) != starts[0]['details'].get(k) for k in ('setup', 'scenario'))):
            errors.append('config does not match original run identity/setup/scenario')
    if paths['dataset']:
        expected_hash = starts[0]['details'].get('datasetHash') if len(starts) == 1 else None
        if len(paths['dataset']) != 1 or hashlib.sha256(paths['dataset'][0].read_bytes()).hexdigest() != expected_hash:
            errors.append('dataset does not match original run_started datasetHash')
    checker = dict(status='unknown', reason='no outcome checker output imported')
    outcome_rows = optional_json('outcomes', jsonl=True)
    if outcome_rows is not None:
        checker = checker_result(outcome_rows)
        if set(checker.get('taskIds', [])) != set(task_ids):
            checker = dict(status='incomplete', reason='checker task IDs differ from accepted manifest')
    write_json(output / 'outcome-check.json', checker)
    audit = optional_json('audit')
    from scripts.audit_run import failed
    audit_failed = False
    if audit is not None:
        if (not isinstance(audit, dict) or not isinstance(audit.get('perTask'), dict)
                or set(audit['perTask']) != set(task_ids)):
            errors.append('audit task IDs do not match the accepted manifest')
        else:
            try:
                audit_failed = failed(audit) or any(audit.get(k) for k in ('unfinished', 'missingRecords', 'replicaDivergence'))
            except (KeyError, TypeError):
                errors.append('incomplete audit report')
    from scripts.audit_run import history_checks, read_samples
    try:
        samples = list(read_samples(paths['samples'])) if paths['samples'] else None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append(f'samples: {exc}')
        samples = None
    history = history_checks(events, set(task_ids), samples)
    write_json(output / 'history-audit.json', history)
    audit_failed |= bool(history.get('checkpointVersionsBackward') or history.get('staleActions') or history.get('ownerChangedMoreThanOnce'))
    snapshots = optional_json('outbox', [])
    if not isinstance(snapshots, list) or any(not isinstance(s, dict) for s in snapshots):
        errors.append('outbox: expected snapshot objects')
        snapshots = []
    write_json(output / 'duplicate-evidence.json', duplicate_evidence(snapshots, events, set(task_ids)))
    status = 'incomplete' if errors or coverage_gaps or checker['status'] in ('unknown', 'incomplete') or audit is None else 'invalid' if checker['status'] == 'invalid' else 'valid'
    if command_failed or audit_failed or checker['status'] == 'invalid':
        status = 'invalid'
        errors.append('operator command, outcome checker or table audit reports failure')
    if any(not r.get('valid') for r in result['runs'].values()) or not result['runs']:
        status = 'invalid' if status == 'invalid' else 'incomplete' if not result['runs'] or errors else 'invalid'
    completion = result.get('runs', {}).get(run_id, {}).get('metrics', {}).get('completion_percent', {}).get('value')
    if not isinstance(completion, dict) or any(completion.get(k) != len(task_ids) for k in ('accepted', 'done', 'correct')):
        errors.append('original collection does not prove all accepted tasks DONE and correct by its deadline')
        status = 'invalid' if status == 'invalid' or isinstance(completion, dict) and (completion.get('incorrect') or completion.get('failed')) else 'incomplete'
    write_results(calculate(events, probes, issues=errors), output / 'metrics.json')
    summary = dict(runId=run_id, status=status, valid=status == 'valid', output=str(output), errors=errors,
                   imported=True, awsVerified=False, coverageGaps=coverage_gaps, coverage=dict(audit=audit is not None, outcomes=checker['status'],
                       workerEvents=bool(paths['events']), probe=bool(probes)),
                   limitations=['Import is not T41 hand validation. Coverage comes from original producers, never from file presence.'])
    write_json(output / 'summary.json', summary)
    return summary
