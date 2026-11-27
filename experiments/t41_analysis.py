"""Offline T41 worksheet for Kamel's two-region takeover exports. Never calls AWS.

Run independent first; calculator comparison is a separate, explicit second phase.
Derived calculator records are analytical adapters, never original runner logs.
"""
import argparse
import collections
import csv
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
REGIONS = ('us-east-1', 'us-west-2')
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))


def read(path):
    return json.loads(Path(path).read_text())


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stamp(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00'))


def save(path, value):
    with Path(path).open('x') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')


def jsonl(path, rows):
    with Path(path).open('x') as stream:
        for row in rows:
            stream.write(json.dumps(row, allow_nan=False) + '\n')


class ExportStore:
    """Read-only StateStore view over an already downloaded plain-JSON export."""
    def __init__(self, path):
        records = read(path)
        self.items = {(r['PK'], r['SK']): r for r in records}
        if len(self.items) != len(records):
            raise ValueError('duplicate PK/SK in exported snapshot')

    def get_task(self, tid):
        r = self.items.get(('TASK#' + tid, 'META'))
        if r is None:
            return None
        return SimpleNamespace(**{k: r.get(v) for k, v in dict(task_id='taskId', ticket_text='ticketText',
            status='status', owner_region='ownerRegion', lease_epoch='leaseEpoch', lease_owner='leaseOwner',
            version='version', iteration='iteration').items()})

    def get_checkpoint(self, tid):
        r = self.items.get(('TASK#' + tid, 'CHECKPOINT'))
        return SimpleNamespace(iteration=r['iteration'], history=json.loads(r['history']),
                               last_result=json.loads(r['lastResult']), version=r['version']) if r else None

    def record(self, tid, kind, iteration):
        r = self.items.get(('TASK#' + tid, f'{kind}#{iteration:06d}'))
        return json.loads(r['data']) if r else None

    def get_intent(self, tid, iteration):
        return self.record(tid, 'INTENT', iteration)

    def get_effect(self, tid, iteration):
        return self.record(tid, 'EFFECT', iteration)

    def get_outbox(self, key):
        r = self.items.get(('OUTBOX#' + key, 'OUTBOX'))
        return json.loads(r['data']) if r else None

    def list_outbox(self):
        return [dict(json.loads(r['data']), idempotencyKey=r['idempotencyKey'])
                for r in self.items.values() if r['SK'] == 'OUTBOX']


def sources(base):
    workers, operators = [], []
    for path in sorted((base / 'service-logs').glob('*.jsonl')):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if line.strip():
                workers.append(dict(read_record=json.loads(line), source=str(path), line=number))
    for path in sorted((base / 'failure-logs').glob('*.log')):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if line.startswith('{'):
                operators.append(dict(read_record=json.loads(line), source=str(path), line=number))
    return workers, operators


def independent(source, output):
    """Read definitions, then count raw facts without importing the metric calculator."""
    inventory = read(source / 'inventory.json')
    for item in inventory['files']:
        if digest(source / item['path']) != item['sha256']:
            raise ValueError('source inventory mismatch: ' + item['path'])
    dataset = [json.loads(l) for l in (ROOT / 'data/s1-long5.jsonl').read_text().splitlines() if l.strip()]
    results = {}
    for run in ('c-s1-r4', 'c-s1-r5'):
        base, dest = source / 'raw' / run, output / run
        dest.mkdir(parents=True, exist_ok=False)
        manifest = read(base / 'accepted_task_ids.json'); ids = manifest['taskIds']
        if len(ids) != 5 or set(ids) != {run + '-' + t['taskId'] for t in dataset}:
            raise ValueError('accepted manifest does not match the five-ticket dataset')
        records = read(base / 'agent_state_us-east-1.json')
        assert records == read(base / 'agent_state_us-west-2.json')
        items = {(r['PK'], r['SK']): r for r in records}
        workers, operators = sources(base)
        events = [r['read_record'] for r in workers]
        confirmed = next(r for r in operators if r['read_record']['event'] == 'failure_injected')
        launch = next(r for r in operators if r['read_record']['event'] == 'failure_injection_started')
        failure = confirmed['read_record']; failure_time = Decimal(str(failure['ts']))
        log = base / 'failure-logs' / ('fail_region_A.log' if run.endswith('r4') else 'fail_and_restore_region_A.log')
        heading = re.search(r'tickets at (\d\d:\d\d:\d\d)Z:', log.read_text())
        if heading is None:
            raise ValueError('missing original operator DONE observation heading')
        date = datetime.fromtimestamp(float(failure_time), timezone.utc).date().isoformat()
        observed_done = stamp(date + 'T' + heading[1] + '+00:00')
        recovery = float(Decimal(str(observed_done.timestamp())) - failure_time)
        expected = {run + '-' + t['taskId']: t for t in dataset}
        per_task, repeats_before_failure, repeats_before_takeover = {}, [], []
        for tid in ids:
            meta = items[('TASK#' + tid, 'META')]; cp = items[('TASK#' + tid, 'CHECKPOINT')]
            history = json.loads(cp['history'])
            rows = [json.loads(r['data']) for r in records if r['SK'] == 'OUTBOX' and json.loads(r['data'])['taskId'] == tid]
            refunds = sorted([dict(orderId=r['args']['orderId'], amount=r['args']['amount']) for r in rows if r['tool'] == 'issue_refund'], key=lambda r: (r['orderId'], r['amount']))
            reasons = [h['observation']['result']['reason'] for h in history if (h.get('action') or {}).get('tool') == 'check_refund_policy']
            actual = dict(finalAction=history[-1]['answer'], reason=reasons[0] if len(reasons) == 1 else reasons or None,
                          refund=refunds[0] if len(refunds) == 1 else refunds or None,
                          notified=sum(r['tool'] == 'notify_customer' for r in rows) == 1)
            assert actual == expected[tid]['expectedOutcome'] and meta['status'] == 'DONE'
            assert meta['ownerRegion'] == REGIONS[1] and meta.get('leaseOwner') is None and meta.get('leaseExpiresAt') is None
            assert expected[tid]['ticketText'] == meta['ticketText']
            resume = next(e for e in events if e['taskId'] == tid and e['eventType'] == 'task_resumed')
            assert resume['details']['failureId'] == failure['failureId'] and resume['details']['previousRegion'] == REGIONS[0]
            starts = [e for e in events if e['taskId'] == tid and e['eventType'] == 'iteration_started']
            completed = [e for e in events if e['taskId'] == tid and e['eventType'] == 'iteration_completed']
            assert any(e['region'] == REGIONS[0] and e['ts'] < float(failure_time) for e in starts)
            assert all(any(e['iteration'] == i for e in starts) for i in range(cp['iteration']))
            lost, extended = [], []
            for b in starts:
                if b['region'] != REGIONS[1] or b['ts'] < resume['ts']:
                    continue
                a = [e for e in starts if e['region'] == REGIONS[0] and e['iteration'] == b['iteration'] and e['ts'] < resume['ts'] and e['details']['attemptId'] != b['details']['attemptId']]
                if a:
                    end = next((e for e in completed if e['details']['attemptId'] == b['details']['attemptId'] and e['iteration'] == b['iteration']), None)
                    record = dict(taskId=tid, iteration=b['iteration'], oldAttemptId=a[0]['details']['attemptId'],
                                  oldTimestamp=a[0]['timestamp'], resumedAttemptId=b['details']['attemptId'],
                                  resumedTimestamp=b['timestamp'], durationMs=end['details']['durationMs'] if end else None)
                    extended.append(record)
                    if any(Decimal(str(e['ts'])) < failure_time for e in a):
                        lost.append(record)
            repeats_before_failure += lost; repeats_before_takeover += extended
            final = next(e for e in completed if e['details'].get('outcome') == 'final')
            lower = float(Decimal(str(final['ts'])) - failure_time)
            upper = float(Decimal(str(meta['updatedAt'])) / 1000 - failure_time)
            assert upper >= lower
            per_task[tid] = dict(correct=True, actualOutcome=actual, checkpointIterations=cp['iteration'],
                operatorDoneObservation=observed_done.isoformat(), observedRecoveryUpperSeconds=recovery,
                doneIntervalSeconds=dict(lower=lower, upper=upper,
                    basis='final iteration_completed precedes finish; META.updatedAt is overwritten by release_lease; conditional on service clock/order'),
                resumeTimestamp=resume['timestamp'], resumeIteration=resume['iteration'],
                resumeAfterConfirmedFailureSeconds=resume['ts'] - float(failure_time),
                preFailureObservedRepeats=lost, preTakeoverObservedRepeats=extended,
                missingIterationCompletionAttempts=[e['details']['attemptId'] for e in starts if not any(c['iteration'] == e['iteration'] and c['details']['attemptId'] == e['details']['attemptId'] for c in completed)])
        counts = collections.defaultdict(set)
        for e in events:
            if e['eventType'] == 'tool_started':
                counts[e['details']['key']].add(e['details']['attemptId'])
        known_attempt_duplicates = sum(max(len(v) - 1, 0) for v in counts.values())
        effect_keys = {json.loads(r['data'])['key'] for r in records if r['type'] == 'effect'}
        logged_keys = {e['details']['key'] for e in events if e['eventType'] == 'tool_completed'}
        missing_tool_completions = sorted(effect_keys - logged_keys)
        nonfinal = sum(r['type'] == 'effect' for r in records)
        outbox_keys = [r['idempotencyKey'] for r in records if r['SK'] == 'OUTBOX']
        snapshot_duplicates = sum(n - 1 for n in collections.Counter(outbox_keys).values())
        # Missing costs are unknown. This optional benchmark is explicitly partial.
        left = min(r['createdAt'] for r in manifest['meta'])
        seconds = Decimal(str(observed_done.timestamp())) - Decimal(left) / 1000
        allocation = Decimal('0.146') * seconds / 3600
        worksheet = dict(runId=run, realTakeoverVerifiedFromExports=True, orchestration='external teammate run, not our runner',
            failureId=failure['failureId'], failureConfirmedUtc=datetime.fromtimestamp(float(failure_time), timezone.utc).isoformat(),
            failureStartedUtc=datetime.fromtimestamp(launch['read_record']['ts'], timezone.utc).isoformat(),
            failureSource=dict(path=confirmed['source'], line=confirmed['line']), acceptedTaskIds=ids,
            metrics=dict(failover_time_seconds=dict(value=None, reason='No historical probe; operator domain observations are not probe failures/B completion'),
                task_recovery_seconds=dict(valueByTask={tid: recovery for tid in ids}, status='observed_upper_bound',
                    formula='first supplied operator DONE observation - failure_injected confirmation', source=str(log),
                    resolution='one-second/group observation; not exact worker DONE or resume latency'),
                work_lost=dict(iterations=None, seconds=None, reason='No certified complete attempt audit; post-failure/pre-takeover redo is supplemental, not pre-failure work',
                    observedPreFailureRepeatCount=len(repeats_before_failure), observedPreFailureRedoSeconds=sum(r['durationMs'] or 0 for r in repeats_before_failure)/1000,
                    observedPreTakeoverRepeatCount=len(repeats_before_takeover), observedPreTakeoverRedoSeconds=sum(r['durationMs'] or 0 for r in repeats_before_takeover)/1000,
                    additionalPreTakeoverRepeats=repeats_before_takeover),
                completion_percent=dict(done=5, correct=5, accepted=5, done_percent=100, correct_percent=100, formula='5 / 5 * 100',
                    source='accepted_task_ids.json, terminal META, CHECKPOINT history and OUTBOX matched to versioned dataset'),
                duplicate_executions=dict(tool_attempts=None, outbox_records=None, side_effects=None,
                    observedLoggedAttemptDuplicates=known_attempt_duplicates, observedSnapshotDuplicateKeys=snapshot_duplicates,
                    reason='Final replicated outbox copies are not physical-write history; no executor effectId audit'),
                divergence_percent=dict(value=None, comparable=0, reason='No paired original/resumed model decisions for replay; final snapshots equal does not establish transient divergence'),
                cost_per_task_usd=dict(value=None, reason='No complete per-run cost allocation', partialEstimate=dict(amountUsd=float(allocation),
                    perAcceptedTask=float(allocation/5), seconds=float(seconds), hourlyRateUsd=.146,
                    source='docs/cost.md, PR114 measured unit rate; fixed setup-C allocation estimate, not billing', coverageComplete=False))),
            perTask=per_task, evidenceCoverage=dict(iterationStarts=len([e for e in events if e['eventType']=='iteration_started']),
                iterationCompletions=len([e for e in events if e['eventType']=='iteration_completed']),
                tableEffects=nonfinal, missingToolCompletionKeys=missing_tool_completions, originalTaskDoneEvents=0,
                snapshotRecordsPerRegion=len(records), leaseHistory='terminal META and resume epoch fields only',
                outOfOrderSources=[str(p) for p in (base/'service-logs').glob('*.jsonl') if [json.loads(l)['ts'] for l in p.read_text().splitlines()] != sorted(json.loads(l)['ts'] for l in p.read_text().splitlines())]),
            limitations=['No historical probe CSV; no full T41 completion', 'No original runner client boundaries; analytical envelopes must be explicitly marked',
                'No task_done worker log; supplied grouped DONE observations bound completion, META.updatedAt is not a DONE timestamp',
                'Raw evidence is preserved; unknown coverage is not automatically zero'])
        save(dest/'independent.json', worksheet)
        ordered = sorted(workers + operators, key=lambda r: r['read_record'].get('ts', 0))
        jsonl(dest/'chronological-source-records.jsonl', ordered)
        with (dest/'timeline.csv').open('x', newline='') as f:
            w=csv.writer(f);w.writerow(['timestamp','eventType','region','taskId','iteration','source','line'])
            for r in ordered:
                e=r['read_record'];w.writerow([e.get('timestamp') or datetime.fromtimestamp(e['ts'], timezone.utc).isoformat(),e.get('eventType',e.get('event')),e.get('region'),e.get('taskId'),e.get('iteration'),r['source'],r['line']])
        results[run]=worksheet
    save(output/'independent-summary.json',results)
    with (output/'per-task.csv').open('x',newline='') as f:
        w=csv.writer(f);w.writerow(['run','task','observedRecoveryUpperSeconds','doneLowerSeconds','doneUpperSeconds','resumeAfterFailureSeconds','preFailureObservedRepeats','preTakeoverObservedRepeats'])
        for run,result in results.items():
            for tid,t in result['perTask'].items():w.writerow([run,tid,t['observedRecoveryUpperSeconds'],t['doneIntervalSeconds']['lower'],t['doneIntervalSeconds']['upper'],t['resumeAfterConfirmedFailureSeconds'],len(t['preFailureObservedRepeats']),len(t['preTakeoverObservedRepeats'])])
    print(json.dumps({r:{'recoveryUpper':v['metrics']['task_recovery_seconds']['valueByTask'],'work':v['metrics']['work_lost']} for r,v in results.items()},indent=2))


def compare(source, output):
    from experiments.metrics import calculate, write_results
    from experiments.orchestration import EventCollector, duplicate_evidence, timeline
    from scripts.check_outcomes import check, summary
    from scripts.audit_run import audit
    sheets = read(output / 'independent-summary.json')
    save(output / 'independent-before-calculator.json', dict(sha256=digest(output / 'independent-summary.json')))
    results, rows = {}, []
    for run, sheet in sheets.items():
        base, dest = source / 'raw' / run, output / run
        stores = {r: ExportStore(base / f'agent_state_{r}.json') for r in REGIONS}
        ids = sheet['acceptedTaskIds']
        workers, operators = sources(base)
        operator_path = dest / 'operator-events.jsonl'
        jsonl(operator_path, [r['read_record'] for r in operators])
        collector = EventCollector(run, ids, dest, dict(A=REGIONS[0], B=REGIONS[1]))
        collector.poll([*sorted((base / 'service-logs').glob('*.jsonl')), operator_path],
                       final=True, scoped_paths=[operator_path])
        if collector.issues:
            raise ValueError(collector.issues)
        events = collector.failures(ids) + [e for e in collector.events if e['eventType'] != 'failure_injected']
        events.sort(key=lambda e: stamp(e['timestamp']))
        jsonl(dest / 'calculator-events.jsonl', events)
        dataset = [json.loads(l) for l in (ROOT / 'data/s1-long5.jsonl').read_text().splitlines() if l.strip()]
        checked = check(stores[REGIONS[1]], ids, dataset)
        assert all(r['status'] == 'DONE' and r['correct'] for r in checked)
        jsonl(dest / 'offline-outcome-check.jsonl', checked + [dict(summary=summary(checked))])
        audit_result = audit(stores, ids, [r['read_record'] for r in workers])
        save(dest / 'offline-table-history-audit.json', audit_result)
        assert not any(audit_result[k] for k in ('unfinished', 'skippedIterations', 'missingRecords', 'replicaDivergence'))
        snapshot = dict(runId=run, taskIds=ids, scenario='S1', setup='C', regions=dict(A=REGIONS[0], B=REGIONS[1]),
            observationEnd=next(iter(sheet['perTask'].values()))['operatorDoneObservation'],
            provenance=dict(acceptedManifest=str(base / 'accepted_task_ids.json'),
                manifestSha256=digest(base / 'accepted_task_ids.json'),
                tables={r: dict(path=str(base / f'agent_state_{r}.json'), sha256=digest(base / f'agent_state_{r}.json')) for r in REGIONS},
                doneObservation=sheet['metrics']['task_recovery_seconds']['source'],
                datasetSha256=digest(ROOT / 'data/s1-long5.jsonl')),
            tasks={tid:dict(status='DONE', observedAt=sheet['perTask'][tid]['operatorDoneObservation'],
                expectedOutcome=next(t['expectedOutcome'] for t in dataset if tid == run + '-' + t['taskId']),
                actualOutcome=sheet['perTask'][tid]['actualOutcome']) for tid in ids})
        save(dest / 'snapshot-context.json', snapshot)
        result = calculate(events, snapshots={run:snapshot})
        write_results(result, dest / 'calculator-metrics.json')
        m = result['runs'][run]['metrics']; independent_m = sheet['metrics']; fid = sheet['failureId']
        assert not result['issues'] and 'error' not in result['runs'][run], result
        assert m['completion_percent']['value']['done_percent'] == independent_m['completion_percent']['done_percent']
        assert m['completion_percent']['value']['correct_percent'] == independent_m['completion_percent']['correct_percent']
        assert m['task_recovery_seconds']['upper_bounds'][fid] == independent_m['task_recovery_seconds']['valueByTask']
        assert all(v is None for v in m['task_recovery_seconds']['value'][fid].values())
        assert m['failover_time_seconds']['value'][fid]['value'] is None
        assert m['work_lost']['value'] == dict(iterations=None,seconds=None)
        assert all(v is None for v in m['duplicate_executions']['value'].values())
        assert m['divergence_percent']['value'] is None
        assert m['cost_per_task_usd']['value']['accepted_task'] is None
        supplemental = duplicate_evidence([dict(items=stores[REGIONS[1]].list_outbox())], events, set(ids))
        assert supplemental['loggedDuplicateAttempts'] == independent_m['duplicate_executions']['observedLoggedAttemptDuplicates']
        save(dest / 'duplicate-observations.json', supplemental)
        save(dest / 'region-recovery-timeline.json', timeline([], events, REGIONS[1]))
        # Existing strict import/CLI lacks original client boundaries: retain its result separately.
        strict = calculate(events)
        write_results(strict, dest / 'strict-event-only-metrics.json')
        assert 'need one run_started' in strict['runs'][run]['error']
        comparison = dict(supportedValuesMatch=True, completion='5/5 DONE and correct',
            recovery='Exact times unavailable; operator-observation upper bounds match arithmetic',
            workLost='Both totals remain unknown; the corrected counter follows the pre-confirmation cutoff; post-failure/pre-takeover repeats remain supplemental',
            failover='Unknown in both; no historical probe supplied',
            duplicates='Observed attempt/outbox counts agree; missing physical audit stays unknown',
            divergence='Unknown; no comparable replayed model pair',cost='Unknown; rate-only runtime estimate is incomplete',
            inputContract='Original runner boundary/task_done events are absent; snapshot context avoids fabricating them',
            discrepancies=[dict(issue='Work-lost temporal scope',
                details='Corrected counter to require prior attempts before failure confirmation per docs/metrics.md. Epoch metadata cannot promote later A work; probeWindowStart is only an availability-window selector. Post-failure/pre-takeover repeats are retained separately.'),
                dict(issue='Missing failover evidence was labeled complete by outer metric status',resolution='Parent now remains unknown/partial when child measurements are unavailable')])
        save(dest / 'comparison.json', comparison)
        results[run] = comparison
        rows.append(dict(slotId=run,setup='C',scenario='S1',status='incomplete',runId=run,
            metrics=m, reason='Archived external run; T41 metric coverage remains incomplete',
            output=str(dest),sourceKind='external_snapshot_analysis',awsVerified=False))
    save(output / 'comparison.json', results)
    save(output / 'batch-summary.json',dict(version=1,simulation=False,counts=dict(planned=2,incomplete=2),rows=rows))
    print('Independent results compared successfully; missing metrics remain unavailable. T41 not complete.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--phase',choices=('independent','calculator'),default='independent')
    args=p.parse_args()
    if args.output.resolve() == args.source.resolve() or args.source.resolve() in args.output.resolve().parents:
        p.error('analysis output must be outside the preserved source evidence directory')
    args.output.mkdir(parents=True,exist_ok=True)
    (independent if args.phase == 'independent' else compare)(args.source.resolve(),args.output.resolve())


if __name__=='__main__':
    main()
