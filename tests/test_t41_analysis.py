"""Offline snapshot evidence must never fabricate original runner/DONE events."""
import copy
import json
from pathlib import Path
import subprocess
import sys

import pytest
from experiments.metrics import calculate
from experiments.t41_analysis import ExportStore


def packet():
    events=[dict(timestamp='2026-11-26T20:45:13+00:00',runId='r4',region='us-east-1',taskId=None,iteration=None,
                 eventType='failure_injected',details=dict(failureId='f4',affectedTaskIds=['r4-t'],affectedRegions=['us-east-1']))]
    events += [dict(timestamp='2026-11-26T20:44:00+00:00',runId='r4',region='us-east-1',taskId='r4-t',iteration=2,
                    eventType='iteration_started',details=dict(attemptId='original-a')),
               dict(timestamp='2026-11-26T20:46:00+00:00',runId='r4',region='us-west-2',taskId='r4-t',iteration=2,
                    eventType='task_resumed',details=dict(failureId='f4',previousRegion='us-east-1',resumeIteration=2))]
    snapshot=dict(runId='r4',taskIds=['r4-t'],scenario='S1',regions=dict(A='us-east-1',B='us-west-2'),
        observationEnd='2026-11-26T20:47:20+00:00',provenance=dict(source='explicit exported state/observation fixture'),
        auditCoverage=dict(iterations=True,side_effects=True),
        tasks={'r4-t':dict(status='DONE',observedAt='2026-11-26T20:47:20+00:00',expectedOutcome={'ok':True},actualOutcome={'ok':True})})
    return events,snapshot


def test_snapshot_completion_is_known_but_exact_recovery_and_audits_are_not():
    events,context=packet();original=copy.deepcopy((events,context))
    result=calculate(events,snapshots={'r4':context})['runs']['r4'];m=result['metrics']
    assert not result['valid'] and result['sourceKind']=='external_snapshot_analysis'
    assert m['completion_percent']['value']['correct_percent']==100
    assert m['task_recovery_seconds']['value']=={'f4':{'r4-t':None}}
    assert m['task_recovery_seconds']['upper_bounds']=={'f4':{'r4-t':127}}
    assert m['task_recovery_seconds']['status']=='bounded'
    assert m['failover_time_seconds']['status']=='unknown'
    assert m['work_lost']['value']['iterations'] is None
    assert m['duplicate_executions']['value']['side_effects'] is None
    assert (events,context)==original  # even user-declared audit flags cannot promote snapshot coverage


@pytest.mark.parametrize('change',['wrong_run','wrong_tasks','no_provenance','late','unknown_status','conflicting_boundaries'])
def test_bad_snapshot_context_is_rejected(change):
    events,context=packet()
    if change=='wrong_run':context['runId']='wrong'
    if change=='wrong_tasks':context['taskIds']=['unrelated']
    if change=='no_provenance':context['provenance']={}
    if change=='late':context['tasks']['r4-t']['observedAt']='2026-11-26T21:00:00+00:00'
    if change=='unknown_status':context['tasks']['r4-t']['status']='maybe'
    if change=='conflicting_boundaries':
        events.append(dict(events[0],eventType='run_started',details=dict(taskIds=['r4-t'])))
    result=calculate(events,snapshots={'r4':context})['runs']['r4']
    assert 'error' in result and not result['valid']


def test_wrong_snapshot_outcome_is_not_counted_correct():
    events,context=packet();context['tasks']['r4-t']['actualOutcome']={'ok':False}
    m=calculate(events,snapshots={'r4':context})['runs']['r4']['metrics']['completion_percent']['value']
    assert m['done_percent']==100 and m['correct_percent']==0 and m['incorrect']==1


