"""All network in this file is loopback or monkeypatched; no AWS operation."""
import copy
import csv
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments.batch import confirmation, load_grid, run_grid
from experiments.config import load_config
from experiments.evidence import allocated_cost, checker_result, import_run, outcome_check
from experiments.metrics import read_probes
from experiments.run_experiment import run_one
from test_orchestration import fake_aws

ROOT = Path(__file__).resolve().parents[1]


def config(tmp_path):
    conf = load_config(ROOT / 'experiments/local.yaml', output_dir=str(tmp_path / 'runs'),
                       dataset=str(ROOT / 'experiments/t47-offline.jsonl'))
    conf.update(task_timeout_seconds=5, cleanup_timeout_seconds=0.3, script_timeout_seconds=3)
    return conf


def grid():
    value = load_grid(ROOT / 'experiments/t47-grid.yaml')
    value['counts'] = {'S1': 1, 'S2': 1, 'S3': 1}
    return value


def read(path):
    return json.loads(Path(path).read_text())


@pytest.mark.parametrize('setup,scenario', [(s, c) for s in ('A', 'B', 'C') for c in ('S0', 'S1', 'S2', 'S3')])
def test_local_scenarios_and_setup_specific_boundaries(tmp_path, setup, scenario):
    conf = config(tmp_path)
    conf.update(setup=setup, scenario=scenario, require_correct_outcomes=True)
    conf['failure'].update(trigger='after_checkpoint' if scenario == 'S2' else 'after_seconds', slow_seconds=0.02)
    if setup == 'A' and scenario == 'S2':
        with pytest.raises(ValueError, match='no intermediate checkpoint'):
            run_one(conf, local=True)
        assert not (tmp_path / 'runs').exists()
        return
    result = run_one(conf, local=True)
    assert result['valid'], result['errors']
    assert result['simulation'] and not result['awsVerified']
    events = [json.loads(l) for l in (Path(result['output']) / 'client-events.jsonl').read_text().splitlines()]
    assert any(e['eventType'] == 'failure_injected' for e in events)
    metrics = read(Path(result['output']) / 'metrics.json')['runs'][result['runId']]['metrics']
    assert metrics['completion_percent']['value']['correct_percent'] == 100
    assert metrics['duplicate_executions']['value']['side_effects'] is None


def test_offline_grid_resume_and_evidence_isolation(tmp_path):
    conf = config(tmp_path)
    root = tmp_path / 'grid'
    first = run_grid(grid(), conf, root, offline=True)
    assert first['counts']['planned'] == 8
    assert first['counts']['valid'] == 8 and first['counts']['unsupported'] == 0
    assert first['notApplicable'] == [dict(setup='A', scenario='S2', reason='setup A has no intermediate checkpoint')]
    assert [r['setup'] for r in first['rows']] == ['C'] * 3 + ['B'] * 3 + ['A'] * 2
    ledger_before = (root / 'grid-ledger.json').read_bytes()
    assert len({r['runId'] for r in first['rows'] if r['runId']}) == 8
    for row in first['rows']:
        if row['status'] == 'valid':
            assert len(row['metrics']) == 7
            assert (Path(row['output']) / 'task-manifest.json').exists()
    second = run_grid(grid(), conf, root, offline=True, resume=True)
    assert second == first and (root / 'grid-ledger.json').read_bytes() == ledger_before
    with pytest.raises(ValueError, match='ledger exists'):
        run_grid(grid(), conf, root, offline=True)
    changed = copy.deepcopy(conf)
    changed['seed'] += 1
    with pytest.raises(ValueError, match='changed'):
        run_grid(grid(), changed, root, offline=True, resume=True)


def test_configurable_counts_interruption_and_explicit_retry(tmp_path):
    value = grid(); value['counts'] = {'S1': 2}; value['setups'] = ['C']
    calls = []
    def interrupted(conf, **kwargs):
        calls.append(conf)
        partial=Path(conf['output_dir'])/kwargs['run_id']
        partial.mkdir(parents=True)
        (partial/'partial.txt').write_bytes(b'original interrupted evidence')
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        run_grid(value, config(tmp_path), tmp_path / 'grid', offline=True, run=interrupted)
    ledger = read(tmp_path / 'grid/grid-ledger.json')
    assert ledger['slots'][0]['status'] == 'incomplete'
    partial=Path(ledger['slots'][0]['attempts'][0]['output'])/'partial.txt'
    # Simulate SIGKILL between the reserved attempt and normal exception handling.
    ledger['slots'][0]['status']='running';ledger['slots'][0]['attempts'][0]['status']='running'
    (tmp_path/'grid/grid-ledger.json').write_text(json.dumps(ledger))
    def fake(conf, **kwargs):
        return dict(valid=True, errors=[], runId=kwargs['run_id'], output=str(Path(conf['output_dir']) / kwargs['run_id']))
    resumed = run_grid(value, config(tmp_path), tmp_path / 'grid', offline=True, resume=True, run=fake)
    assert resumed['counts']['incomplete'] == 1 and resumed['counts']['valid'] == 1
    retried = run_grid(value, config(tmp_path), tmp_path / 'grid', offline=True, resume=True, retry=True, run=fake)
    assert retried['counts']['valid'] == 2 and retried['counts']['attempted'] == 3
    assert partial.read_bytes()==b'original interrupted evidence'


