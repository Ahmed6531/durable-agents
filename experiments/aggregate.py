"""T53 offline comparisons of existing metric outputs; never collects live evidence."""
import argparse
import csv
import hashlib
import json
import re
import statistics
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from experiments.batch import load_grid
from experiments.metrics import canonical, number, read_events, read_json

ROOT = Path(__file__).resolve().parents[1]
METRICS = {
    'failover_time_seconds': {'seconds': ('seconds', 'failure_window')},
    'task_recovery_seconds': {'seconds': ('seconds', 'task_failure_window')},
    'work_lost': {'iterations': ('iterations/run', 'run'), 'seconds': ('seconds/run', 'run')},
    'completion_percent': {k: ('percent accepted tasks', 'run') for k in
                           ('done_percent', 'correct_percent', 'terminal_done_percent', 'terminal_correct_percent')},
    'duplicate_executions': {k: ('count/run', 'run') for k in
                             ('tool_attempts', 'outbox_records', 'side_effects', 'audited_money_duplicate_keys')},
    'divergence_percent': {'percent': ('percent comparable decisions', 'run')},
    'cost_per_task_usd': {'accepted_task': ('USD/accepted task', 'run'),
                          'verified_correct_task': ('USD/verified correct task', 'run')},
}
STATUSES = {'credited', 'valid', 'invalid', 'incomplete', 'running', 'missing', 'pending', 'unsupported'}
LIMITS = [
    'Preliminary evidence; final grid import, independent validation and T53 acceptance pending.',
    'Credits are completed planning slots, not complete metric coverage. Pending measurements are null.',
    'Statistics are separated by release, workload, model and evidence class; unknown releases are not assumed equal.',
    'The final A/S1 and A/S3 runs accepted four tickets; B/C use five. Absolute work totals differ in workload/capacity.',
    'Measured task recovery ends at the runner’s first DONE observation after polling, not an exact server completion timestamp. Historical grouped DONE times are upper bounds; takeover inference is not measured recovery.',
    'Historical terminal correctness does not establish completion by a runner deadline.',
    'Zero observed money duplicates and equal final replicas do not prove physical exactly-once execution or no transient divergence.',
    'Cost allocations are estimates unless explicitly supported as billing; partial estimates exclude unallocated services.',
]


def stats(values):
    return dict(median=statistics.median(values) if values else None,
                minimum=min(values) if values else None, maximum=max(values) if values else None, n=len(values))


