"""Frozen planning and delayed worker exports: no AWS calls."""
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import time

import pytest

from experiments.batch import load_grid, run_grid
from experiments.config import load_config
from experiments.export_worker_events import export, main

ROOT = Path(__file__).resolve().parents[1]


def test_frozen_credits_workloads_and_counts(tmp_path):
    grid=load_grid(ROOT/'experiments/t47-grid.yaml')
    assert grid['slow_seconds']==180 and grid['slow_ms']==40000
    conf=load_config(ROOT/'experiments/t35.yaml')
    result=run_grid(grid,conf,tmp_path/'plan',plan=True)
    assert result['counts']['planned']==30 and result['counts']['credited']==13 and result['counts']['missing']==17
    assert {s:sum(r['status']=='missing' and r['setup']==s for r in result['rows']) for s in 'CBA'}=={'C':9,'B':0,'A':8}
    assert all(not r['metrics'] for r in result['rows'] if r['status']=='credited')
    for setup,count in [('A',4),('B',5),('C',5)]:
        rows=list(map(json.loads,Path(grid['datasets'][setup]['S1']).read_text().splitlines()))
        assert len(rows)==count
        assert ('v1-38' in {r['taskId'] for r in rows}) == (setup!='A')
    assert grid['topology']['A']=={'A':4,'B':0,'maxInstances':4}
    assert all(r['priorRun']['metricCoverage']['recovery']=='inferred, not directly measured' for r in result['rows'] if r['setup']=='B' and r['scenario']=='S1')


def event(tid='r-t',region='us-east-1'):
    return dict(timestamp='2026-11-26T20:45:00+00:00',runId='local',taskId=tid,region=region,
                iteration=0,eventType='iteration_started',details=dict(attemptId='a',leaseEpoch=0))


def test_export_pagination_scope_duplicates_and_original_fields(tmp_path):
    manifest=tmp_path/'manifest.json';manifest.write_text(json.dumps(dict(runId='r',taskIds=['r-t'])))
    def pages(region,*args):
        good=dict(eventId='id-'+region,message='prefix '+json.dumps(event(region=region)),timestamp=1795725900000)
        yield {'events':[],'nextToken':'next'}
        yield {'events':[good,dict(eventId='other',message=json.dumps(event('unrelated',region)))]}
        yield {'events':[good]}
    report=export(manifest,tmp_path/'export','2026-11-26T20:44:00Z','2026-11-26T20:46:00Z',pages)
    assert not report['issues'] and report['coverageComplete'] is False
    assert len(list((tmp_path/'export').glob('raw-*.json')))==6
    rows=list(map(json.loads,(tmp_path/'export/worker-a.jsonl').read_text().splitlines()))
    assert rows==[event()]  # original worker runId retained, no synthetic boundaries
    with pytest.raises(FileExistsError):export(manifest,tmp_path/'export','2026-11-26T20:44:00Z','2026-11-26T20:46:00Z',pages)


def test_export_missing_or_bad_region_is_not_success(tmp_path):
    manifest=tmp_path/'manifest.json';manifest.write_text(json.dumps(dict(runId='r',taskIds=['r-t'])))
    result=export(manifest,tmp_path/'bad','2026-11-26T20:44:00Z','2026-11-26T20:46:00Z',
        lambda region,*a: [{'events':[dict(eventId='x',message=json.dumps(event(region='wrong')))]}])
    assert len(result['issues'])==2 and list((tmp_path/'bad').glob('raw-*.json'))
    with pytest.raises(SystemExit):main(['--manifest',str(manifest),'--start','2026-11-26T20:44:00Z','--end','2026-11-26T20:46:00Z','--output',str(tmp_path/'no-opt-in')])
    assert not (tmp_path/'no-opt-in').exists()


