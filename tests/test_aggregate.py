"""T53 offline evidence integrity, real archived compatibility, and output contract."""
import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from experiments.aggregate import Evidence, ROOT, aggregate, main, observations, stats, write_outputs
from experiments.batch import load_grid
from experiments.metrics import calculate, read_events, read_probes

requires_r = pytest.mark.skipif(shutil.which('Rscript') is None,
                                reason='Rscript is unavailable; PNG/PDF chart generation requires base R')


def historical():
    e = Evidence(); e.manifest(ROOT / 'docs/t53-evidence/evidence.json')
    return e


def report(e=None):
    return aggregate(e or historical(), load_grid(ROOT / 'experiments/t47-grid.yaml'))


def run(**changes):
    r = dict(runId='retry', slotId='C-S1-3', setup='C', scenario='S1', status='valid',
             metrics={}, sources=[], limitations=[], release='0936ca4', modelMode='stub')
    r.update(changes)
    return r


def metric(value, status='complete', **extra):
    return dict(value=value, status=status, reason=None, **extra)


def test_statistics_empty_single_even_and_odd():
    assert stats([]) == dict(median=None, minimum=None, maximum=None, n=0)
    assert stats([3]) == dict(median=3, minimum=3, maximum=3, n=1)
    assert stats([8, 0, 2, 4]) == dict(median=3, minimum=0, maximum=8, n=4)
    assert stats([8, 0, 2])['median'] == 2


def test_real_credits_and_invalid_pending_not_zero():
    r = report()
    assert r['counts'] == dict(planned=30, credited=13, completed=13, validLive=0, pending=17, invalid=1, incomplete=0, attempts=1)
    c = next(c for c in r['cells'] if (c['setup'], c['scenario']) == ('C', 'S1'))
    assert c['metrics']['failover_time_seconds']['seconds']['strata'] == []
    assert c['metrics']['task_recovery_seconds']['seconds']['coverage'] == dict(eligibleRuns=2, observedRuns=2, exactRuns=0, missingMeasurements=0, pendingRuns=3)
    recovery = c['metrics']['task_recovery_seconds']['seconds']['strata'][0]
    assert recovery['classification'] == 'upper_bound' and recovery['n'] == 10 and recovery['runCount'] == 2
    assert recovery['median'] == pytest.approx((126.814610 + 151.866518) / 2)
    assert sum(r.get('terminalEvidence', {}).get('correct', 0) for r in r['runs']) == 65
    assert not next(c for c in r['cells'] if (c['setup'], c['scenario']) == ('A', 'S2'))['applicable']
    assert all('demo' not in run['runId'] for run in r['runs'])


def test_omitted_slots_are_neither_pending_nor_completed(tmp_path):
    manifest = tmp_path / 'evidence.json'
    manifest.write_text(json.dumps({'version': 1, 'runs': [], 'omittedSlots': {
        'A-S3-2': 'Cut by agreement', 'A-S3-3': 'Cut by agreement'}}))
    e = historical(); e.manifest(manifest)
    result = report(e)
    assert result['counts']['planned'] == 30
    assert result['counts']['omitted'] == 2
    assert result['counts']['pending'] == 15
    assert next(s for s in result['slots'] if s['id'] == 'A-S3-2')['omission']['reason'] == 'Cut by agreement'
    e.merge(run(runId='unexpected', setup='A', scenario='S3', slotId='A-S3-2'))
    with pytest.raises(ValueError, match='omitted slot has accepted'):
        report(e)


def test_explicit_final_snapshot_preserves_review_limit(tmp_path):
    manifest = tmp_path / 'evidence.json'
    manifest.write_text(json.dumps({'version': 1, 'runs': [], 'resultStatus': 'final'}))
    e = historical(); e.manifest(manifest)
    result = report(e)
    assert result['status'] == 'final'
    assert 'peer review' in result['limitations'][0]
    manifest.write_text(json.dumps({'version': 1, 'runs': [], 'resultStatus': 'approved'}))
    with pytest.raises(ValueError, match='resultStatus'):
        historical().manifest(manifest)


def test_invalid_or_unknown_omitted_slots_are_rejected(tmp_path):
    manifest = tmp_path / 'evidence.json'
    manifest.write_text(json.dumps({'version': 1, 'runs': [], 'omittedSlots': {'A-S2-1': 'Cut'}}))
    e = historical(); e.manifest(manifest)
    with pytest.raises(ValueError, match='outside approved grid'):
        report(e)
    manifest.write_text(json.dumps({'version': 1, 'runs': [], 'omittedSlots': {'A-S3-2': ''}}))
    with pytest.raises(ValueError, match='nonempty reasons'):
        historical().manifest(manifest)