def test_operator_gates_no_network_and_grid_order(tmp_path):
    conf = config(tmp_path); conf['expected_app_version'] = 'release'
    value = grid(); value['counts'] = {'S1': 1}; value['prior_runs'] = []
    calls = []
    with pytest.raises(ValueError, match='batch_confirmed'):
        run_grid(value, conf, tmp_path / 'grid', run=lambda *a, **k: calls.append(a))
    assert not calls
    with pytest.raises(ValueError, match='earlier'):
        run_grid(value, conf, tmp_path / 'grid', resume=True, setup_batch='B')
    now = datetime.now(timezone.utc)
    record = dict(eventType='clean_start_confirmed', timestamp=now.isoformat(), operator='Kamel', setup='C', slotId='C-S1-1',
                  aHealthy=True, bExpected=True, queuesEmpty=True, oldDataAbsent=True,
                  appVersion='release', topology=value['topology']['C'])
    assert confirmation([record], 'clean_start_confirmed', (now - timedelta(seconds=1)).isoformat(),
                        setup='C', slot='C-S1-1', expected_version='release', topology=value['topology']['C']) == record
    for change in [dict(operator='someone'), dict(queuesEmpty=False), dict(appVersion='old'),
                   dict(timestamp=(now - timedelta(days=1)).isoformat()), dict(topology={'A': 1})]:
        with pytest.raises(ValueError):
            confirmation([dict(record, **change)], 'clean_start_confirmed', (now-timedelta(seconds=1)).isoformat(),
                         setup='C', slot='C-S1-1', expected_version='release', topology=value['topology']['C'])


def test_public_run_without_preflight_never_submits_or_starts_probe(tmp_path, monkeypatch):
    import experiments.run_experiment as runner
    posts = []
    def request(base, path, **kw):
        if kw.get('method') == 'POST': posts.append(path)
        return {'region':'us-east-1', 'ok':True, 'appVersion':'release'}
    monkeypatch.setattr(runner, 'request_json', request)
    conf = config(tmp_path); conf.update(service_url='http://example.invalid', expected_app_version='release')
    result = run_one(conf)
    assert not result['valid'] and not posts
    assert not (Path(result['output']) / 'probe.csv').exists()


@pytest.mark.parametrize('scenario,setup', [('S2','B'), ('S2','C'), ('S3','C')])
def test_scripts_use_fakes_and_keep_warm_standby(tmp_path, api_server, monkeypatch, fake_aws, scenario, setup):
    original = api_server.snapshot
    def snapshot(task):
        observed = original(dict(task, _delay=3))
        # Keep A in flight until the fake injector switches regions; not a wall-clock race.
        if observed['status']=='DONE' and api_server.region=='us-east-1':
            observed.update(status='RUNNING',iteration=3)
        if observed['status'] == 'DONE':
            observed['outcomeEvidenceComplete'] = True  # this fixture explicitly supplies synthetic outcome evidence
        return observed
    api_server.snapshot = snapshot
    api_server.progress_checkpoints = scenario == 'S2'
    monkeypatch.setenv('FAKE_API', api_server.url)
    conf = config(tmp_path); conf.update(service_url=api_server.url, scenario=scenario, setup=setup)
    conf['failure'].update(trigger='after_checkpoint' if scenario == 'S2' else 'after_seconds', slow_seconds=0.03)
    result = run_one(conf, failure_mode='scripts', execute_scripts=True, allow_aws_changes=True, operator='Kamel')
    assert result['valid'], result['errors']
    jobs = read(Path(result['output']) / 'scripts.json')
    names = [j['name'] for j in jobs]
    assert ('start_standby' in names) is (setup != 'C')
    assert names[0] == ('s2_freeze' if scenario == 'S2' else 'slow_region')
    restores = [j['command'][2:] for j in jobs if j['name'] == 'restore_region']
    assert restores == [['A'], ['B', '1' if setup == 'C' else '0']]


