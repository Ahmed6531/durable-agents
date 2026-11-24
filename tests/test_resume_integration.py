"""Local-only resume instrumentation and inference checks."""
import copy
import json
from pathlib import Path

import pytest

from experiments.metrics import calculate, correlate_recoveries, read_events, read_probes
from service.queue import LocalQueue
from service.recovery import RecoveryJob
from service.state_runtime import WorkerState
from service.worker import Worker
from state import InMemoryStore


@pytest.mark.parametrize('checkpoint_iteration', [0, 2])
def test_resume_only_on_real_recovered_execution(monkeypatch, checkpoint_iteration):
    from state import Checkpoint
    now=[1000]
    store=InMemoryStore(clock=lambda:now[0],lease_ms=10,takeover_margin_ms=0,cross_region_margin_ms=0)
    store.create_task('t','ticket')
    old=WorkerState(store,'a','dead').claim('t')
    if checkpoint_iteration:
        old.checkpoint(checkpoint_iteration,[{}]*checkpoint_iteration)
    now[0]+=11
    queue=LocalQueue()
    job=RecoveryJob(store,queue,'b',quiet_ms=1)
    assert job.scan_once()==['t']
    events=[]
    monkeypatch.setenv('AWS_REGION','b')
    monkeypatch.setenv('SETUP','A' if checkpoint_iteration==0 else 'B')
    monkeypatch.setattr('service.worker.log_event', lambda *a,**kw:events.append((a,kw)))
    def step(task,i,session):
        assert len(events)==1  # emitted at execution, not discovery
        raise RuntimeError('retry same delivery')
    worker=Worker(store,queue,session_step=step)
    handle,message=queue.receive(wait_seconds=0)[0]
    assert not events
    worker.process(handle,message)
    worker.process(handle,message)  # failed step must not emit another logical resume
    assert len(events)==1
    args,details=events[0]
    assert args[2:5]==('t',checkpoint_iteration,'task_resumed')
    assert details['resumeIteration']==details['checkpointIteration']==checkpoint_iteration
    assert details['failureId'] is None and details['previousRegion']=='a'
    assert details['leaseEpoch']>=1 and details['resumeId']
    # Stale messages, successful normal next iterations and lease contention do not resume.
    worker.process(handle,dict(message,iteration=checkpoint_iteration-1))
    assert len(events)==1


def test_new_recovered_task_and_normal_start_are_not_resumptions(monkeypatch):
    now=[1000];store=InMemoryStore(clock=lambda:now[0]);store.create_task('new','ticket')
    now[0]+=100000
    queue=LocalQueue();RecoveryJob(store,queue,'local',quiet_ms=1).scan_once()
    events=[];monkeypatch.setattr('service.worker.log_event',lambda *a,**kw:events.append(a))
    worker=Worker(store,queue,step=lambda t,i:'final')
    worker.process(*queue.receive(wait_seconds=0)[0])
    assert not events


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


@pytest.mark.parametrize('state', ['normal_next','contended','expired'])
def test_lease_state_does_not_invent_resumptions(monkeypatch,state):
    now=[1000];store=InMemoryStore(clock=lambda:now[0],lease_ms=10,takeover_margin_ms=0,cross_region_margin_ms=0)
    store.create_task('t','ticket');old=WorkerState(store,'a','first').claim('t')
    if state=='normal_next':old.close()
    if state=='expired':now[0]+=11
    queue=LocalQueue();queue.send({'taskId':'t','iteration':0})
    events=[];calls=[]
    monkeypatch.setenv('AWS_REGION','a')
    monkeypatch.setattr('service.worker.log_event',lambda *a,**kw:events.append((a,kw)))
    worker=Worker(store,queue,step=lambda t,i:calls.append(i) or 'final')
    worker.process(*queue.receive(wait_seconds=0)[0])
    assert len(events)==(1 if state=='expired' else 0)
    assert bool(calls) is (state!='contended')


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
def test_execution_after_injection_request_before_takeover_needs_epoch_evidence(epochs):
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
    assert value==(2 if epochs else None)