def test_four_task_a_s3_denominator_is_accepted():
    e = historical()
    e.merge(run(runId='a-s3', setup='A', scenario='S3', slotId='A-S3-1',
                metrics={'completion_percent': metric(dict(accepted=4, done=4, correct=4,
                    done_percent=100, correct_percent=100))}))
    result = report(e)
    cell = next(c for c in result['cells'] if c['setup'] == 'A' and c['scenario'] == 'S3')
    assert cell['taskTotals']['deadline']['correct']['denominator'] == 4


def test_multiple_ledgers_preserve_invalid_attempt_and_empty_outcome(tmp_path):
    e = historical()
    for folder, rid, status in [('first', 'failed', 'invalid'), ('retry', 'accepted', 'valid')]:
        root = tmp_path / folder
        packet = root / 'runs' / rid
        packet.mkdir(parents=True)
        if status == 'invalid':
            (packet / 'outcome-check.stdout.jsonl').write_text('')
        slot = dict(id='C-S1-3', setup='C', scenario='S1', status=status,
                    attempts=[dict(runId=rid, status=status)])
        ledger = root / 'grid-ledger.json'
        ledger.write_text(json.dumps(dict(version=1, offline=False,
                                          config=dict(model_mode='stub'), slots=[slot])))
        e.ledger(ledger, {})
    result = report(e)
    slot = next(s for s in result['slots'] if s['id'] == 'C-S1-3')
    assert {'failed', 'accepted'} <= set(slot['attempts'])
    assert result['counts']['completed'] == 14
    assert any('empty outcome output' in issue for issue in result['issues'])


def test_invalid_retry_retains_history_and_only_valid_slot_counts():
    e = historical(); e.merge(run(metrics={'work_lost': metric(dict(iterations=0, seconds=0))}))
    r = report(e)
    assert (r['counts']['completed'], r['counts']['pending'], r['counts']['invalid']) == (14, 16, 1)
    slot = next(s for s in r['slots'] if s['id'] == 'C-S1-3')
    assert set(slot['attempts']) == {'retry', 's1-c-1b96d537a292'}
    invalid = next(run for run in r['runs'] if run['status'] == 'invalid')
    assert not invalid['included']
    e.merge(run(runId='another'))
    with pytest.raises(ValueError, match='multiple accepted'):
        report(e)


def test_duplicate_records_merge_and_conflicts_fail():
    e = historical(); record = run(metrics={'work_lost': metric(dict(iterations=0, seconds=None), 'partial')})
    e.merge(copy.deepcopy(record)); e.merge(copy.deepcopy(record))
    assert len([r for r in report(e)['runs'] if r['runId'] == 'retry']) == 1
    record['metrics']['work_lost']['value']['iterations'] = 3
    with pytest.raises(ValueError, match='conflicting work_lost'):
        e.merge(record)


def test_classifications_bounds_censoring_and_exact_are_separate():
    r = run(metrics={
        'failover_time_seconds': metric({'f': metric(None, 'censored', lower_bound_seconds=40)}, 'censored'),
        'task_recovery_seconds': metric({'f': {'a': 10, 'b': None}}, 'partial',
                                       lower_bounds={'f': {'b': 30}}, upper_bounds={'f': {'c': 20}}),
        'work_lost': metric({'iterations': 0, 'seconds': None}, 'partial'),
        'divergence_percent': metric(None, 'unknown')})
    o = observations(r)
    assert {(x['classification'], x['value']) for x in o if x['metric'] == 'task_recovery_seconds'} == {('measured', 10), ('censored_lower_bound', 30), ('upper_bound', 20)}
    assert next(x for x in o if x['metric'] == 'work_lost')['value'] == 0
    assert not any(x['metric'] == 'divergence_percent' for x in o)
    r['metrics']['task_recovery_seconds'] = metric({'f': {'a': 5}}, 'inferred')
    assert next(x for x in observations(r) if x['metric'] == 'task_recovery_seconds')['classification'] == 'inferred'


