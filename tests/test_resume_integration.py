"""Local-only metrics checks, including PR #108 producer compatibility."""
import copy
from pathlib import Path

import pytest

from experiments.metrics import calculate, correlate_recoveries, read_events, read_probes
def evidence():
    root=Path(__file__).parent/'fixtures'
    events,issues=read_events([root/'recovery.jsonl']);assert not issues
    probes,issues=read_probes(root/'recovery-probe.csv');assert not issues
    return events,probes


def test_null_failure_id_is_inferred_without_mutating_sources():
    events,probes=evidence()
    for e in events:
        if e['eventType']=='task_resumed':
            e['details'].update(failureId=None,previousRegion='us-east-1',resumeIteration=e['iteration'],checkpointIteration=e['iteration'])
    original=copy.deepcopy(events)
    correlated=correlate_recoveries(events)
    resumes=[e for e in correlated if e['eventType']=='task_resumed']
    assert events==original
    assert all(e['details']['failureId']=='f1' and e['details']['sourceFailureId'] is None for e in resumes)
    result=calculate(events,probes)['runs']['recovery']['metrics']['work_lost']
    assert result['value']=={'iterations':2,'seconds':5}


@pytest.mark.parametrize('problem',['ambiguous','missing_resume','wrong_region'])
def test_missing_or_ambiguous_resume_evidence_is_unknown(problem):
    events,probes=evidence()
    for e in events:
        if e['eventType']=='task_resumed':e['details'].update(failureId=None,previousRegion='us-east-1')
    if problem=='missing_resume':events=[e for e in events if e['eventType']!='task_resumed']
    if problem=='wrong_region':
        for e in events:
            if e['eventType']=='task_resumed':e['details']['previousRegion']='unrelated'
    if problem=='ambiguous':
        extra=copy.deepcopy(next(e for e in events if e['eventType']=='failure_injected'))
        extra['details']['failureId']='f2';events.append(extra)
    result=calculate(events,probes)['runs']['recovery']['metrics']['work_lost']
    assert result['value']['iterations'] is None


def test_setup_a_redoes_only_observed_previously_executed_iterations():
    events,probes=evidence()
    # Existing evidence contains a replay at i=0 and a replay at i=1. Setup A's
    # execution boundary is zero; counts still come from attempt pairs, not the index.
    for e in events:
        if e['eventType']=='task_resumed':
            e['iteration']=0;e['details'].update(resumeIteration=0,checkpointIteration=0,setup='A')
    assert calculate(events,probes)['runs']['recovery']['metrics']['work_lost']['value']['iterations']==2
    events=[e for e in events if not(e['eventType']=='iteration_started' and e['timestamp']<'2026-11-22T12:00:10')]
    # A missing pre-trace cannot prove how much was repeated, even with a resume index.
    assert calculate(events,probes)['runs']['recovery']['metrics']['work_lost']['value']['iterations'] is None


def test_inconsistent_checkpoint_or_resume_without_execution_is_not_zero():
    events,probes=evidence()
    for e in events:
        if e['eventType']=='task_resumed':e['details'].update(resumeIteration=e['iteration'],checkpointIteration=999)
    assert calculate(events,probes)['runs']['recovery']['metrics']['work_lost']['value']['iterations'] is None


def test_delayed_script_confirmation_keeps_actual_redo_evidence():
    events,probes=evidence()
    failure=next(e for e in events if e['eventType']=='failure_injected')
    failure['details']['probeWindowStart']=failure['timestamp']
    failure['timestamp']='2026-11-22T12:00:13.500+00:00'
    for e in events:
        if e['eventType']=='task_resumed':e['details'].update(failureId=None,previousRegion='us-east-1')
    assert calculate(events,probes)['runs']['recovery']['metrics']['work_lost']['value']=={'iterations':2,'seconds':5}