def test_snapshot_cli_does_not_overwrite_context(tmp_path):
    events,context=packet();source=tmp_path/'events.jsonl';source.write_text(json.dumps(events[0])+'\n')
    snapshot=tmp_path/'context.json';snapshot.write_text(json.dumps(context));before=snapshot.read_bytes()
    result=subprocess.run([sys.executable,'experiments/metrics.py','--events',str(source),'--snapshot-context',str(snapshot),'--output',str(snapshot)],capture_output=True,text=True)
    assert result.returncode==1 and snapshot.read_bytes()==before
    result=subprocess.run([sys.executable,'experiments/metrics.py','--events',str(source),'--snapshot-context',str(snapshot),'--output',str(tmp_path/'metrics.json')],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['runs']['r4']['metrics']['completion_percent']['value']['correct']==1


def test_export_store_is_local_and_read_only(tmp_path):
    records=[dict(PK='TASK#t',SK='META',taskId='t',ticketText='ticket',status='DONE',iteration=1,version=2,ownerRegion='B'),
             dict(PK='TASK#t',SK='CHECKPOINT',history='[{"answer":"done"}]',lastResult='{}',iteration=1,version=1)]
    source=tmp_path/'table.json';source.write_text(json.dumps(records));before=source.read_bytes()
    store=ExportStore(source)
    assert store.get_task('t').status=='DONE' and store.get_checkpoint('t').history[-1]['answer']=='done'
    assert store.get_task('missing') is None and store.get_intent('t',0) is None
    assert source.read_bytes()==before and not hasattr(store,'set_status')


def test_missing_probe_is_coverage_gap_not_corrupt_completion_and_baselines_need_no_failure(tmp_path):
    from experiments.evidence import import_run
    events=[json.loads(l) for l in Path('tests/fixtures/normal.jsonl').read_text().splitlines()]
    next(e for e in events if e['eventType']=='run_started')['details']['config']={'failure':{'trigger':'none'}}
    verified=copy.deepcopy(next(e for e in events if e['eventType']=='outcome_verified'))
    verified['taskId']='t2';events.append(verified)
    client=tmp_path/'client.jsonl';client.write_text(''.join(json.dumps(e)+'\n' for e in events))
    checker=[dict(taskId=t,status='DONE',correct=True) for t in ['t1','t2']]+[dict(summary=dict(tasks=2,done=2,correct=2))]
    (tmp_path/'checker.jsonl').write_text(''.join(json.dumps(e)+'\n' for e in checker))
    (tmp_path/'audit.json').write_text(json.dumps(dict(perTask={'t1':{},'t2':{}},skippedIterations=[],duplicates=None)))
    packet=dict(runId='normal',taskIds=['t1','t2'],clientEvents='client.jsonl',outcomes='checker.jsonl',audit='audit.json')
    manifest=tmp_path/'manifest.json';manifest.write_text(json.dumps(packet))
    result=import_run(manifest,tmp_path/'imports')
    assert result['status']=='incomplete' and result['coverageGaps']
    assert not result['errors'],result['errors']
    m=json.loads((Path(result['output'])/'metrics.json').read_text())['runs']['normal']['metrics']
    assert m['completion_percent']['value']['correct_percent']==100
    assert m['failover_time_seconds']['status']=='not_applicable'
    events[0]['details']['config']=None
    client.write_text(''.join(json.dumps(e)+'\n' for e in events))
    missing_config=import_run(manifest,tmp_path/'imports')
    assert missing_config['status']=='incomplete' and any('failure confirmation' in e for e in missing_config['errors'])


def test_snapshot_manifest_can_correlate_null_failure_ids_without_fake_runner_events():
    from experiments.metrics import correlate_recoveries
    events,context=packet()
    events.append(dict(timestamp='2026-11-26T20:46:40+00:00',runId='r4',taskId='r4-t',iteration=2,
        region='us-west-2',eventType='recovery_started',details=dict(failureId=None,previousRegion='us-east-1')))
    before=copy.deepcopy(events)
    result=correlate_recoveries(events,task_ids=context['taskIds'],observation_end=context['observationEnd'])
    recovery=result[-1]['details']
    assert recovery['failureId']=='f4' and recovery['failureCorrelation']=='inferred_task_region_window'
    assert recovery['sourceFailureId'] is None and events==before


def test_analysis_cannot_write_inside_original_evidence(tmp_path):
    from experiments.t41_analysis import main
    from unittest.mock import patch
    with patch('sys.argv',['t41_analysis','--source',str(tmp_path),'--output',str(tmp_path/'new-analysis')]):
        with pytest.raises(SystemExit):main()
    assert not (tmp_path/'new-analysis').exists()


def test_null_snapshot_outcomes_are_unverified_not_correct():
    events,context=packet()
    context['tasks']['r4-t'].update(expectedOutcome=None,actualOutcome=None)
    value=calculate(events,snapshots={'r4':context})['runs']['r4']['metrics']['completion_percent']['value']
    assert value['done']==1 and value['correct']==0 and value['unverified']==1
    assert calculate(events,snapshots={'r4':context})['runs']['r4']['metrics']['completion_percent']['status']=='partial'


def test_s0_missing_probe_remains_not_applicable_at_parent_and_child():
    events,context=packet();context['scenario']='S0'
    value=calculate(events,snapshots={'r4':context})['runs']['r4']['metrics']['failover_time_seconds']
    assert value['status']=='not_applicable' and value['value']['f4']['status']=='not_applicable'


def test_snapshot_recovery_uses_each_actual_observation_not_global_deadline():
    events,context=packet()
    context['tasks']['r4-t']['observedAt']='2026-11-26T20:46:13+00:00'
    metric=calculate(events,snapshots={'r4':context})['runs']['r4']['metrics']['task_recovery_seconds']
    assert metric['upper_bounds']=={'f4':{'r4-t':60}}
    assert metric['value']=={'f4':{'r4-t':None}}


def test_snapshot_mixed_done_and_censored_tasks_are_partial():
    events,context=packet()
    context['taskIds'].append('r4-pending')
    context['tasks']['r4-pending']=dict(status='RUNNING',observedAt=context['observationEnd'])
    events[0]['details']['affectedTaskIds'].append('r4-pending')
    metric=calculate(events,snapshots={'r4':context})['runs']['r4']['metrics']['task_recovery_seconds']
    assert metric['status']=='partial'
    assert metric['upper_bounds']=={'f4':{'r4-t':127}}
    assert metric['lower_bounds']=={'f4':{'r4-pending':127}}


def test_stale_running_snapshot_cannot_prove_deadline_collection():
    events,context=packet()
    context['tasks']['r4-t'].update(status='RUNNING',observedAt='2026-11-26T20:46:13+00:00')
    result=calculate(events,snapshots={'r4':context})['runs']['r4']
    assert 'nonterminal snapshot' in result['error']


def test_snapshot_done_before_its_declared_failure_is_inconsistent():
    events,context=packet()
    context['tasks']['r4-t']['observedAt']='2026-11-26T20:44:00+00:00'
    result=calculate(events,snapshots={'r4':context})['runs']['r4']
    assert 'already observed DONE' in result['error']


def test_snapshot_with_no_matching_run_is_not_silently_ignored():
    events,context=packet()
    result=calculate(events,snapshots={'different-run':context})
    assert result['issues'] and 'no matching events' in result['issues'][0]
    assert not result['runs']['r4']['valid']


def test_duplicate_export_keys_are_not_silently_discarded(tmp_path):
    path=tmp_path/'snapshot.json'
    path.write_text(json.dumps([dict(PK='TASK#t',SK='META')]*2))
    with pytest.raises(ValueError,match='duplicate PK/SK'):ExportStore(path)