def test_workload_and_release_strata_and_denominators():
    e = historical()
    for i, (n, release) in enumerate([(4, 'x'), (5, 'x'), (4, 'y')], 1):
        e.merge(run(runId=f'a{i}', setup='A', slotId=f'A-S1-{i}', release=release,
                    metrics={'completion_percent': metric(dict(accepted=n, correct=n-1, done=n, done_percent=100, correct_percent=100*(n-1)/n)),
                             'cost_per_task_usd': metric(dict(accepted_task=.04/n, verified_correct_task=.04/(n-1), source='estimate'))}))
    a = next(c for c in report(e)['cells'] if (c['setup'], c['scenario']) == ('A', 'S1'))
    assert len(a['metrics']['cost_per_task_usd']['accepted_task']['strata']) == 3
    assert all(s['classification'] == 'estimate' for s in a['metrics']['cost_per_task_usd']['accepted_task']['strata'])


def test_checker_overlap_audit_partial_and_cost(tmp_path):
    e = Evidence()
    checker = [dict(taskId='a', status='DONE', correct=True), dict(taskId='b', status='DONE', correct=False), dict(summary=dict(tasks=2, done=2, correct=1))]
    r = run(terminalEvidence=dict(accepted=2,done=2,correct=1), outcomesEvidence=checker,
            auditEvidence=dict(tasks=2, perTask=dict(a={},b={}), duplicates=0),
            costEvidence=dict(details=dict(amountUsd=.2, source='estimate', windowStart='2026-11-27T00:00:00Z',windowEnd='2026-11-27T00:01:00Z',allocationMethod='elapsed',includedServices=['EC2'],priceSource='bill-derived rate',priceDate='2026-11-26',usage={'seconds':60},coverageComplete=False)),
            metrics={'completion_percent': metric(dict(accepted=2,correct=1,done=2,unverified=1,done_percent=100,correct_percent=50),'partial')})
    o = observations(r)
    assert len([x for x in o if x['component'] == 'terminal_correct_percent']) == 1
    assert next(x for x in o if x['component'] == 'accepted_task')['value'] == .1
    assert next(x for x in o if x['component'] == 'verified_correct_task')['value'] == .2
    assert next(x for x in o if x['component'] == 'accepted_task')['classification'] == 'partial_estimate'
    assert r['auditStatus'] == 'partial'
    assert next(x for x in o if x['component'] == 'correct_percent')['classification'] == 'verified_lower_bound'
    r['terminalEvidence']['accepted'] = 3
    with pytest.raises(ValueError, match='disagree'):
        observations(r)


def test_calculator_real_output_compatibility_and_schema():
    r = report()
    assert r['schemaVersion'] == 't53.results.v1' and r['status'] == 'preliminary'
    for c in r['cells']:
        for components in c['metrics'].values():
            for m in components.values():
                assert {'unit','denominator','observationLevel','coverage','strata'} == m.keys()
                assert m['coverage']['observedRuns'] <= m['coverage']['eligibleRuns']
                for g in m['strata']:
                    assert g['n'] >= g['runCount'] > 0
                    assert g['minimum'] <= g['median'] <= g['maximum']
    assert all(len(v['sha256']) == 64 for v in r['sources'].values())


def test_final_snapshot_retains_cohorts_cost_coverage_and_early_takeover_exclusion():
    result = json.loads((ROOT / 'docs/t53-final-results/results.json').read_text())
    assert result['counts']['completed'] == 28
    assert result['counts']['omitted'] == 2 and result['counts']['pending'] == 0
    included = [r for r in result['runs'] if r['included']]
    assert sum(r['acceptedTasks'] for r in included) == 134
    for setup, tasks, expected in [('A', 24, .0053), ('B', 55, .0025), ('C', 55, .0040)]:
        runs = [r for r in included if r['setup'] == setup]
        assert sum(r['acceptedTasks'] for r in runs) == tasks
        assert sum(r['costEvidence']['amountUsd'] for r in runs) / tasks == pytest.approx(expected, abs=.00005)
    run = next(r for r in included if r['runId'] == 's3-c-0169a718dbf1')
    observations = [o for o in run['observations'] if o['metric'] == 'task_recovery_seconds']
    assert len(observations) == 4 and all('v1-29' not in o['identity'] for o in observations)