@pytest.mark.parametrize('signal',['fresh','stale','missing'])
def test_delayed_worker_evidence_is_ingested_before_metrics(tmp_path,monkeypatch,signal):
    import experiments.run_experiment as runner
    conf=load_config(ROOT/'experiments/local.yaml',output_dir=str(tmp_path/'runs'))
    conf.update(task_timeout_seconds=2,poll_interval_seconds=.01,evidence_timeout_seconds=.15)
    conf['failure']['trigger']='none'
    source=tmp_path/'worker.jsonl';run='handoff';directory=tmp_path/'runs'/run
    def request(base,path,**kw):
        if path=='/health':return {'region':'us-east-1','simulation':True}
        if path=='/region-health':return {}
        if path=='/status':return {'region':'us-east-1','counts':{}}
        if path=='/outbox':return {'count':0,'items':[]}
        if path=='/tasks':return dict(taskId=kw['data']['taskId'],status='NEW')
        return dict(taskId=path.split('/')[-1],status='DONE',actualOutcome={'done':True})
    monkeypatch.setattr(runner,'request_json',request)
    failures=[]
    def operator():
        try:
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                log=directory/'client-events.jsonl'
                rows=[json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
                if any(r['eventType']=='evidence_requested' for r in rows):break
                time.sleep(.005)
            else:raise AssertionError('missing evidence request')
            source.write_text(json.dumps(event('handoff-local-01'))+'\n')
            if signal!='missing':
                when=datetime.now(timezone.utc).isoformat() if signal=='fresh' else '2000-01-01T00:00:00Z'
                with (directory/'manual-events.jsonl').open('a') as f:
                    f.write(json.dumps(dict(timestamp=when,runId=run,region=None,taskId=None,iteration=None,eventType='evidence_ready',details={}))+'\n')
        except Exception as e:failures.append(e)
    thread=threading.Thread(target=operator);thread.start()
    result=runner.run_one(conf,event_files=[source],run_id=run);thread.join(4)
    assert not failures
    combined=[json.loads(l) for l in (directory/'events.jsonl').read_text().splitlines()]
    assert any(e['eventType']=='iteration_started' and e['details']['sourceRunId']=='local' for e in combined)
    assert any('evidence_ready' in e for e in result['errors']) == (signal!='fresh')


def test_clean_confirmation_is_bound_to_reserved_run_prefix():
    from experiments.batch import confirmation
    now=datetime.now(timezone.utc).isoformat()
    record=dict(eventType='clean_start_confirmed',timestamp=now,operator='Kamel',setup='A',slotId='A-S1-1',
                runId='old-run',aHealthy=True,bExpected=True,queuesEmpty=True,oldDataAbsent=True,
                appVersion='v',topology={'A':4,'B':0,'maxInstances':4},slowDownMs=20000)
    with pytest.raises(ValueError):confirmation([record],'clean_start_confirmed',now,setup='A',slot='A-S1-1',
        expected_version='v',topology=record['topology'],slow_ms=20000,expected_run_id='new-run')


@pytest.mark.parametrize('active',[0,1])
def test_completed_historical_rows_do_not_require_reset(tmp_path,monkeypatch,active):
    import experiments.run_experiment as runner
    now=datetime.now(timezone.utc).isoformat();run='new-run'
    conf=load_config(ROOT/'experiments/local.yaml',service_url='http://example.invalid',output_dir=str(tmp_path/'runs'))
    topology={'A':2,'B':1,'maxInstances':4}
    conf.update(setup='C',expected_app_version='v',expected_topology=topology,preflight_requested_at=now,
        operator_preflight=dict(eventType='clean_start_confirmed',timestamp=now,operator='Kamel',setup='C',runId=run,
           aHealthy=True,bExpected=True,queuesEmpty=True,oldDataAbsent=True,appVersion='v',topology=topology,slowDownMs=20000))
    posts=[]
    def request(base,path,**kw):
        if kw.get('method')=='POST':posts.append(path);raise RuntimeError('fixture stops before submission')
        if path=='/status':return dict(counts=dict(NEW=active,RUNNING=0,DONE=99,FAILED=0))
        return dict(ok=True,region='us-east-1',appVersion='v',setup='C',worker=dict(running=True),recovery=dict(ok=True))
    monkeypatch.setattr(runner,'request_json',request)
    runner.run_one(conf,run_id=run)
    assert bool(posts)==(active==0)


def test_dataset_contents_are_part_of_frozen_signature(tmp_path):
    grid=load_grid(ROOT/'experiments/t47-grid.yaml');dataset=tmp_path/'a.jsonl'
    dataset.write_text(Path(grid['datasets']['A']['S1']).read_text());grid['datasets']['A']['S1']=str(dataset)
    conf=load_config(ROOT/'experiments/local.yaml');run_grid(grid,conf,tmp_path/'plan',plan=True)
    dataset.write_text(dataset.read_text()+'\n')
    with pytest.raises(ValueError,match='changed'):run_grid(grid,conf,tmp_path/'plan',plan=True,resume=True)


def test_export_retains_plain_errors_but_flags_truncated_structured_events(tmp_path):
    path=tmp_path/'manifest.json';path.write_text(json.dumps(dict(runId='r',taskIds=['r-t'])))
    def pages(region,*args):
        return [dict(events=[dict(eventId='error',message='LeaseHeld for r-t'),
            dict(eventId='broken',message='{"eventType":"tool_completed","taskId":"r-t"'),
            dict(eventId='valid',message=json.dumps(event(region=region)))])]
    result=export(path,tmp_path/'out','2026-11-26T20:44:00Z','2026-11-26T20:46:00Z',pages)
    assert len(result['issues'])==2 and all('unparseable' in x for x in result['issues'])
    assert len((tmp_path/'out/worker-a.jsonl').read_text().splitlines())==1
    assert 'LeaseHeld' in (tmp_path/'out/raw-a-0000.json').read_text()


def test_aws_opt_in_uses_both_paginators_with_bounded_window_and_no_real_sdk_calls(tmp_path,monkeypatch):
    import sys
    from types import SimpleNamespace
    path=tmp_path/'manifest.json';path.write_text(json.dumps(dict(runId='r',taskIds=['r-t'])))
    calls=[];clients=[]
    class Paginator:
        def __init__(self,region):self.region=region
        def paginate(self,**kwargs):
            calls.append((self.region,kwargs))
            yield dict(events=[dict(eventId='one',message=json.dumps(event(region=self.region)))])
    class Client:
        def __init__(self,region):self.region=region
        def get_paginator(self,name):
            assert name=='filter_log_events'
            return Paginator(self.region)
    def client(service,region_name,config):
        assert service=='logs';clients.append(region_name)
        return Client(region_name)
    monkeypatch.setitem(sys.modules,'boto3',SimpleNamespace(client=client))
    assert main(['--manifest',str(path),'--start','2026-11-26T20:44:00Z','--end','2026-11-26T20:46:00Z',
                 '--output',str(tmp_path/'out'),'--aws','--passes','3','--settle-seconds','0'])==0
    assert clients==['us-east-1','us-west-2'] and len(calls)==6
    assert {c['logGroupName'] for _,c in calls}=={'agent-service-use1','agent-service-usw2'}
    assert all(c['startTime']<c['endTime'] and set(c)=={'logGroupName','startTime','endTime'} for _,c in calls)