def test_outcome_checker_preserved_output_and_invalid_results(tmp_path, monkeypatch):
    def fake(command, stdout, stderr, **kwargs):
        stdout.write(json.dumps({'taskId':'run-t', 'status':'DONE', 'correct':True})+'\n')
        stdout.write(json.dumps({'summary':{'tasks':1,'done':1,'correct':1}})+'\n')
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess, 'run', fake)
    report = outcome_check(tmp_path, ROOT/'experiments/t47-offline.jsonl', 'run-', execute=True)
    assert report['status'] == 'valid'
    assert report['command'][1:3] == ['-m', 'scripts.check_outcomes']
    assert (tmp_path/'outcome-check.stdout.jsonl').exists()
    assert checker_result([{'taskId':'x','status':'FAILED','correct':False},
                           {'summary':{'tasks':1,'done':0,'correct':0}}])['status'] == 'invalid'


def test_explicit_cost_allocation_and_missing_coverage(tmp_path):
    conf = config(tmp_path); conf.update(setup='C', expected_topology=grid()['topology']['C'])
    rates = dict(hourly_by_setup={'C':0.146}, topology_by_setup={'C':conf['expected_topology']},
                 source='PR114 measured rates', date='2026-11-26', assumptions='fixed topology, runtime allocation only')
    event = allocated_cost(rates, conf, 'run', '2026-11-26T10:00:00+00:00','2026-11-26T11:00:00+00:00')
    assert event['details']['amountUsd'] == pytest.approx(0.146) and event['details']['source'] == 'estimate'
    assert event['details']['coverageComplete'] is False
    with pytest.raises(ValueError, match='topology'):
        allocated_cost(dict(rates, topology_by_setup={}), conf, 'run', '2026-11-26T10:00:00+00:00','2026-11-26T11:00:00+00:00')


def test_import_retains_sources_and_never_invents_missing_run_boundaries(tmp_path):
    source = tmp_path/'packet';source.mkdir()
    (source/'manifest.json').write_text(json.dumps(dict(runId='recovery',taskIds=['t1','t2'],
        regions={'A':'us-east-1','B':'us-west-2'}, events=[str(ROOT/'tests/fixtures/recovery.jsonl')],
        probe=[str(ROOT/'tests/fixtures/recovery-probe.csv')], outcomes='missing.jsonl')))
    result = import_run(source/'manifest.json', tmp_path/'imports')
    assert result['status'] == 'incomplete'
    assert any('missing client' in e for e in result['errors'])
    assert (Path(result['output'])/'events-0.jsonl').read_bytes() == (ROOT/'tests/fixtures/recovery.jsonl').read_bytes()
    assert (Path(result['output'])/'metrics.json').exists()


def test_http_template_and_default():
    assert 'default=\'http://durable-agents.click\'' in (ROOT/'dashboard/serve.py').read_text()
    assert load_config(ROOT/'experiments/t35.yaml')['service_url'] == 'http://durable-agents.click'


def test_batch_confirmation_then_fresh_slot_gate_and_next_setup_gate(tmp_path):
    value=grid(); value['counts']={'S1':1}; value['setups']=['C','B']; value['prior_runs']=[]
    conf=config(tmp_path); conf['expected_app_version']='release'
    root=tmp_path/'grid'; records=[]; source=tmp_path/'operator.jsonl'; calls=[]
    def fake(conf, **kwargs):
        calls.append(conf['setup'])
        return dict(valid=True,errors=[],runId=kwargs['run_id'],output=str(Path(conf['output_dir'])/kwargs['run_id']))
    with pytest.raises(ValueError,match='batch_confirmed'):
        run_grid(value,conf,root,run=fake,outcome_checker=True)
    records.append(dict(eventType='batch_confirmed',timestamp=datetime.now(timezone.utc).isoformat(),operator='Kamel',
                        setup='C',notified=True,setupPr='PR113',setupApplied=True,refreshComplete=True,
                        appVersion='release',topology=value['topology']['C'],slowDownMs=20000))
    source.write_text('\n'.join(json.dumps(r) for r in records))
    with pytest.raises(ValueError,match='clean_start_confirmed'):
        run_grid(value,conf,root,resume=True,run=fake,confirmations=source,outcome_checker=True)
    records.append(dict(eventType='clean_start_confirmed',timestamp=datetime.now(timezone.utc).isoformat(),operator='Kamel',
                        setup='C',slotId='C-S1-1',runId=read(root/'grid-ledger.json')['slots'][0]['reservedRunId'],aHealthy=True,bExpected=True,queuesEmpty=True,oldDataAbsent=True,
                        appVersion='release',topology=value['topology']['C'],slowDownMs=20000))
    source.write_text('\n'.join(json.dumps(r) for r in records))
    with pytest.raises(ValueError,match='batch_confirmed'):
        run_grid(value,conf,root,resume=True,run=fake,confirmations=source,outcome_checker=True)
    assert calls==['C']
    ledger=read(root/'grid-ledger.json')
    assert ledger['slots'][0]['status']=='valid' and ledger['slots'][1]['status']=='missing'