def test_existing_calculator_fixture_and_runner_ledger_compatibility(tmp_path):
    events, issues = read_events([ROOT / 'tests/fixtures/recovery.jsonl'])
    probes, probe_issues = read_probes(ROOT / 'tests/fixtures/recovery-probe.csv')
    calculated = calculate(events, probes, issues=issues+probe_issues)
    rid = next(iter(calculated['runs']))
    folder = tmp_path / 'runs' / rid; folder.mkdir(parents=True)
    (folder / 'metrics.json').write_text(json.dumps(calculated))
    (folder / 'config.json').write_text(json.dumps(dict(runId=rid,expected_app_version='0936ca4', model_mode='stub',simulation=False)))
    slots = report()['slots']
    for slot in slots:
        slot['attempts'] = [dict(runId=rid,status='valid',output='/other-host/results/'+rid)] if slot['id']=='C-S1-3' else []
    path = tmp_path / 'grid-ledger.json'; path.write_text(json.dumps(dict(version=1,offline=False,slots=slots)))
    e = historical(); e.ledger(path,{})
    r = report(e)
    assert r['counts']['completed'] == 14
    actual = next(x for x in r['runs'] if x['runId']==rid)
    assert actual['metrics'] == calculated['runs'][rid]['metrics']
    assert actual['acceptedTasks'] == 3


@pytest.mark.parametrize('value',[-1, float('nan'), True, '5'])
def test_malformed_numeric_values_rejected(value):
    with pytest.raises(ValueError):
        observations(run(metrics={'work_lost':metric(dict(iterations=value,seconds=None))}))


def test_malformed_json_and_raw_output_protection(tmp_path):
    path = tmp_path / 'evidence.json'; path.write_text('{broken')
    assert main(['--input',str(path),'--output',str(tmp_path/'derived')]) == 1
    raw = tmp_path / 'raw'; raw.mkdir(); (raw / 'evidence.txt').write_text('preserve')
    with pytest.raises(ValueError, match='output must be new'):
        write_outputs(report(),raw,charts=False)
    assert (raw/'evidence.txt').read_text() == 'preserve'


def test_excluded_model_and_non_grid_runs():
    e = historical(); assert e.merge(run(runId='bedrock',modelMode='bedrock')) is None
    e.merge(run(runId='demo-1',slotId=None))
    r = report(e)
    assert r['counts']['completed'] == 13
    assert not next(x for x in r['runs'] if x['runId']=='demo-1')['included']


@requires_r
def test_deterministic_regeneration_all_outputs(tmp_path):
    r = report(); path = tmp_path / 'derived'
    write_outputs(r,path)
    before = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in path.iterdir()}
    write_outputs(report(),path)
    after = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in path.iterdir()}
    assert before == after


def test_completed_duplicate_coverage_and_unknown_are_distinct():
    e = historical()
    e.merge(run(metrics={'duplicate_executions':metric(dict(tool_attempts=0,outbox_records=0,side_effects=0))}))
    r = report(e)
    accepted = next(x for x in r['runs'] if x['runId']=='retry')
    assert accepted['auditCoverage'] == dict(tool_attempts='complete',outbox_records='complete',side_effects='complete')
    assert accepted['auditStatus'] == 'complete_duplicate_coverage'
    prior = next(x for x in r['runs'] if x['runId']=='c-s1-r4')
    assert prior['auditCoverage']['side_effects'] == 'unknown'


@requires_r
def test_offline_main_and_duplicate_inputs_are_deterministic(tmp_path, monkeypatch):
    import socket
    import urllib.request
    def forbidden(*args, **kwargs):
        raise AssertionError('network forbidden in T53')
    monkeypatch.setattr(socket, 'create_connection', forbidden)
    monkeypatch.setattr(urllib.request, 'urlopen', forbidden)
    path = ROOT/'docs/t53-evidence'
    out = tmp_path/'derived'
    assert main(['--input',str(path),'--input',str(path),'--output',str(out)]) == 0
    result = json.loads((out/'results.json').read_text())
    assert result['counts']['credited']==13 and len(result['runs'])==14


def test_partial_independent_t41_allocation_uses_accepted_denominator():
    r = run(terminalEvidence=dict(accepted=5,done=5,correct=5),
            independentEvidence=dict(runId='retry',metrics={'cost_per_task_usd':dict(partialEstimate=dict(amountUsd=.01,perAcceptedTask=.002))}))
    o = observations(r)
    assert next(x for x in o if x['metric']=='cost_per_task_usd')['classification']=='partial_estimate'
    r['terminalEvidence']['accepted']=4
    with pytest.raises(ValueError):
        observations(r)


