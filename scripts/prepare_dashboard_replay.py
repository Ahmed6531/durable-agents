"""Build a sanitized local replay from a reviewed T41 archive, without network access."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from experiments.metrics import calculate, read_events, regional_resume, timestamp


def build(archive, run_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]+', run_id):
        raise ValueError('Invalid run ID')
    folder = archive / run_id
    names = ['calculator-events.jsonl', 'snapshot-context.json', 'offline-outcome-check.jsonl',
             'offline-table-history-audit.json', 'duplicate-observations.json']
    sources = [{'path': f'{run_id}/{n}', 'sha256': hashlib.sha256((folder / n).read_bytes()).hexdigest()} for n in names]
    context = json.loads((folder / names[1]).read_text())
    events, issues = read_events([folder / names[0]])
    if context.get('runId') != run_id or any(e['runId'] != run_id for e in events):
        raise ValueError('Conflicting replay source run identity')
    if issues:
        raise ValueError(issues)
    calculated = calculate(events, snapshots={run_id: context})['runs'][run_id]
    if 'error' in calculated:
        raise ValueError(calculated['error'])
    checks = {r['taskId']: r for r in map(json.loads, (folder / names[2]).read_text().splitlines()) if 'taskId' in r}
    if set(checks) != set(context['taskIds']) or set(context['tasks']) != set(context['taskIds']):
        raise ValueError('Checker/snapshot task set differs from accepted manifest')
    audit = json.loads((folder / names[3]).read_text())
    timeline = []
    kinds = {'iteration_started', 'checkpoint_saved', 'task_resumed', 'failure_injection_started',
             'failure_injected', 'region_restore_started', 'region_restored'}
    for e in events:
        if e['eventType'] not in kinds:
            continue
        row = {k: e[k] for k in ['timestamp', 'eventType', 'taskId', 'region', 'iteration']}
        if e['eventType'] == 'task_resumed':
            row['recovery'] = ('same_region' if context['scenario'] == 'S0' and e['details'].get('previousRegion') == e['region'] else
                               'verified_cross_region' if regional_resume(e, events, context['regions']) else 'unknown')
        if e['eventType'] == 'checkpoint_saved':
            row['checkpointVersion'] = e['details'].get('version')
        if 'checkpointVersion' in e['details']:
            row['checkpointVersion'] = e['details']['checkpointVersion']
        timeline.append(row)
    for tid, task in context['tasks'].items():
        timeline.append({'timestamp': task['observedAt'], 'eventType': 'terminal_snapshot', 'taskId': tid,
                         'status': task['status'], 'actualOutcome': task['actualOutcome'],
                         'correct': checks[tid]['correct']})
    # Snapshot availability is bounded by the archive observation end, never by row creation times.
    raw = archive / 'portable-evidence' / 'raw' / run_id / 'agent_state_us-west-2.json'
    sources.append({'path': f'raw/{run_id}/{raw.name}', 'sha256': hashlib.sha256(raw.read_bytes()).hexdigest()})
    rows = []
    for r in json.loads(raw.read_text()):
        if r.get('type') == 'outbox':
            data = json.loads(r['data'])
            if data.get('taskId') in context['taskIds']:
                rows.append({k: data.get(k) for k in ['key', 'taskId', 'iteration', 'tool', 'region']})
    return {'schemaVersion': 't55.replay.v1', 'runId': run_id, 'setup': context['setup'],
            'scenario': context['scenario'], 'taskIds': context['taskIds'], 'sources': sources,
            'qualification': 'experiments.metrics.regional_resume (PR #131 correction)',
            'events': sorted(timeline, key=lambda r: timestamp(r['timestamp'])), 'metrics': calculated['metrics'],
            'observedAt': context['observationEnd'], 'outbox': {'count': len(rows), 'items': rows},
            'duplicates': json.loads((folder / names[4]).read_text()),
            'audit': {k: audit[k] for k in ['moneyExecutions', 'moneyKeys', 'duplicates', 'duplicateKeys']},
            'limitations': ['No genuine external probe CSV exists for this historical run; failover is unavailable.',
                            'Terminal states are snapshot observations, not exact task_done timestamps or deadline evidence.',
                            'Partial money-key audit; physical effects and unlogged attempts remain unknown.',
                            'Restoration records ALB health, not a measured client return to A.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--run-id', default='c-s1-r4')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.archive.resolve()):
        raise ValueError('Replay output must be outside the protected archive')
    result = build(args.archive, args.run_id)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