@pytest.mark.parametrize('epochs', [True,False])
def test_execution_after_request_before_confirmation_counts_without_epoch_guessing(epochs):
    events,probes=evidence()
    failure=next(e for e in events if e['eventType']=='failure_injected')
    failure['details']['probeWindowStart']=failure['timestamp']
    failure['timestamp']='2026-11-22T12:00:11.500+00:00'
    starts=[e for e in events if e['eventType']=='iteration_started' and e['taskId']=='t1']
    pre=min(starts,key=lambda e:e['timestamp']);post=max(starts,key=lambda e:e['timestamp'])
    pre['timestamp']='2026-11-22T12:00:10.500+00:00'
    if epochs:
        pre['details']['leaseEpoch']=0;post['details']['leaseEpoch']=1
    value=calculate(events,probes)['runs']['recovery']['metrics']['work_lost']['value']['iterations']
    assert value==2  # the prior attempt predates confirmation, regardless of epoch metadata


@pytest.mark.parametrize('setup', ['A', 'B'])
@pytest.mark.parametrize('failure_id', ['f1', None])
def test_pr108_event_schema_preserves_work_lost(setup, failure_id):
    events, probes = evidence()
    for event in events:
        if event['eventType'] == 'task_resumed':
            iteration = 0 if setup == 'A' else event['iteration']
            event['iteration'] = iteration
            # Exact #108 fields: no resumeId or checkpointIteration.
            event['details'] = dict(failureId=failure_id, leaseEpoch=1,
                                    checkpointVersion=None if setup == 'A' else 3,
                                    resumeIteration=iteration, previousRegion='us-east-1',
                                    previousStatus='RUNNING', recoveredBy='i-b', setup=setup)
    result = calculate(events, probes)['runs']['recovery']['metrics']['work_lost']
    assert result['value'] == {'iterations': 2, 'seconds': 5}


@pytest.mark.parametrize('epochs', [True, False])
def test_post_confirmation_work_is_supplemental_not_pre_failure_work_lost(epochs):
    events,probes=evidence()
    failure=next(e for e in events if e['eventType']=='failure_injected')
    failure['details']['probeWindowStart']=failure['timestamp']
    failure['timestamp']='2026-11-22T12:00:11.500+00:00'
    starts=[e for e in events if e['eventType']=='iteration_started' and e['taskId']=='t1']
    old=min(starts,key=lambda e:e['timestamp']);new=max(starts,key=lambda e:e['timestamp'])
    old['timestamp']='2026-11-22T12:00:11.700+00:00'
    if epochs:old['details']['leaseEpoch']=0;new['details']['leaseEpoch']=1
    value=calculate(events,probes)['runs']['recovery']['metrics']['work_lost']['value']
    assert value=={'iterations':1,'seconds':3}  # only t2 has a qualifying pre-failure attempt


@pytest.mark.parametrize('resume_region,takeovers',[('us-east-1',0),('us-west-2',2)])
def test_offline_import_uses_shared_regional_resume_qualification(tmp_path,resume_region,takeovers):
    import json
    from experiments.evidence import import_run
    events,_=evidence()
    events=[e for e in events if e['taskId']!='t3']
    for e in events:
        if e['eventType']=='run_started':e['details']['taskIds']=['t1','t2']
        if e['eventType']=='failure_injected':e['details']['affectedTaskIds']=['t1','t2']
        if e['eventType']=='task_resumed':
            e['region']=resume_region;e['details']['previousRegion']='us-east-1'
        if e['eventType']=='task_done':e['details']['actualOutcome']={'ok':True}
        if e['eventType']=='outcome_verified':e['details'].update(correct=True,actualOutcome={'ok':True})
    source=tmp_path/'client.jsonl';source.write_text(''.join(json.dumps(e)+'\n' for e in events))
    before=source.read_bytes()
    manifest=tmp_path/'import.json';manifest.write_text(json.dumps(dict(runId='recovery',taskIds=['t1','t2'],
        regions={'A':'us-east-1','B':'us-west-2'},clientEvents='client.jsonl')))
    result=import_run(manifest,tmp_path/'imports')
    m=json.loads((Path(result['output'])/'metrics.json').read_text())['runs']['recovery']['metrics']
    assert m['task_recovery_seconds']['regional_takeovers']=={'f1':takeovers}
    assert m['work_lost']['value']['iterations']==(2 if takeovers else None)
    assert m['task_recovery_seconds']['value']['f1']['t1']==(10 if takeovers else None)
    assert source.read_bytes()==before