def test_completion_denominator_mismatch_and_wrong_outcome_ids_fail():
    with pytest.raises(ValueError,match='denominator'):
        observations(run(metrics={'completion_percent':metric(dict(accepted=4,done=4,correct=3,done_percent=100,correct_percent=100))}))
    with pytest.raises(ValueError,match='tasks differ'):
        observations(run(taskIds=['expected'],outcomesEvidence=[dict(taskId='other',status='DONE',correct=True),dict(summary=dict(tasks=1,done=1,correct=1))]))


def test_summary_or_ledger_cannot_silently_masquerade_as_manifest(tmp_path):
    path=tmp_path/'evidence.json'
    for payload in [dict(version=1,slots=[]),dict(version=1,rows=[]),dict(version=1)]:
        path.write_text(json.dumps(payload))
        with pytest.raises(ValueError,match='evidence.json'):
            Evidence().manifest(path)


def test_formal_dashboard_schema_and_money_audit_denominator():
    schema=json.loads((ROOT/'docs/t53-results.schema.json').read_text())
    r=report()
    assert set(schema['required']) <= r.keys()
    assert r['schemaVersion']==schema['properties']['schemaVersion']['const']
    assert len(r['cells'])==schema['properties']['cells']['minItems']==9
    assert sum(run.get('moneyExecutions',0) for run in r['runs'])==143


def test_empty_invalid_manifest_and_zero_correct_cost_are_undefined():
    e=historical()
    e.merge(run(runId='no-tasks',slotId='C-S1-4',status='invalid',taskIds=[],
                metrics={'completion_percent':metric(dict(accepted=0,done=0,correct=0,done_percent=None,correct_percent=None),'unknown')}))
    result=report(e)
    assert next(x for x in result['runs'] if x['runId']=='no-tasks')['acceptedTasks']==0
    assert result['counts']['completed']==13
    r=run(metrics={'completion_percent':metric(dict(accepted=4,done=4,correct=0,done_percent=100,correct_percent=0)),
                  'cost_per_task_usd':metric(dict(accepted_task=.01,verified_correct_task=None,source='estimate'))})
    assert not any(o['component']=='verified_correct_task' for o in observations(r))


def test_json_shape_errors_and_metric_component_shapes_are_rejected(tmp_path):
    path=tmp_path/'evidence.json';path.write_text('[]')
    assert main(['--input',str(path),'--output',str(tmp_path/'derived')])==1
    for name,value in [('work_lost',[]),('failover_time_seconds',{'f':3}),('task_recovery_seconds',{'f':[]})]:
        with pytest.raises(ValueError):
            observations(run(metrics={name:metric(value)}))


def test_unlabeled_model_cannot_be_assumed_stub():
    e=historical()
    record=run(runId='unlabeled');record.pop('modelMode')
    assert e.merge(record) is None
    assert report(e)['counts']['completed']==13


def test_snapshot_terminal_outcomes_never_populate_deadline_rates():
    r=report()
    c=next(c for c in r['cells'] if (c['setup'],c['scenario'])==('C','S1'))
    assert c['metrics']['completion_percent']['done_percent']['strata']==[]
    assert c['metrics']['completion_percent']['correct_percent']['strata']==[]
    assert c['taskTotals']['terminal']['correct']['numerator']==10
    assert c['taskTotals']['deadline']['correct']['denominator']==0


def test_task_weighted_percent_is_distinct_from_run_percent_statistics():
    e=historical()
    for i,n,correct in [(1,4,3),(2,5,5)]:
        e.merge(run(runId=f'a{i}',setup='A',slotId=f'A-S1-{i}',terminalEvidence=dict(accepted=n,done=n,correct=correct)))
    c=next(c for c in report(e)['cells'] if (c['setup'],c['scenario'])==('A','S1'))
    assert c['taskTotals']['terminal']['correct']['percent']==pytest.approx(800/9)
    assert c['taskTotals']['terminal']['correct']['denominator']==9
    assert stats([75,100])['median']==87.5


@pytest.mark.parametrize('metrics',[
    {'completion_percent':metric(dict(accepted=4,done=0,correct=4,done_percent=0,correct_percent=100))},
    {'task_recovery_seconds':metric({'f':{'task':12}},'unknown')},
    {'failover_time_seconds':metric({'f':metric(12,'unknown')},'unknown')},
    {'work_lost':metric(dict(iterations=.5,seconds=None),'partial')},
    {'divergence_percent':metric(0,'complete',comparable=0,divergent=0)},
])
def test_contradictory_or_unsupported_measurements_cannot_become_valid(metrics):
    with pytest.raises(ValueError): observations(run(metrics=metrics))