def test_incorrect_outcomes_are_invalid_for_t47(tmp_path):
    conf=config(tmp_path);conf['dataset']=str(ROOT/'experiments/local-tickets.jsonl');conf['require_correct_outcomes']=True
    result=run_one(conf,local=True)
    assert not result['valid'] and any('incorrect' in e for e in result['errors'])


def test_import_complete_local_packet_with_probe_continuation(tmp_path):
    result=run_one(config(tmp_path),local=True)
    original=Path(result['output']);ids=read(original/'task-manifest.json')['taskIds']
    outcomes=[dict(taskId=t,status='DONE',correct=True) for t in ids]
    outcomes.append(dict(summary=dict(tasks=len(ids),done=len(ids),correct=len(ids))))
    (tmp_path/'outcomes.jsonl').write_text(''.join(json.dumps(x)+'\n' for x in outcomes))
    audit=dict(perTask={t:{'status':'DONE'} for t in ids},skippedIterations=[],duplicates=None,
               unfinished=[],missingRecords=[],replicaDivergence=[])
    (tmp_path/'audit.json').write_text(json.dumps(audit))
    probe_rows, issues=read_probes(original/'probe.csv');assert not issues
    for part, rows in enumerate((probe_rows[:len(probe_rows)//2],probe_rows[len(probe_rows)//2:]),1):
        with (tmp_path/f'part{part}.csv').open('w',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(probe_rows[0]));writer.writeheader()
            for number,row in enumerate(rows,1):writer.writerow(dict(row,sequence=str(number)))
    (tmp_path/'operator.stderr').write_text('original stderr retained, not interpreted as success\n')
    manifest=dict(runId=result['runId'],taskIds=ids,regions={'A':'us-east-1','B':'us-west-2'},
                  clientEvents=str(original/'client-events.jsonl'),probe=['part1.csv','part2.csv','part1.csv'],
                  probeIntervalSeconds=.05,
                  outcomes='outcomes.jsonl',audit='audit.json',rawLogs='operator.stderr',
                  dataset=str(original/'dataset.jsonl'),config=str(original/'config.json'))
    (tmp_path/'import.json').write_text(json.dumps(manifest))
    imported=import_run(tmp_path/'import.json',tmp_path/'imports')
    assert imported['status']=='valid',imported['errors']
    assert not imported['awsVerified']
    joined, issues=read_probes(Path(imported['output'])/'probe.csv');assert not issues
    assert [r['timestamp'] for r in joined]==[r['timestamp'] for r in probe_rows]
    coverage=read(Path(imported['output'])/'probe-coverage.json')
    assert coverage['duplicateRowsRemoved']==len(probe_rows)//2 and not coverage['clockDisagreements']
    assert (Path(imported['output'])/'probe-1.csv').read_bytes()==(tmp_path/'part2.csv').read_bytes()
    assert read(Path(imported['output'])/'metrics.json')['runs'][result['runId']]['metrics']['work_lost']['value']['iterations'] is None
    assert (Path(imported['output'])/'rawLogs-0.stderr').read_bytes()==(tmp_path/'operator.stderr').read_bytes()
    operator=dict(timestamp=probe_rows[-1]['timestamp'], runId=result['runId'], region=None, taskId=None,
                  iteration=None, eventType='operation_finished', details=dict(exitStatus=1))
    (tmp_path/'operator.jsonl').write_text(json.dumps(operator)+'\n')
    (tmp_path/'changed-dataset.jsonl').write_text('different dataset bytes\n')
    altered=dict(manifest,dataset='changed-dataset.jsonl')
    (tmp_path/'altered.json').write_text(json.dumps(altered))
    mismatch=import_run(tmp_path/'altered.json',tmp_path/'imports')
    assert mismatch['status']=='incomplete' and any('datasetHash' in e for e in mismatch['errors'])
    manifest['operatorEvents']='operator.jsonl'
    (tmp_path/'import.json').write_text(json.dumps(manifest))
    failed=import_run(tmp_path/'import.json',tmp_path/'imports')
    assert failed['status']=='invalid' and any('nonzero exit' in e for e in failed['errors'])



def test_outcome_checker_timeout_retains_failure(tmp_path,monkeypatch):
    def timeout(*a,**kw):raise subprocess.TimeoutExpired(a[0],120)
    monkeypatch.setattr(subprocess,'run',timeout)
    report=outcome_check(tmp_path,ROOT/'experiments/t47-offline.jsonl','run-',execute=True)
    assert report['status']=='incomplete' and (tmp_path/'outcome-check.stderr').exists()


def test_warm_standby_without_failed_probe_keeps_failover_unknown(tmp_path,monkeypatch):
    import experiments.run_experiment as runner
    from experiments.local_api import Handler,LocalAPI
    class Seamless(Handler):
        def do_GET(self):
            if self.path=='/health':self.reply(200,dict(region=self.server.region,simulation=True))
            else:super().do_GET()
    class API(LocalAPI):
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw);self.RequestHandlerClass=Seamless
    monkeypatch.setattr(runner,'LocalAPI',API)
    conf=config(tmp_path);conf['setup']='C'
    result=run_one(conf,local=True)
    assert result['valid'],result['errors']
    metric=read(Path(result['output'])/'metrics.json')['runs'][result['runId']]['metrics']['failover_time_seconds']
    assert all(value['value'] is None for value in metric['value'].values())


def test_grid_forwards_event_sources_and_blocks_earlier_incomplete(tmp_path):
    value = grid(); value['setups'] = ['C', 'B']; value['counts'] = {'S1': 1}
    calls = []
    def fake(conf, **kw):
        calls.append((conf, kw))
        return dict(valid=False, errors=['observation timeout'], runId=kw['run_id'],
                    output=str(Path(conf['output_dir']) / kw['run_id']))
    with pytest.raises(ValueError, match='earlier'):
        run_grid(value, config(tmp_path), tmp_path/'grid', offline=True, run=fake,
                 event_files=['workers.jsonl'], cost_file='costs.jsonl')
    assert len(calls) == 1
    assert calls[0][1]['event_files'] == ['workers.jsonl'] and calls[0][1]['cost_file'] == 'costs.jsonl'
    assert read(tmp_path/'grid/grid-ledger.json')['slots'][0]['status'] == 'incomplete'


def test_grid_lock_and_reserved_identity(tmp_path):
    import fcntl
    root = tmp_path/'grid'; root.mkdir()
    with (root/'.controller.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ValueError, match='controller is active'):
            run_grid(grid(), config(tmp_path), root, offline=True, resume=True)
    # The same persistent inode is usable after process exit/unlock, with no stale PID recovery.
    value = grid(); value['setups'] = ['C']; value['counts'] = {'S1': 1}
    with pytest.raises(ValueError, match='reserved run ID'):
        run_grid(value, config(tmp_path), root, offline=True,
                 run=lambda *a, **kw: dict(runId='wrong', output='wrong', valid=True))
    assert read(root/'grid-ledger.json')['slots'][0]['status'] == 'incomplete'


@pytest.mark.parametrize('task_id', [[], {}, None, '', 5])
def test_malformed_checker_ids_are_incomplete(task_id):
    assert checker_result([dict(taskId=task_id, status='DONE', correct=True),
                           dict(summary=dict(tasks=1, done=1, correct=1))])['status'] == 'incomplete'


def test_invalid_costs_fail_before_any_run(tmp_path, monkeypatch):
    import experiments.run_experiment as runner
    monkeypatch.setattr(runner, 'request_json', lambda *a, **kw: pytest.fail('invalid cost must fail before HTTP'))
    with pytest.raises(ValueError, match='rates must be an object'):
        run_one(config(tmp_path), cost_rates=[])
    assert not (tmp_path/'runs').exists()


def test_import_shared_unlabelled_failures_are_not_attributed(tmp_path):
    failure = dict(timestamp='2026-11-26T10:00:00+00:00', eventType='failure_injected',
                   region='us-east-1', details=dict(failureId='unrelated', affectedTaskIds=['task']))
    (tmp_path/'worker.jsonl').write_text(json.dumps(dict(failure, eventType='failure_injection_started'))+'\n'+json.dumps(failure)+'\n')
    (tmp_path/'manifest.json').write_text(json.dumps(dict(runId='run', taskIds=['task'], events='worker.jsonl')))
    imported = import_run(tmp_path/'manifest.json', tmp_path/'imports')
    assert not (Path(imported['output'])/'events.jsonl').read_text().strip()
    # Explicit operatorEvents is a declaration that this file belongs to this run.
    (tmp_path/'manifest.json').write_text(json.dumps(dict(runId='run', taskIds=['task'], operatorEvents='worker.jsonl')))
    imported = import_run(tmp_path/'manifest.json', tmp_path/'imports')
    assert 'unrelated' in (Path(imported['output'])/'events.jsonl').read_text()


def test_import_malformed_optional_artifacts_are_retained_and_reported(tmp_path):
    (tmp_path/'bad.jsonl').write_text('{broken\n')
    (tmp_path/'manifest.json').write_text(json.dumps(dict(runId='run', taskIds=['task'],
        audit='bad.jsonl', outcomes='bad.jsonl', samples='bad.jsonl', outbox='bad.jsonl')))
    imported = import_run(tmp_path/'manifest.json', tmp_path/'imports')
    assert imported['status'] == 'incomplete'
    for kind in ('audit', 'outcomes', 'samples', 'outbox'):
        assert any(e.startswith(kind+':') for e in imported['errors'])
        assert (Path(imported['output'])/(kind+'-0.jsonl')).read_bytes() == b'{broken\n'
    assert read(Path(imported['output'])/'metrics.json')['issues']


def test_dry_run_never_executes_outcome_checker(tmp_path, api_server, monkeypatch, fake_aws):
    import experiments.evidence as evidence
    original = evidence.outcome_check
    def guarded(*args, **kwargs):
        assert kwargs['execute'] is False
        assert Path(args[1]) == Path(args[0])/'dataset.jsonl'
        return original(*args, **kwargs)
    monkeypatch.setattr(evidence, 'outcome_check', guarded)
    conf = config(tmp_path); conf['service_url'] = api_server.url
    result = run_one(conf, failure_mode='scripts', execute_scripts=True, dry_run=True, check_outcomes=True)
    assert result['dryRun'] and not result['valid']
    assert read(Path(result['output'])/'outcome-check.json')['status'] == 'unknown'


def test_published_cost_example_retains_partial_estimate(tmp_path):
    conf = config(tmp_path); conf.update(setup='C', expected_topology=grid()['topology']['C'])
    event = allocated_cost(read(ROOT/'experiments/t47-cost-rates.example.json'), conf, 'run',
                           '2026-11-26T10:00:00+00:00', '2026-11-26T11:00:00+00:00')
    assert event['details']['amountUsd'] == pytest.approx(.146)
    assert event['details']['coverageComplete'] is False


def test_confirmed_bad_outcomes_stay_invalid_with_other_missing_evidence(tmp_path):
    (tmp_path/'outcomes.jsonl').write_text(json.dumps(dict(taskId='task', status='FAILED', correct=False))+'\n'+
        json.dumps(dict(summary=dict(tasks=1, done=0, correct=0)))+'\n')
    (tmp_path/'manifest.json').write_text(json.dumps(dict(runId='run', taskIds=['task'], outcomes='outcomes.jsonl')))
    result = import_run(tmp_path/'manifest.json', tmp_path/'imports')
    assert result['status'] == 'invalid' and any('missing' in e for e in result['errors'])


def test_import_flags_probe_gaps_and_clock_discontinuity(tmp_path):
    from experiments.probe import COLUMNS
    with (ROOT/'tests/fixtures/recovery-probe.csv').open() as stream:
        rows=list(csv.DictReader(stream))
    first, last = dict(rows[0]), dict(rows[-1])
    first['runId']=last['runId']='run'
    first['sequence']='1';last['sequence']='2'
    # Keep the original measured latency but simulate a suspended in-flight request.
    first['completedAt']=(datetime.fromisoformat(first['timestamp'])+timedelta(seconds=10)).isoformat()
    with (tmp_path/'probe.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=COLUMNS);writer.writeheader();writer.writerows([first,last])
    (tmp_path/'manifest.json').write_text(json.dumps(dict(runId='run',taskIds=['task'],probe='probe.csv',probeIntervalSeconds=1)))
    result=import_run(tmp_path/'manifest.json',tmp_path/'imports')
    coverage=read(Path(result['output'])/'probe-coverage.json')
    assert coverage['clockDisagreements'] and coverage['gaps']
    assert result['status']=='incomplete' and any('clock' in e for e in result['errors'])


def test_grid_cli_passes_shared_sources_and_rejects_single_run_options(tmp_path, monkeypatch, capsys):
    import experiments.batch as batch
    from experiments.run_experiment import main
    received=[]
    def fake(*a, **kw):
        received.append(kw)
        return dict(counts=dict(planned=8,invalid=0,incomplete=0,missing=0))
    monkeypatch.setattr(batch,'run_grid',fake)
    args=['--grid',str(ROOT/'experiments/t47-grid.yaml'),'--offline-grid','--output-dir',str(tmp_path/'grid'),
          '--events','workers-a.jsonl','workers-b.jsonl','--cost-events','costs.jsonl']
    assert main(args)==0
    assert received[0]['event_files']==['workers-a.jsonl','workers-b.jsonl'] and received[0]['cost_file']=='costs.jsonl'
    with pytest.raises(SystemExit):main(args+['--manual-events','shared-operator.jsonl'])
    assert len(received)==1


def test_live_s3_rejects_zero_slow_window_before_contact(tmp_path, monkeypatch):
    import experiments.run_experiment as runner
    monkeypatch.setattr(runner, 'request_json', lambda *a, **kw: pytest.fail('no network before S3 validation'))
    conf=config(tmp_path);conf['scenario']='S3'
    with pytest.raises(ValueError, match='positive slow_seconds'):
        run_one(conf)
    assert not (tmp_path/'runs').exists()


def test_confirmed_grid_plan_and_unverified_prior_credits(tmp_path):
    value=load_grid(ROOT/'experiments/t47-grid.yaml')
    result=run_grid(value,config(tmp_path),tmp_path/'grid',plan=True)
    assert result['counts']['planned']==30 and result['counts']['credited']==13
    assert result['counts']['missing']==17 and result['counts']['valid']==0 and result['counts']['attempted']==0
    assert [r['setup'] for r in result['rows']]==['C']*11+['B']*11+['A']*8
    for setup in ('C','B','A'):
        rows=[r for r in result['rows'] if r['setup']==setup]
        assert [r['scenario'] for r in rows[:5]]==['S1']*5
    credit=result['rows'][0]
    assert credit['runId']=='c-s1-r4' and credit['status']=='credited'
    assert credit['metrics']=={} and credit['awsVerified'] is False and credit['attempts']==0
    assert all(r['status']=='credited' and not r['metrics'] for r in result['rows'] if r['priorRun'])
    assert sum(r['priorRun'] is not None for r in result['rows'])==13
    assert result['notApplicable'][0]['setup']=='A'


@pytest.mark.parametrize('value',[3000,0,19999,20000.0,True,'20000'])
def test_s1_pacing_rejects_stale_or_invalid_config_before_any_request(tmp_path,monkeypatch,value):
    import experiments.run_experiment as runner
    monkeypatch.setattr(runner,'request_json',lambda *a,**kw:pytest.fail('no HTTP for invalid pacing'))
    conf=config(tmp_path);conf['failure']['s1_slow_ms']=value
    with pytest.raises(ValueError,match='must be 20000'):run_one(conf)
    with pytest.raises(ValueError,match='must be 20000'):
        load_config(ROOT/'experiments/local.yaml',failure=conf['failure'])
    assert not (tmp_path/'runs').exists()


def test_s1_coordination_requires_twenty_seconds_without_setting_ssm(tmp_path):
    conf=config(tmp_path)
    result=run_one(conf,local=True)
    plan=read(Path(result['output'])/'coordination.json')
    assert plan['commands']['slowDown']['requiredMilliseconds']==20000
    assert read(Path(result['output'])/'config.json')['failure']['s1_slow_ms']==20000
    assert read(Path(result['output'])/'scripts.json')==[]


def test_s1_clean_start_requires_correct_pacing(tmp_path):
    now=datetime.now(timezone.utc);requested=(now-timedelta(seconds=1)).isoformat()
    record=dict(eventType='clean_start_confirmed',timestamp=now.isoformat(),operator='Kamel',setup='C',slotId='C-S1-2',
                aHealthy=True,bExpected=True,queuesEmpty=True,oldDataAbsent=True,
                appVersion='release',topology=grid()['topology']['C'])
    kwargs=dict(setup='C',slot='C-S1-2',expected_version='release',topology=grid()['topology']['C'],slow_ms=20000)
    for value in (None,3000,20000.0,True):
        with pytest.raises(ValueError):confirmation([dict(record,slowDownMs=value)],'clean_start_confirmed',requested,**kwargs)
    approved=dict(record,slowDownMs=20000)
    assert confirmation([approved],'clean_start_confirmed',requested,**kwargs)==approved


@pytest.mark.parametrize('change',[dict(decision='valid'),dict(decision='credited',approvedBy='Kamel'),dict(slotId='A-S2-1')])
def test_prior_run_policy_rejects_implicit_or_inapplicable_credits(tmp_path,change):
    import yaml
    value=load_grid(ROOT/'experiments/t47-grid.yaml')
    value['prior_runs']=[dict(value['prior_runs'][0],**change)]
    path=tmp_path/'grid.yaml';path.write_text(yaml.safe_dump(value))
    with pytest.raises(ValueError):load_grid(path)


def test_existing_credit_is_not_executed_and_next_slot_still_needs_fresh_gates(tmp_path):
    value=load_grid(ROOT/'experiments/t47-grid.yaml');value['setups']=['C'];value['counts']={'S1':3}
    conf=config(tmp_path);conf['expected_app_version']='release'
    root=tmp_path/'grid';source=tmp_path/'confirmations.jsonl';records=[];calls=[]
    def fake(conf,**kw):
        calls.append(conf)
        return dict(valid=True,errors=[],runId=kw['run_id'],output=str(Path(conf['output_dir'])/kw['run_id']))
    with pytest.raises(ValueError,match='batch_confirmed'):
        run_grid(value,conf,root,run=fake,outcome_checker=True)
    records.append(dict(eventType='batch_confirmed',timestamp=datetime.now(timezone.utc).isoformat(),operator='Kamel',
        setup='C',notified=True,setupPr='actual-setup-pr',setupApplied=True,refreshComplete=True,
        appVersion='release',topology=value['topology']['C']))
    source.write_text('\n'.join(map(json.dumps,records)))
    with pytest.raises(ValueError,match='clean_start_confirmed'):
        run_grid(value,conf,root,resume=True,run=fake,outcome_checker=True,confirmations=source)
    ledger=read(root/'grid-ledger.json')
    assert ledger['slots'][0]['status']=='credited' and not ledger['slots'][0]['attempts']
    assert ledger['slots'][2]['requestedAt'] and not calls
    records.append(dict(eventType='clean_start_confirmed',timestamp=datetime.now(timezone.utc).isoformat(),operator='Kamel',
        setup='C',slotId='C-S1-3',runId=ledger['slots'][2]['reservedRunId'],aHealthy=True,bExpected=True,queuesEmpty=True,oldDataAbsent=True,slowDownMs=20000,
        appVersion='release',topology=value['topology']['C']))
    source.write_text('\n'.join(map(json.dumps,records)))
    result=run_grid(value,conf,root,resume=True,run=fake,outcome_checker=True,confirmations=source)
    assert len(calls)==1 and result['counts']['credited']==2 and result['counts']['valid']==1
    assert result['rows'][0]['runId']=='c-s1-r4' and result['rows'][0]['metrics']=={}


def test_s1_order_is_explicit_and_s2_a_cannot_succeed_as_an_experiment(tmp_path):
    value=grid();value['setups']=['A'];value['counts']={'S3':1,'S2':1,'S1':1}
    result=run_grid(value,config(tmp_path),tmp_path/'plan',plan=True)
    assert [r['scenario'] for r in result['rows']]==['S1','S3']
    from experiments.run_experiment import main
    args=['--grid',str(ROOT/'experiments/t47-grid.yaml'),'--offline-grid','--setups','A','--scenarios','S2','--output-dir',str(tmp_path/'empty')]
    assert main(args)==1
    summary=read(tmp_path/'empty/batch-summary.json')
    assert summary['counts']['planned']==0 and len(summary['notApplicable'])==1


@pytest.mark.parametrize('duplicate',['slot','run'])
def test_prior_runs_cannot_double_count_a_slot_or_run(tmp_path,duplicate):
    import yaml
    value=load_grid(ROOT/'experiments/t47-grid.yaml');prior=dict(value['prior_runs'][0])
    prior.update(slotId='C-S1-1' if duplicate=='slot' else 'C-S1-2',runId='another-run' if duplicate=='slot' else 'c-s1-r4')
    value['prior_runs'].append(prior)
    source=tmp_path/'grid.yaml';source.write_text(yaml.safe_dump(value))
    with pytest.raises(ValueError,match='unique slots/run IDs'):load_grid(source)


def test_public_s1_pacing_attestation_blocks_submissions(tmp_path,monkeypatch):
    import experiments.run_experiment as runner
    conf=config(tmp_path);now=datetime.now(timezone.utc)
    conf.update(setup='C',service_url='http://example.invalid',expected_app_version='release',
        expected_topology=grid()['topology']['C'],preflight_requested_at=(now-timedelta(seconds=1)).isoformat(),
        operator_preflight=dict(eventType='clean_start_confirmed',timestamp=now.isoformat(),operator='Kamel',setup='C',runId='pacing-test',
            aHealthy=True,bExpected=True,queuesEmpty=True,oldDataAbsent=True,slowDownMs=3000,
            appVersion='release',topology=grid()['topology']['C']))
    calls=[]
    def request(base,path,**kw):
        calls.append((path,kw.get('method','GET')))
        assert kw.get('method')!='POST','bad pacing must not submit tasks'
        if path=='/outbox':return dict(count=0,items=[])
        return dict(ok=True,region='us-east-1',setup='C',appVersion='release',worker=dict(running=True),recovery=dict(ok=True))
    monkeypatch.setattr(runner,'request_json',request)
    result=run_one(conf,run_id='pacing-test')
    assert not result['valid'] and any('clean_start_confirmed' in e for e in result['errors'])
    assert not (Path(result['output'])/'probe.csv').exists()