class Evidence:
    def __init__(self):
        self.sources = {}
        self.runs = {}
        self.issues = []
        self.ledgers = []
        self.omitted = {}
        self.result_status = 'preliminary'
        self.paths = set()
        self.cutoffs = []

    def read(self, path, *, lines=False, raw=False):
        path = Path(path).resolve()
        self.paths.add(path)
        data = path.read_bytes()
        label = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name
        digest = hashlib.sha256(data).hexdigest()
        key = label + '#' + digest[:12]
        self.sources[key] = dict(path=label, sha256=digest)
        if raw:
            return None, key
        text = data.decode('utf-8')
        value = [read_json(line) for line in text.splitlines() if line.strip()] if lines else read_json(text)
        if lines and any(not isinstance(row, dict) for row in value) or not lines and not isinstance(value, dict):
            raise ValueError(f'{path.name}: expected JSON objects')
        return value, key

    def merge(self, record):
        rid = record['runId']
        if not isinstance(rid, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', rid):
            raise ValueError('runId must be a nonempty string')
        if record.get('setup') not in ('A', 'B', 'C') or record.get('scenario') not in ('S1', 'S2', 'S3'):
            raise ValueError(f'{rid}: unsupported setup/scenario')
        if record.get('status') not in STATUSES:
            raise ValueError(f'{rid}: unsupported validity status')
        if record['setup'] == 'A' and record['scenario'] == 'S2':
            raise ValueError('A/S2 is not applicable')
        record['modelMode'] = record.get('modelMode') or self.runs.get(rid, {}).get('modelMode', 'unknown')
        if record['modelMode'] != 'stub' or record.get('simulation'):
            self.issues.append(f'{rid}: excluded model-capability/unknown-model/synthetic evidence')
            return None
        record.setdefault('metrics', {})
        record.setdefault('sources', [])
        record.setdefault('limitations', [])
        old = self.runs.get(rid)
        if old is None:
            self.runs[rid] = record
            return record
        for key, value in record.items():
            if key in ('sources', 'limitations'):
                old[key] = sorted(set(old[key] + value))
            elif key not in old or old[key] is None:
                old[key] = value
            elif key == 'metrics':
                for metric, measurement in value.items():
                    if metric in old[key] and old[key][metric] != measurement:
                        raise ValueError(f'{rid}: conflicting {metric}; resolve overlapping evidence explicitly')
                    old[key][metric] = measurement
            elif key in ('release', 'datasetHash', 'topology', 'protocol') and value is None:
                continue
            elif key == 'status' and 'invalid' in (old[key], value):
                old[key] = 'invalid'
            elif old[key] != value:
                raise ValueError(f'{rid}: conflicting {key}; resolve overlapping evidence explicitly')
        return old

    def packet(self, record, base):
        record = dict(record)
        for field in ('calculator', 'outcomes', 'audit', 'cost', 'independent'):
            if not record.get(field):
                continue
            path = base / record.pop(field)
            data, source = self.read(path, lines=field == 'outcomes')
            record.setdefault('sources', []).append(source)
            if field == 'calculator':
                calculated = data['runs'][record['runId']]
                if data.get('issues') or calculated.get('error'):
                    record['status'] = 'invalid'
                    record['calculatorIssues'] = data.get('issues', [])
                    record['calculatorError'] = calculated.get('error')
                    self.issues.append(record['runId'] + ': calculator input errors; measurements excluded')
                if not calculated.get('valid') and calculated.get('sourceKind') != 'external_snapshot_analysis':
                    record['status'] = 'invalid'
                record['metrics'] = calculated['metrics']
                record['calculatorValidity'] = calculated.get('valid')
                record['sourceKind'] = calculated.get('sourceKind', 'runner_events')
            else:
                record[field + 'Evidence'] = data
        return self.merge(record)

    def ledger(self, path, directories):
        data, source = self.read(path)
        if type(data.get('version')) is not int or data['version'] != 1 or not isinstance(data.get('slots'), list):
            raise ValueError('expected version 1 grid-ledger.json with slots (batch summaries omit retry history)')
        if data.get('offline') is not False:
            raise ValueError('synthetic/offline grid is not experimental evidence')
        if len({slot['id'] for slot in data['slots']}) != len(data['slots']):
            raise ValueError('duplicate ledger slot IDs')
        self.ledgers.append((data, source))
        cutoff = dict(source=source, asOf=data.get('exportedAt'),
                      scope='Copied controller ledger; export cutoff unspecified unless exportedAt is provided. Not live state.')
        if cutoff not in self.cutoffs:
            self.cutoffs.append(cutoff)
        base = path.parent
        for slot in data['slots']:
            if slot['attempts'] and slot.get('status') is not None and slot['status'] != slot['attempts'][-1]['status']:
                raise ValueError('ledger slot status contradicts its latest attempt')
            seen = set()
            for index, attempt in enumerate(slot['attempts']):
                rid = attempt['runId']
                if rid in seen:
                    raise ValueError(f'{slot["id"]}: repeated attempt runId')
                seen.add(rid)
                record = dict(runId=rid, slotId=slot['id'], setup=slot['setup'], scenario=slot['scenario'],
                              status=attempt['status'], sources=[source], limitations=attempt.get('errors', []),
                              release=data.get('config', {}).get('expected_app_version'),
                              modelMode=data.get('config', {}).get('model_mode'),
                              attemptIndex=index, startedAt=attempt.get('startedAt'))
                # Exported controller paths may belong to another host; map explicitly or use portable runs/<id> packets.
                folder = base / directories[rid] if rid in directories else base / 'runs' / rid
                if not folder.exists() and attempt.get('output'):
                    folder = base / attempt['output']
                config_path = folder / 'config.json'
                if config_path.exists():
                    config, key = self.read(config_path)
                    if any(config.get(k, record[k]) != record[k] for k in ('runId', 'setup', 'scenario')):
                        raise ValueError('run config identity differs from ledger')
                    record['sources'].append(key)
                    record.update(release=config.get('expected_app_version', record['release']),
                                  modelMode=config.get('model_mode', record['modelMode']),
                                  datasetHash=config.get('datasetHash'), topology=config.get('expected_topology'),
                                  protocol=config.get('failure'), simulation=config.get('simulation', False))
                manifest_path = folder / 'task-manifest.json'
                if manifest_path.exists():
                    manifest, key = self.read(manifest_path)
                    if manifest.get('runId') != rid:
                        raise ValueError('accepted task manifest runId mismatch')
                    record['plannedTaskIds'] = manifest['taskIds']
                    record['sources'].append(key)
                client_path = folder / 'client-events.jsonl'
                if client_path.exists():
                    _, key = self.read(client_path, lines=True)
                    events, issues = read_events([client_path])
                    starts = [e for e in events if e['eventType'] == 'run_started']
                    if issues or len(starts) != 1 or any(e['runId'] != rid for e in events):
                        raise ValueError('client events need one matching accepted run manifest')
                    meta = starts[0]['details']
                    if any(meta.get(k, record[k]) != record[k] for k in ('setup', 'scenario')):
                        raise ValueError('client manifest setup/scenario differs from ledger')
                    record['taskIds'] = meta['taskIds']
                    for source_key, target_key in [('modelMode', 'modelMode'), ('datasetHash', 'datasetHash')]:
                        if record.get(target_key) is not None and meta.get(source_key) is not None and record[target_key] != meta[source_key]:
                            raise ValueError('client manifest metadata contradicts run config')
                        if meta.get(source_key) is not None:
                            record[target_key] = meta[source_key]
                    if record.get('plannedTaskIds') is not None and not set(record['taskIds']) <= set(record['plannedTaskIds']):
                        raise ValueError('accepted tasks are outside planned task manifest')
                    record['sources'].append(key)
                for field, name in [('calculator', 'metrics.json'), ('outcomes', 'outcome-check.stdout.jsonl'),
                                    ('audit', 'audit.json'), ('cost', 'cost-allocation.json')]:
                    if (folder / name).exists():
                        if field == 'outcomes' and not (folder / name).stat().st_size and record['status'] in ('invalid', 'incomplete'):
                            _, key = self.read(folder / name, raw=True)
                            record['sources'].append(key)
                            self.issues.append(f'{rid}: empty outcome output retained as missing for excluded attempt')
                            continue
                        record[field] = str((folder / name).resolve())
                if 'calculator' not in record:
                    self.issues.append(f'{rid}: missing metrics.json; validity does not imply measurement coverage')
                summary_path = folder / 'summary.json'
                if summary_path.exists():
                    summary, key = self.read(summary_path)
                    if summary.get('runId') != rid or record['status'] == 'valid' and summary.get('valid') is not True:
                        raise ValueError('run summary contradicts ledger identity/validity')
                    record['sources'].append(key)
                self.packet(record, base)

    def manifest(self, path):
        data, source = self.read(path)
        if type(data.get('version')) is not int or data['version'] != 1 or not isinstance(data.get('runs', []), list) or not any(k in data for k in ('runs', 'ledgers', 't41Verified')) or 'slots' in data or 'rows' in data:
            raise ValueError('evidence.json requires version 1 and runs list')
        cutoff = dict(source=source, **data.get('evidenceCutoff', dict(asOf=None, scope='Copied evidence; cutoff not declared')))
        if cutoff not in self.cutoffs:
            self.cutoffs.append(cutoff)
        status = data.get('resultStatus', 'preliminary')
        if status not in ('preliminary', 'final'):
            raise ValueError('resultStatus must be preliminary or final')
        if status == 'final':
            self.result_status = status
        omitted = data.get('omittedSlots', {})
        if not isinstance(omitted, dict) or any(not isinstance(k, str) or not isinstance(v, str) or not v.strip() for k, v in omitted.items()):
            raise ValueError('omittedSlots must map slot IDs to nonempty reasons')
        for sid, reason in omitted.items():
            if sid in self.omitted and self.omitted[sid]['reason'] != reason:
                raise ValueError(f'{sid}: conflicting omission reasons')
            self.omitted[sid] = dict(reason=reason, source=source)
        for reference in data.get('references', []):
            self.read(path.parent / reference, raw=True)
        for record in data.get('runs', []):
            self.packet(dict(record, sources=[source]), path.parent)
        for ledger in data.get('ledgers', []):
            self.ledger(path.parent / ledger, data.get('runDirectories', {}))
        if data.get('t41Verified'):
            verified, key = self.read(path.parent / data['t41Verified'])
            for rid, row in verified['runs'].items():
                run = self.runs.get(rid)
                if run is None:
                    raise ValueError(f'{rid}: T41 verification needs a declared run')
                if len(row['acceptedTaskIds']) != row['doneCorrect']:
                    raise ValueError('T41 accepted/correct counts disagree')
                if run.get('terminalEvidence') and run['terminalEvidence'] != dict(accepted=len(row['acceptedTaskIds']), done=row['doneCorrect'], correct=row['doneCorrect']):
                    raise ValueError('T41 verification conflicts with historical terminal summary')
                run['t41Evidence'] = row
                run['sources'].append(key)


def observations(run):
    """Normalize calculator components without recalculating its scientific metrics."""
    result = []
    def add(metric, component, value, classification='measured', identity='run'):
        if value is None:
            return
        if classification in ('missing', 'unknown', 'not_applicable'):
            raise ValueError('unavailable evidence cannot contain a numeric observation')
        if not number(value):
            raise ValueError(f'{run["runId"]}: {metric}/{component} must be finite and nonnegative')
        if (metric == 'duplicate_executions' or metric == 'work_lost' and component == 'iterations') and type(value) is not int:
            raise ValueError('execution and iteration counts must be integers')
        if 'percent' in component or metric == 'divergence_percent':
            if value > 100:
                raise ValueError('percentage outside 0..100')
        result.append(dict(metric=metric, component=component, value=value,
                           classification=classification, identity=identity))
    for name, m in run['metrics'].items():
        if name not in METRICS:
            raise ValueError(f'unknown calculator metric {name}')
        if not isinstance(m, dict) or 'status' not in m or 'value' not in m:
            raise ValueError(f'{name}: expected calculator measurement object')
        value, status = m['value'], m['status']
        if name != 'divergence_percent' and value is not None and not isinstance(value, dict):
            raise ValueError(f'{name}: expected component object')
        if name == 'cost_per_task_usd' and status == 'complete' and (not isinstance(value, dict) or value.get('source') not in ('estimate', 'billing')):
            raise ValueError('complete cost requires estimate/billing classification')
        classification = {'complete': 'measured', 'inferred': 'inferred', 'bounded': 'bounded',
                          'partial': 'partial', 'censored': 'censored', 'unknown': 'missing',
                          'not_applicable': 'not_applicable'}.get(status)
        if classification is None:
            raise ValueError(f'unknown metric status {status}')
        if name == 'completion_percent' and isinstance(value, dict):
            accepted = value.get('accepted')
            if type(accepted) is not int or accepted < 0:
                raise ValueError('completion requires accepted task count')
            if value.get('correct') is not None and value.get('done') is not None and value['correct'] > value['done']:
                raise ValueError('verified correct DONE count cannot exceed DONE count')
            for component, count in [('done_percent', 'done'), ('correct_percent', 'correct')]:
                if status in ('unknown', 'not_applicable') and value.get(component) is not None:
                    raise ValueError('unavailable completion cannot contain a numeric rate')
                if value.get(component) is not None and (not accepted or type(value.get(count)) is not int or not 0 <= value[count] <= accepted or abs(value[component] - 100 * value[count] / accepted) > 1e-9):
                    raise ValueError('completion percentage disagrees with accepted task denominator')
        if name == 'failover_time_seconds':
            for fid, item in (value or {}).items():
                if not isinstance(item, dict):
                    raise ValueError('failover window must be a measurement object')
                child = item['status']
                if child not in ('complete', 'inferred', 'unknown', 'not_applicable', 'censored'):
                    raise ValueError('unsupported failover observation status')
                if child not in ('complete', 'inferred') and item.get('value') is not None:
                    raise ValueError('non-exact failover requires an explicit bound, not a scalar value')
                add(name, 'seconds', item.get('value'), 'measured' if child == 'complete' else child, fid)
                add(name, 'seconds', item.get('lower_bound_seconds'), 'censored_lower_bound', fid)
        elif name == 'task_recovery_seconds':
            for fid, tasks in (value or {}).items():
                if not isinstance(tasks, dict):
                    raise ValueError('recovery window must map task IDs to values')
                for tid, seconds in tasks.items():
                    cls = classification if status in ('unknown', 'not_applicable', 'inferred') else 'measured'
                    add(name, 'seconds', seconds, cls, fid + '/' + tid)
            for field, label in [('lower_bounds', 'censored_lower_bound'), ('upper_bounds', 'upper_bound')]:
                for fid, tasks in m.get(field, {}).items():
                    for tid, seconds in tasks.items():
                        add(name, 'seconds', seconds, label, fid + '/' + tid)
        elif name == 'divergence_percent':
            if value is not None:
                comparable, divergent = m.get('comparable'), m.get('divergent')
                if type(comparable) is not int or comparable < 1 or type(divergent) is not int or not 0 <= divergent <= comparable or abs(value - 100 * divergent / comparable) > 1e-9:
                    raise ValueError('divergence requires consistent nonzero comparable decision denominator')
            add(name, 'percent', value, classification)
        elif isinstance(value, dict):
            for component in METRICS[name]:
                if name == 'completion_percent' and component.startswith('terminal_'):
                    continue
                cls = classification
                if name in ('duplicate_executions', 'work_lost') and status == 'partial' and value.get(component) is not None:
                    # The calculator returns each component only when that component's audit is complete.
                    cls = 'measured'
                if name == 'cost_per_task_usd':
                    if value.get(component) is not None and (status in ('unknown', 'not_applicable') or value.get('source') not in ('estimate', 'billing')):
                        raise ValueError('numeric cost needs supported coverage and billing/estimate source')
                    cls = value.get('source') if status == 'complete' else 'partial_' + str(value.get('source'))
                if name == 'completion_percent' and run.get('sourceKind') == 'external_snapshot_analysis':
                    if run.get('terminalEvidence') or run.get('outcomesEvidence') is not None:
                        continue
                    cls = 'snapshot_verified'
                    component = {'done_percent': 'terminal_done_percent', 'correct_percent': 'terminal_correct_percent'}.get(component, component)
                    raw_component = component.removeprefix('terminal_')
                    add(name, component, value.get(raw_component), cls)
                    continue
                if name == 'completion_percent' and component == 'correct_percent' and value.get('unverified'):
                    cls = 'verified_lower_bound'
                add(name, component, value.get(component), cls)
    terminal = run.get('terminalEvidence')
    if terminal:
        for key in ('accepted', 'done', 'correct'):
            if type(terminal.get(key)) is not int or terminal[key] < 0:
                raise ValueError('terminal evidence needs nonnegative integer counts')
        if not 0 <= terminal['correct'] <= terminal['done'] <= terminal['accepted'] or not terminal['accepted']:
            raise ValueError('invalid terminal outcome denominator')
        for component, key in ([] if run.get('outcomesEvidence') is not None else [('terminal_done_percent', 'done'), ('terminal_correct_percent', 'correct')]):
            add('completion_percent', component, 100 * terminal[key] / terminal['accepted'], 'audited_terminal')
    outcome = run.get('outcomesEvidence')
    if outcome is not None:
        tasks = [r for r in outcome if 'taskId' in r]
        summaries = [r['summary'] for r in outcome if 'summary' in r]
        if len(summaries) != 1 or not tasks or len({r['taskId'] for r in tasks}) != len(tasks):
            raise ValueError('outcome output needs unique tasks and one summary')
        if any(not isinstance(r['taskId'], str) or not r['taskId'] or type(r.get('correct')) is not bool or r.get('status') not in ('NEW', 'RUNNING', 'DONE', 'FAILED', None) for r in tasks):
            raise ValueError('malformed outcome checker task row')
        n = len(tasks)
        done = sum(r.get('status') == 'DONE' for r in tasks)
        correct = sum(r.get('status') == 'DONE' and r.get('correct') is True for r in tasks)
        if any(summaries[0].get(k) != v for k, v in [('tasks', n), ('done', done), ('correct', correct)]):
            raise ValueError('outcome summary disagrees with task rows')
        run['outcomeCounts'] = dict(accepted=n, done=done, correct=correct)
        if terminal and terminal != run['outcomeCounts']:
            raise ValueError('checker and historical terminal counts disagree')
        if run.get('taskIds') and set(run['taskIds']) != {r['taskId'] for r in tasks}:
            raise ValueError('checker tasks differ from accepted manifest')
        completion = run['metrics'].get('completion_percent', {}).get('value') or {}
        if completion.get('accepted') is not None and completion['accepted'] != n:
            raise ValueError('outcome accepted count differs from calculator')
        if any(completion.get(k) is not None and v < completion[k] for k, v in [('done', done), ('correct', correct)]):
            raise ValueError('terminal outcomes contradict earlier confirmed completion')
        if any(r.get('status') is None for r in tasks):
            run['outcomeCounts'] = dict(accepted=n, done=None, correct=None)
            run['limitations'].append('Checker could not find every accepted task; terminal rates unavailable.')
            done = correct = None
        for component, value in [('terminal_done_percent', done), ('terminal_correct_percent', correct)]:
            add('completion_percent', component, 100 * value / n if value is not None else None, 'checker_terminal')
    audit = run.get('auditEvidence', {})
    if audit:
        if not isinstance(audit.get('perTask'), dict) or audit.get('tasks') != len(audit['perTask']):
            raise ValueError('audit needs tasks count and perTask entries')
        run['auditStatus'] = 'findings' if any(audit.get(k) for k in
            ('duplicates', 'unfinished', 'skippedIterations', 'missingRecords', 'replicaDivergence', 'checkpointVersionsBackward', 'staleActions', 'ownerChangedMoreThanOnce')) else 'partial'
        add('duplicate_executions', 'audited_money_duplicate_keys', audit.get('duplicates'), 'audit_observed')
    if 'observedMoneyDuplicateKeys' in run:
        add('duplicate_executions', 'audited_money_duplicate_keys', run['observedMoneyDuplicateKeys'], 'audit_observed')
    independent = run.get('independentEvidence')
    if independent:
        if independent['runId'] != run['runId']:
            raise ValueError('independent worksheet runId mismatch')
        partial = independent['metrics']['cost_per_task_usd'].get('partialEstimate')
        if partial:
            n = accepted_count(run)
            if not n or abs(partial['amountUsd'] / n - partial['perAcceptedTask']) > 1e-12:
                raise ValueError('independent partial cost denominator mismatch')
            add('cost_per_task_usd', 'accepted_task', partial['perAcceptedTask'], 'partial_estimate')
    cost = run.get('costEvidence')
    if cost:
        cost = cost.get('details', cost)
        if cost.get('source') not in ('estimate', 'billing') or not number(cost.get('amountUsd')):
            raise ValueError('cost allocation needs source and finite amountUsd')
        if not all(cost.get(k) for k in ('windowStart', 'windowEnd', 'allocationMethod', 'includedServices')):
            raise ValueError('cost allocation needs window, method and included services')
        from experiments.metrics import timestamp
        if timestamp(cost['windowEnd']) <= timestamp(cost['windowStart']):
            raise ValueError('cost allocation window must be positive')
        if cost['source'] == 'estimate' and not all(cost.get(k) for k in ('priceSource', 'priceDate', 'usage')):
            raise ValueError('estimated cost needs price provenance and usage')
        n = accepted_count(run)
        calculated_cost = run['metrics'].get('cost_per_task_usd', {}).get('value') or {}
        if calculated_cost.get('source') is not None and calculated_cost['source'] != cost['source']:
            raise ValueError('cost allocation source conflicts with calculator billing/estimate classification')
        completion_metric = run['metrics'].get('completion_percent', {})
        c = (completion_metric.get('value') or {}).get('correct') if completion_metric.get('status') in ('complete', 'partial') and (completion_metric.get('value') or {}).get('done_percent') is not None else None
        for component, denominator in [('accepted_task', n), ('verified_correct_task', c)]:
            if denominator:
                amount = cost['amountUsd'] / denominator
                existing = [o for o in result if o['metric'] == 'cost_per_task_usd' and o['component'] == component]
                if existing:
                    if any(abs(o['value'] - amount) > 1e-12 for o in existing):
                        raise ValueError('cost allocation disagrees with calculator; do not combine allocations')
                else:
                    add('cost_per_task_usd', component, amount,
                        cost['source'] if cost.get('coverageComplete') is True else 'partial_' + cost['source'])
    calculated_cost = run['metrics'].get('cost_per_task_usd', {}).get('value') or {}
    completion = run['metrics'].get('completion_percent', {}).get('value') or {}
    for component, denominator in [('accepted_task', accepted_count(run)),
                                   ('verified_correct_task', completion.get('correct') if completion.get('correct_percent') is not None else None)]:
        amount = calculated_cost.get(component)
        total = calculated_cost.get('total_usd')
        if amount is not None and (not denominator or total is not None and (not number(total) or abs(amount * denominator - total) > 1e-9)):
            raise ValueError('calculator cost conflicts with accepted/verified-correct denominator')
    # Multiple adapters must not silently double count the same observation.
    unique = {}
    for observation in result:
        key = (observation['metric'], observation['component'], observation['classification'], observation['identity'])
        if key in unique and unique[key] != observation:
            raise ValueError('conflicting observation')
        unique[key] = observation
    return list(unique.values())


def accepted_count(run):
    value = run['metrics'].get('completion_percent', {}).get('value') or {}
    counts = [v for v in (len(run['taskIds']) if 'taskIds' in run else None, value.get('accepted'), run.get('terminalEvidence', {}).get('accepted'),
                          run.get('outcomeCounts', {}).get('accepted')) if v is not None]
    if any(type(n) is not int or n < 0 for n in counts) or len(set(counts)) > 1:
        raise ValueError('conflicting/invalid accepted task counts')
    return counts[0] if counts else None


def task_totals(runs):
    """Descriptive task-weighted rates, separate from medians of run percentages."""
    totals = {scope: {kind: dict(numerator=0, denominator=0, percent=None, runIds=[]) for kind in ('done', 'correct')}
              for scope in ('deadline', 'terminal')}
    for run in runs:
        completion = run['metrics'].get('completion_percent', {}).get('value') or {}
        snapshot = run.get('sourceKind') == 'external_snapshot_analysis'
        terminal = run.get('outcomeCounts') or run.get('terminalEvidence') or (completion if snapshot and completion.get('done_percent') is not None else {})
        for scope, counts in [('deadline', {} if snapshot else completion), ('terminal', terminal)]:
            n = counts.get('accepted')
            for kind, component in [('done', 'done_percent'), ('correct', 'correct_percent')]:
                if not n or type(counts.get(kind)) is not int or scope == 'deadline' and counts.get(component) is None:
                    continue
                item = totals[scope][kind]
                item['numerator'] += counts[kind]
                item['denominator'] += n
                item['runIds'].append(run['runId'])
    for kinds in totals.values():
        for item in kinds.values():
            item['percent'] = 100 * item['numerator'] / item['denominator'] if item['denominator'] else None
            item['runIds'].sort()
    return totals


def aggregate(evidence, grid):
    credits = {r['slotId']: r for r in grid['prior_runs'] if r['decision'] == 'credited'}
    slots = {}
    for setup in 'ABC':
        for scenario, n in grid['counts'].items():
            if setup == 'A' and scenario == 'S2':
                continue
            for i in range(1, n + 1):
                sid = f'{setup}-{scenario}-{i}'
                slots[sid] = dict(id=sid, setup=setup, scenario=scenario,
                                  credit=credits.get(sid), attempts=[])
    if not set(evidence.omitted) <= slots.keys():
        raise ValueError('omitted slot is outside approved grid')
    for sid, omission in evidence.omitted.items():
        slots[sid]['omission'] = omission
    for ledger, source in evidence.ledgers:
        if not ledger['slots'] or not {s['id'] for s in ledger['slots']} <= set(slots):
            raise ValueError('ledger slots must be a nonempty subset of the approved grid')
        for slot in ledger['slots']:
            target = slots[slot['id']]
            if (target['setup'], target['scenario']) != (slot['setup'], slot['scenario']):
                raise ValueError('ledger setup/scenario mismatch')
            prior = slot.get('priorRun')
            if prior and prior.get('decision') == 'credited' and (not target['credit'] or prior['runId'] != target['credit']['runId']):
                raise ValueError('ledger credit differs from approved grid')
    for rid, run in sorted(evidence.runs.items()):
        run['sources'] = sorted(set(run['sources']))
        run['limitations'] = sorted(set(run['limitations']))
        sid = run.get('slotId')
        if sid not in slots:
            run['included'] = False
            evidence.issues.append(f'{rid}: outside approved grid; retained separately')
            continue
        slot = slots[sid]
        if (run['setup'], run['scenario']) != (slot['setup'], slot['scenario']):
            raise ValueError(f'{rid}: slot/setup/scenario conflict')
        credit = slot['credit']
        if run['status'] == 'credited' and (not credit or credit['runId'] != rid):
            raise ValueError('historical run not credited by approved grid')
        run['included'] = run['status'] in ('valid', 'credited')
        run['observations'] = [] if run.get('calculatorError') or run.get('calculatorIssues') else observations(run)
        run['acceptedTasks'] = accepted_count(run)
        if run.get('auditEvidence') and run.get('taskIds') and set(run['auditEvidence']['perTask']) != set(run['taskIds']):
            raise ValueError('audit task IDs differ from accepted manifest')
        if run.get('taskIds') is not None and (not isinstance(run['taskIds'], list) or any(not isinstance(t, str) or not t for t in run['taskIds']) or len(set(run['taskIds'])) != len(run['taskIds']) or run['acceptedTasks'] is not None and len(run['taskIds']) != run['acceptedTasks']):
            raise ValueError('accepted manifest differs from calculated denominator')
        run.setdefault('auditStatus', 'partial' if run.get('terminalEvidence') else 'missing')
        run['auditCoverage'] = {k: ('complete' if any(o['metric'] == 'duplicate_executions' and o['component'] == k and o['classification'] == 'measured' for o in run['observations']) else 'unknown') for k in ('tool_attempts', 'outbox_records', 'side_effects')}
        if run['auditStatus'] != 'findings' and all(v == 'complete' for v in run['auditCoverage'].values()):
            run['auditStatus'] = 'complete_duplicate_coverage'
        if run['status'] == 'invalid':
            evidence.issues.append(rid + ': invalid attempt excluded: ' + '; '.join(run['limitations']))
        slot['attempts'].append(rid)
    cells = []
    for slot in slots.values():
        slot['attempts'].sort(key=lambda rid: (evidence.runs[rid].get('attemptIndex', -1), evidence.runs[rid].get('startedAt') or '', rid))
    for setup in 'ABC':
        for scenario in ('S1', 'S2', 'S3'):
            applicable = not (setup == 'A' and scenario == 'S2')
            selected = [s for s in slots.values() if s['setup'] == setup and s['scenario'] == scenario]
            completed = 0
            for slot in selected:
                valid = [rid for rid in slot['attempts'] if evidence.runs[rid]['included']]
                if len(valid) > 1:
                    raise ValueError(f'{slot["id"]}: multiple accepted runs; choose authoritative accepted attempt')
                if slot.get('omission') and (valid or slot['credit']):
                    raise ValueError(f'{slot["id"]}: omitted slot has accepted run or credit')
                completed += bool(valid or slot['credit'])
            runs = [r for r in evidence.runs.values() if r.get('slotId') in {s['id'] for s in selected}]
            included = [r for r in runs if r['included']]
            omitted = sum(bool(s.get('omission')) for s in selected)
            counts = dict(planned=len(selected), credited=sum(bool(s['credit']) for s in selected), completed=completed,
                          validLive=sum(r['status'] == 'valid' for r in included), pending=len(selected) - completed - omitted,
                          invalid=sum(r['status'] == 'invalid' for r in runs),
                          incomplete=sum(r['status'] in ('incomplete', 'running', 'pending') for r in runs), attempts=sum(r['status'] != 'credited' for r in runs))
            if evidence.omitted:
                counts['omitted'] = omitted
            cell = dict(setup=setup, scenario=scenario, applicable=applicable, counts=counts, metrics={}, taskTotals=task_totals(included))
            for metric, components in METRICS.items():
                cell['metrics'][metric] = {}
                for component, (unit, level) in components.items():
                    obs = [(r, o) for r in included for o in r.get('observations', []) if o['metric'] == metric and o['component'] == component]
                    strata = defaultdict(list)
                    for run, o in obs:
                        cohort = canonical({k: run.get(k) for k in ('datasetHash', 'topology', 'protocol')})
                        key = (run.get('release') or 'unknown', run['acceptedTasks'], run.get('modelMode', 'stub'), o['classification'], cohort)
                        strata[key].append((run, o))
                    groups = []
                    for (release, accepted, model, classification, cohort), rows in sorted(strata.items(), key=lambda x: str(x[0])):
                        groups.append(dict(release=release, acceptedTasksPerRun=accepted, modelMode=model,
                            cohortId=hashlib.sha256(cohort.encode()).hexdigest()[:8],
                            classification=classification, cohort=read_json(cohort), **stats([o['value'] for _, o in rows]),
                            runCount=len({r['runId'] for r, _ in rows}), runIds=sorted({r['runId'] for r, _ in rows})))
                    covered = len({r['runId'] for r, _ in obs})
                    exact = len({r['runId'] for r, o in obs if o['classification'] in ('measured', 'billing', 'snapshot_verified', 'audited_terminal', 'checker_terminal')})
                    cell['metrics'][metric][component] = dict(unit=unit, observationLevel=level,
                        denominator='accepted tasks' if metric == 'completion_percent' or component == 'accepted_task' else
                                    'verified correct completions' if component == 'verified_correct_task' else
                                    'comparable resumed decisions' if metric == 'divergence_percent' else level,
                        coverage=dict(eligibleRuns=completed, observedRuns=covered, exactRuns=exact,
                                      missingMeasurements=completed - covered, pendingRuns=counts['pending']), strata=groups)
            cells.append(cell)
    pending = sum(c['counts']['pending'] for c in cells)
    if pending:
        evidence.issues.append(f'{pending} experiment slots pending; no numeric results substituted')
    for metric, component in [('failover_time_seconds', 'seconds'), ('task_recovery_seconds', 'seconds'), ('work_lost', 'iterations'), ('completion_percent', 'correct_percent'), ('duplicate_executions', 'side_effects'), ('divergence_percent', 'percent'), ('cost_per_task_usd', 'accepted_task')]:
        missing = sum(c['metrics'][metric][component]['coverage']['missingMeasurements'] for c in cells)
        if missing:
            evidence.issues.append(f'{metric}/{component}: {missing} completed slots lack observations; see per-class coverage')
    limitations = LIMITS if evidence.result_status == 'preliminary' else [
        'Final evidence snapshot; peer review and issue acceptance remain pending. Missing measurements remain missing.', *LIMITS[1:]]
    return dict(schemaVersion='t53.results.v1', status=evidence.result_status, frozenRelease='0936ca4',
                evidenceCutoff=dict(liveControllerState='not_observed', inputs=evidence.cutoffs),
                taskTotals=task_totals([r for r in evidence.runs.values() if r.get('included')]),
                counts={k: sum(c['counts'][k] for c in cells) for k in cells[0]['counts']},
                limitations=limitations, cells=cells, slots=list(slots.values()),
                runs=[evidence.runs[k] for k in sorted(evidence.runs)],
                sources=dict(sorted(evidence.sources.items())), issues=sorted(set(evidence.issues)))


def write_outputs(result, output, *, charts=True):
    output = Path(output)
    if output.exists() and not (output / '.t53-derived').is_file():
        raise ValueError('output must be new or an existing T53 derived directory')
    output.mkdir(parents=True, exist_ok=True)
    (output / '.t53-derived').write_text('T53 generated artifacts only\n')
    (output / 'results.json').write_text(json.dumps(result, sort_keys=True, indent=2, allow_nan=False) + '\n')
    coverage = [dict(setup=c['setup'], scenario=c['scenario'], applicable=c['applicable'], **c['counts']) for c in result['cells']]
    def table(name, rows):
        with (output / (name + '.csv')).open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n"); writer.writeheader(); writer.writerows(rows)
        lines = ['# ' + result['status'].capitalize() + ' ' + name.replace('_', ' '), '',
                 'Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.', '',
                 '| ' + ' | '.join(rows[0]) + ' |', '| ' + ' | '.join('---' for _ in rows[0]) + ' |']
        lines += ['| ' + ' | '.join('unavailable' if v is None else str(v).replace('|', '/').replace('\n', ' ') for v in r.values()) + ' |' for r in rows]
        (output / (name + '.md')).write_text('\n'.join(lines) + '\n')
    table('coverage', coverage)
    for metric in METRICS:
        rows = []
        for cell in result['cells']:
            for component, m in cell['metrics'][metric].items():
                metadata = {(r.get('release') or 'unknown', r.get('acceptedTasks')) for r in result['runs']
                            if r.get('included') and (r['setup'], r['scenario']) == (cell['setup'], cell['scenario'])}
                empty_groups = [dict(classification=('missing' if cell['counts']['completed'] else 'pending') if cell['applicable'] else 'not_applicable',
                                     release=release, acceptedTasksPerRun=accepted, median=None, minimum=None, maximum=None,
                                     n=0, runCount=0, cohort={}, cohortId=None) for release, accepted in sorted(metadata or {(None, None)}, key=str)]
                for group in m['strata'] or empty_groups:
                    rows.append(dict(setup=cell['setup'], scenario=cell['scenario'], component=component, unit=m['unit'],
                        level=m['observationLevel'], denominator=m['denominator'], classification=group['classification'],
                        release=group['release'], cohort=canonical(group['cohort']), tasksPerRun=group['acceptedTasksPerRun'], median=group['median'],
                        conditions=group['cohortId'] if any(v is not None for v in group['cohort'].values()) else None,
                        minimum=group['minimum'], maximum=group['maximum'], n=group['n'], runs=group['runCount'],
                        coverage=f'{m["coverage"]["observedRuns"]}/{m["coverage"]["eligibleRuns"]}',
                        exactRuns=m['coverage']['exactRuns'], missing=m['coverage']['missingMeasurements'],
                        pending=m['coverage']['pendingRuns'], limitations={
                            'failover_time_seconds': 'Probe-defined; historical C/S1 probes unavailable.',
                            'task_recovery_seconds': 'Failure confirmation to first runner observation of DONE, not exact server completion; bounds and inference are separate and task samples cluster within runs.',
                            'work_lost': 'Final A/S1 and A/S3 N=4, B/C N=5; incomplete attempt audits cannot establish zero.',
                            'completion_percent': 'Terminal outcomes are separate from deadline rates; DONE alone is unverified.',
                            'duplicate_executions': 'Money-key audit is distinct from physical effect counts; zero observed is not proof.',
                            'divergence_percent': 'Comparable resumed model decisions only; snapshots cannot establish transient agreement.',
                            'cost_per_task_usd': 'Partial infrastructure estimates are not billing; B uses an inferred end and assumed standby interval.'
                        }[metric]))
        table(metric, rows)
        human = ['# ' + result['status'].capitalize() + ' ' + metric.replace('_', ' '), '', rows[0]['limitations'], '',
                 'Saved evidence snapshot only; not current live controller state. Cutoff: `results.json:evidenceCutoff`.', '']
        def display(value):
            return 'unavailable' if value is None else format(value, '.6g')
        for component in METRICS[metric]:
            selected = [r for r in rows if r['component'] == component]
            human += ['## ' + component, '', 'Unit: ' + selected[0]['unit'] + '; denominator: ' + selected[0]['denominator'] +
                      '; observation level: ' + selected[0]['level'] + '. Display rounds to six significant digits; CSV/JSON retain full precision.', '',
                      '| Setup/scenario | Evidence / release / tasks | Median [min, max] | n / runs | Observed coverage / exact runs | Missing / pending |',
                      '| --- | --- | --- | --- | --- | --- |']
            conditions = {}
            for row in selected:
                evidence_label = row['classification'] + ' / ' + str(row['release'] or 'unknown') + ' / N=' + str(row['tasksPerRun'] if row['tasksPerRun'] is not None else '?')
                if row['conditions']:
                    evidence_label += ' / conditions ' + row['conditions']
                    conditions[row['conditions']] = row['cohort']
                interval = display(row['median']) + (' [' + display(row['minimum']) + ', ' + display(row['maximum']) + ']' if row['n'] else '')
                human.append('| ' + ' | '.join([row['setup'] + '/' + row['scenario'], evidence_label, interval,
                    str(row['n']) + ' / ' + str(row['runs']), row['coverage'] + ' / ' + str(row['exactRuns']),
                    str(row['missing']) + ' / ' + str(row['pending'])]) + ' |')
            human += [''] + ['Conditions ' + key + ': `' + value + '`.' for key, value in sorted(conditions.items())] + ['']
        if metric == 'completion_percent':
            human += ['## Pooled task observations (not median run percentages)', '',
                      'Descriptive counts across the listed runs, including different workloads/releases; no causal setup comparison is implied.', '',
                      '| Setup/scenario | Scope | Outcome | Numerator / accepted tasks | Percent | Runs |', '| --- | --- | --- | --- | --- | --- |']
            for cell in result['cells']:
                for scope, kinds in cell['taskTotals'].items():
                    for kind, item in kinds.items():
                        human.append('| ' + ' | '.join([cell['setup'] + '/' + cell['scenario'], scope, kind,
                            str(item['numerator']) + ' / ' + str(item['denominator']), display(item['percent']), str(len(item['runIds']))]) + ' |')
        (output / (metric + '.md')).write_text('\n'.join(human).rstrip() + '\n')
    (output / 'README.md').write_text('# ' + result['status'].capitalize() + ' T53 comparisons\n\nEvidence cutoff (not live controller state):\n\n```json\n' + json.dumps(result['evidenceCutoff'], indent=2) + '\n```\n\n' + '\n\n'.join(result['limitations']) +
        '\n\nEach metric has CSV and Markdown tables. results.json is the T55 contract. n counts observations at the stated level; runs counts unique source runs. '
        'Coverage is observed/credited-or-valid completed slots, including partial/bounded observations; exactRuns counts runs with at least one measured observation, not complete per-task coverage. '
        'Stratum statistics describe only that evidence class, never estimates of missing exact observations. '
        'Run statistics are not pooled across A/B/C or incompatible cohorts. Separate taskTotals describe task-weighted populations, not causal comparisons. Missing and pending have no numeric value.\n\n' +
        '\n'.join('- ' + issue for issue in result['issues']) + '\n')
    if charts:
        subprocess.run(['Rscript', str(ROOT / 'experiments/t53_charts.R'), str(output), result['status']], check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, action='append', default=[], help='evidence manifest or directory containing evidence.json; repeatable')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        manifests = [p / ('evidence.json' if (p / 'evidence.json').exists() else 'grid-ledger.json') if p.is_dir() else p for p in args.input] or [ROOT / 'docs/t53-evidence/evidence.json']
        evidence = Evidence()
        for path in manifests:
            path = path.resolve()
            shape, _ = evidence.read(path)
            if 'slots' in shape:
                evidence.ledger(path, {})
            else:
                evidence.manifest(path)
        grid = load_grid(ROOT / 'experiments/t47-grid.yaml')
        # YAML bytes are retained in provenance without treating them as JSON.
        path = ROOT / 'experiments/t47-grid.yaml'
        evidence.sources['approved-grid'] = dict(path='experiments/t47-grid.yaml', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        result = aggregate(evidence, grid)
        output = args.output.resolve()
        source_paths = evidence.paths | {ROOT / 'experiments/t47-grid.yaml'}
        # Source parents are protected, even for regeneration of a previously marked directory.
        if any(output == p.parent or output in p.parents for p in source_paths):
            raise ValueError('derived output must not contain input evidence')
        write_outputs(result, output)
        print(json.dumps(dict(counts=result['counts'], issues=result['issues'], output=str(args.output)), indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, subprocess.CalledProcessError) as exc:
        print(f'Aggregation failed: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