def test_partial_parent_keeps_individually_complete_component_coverage():
    e=historical()
    e.merge(run(metrics={'duplicate_executions':metric(dict(tool_attempts=0,outbox_records=None,side_effects=None),'partial')}))
    r=report(e);rr=next(r for r in r['runs'] if r['runId']=='retry')
    assert rr['auditCoverage']['tool_attempts']=='complete'
    assert next(o for o in rr['observations'] if o['component']=='tool_attempts')['classification']=='measured'


def test_complete_duplicate_coverage_cannot_hide_audit_findings():
    e=historical()
    e.merge(run(metrics={'duplicate_executions':metric(dict(tool_attempts=0,outbox_records=0,side_effects=0))},
                auditEvidence=dict(tasks=1,perTask={'t':{}},duplicates=0,ownerChangedMoreThanOnce=['t'])))
    rr=next(r for r in report(e)['runs'] if r['runId']=='retry')
    assert rr['auditStatus']=='findings'


def test_duplicate_ledger_slot_ids_are_rejected(tmp_path):
    slots=report()['slots'];slots.append(copy.deepcopy(slots[-1]))
    path=tmp_path/'grid-ledger.json';path.write_text(json.dumps(dict(version=1,offline=False,slots=slots)))
    e=historical()
    with pytest.raises(ValueError,match='duplicate.*slot'): e.ledger(path,{})


def test_run_config_identity_must_match_ledger(tmp_path):
    slots=report()['slots']
    for s in slots:
        s['attempts']=[dict(runId='incoming',status='valid')] if s['id']=='C-S1-4' else []
    folder=tmp_path/'runs/incoming';folder.mkdir(parents=True)
    (folder/'config.json').write_text(json.dumps(dict(runId='wrong',setup='A',scenario='S3',model_mode='stub')))
    path=tmp_path/'grid-ledger.json';path.write_text(json.dumps(dict(version=1,offline=False,slots=slots)))
    with pytest.raises(ValueError,match='config.*identity'): historical().ledger(path,{})


def test_planned_manifest_is_not_accepted_task_manifest(tmp_path):
    folder=tmp_path/'runs/incoming';folder.mkdir(parents=True)
    (folder/'config.json').write_text(json.dumps(dict(runId='incoming',setup='C',scenario='S1',model_mode='stub')))
    (folder/'task-manifest.json').write_text(json.dumps(dict(runId='incoming',taskIds=['accepted','rejected'])))
    event=dict(timestamp='2026-11-27T00:00:00Z',runId='incoming',region=None,taskId=None,iteration=None,eventType='run_started',details=dict(taskIds=['accepted'],setup='C',scenario='S1',modelMode='stub'))
    (folder/'client-events.jsonl').write_text(json.dumps(event)+'\n')
    slots=report()['slots']
    for s in slots: s['attempts']=[dict(runId='incoming',status='invalid')] if s['id']=='C-S1-4' else []
    path=tmp_path/'grid-ledger.json';path.write_text(json.dumps(dict(version=1,offline=False,slots=slots)))
    e=historical();e.ledger(path,{})
    rr=next(r for r in report(e)['runs'] if r['runId']=='incoming')
    assert rr['taskIds']==['accepted'] and rr['plannedTaskIds']==['accepted','rejected']
    assert rr['acceptedTasks']==1


def test_cutoff_is_explicitly_archived_and_not_live_controller_state():
    r=report()
    assert r['evidenceCutoff']['liveControllerState']=='not_observed'
    assert 's1-c-89ce141c4dc8' in json.dumps(r['evidenceCutoff'])


def test_unknown_versions_and_conflicting_ledger_status_are_rejected(tmp_path):
    path=tmp_path/'evidence.json'
    for version in [True,2,'1']:
        path.write_text(json.dumps(dict(version=version,runs=[])))
        with pytest.raises(ValueError): Evidence().manifest(path)
    slots=report()['slots']
    slots[0].update(status='invalid',attempts=[dict(runId='contradiction',status='valid')])
    path.write_text(json.dumps(dict(version=1,offline=False,slots=slots)))
    with pytest.raises(ValueError,match='contradicts'): historical().ledger(path,{})


def test_equal_cost_number_does_not_reconcile_billing_with_estimate():
    r=run(metrics={'completion_percent':metric(dict(accepted=1,done=1,correct=1,done_percent=100,correct_percent=100)),
                   'cost_per_task_usd':metric(dict(accepted_task=.2,verified_correct_task=.2,source='billing'))},
          costEvidence=dict(amountUsd=.2,source='estimate',windowStart='2026-11-27T00:00:00Z',windowEnd='2026-11-27T00:01:00Z',allocationMethod='elapsed',includedServices=['EC2'],priceSource='rate',priceDate='2026-11-26',usage={'seconds':60},coverageComplete=False))
    with pytest.raises(ValueError,match='source conflicts'): observations(r)


def test_missing_checker_task_is_unknown_not_zero_terminal_completion():
    r=run(outcomesEvidence=[dict(taskId='missing',status=None,correct=False),dict(summary=dict(tasks=1,done=0,correct=0))])
    assert observations(r)==[]
    assert r['outcomeCounts']['done'] is None


def test_documented_capture_manifest_and_existing_importer(tmp_path, monkeypatch):
    import re,sys
    from experiments.evidence import import_run
    events,issues=read_events([ROOT/'tests/fixtures/recovery.jsonl']);assert not issues
    packet=tmp_path/'packet';packet.mkdir();capture=tmp_path/'capture';capture.mkdir()
    dataset=(ROOT/'tests/fixtures/dataset.jsonl').read_bytes();digest=hashlib.sha256(dataset).hexdigest()
    for e in events:
        if e['eventType'] in ('run_started','outcome_verified'):e['details']['datasetHash']=digest
    start=next(e for e in events if e['eventType']=='run_started')
    start['details']['setup']='B';start['details']['scenario']='S1'
    (packet/'client-events.jsonl').write_text(''.join(json.dumps(e)+'\n' for e in events))
    (packet/'dataset.jsonl').write_bytes(dataset)
    (packet/'config.json').write_text(json.dumps(dict(runId='recovery',setup='B',scenario='S1')))
    probes=packet/'external-probes';probes.mkdir()
    data=(ROOT/'tests/fixtures/recovery-probe.csv').read_bytes()
    (probes/'part-1.csv').write_bytes(data);(probes/'part-2.csv').write_bytes(data)
    (packet/'probe.csv').write_bytes(data)
    text=(ROOT/'docs/t53-capture.md').read_text()
    code=re.search(r'<!-- capture-manifest-python -->.*?<<\x27PY\x27\n(.*?)\nPY',text,re.S)[1]
    monkeypatch.setattr(sys,'argv',['capture',str(packet),str(capture)])
    exec(compile(code,'docs/t53-capture.md','exec'),{})
    index=json.loads((capture/'import-manifest.json').read_text())
    assert len(index['probe'])==2 and str(packet/'probe.csv') not in index['probe']
    assert str(packet/'probe.csv') in index['rawLogs']
    result=import_run(capture/'import-manifest.json',capture/'imports')
    out=Path(result['output']);metrics=json.loads((out/'metrics.json').read_text())
    assert result['status']=='invalid'  # fixture includes an incorrect and an unfinished task
    assert metrics['issues']
    import subprocess
    saved=capture/'per-run-calculator.json'
    command=[sys.executable,'-m','experiments.metrics','--events',str(out/'events.jsonl'),'--probe',str(out/'probe.csv'),'--output',str(saved)]
    checked=subprocess.run(command,capture_output=True,text=True,cwd=ROOT)
    assert checked.returncode==0,checked.stderr
    observed=json.loads(saved.read_text())
    assert observed['runs']['recovery']['metrics']['failover_time_seconds']['value']['f1']['value']==pytest.approx(3.2)
    assert json.loads((out/'probe-coverage.json').read_text())['duplicateRowsRemoved']==4
    assert (probes/'part-1.csv').read_bytes()==data


def test_unknown_cost_cannot_become_partial_measurement():
    with pytest.raises(ValueError,match='numeric cost'):
        observations(run(metrics={'cost_per_task_usd':metric(dict(accepted_task=.1,source='estimate'),'unknown')}))


@requires_r
def test_direct_controller_export_without_wrapper_and_invalid_calculator(tmp_path):
    folder=tmp_path/'runs/incoming';folder.mkdir(parents=True)
    (folder/'config.json').write_text(json.dumps(dict(runId='incoming',setup='C',scenario='S1',model_mode='stub')))
    (folder/'metrics.json').write_text(json.dumps(dict(issues=['damaged worker record'],runs={'incoming':dict(valid=False,error='damaged input',metrics={})})))
    slots=report()['slots']
    for s in slots:s['attempts']=[dict(runId='incoming',status='invalid')] if s['id']=='C-S1-4' else []
    path=tmp_path/'grid-ledger.json';path.write_text(json.dumps(dict(version=1,offline=False,slots=slots)))
    output=tmp_path/'derived'
    assert main(['--input',str(ROOT/'docs/t53-evidence'),'--input',str(tmp_path),'--output',str(output)])==0
    data=json.loads((output/'results.json').read_text())
    rr=next(r for r in data['runs'] if r['runId']=='incoming')
    assert not rr['included'] and rr['calculatorError']=='damaged input'
    assert data['counts']['invalid']==2 and data['counts']['completed']==13


def test_cost_totals_must_match_per_task_denominator():
    r=run(metrics={'completion_percent':metric(dict(accepted=4,done=4,correct=4,done_percent=100,correct_percent=100)),
                   'cost_per_task_usd':metric(dict(accepted_task=.1,source='billing',total_usd=1))})
    with pytest.raises(ValueError,match='denominator'): observations(r)


def test_duplicate_manifest_import_is_idempotent():
    first=historical();second=historical()
    second.manifest(ROOT/'docs/t53-evidence/evidence.json')
    assert report(first)==report(second)


@requires_r
def test_distinct_conditions_keep_markdown_table_intact_and_render(tmp_path):
    e=historical()
    for i,seconds in [(3,90),(4,180)]:
        e.merge(run(runId=f'cohort-{i}',slotId=f'C-S1-{i}',protocol=dict(slow_seconds=seconds),
                    metrics={'work_lost':metric(dict(iterations=i,seconds=i/10))}))
    r=report(e);out=tmp_path/'charts';write_outputs(r,out)
    section=(out/'work_lost.md').read_text().split('## iterations')[1].split('## seconds')[0]
    assert section.rfind('|') < section.index('Conditions ')
    groups=next(c for c in r['cells'] if (c['setup'],c['scenario'])==('C','S1'))['metrics']['work_lost']['iterations']['strata']
    assert len(groups)==2 and len({g['cohortId'] for g in groups})==2
    assert len(list(out.glob('*.png')))==5 and len(list(out.glob('*.pdf')))==5


def test_scoped_controller_ledgers_do_not_shrink_authoritative_plan(tmp_path):
    slots=[s for s in report()['slots'] if s['setup']=='A']
    path=tmp_path/'grid-ledger.json';path.write_text(json.dumps(dict(version=1,offline=False,slots=slots)))
    e=historical();e.ledger(path,{})
    r=report(e)
    assert (r['counts']['planned'],r['counts']['credited'],r['counts']['pending'])==(30,13,17)
    slots[0]['id']='A-S1-99'
    path.write_text(json.dumps(dict(version=1,offline=False,slots=slots)))
    e=historical();e.ledger(path,{})
    with pytest.raises(ValueError,match='approved grid'): report(e)


def test_chart_generation_failure_is_not_silently_ignored(tmp_path,monkeypatch):
    import subprocess
    def fail(command,**kwargs):
        assert command[0]=='Rscript' and kwargs['check'] is True
        raise subprocess.CalledProcessError(1,command)
    monkeypatch.setattr(subprocess,'run',fail)
    with pytest.raises(subprocess.CalledProcessError):write_outputs(report(),tmp_path/'charts')


def test_same_region_resume_calculation_does_not_enter_t53_recovery_statistics():
    events,issues=read_events([ROOT/'tests/fixtures/recovery.jsonl']);assert not issues
    for event in events:
        if event['eventType']=='task_resumed':
            event['region']='us-east-1';event['details']['previousRegion']='us-east-1'
    calculated=calculate(events)['runs']['recovery']
    e=historical();e.merge(run(runId='same-region',metrics=calculated['metrics']))
    c=next(c for c in report(e)['cells'] if (c['setup'],c['scenario'])==('C','S1'))
    assert c['metrics']['task_recovery_seconds']['seconds']['coverage']['exactRuns']==0
    assert c['metrics']['work_lost']['iterations']['strata']==[]
