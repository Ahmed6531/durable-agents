"""T35 tests: all HTTP and commands are loopback, fake executables or synthetic."""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from experiments.config import load_config
from experiments.metrics import read_probes
from experiments.orchestration import EventCollector, Scripts, duplicate_evidence, timeline, utc
from experiments.run_experiment import request_json, run_one

ROOT = Path(__file__).resolve().parents[1]


def config(tmp_path, **changes):
    result = load_config(ROOT / 'experiments/local.yaml', output_dir=str(tmp_path / 'runs'))
    result.update(task_timeout_seconds=5, script_timeout_seconds=2, cleanup_timeout_seconds=0.2, s0_cache_seconds=0.01)
    result.update(changes)
    return result


def read(output, name):
    return json.loads((Path(output) / name).read_text())


def append(path, record):
    with Path(path).open('a') as stream:
        stream.write(json.dumps(record) + '\n')
        stream.flush()


def until(predicate, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = predicate()
        if result:
            return result
        time.sleep(0.005)
    raise AssertionError('test operator timed out')


def test_legacy_script_events_and_worker_run_correlation(tmp_path):
    collector = EventCollector('run', ['run-t1'], tmp_path, {'A':'a','B':'b'})
    path = tmp_path / 'raw.jsonl'
    records = [dict(ts=10, event='failure_injection_started', failureId='f', runId='', region='a'),
               dict(ts=12, event='failure_injected', failureId='f', affectedRegions='a', region='a'),
               dict(ts=13, event='standby_healthy', secondsToHealthy='2', instances='1'),
               dict(ts=14, event='tool_started', runId='ec2-process-run', taskId='run-t1', iteration=1, details={'key':'k','attemptId':'a'}),
               dict(ts=15, event='tool_started', runId='run', taskId='someone-else', iteration=1, details={}),
               dict(ts=16, event='cost_recorded', runId='unrelated', details={})]
    for record in records:
        append(path, record)
    collector.poll([path], scoped_paths=[path]); collector.poll([path], scoped_paths=[path])
    assert not collector.issues and len(collector.events) == 4
    assert collector.events[1]['details']['affectedRegions'] == ['a']
    assert collector.events[2]['details']['secondsToHealthy'] == 2
    assert collector.events[3]['runId'] == 'run'
    assert collector.events[3]['details']['sourceRunId'] == 'ec2-process-run'
    failure = collector.failures(['run-t1'])[0]
    assert datetime.fromisoformat(failure['timestamp']).timestamp() == 12
    assert datetime.fromisoformat(failure['details']['probeWindowStart']).timestamp() == 10
    assert failure['details']['affectedTaskIds'] == ['run-t1']
    # Original confirmation remains at its original timestamp in source-normalized evidence.
    assert datetime.fromisoformat(collector.events[1]['timestamp']).timestamp() == 12


def test_s0_crash_event_uses_unique_task_join_not_laptop_run_id(tmp_path):
    collector = EventCollector('run', ['run-t'], tmp_path, {})
    collector.add(dict(timestamp=utc(), eventType='failure_injected', runId='local', taskId='run-t', iteration=2,
                       details={'mechanism':'crash_point','crashPoint':'after_tool'}), 'worker')
    failure = collector.failures(['run-t'])[0]
    assert failure['details']['affectedTaskIds'] == ['run-t']
    assert failure['details']['failureId'].startswith('s0-run-t-')
    assert failure['runId'] == 'run'


def test_partial_jsonl_truncation_and_bad_records_are_honest(tmp_path):
    collector = EventCollector('run', [], tmp_path, {})
    path = tmp_path / 'raw.jsonl'
    path.write_text('{"ts":1,"event":"standby_start_requested"}')
    collector.poll([path]); assert not collector.events and not collector.issues
    with path.open('a') as f:
        f.write('\nnot JSON\n')
    collector.poll([path], scoped_paths=[path]); assert len(collector.events) == 1 and collector.issues
    path.write_text('')
    collector.poll([path]); assert any('truncated' in x for x in collector.issues)
    collector.poll([tmp_path / 'missing'], final=True)
    assert any('not found' in x for x in collector.issues)


def test_duplicate_lower_bounds_do_not_count_repeated_snapshots_as_effects():
    row = dict(taskId='run-t', key='k')
    snapshots = [dict(items=[row]), dict(items=[row]), dict(items=[row, dict(row, region='b')])]
    events = [dict(eventType='tool_started',details={'key':'k','attemptId':a}) for a in ['one','one','two']]
    evidence = duplicate_evidence(snapshots, events, {'run-t'})
    assert evidence['observedDuplicateOutboxRows'] == 1
    assert evidence['loggedDuplicateAttempts'] == 1
    assert evidence['confirmedDuplicatePhysicalEffects'] is None
    assert not evidence['coverageComplete']
    assert duplicate_evidence([], [], {'run-t'})['observedDuplicateOutboxRows'] is None


@pytest.fixture
def fake_aws(tmp_path, monkeypatch):
    """Actual shell scripts, but AWS and curl are disposable local fakes."""
    binary = tmp_path / 'bin'; binary.mkdir()
    calls = tmp_path / 'aws-calls.jsonl'
    aws = binary / 'aws'
    aws.write_text('#!' + sys.executable + '\n' + '''
import json,os,sys,urllib.request
args=sys.argv[1:]
with open(os.environ['FAKE_CALLS'],'a') as f:f.write(json.dumps(args)+'\\n')
if 'describe-security-groups' in args:
 print('sg-block' if any('blocked' in a for a in args) else 'sg-normal')
elif 'describe-load-balancers' in args:
 print('fake-alb')
elif 'describe-target-groups' in args:
 print('fake-tg')
elif 'describe-target-health' in args:
 print('2')  # restore_region.sh waits for all n targets; A's default is 2
elif 'set-security-groups' in args and 'sg-block' in args and os.environ.get('FAKE_API'):
 req=urllib.request.Request(os.environ['FAKE_API']+'/__simulation__/failure',data=b'{"scenario":"S1"}',headers={'Content-Type':'application/json'})
 urllib.request.urlopen(req,timeout=1).close()
if os.environ.get('FAKE_RESTORE_FAIL') and 'put-parameter' in args and '/agents/slow-down-ms' in args:
 sys.exit(7)
''')
    aws.chmod(0o755)
    curl = binary / 'curl'; curl.write_text('#!/bin/sh\nexit 1\n'); curl.chmod(0o755)
    monkeypatch.setenv('PATH', str(binary) + os.pathsep + os.environ['PATH'])
    import experiments.run_experiment as runner
    original_request = runner.request_json
    def fake_health(base, path, **kwargs):
        if path == '/region-health' and calls.exists():
            records = [json.loads(line) for line in calls.read_text().splitlines()]
            restored = any('/agents/slow-down-ms' in record and 'put-parameter' in record for record in records)
            if restored:
                return {'ok':True,'region':'us-east-1','worker':{'running':True},'recovery':{'ok':True}}
        return original_request(base, path, **kwargs)
    monkeypatch.setattr(runner, 'request_json', fake_health)
    monkeypatch.setenv('FAKE_CALLS', str(calls))
    monkeypatch.delenv('DRY_RUN', raising=False)
    return calls


def test_s1_authorized_scripts_use_real_repository_order_with_fake_aws(api_server, tmp_path, monkeypatch, fake_aws):
    monkeypatch.setenv('FAKE_API', api_server.url)
    result = run_one(config(tmp_path, service_url=api_server.url), failure_mode='scripts',
                     execute_scripts=True, allow_aws_changes=True, operator='Kamel')
    assert result['valid'], result['errors']
    assert result['simulation'] and result['cleanupConfirmed']
    jobs = read(result['output'], 'scripts.json')
    assert [j['name'] for j in jobs] == ['fail_region','start_standby','restore_region','restore_region']
    assert jobs[2]['command'][-1:] == ['A'] and jobs[3]['command'][-2:] == ['B','0']  # A: default count
    assert all(j['returncode'] == 0 for j in jobs)
    artifact = read(result['output'], 'metrics.json')['runs'][result['runId']]['metrics']
    assert artifact['failover_time_seconds']['value']
    assert artifact['duplicate_executions']['value']['side_effects'] is None
    assert read(result['output'], 'timeline.json')
    assert Path(jobs[0]['stderr']).exists()


def test_dry_run_invokes_only_fake_describes_and_never_submits_tasks(api_server, tmp_path, monkeypatch, fake_aws):
    monkeypatch.setenv('DRY_RUN', '1')
    result = run_one(config(tmp_path, service_url=api_server.url), failure_mode='scripts', execute_scripts=True)
    assert result['dryRun'] and not result['valid'] and not api_server.tasks
    assert not (Path(result['output']) / 'probe.csv').exists()
    calls = [json.loads(line) for line in fake_aws.read_text().splitlines()]
    assert calls and all(any('describe-' in arg for arg in call) for call in calls)
    assert read(result['output'], 'tasks.json') == {}


def test_failed_restore_a_keeps_b_available(api_server, tmp_path, monkeypatch, fake_aws):
    monkeypatch.setenv('FAKE_API', api_server.url)
    monkeypatch.setenv('FAKE_RESTORE_FAIL', '1')
    result = run_one(config(tmp_path, service_url=api_server.url), failure_mode='scripts',
                     execute_scripts=True, allow_aws_changes=True, operator='Kamel')
    assert not result['valid'] and not result['cleanupConfirmed']
    jobs = read(result['output'], 'scripts.json')
    assert len(jobs) == 3 and jobs[-1]['returncode'] == 7
    assert any('B intentionally left' in e for e in result['errors'])


def test_script_start_error_and_timeout_are_retained(tmp_path):
    scripts = Scripts(tmp_path, 'run', 'S1', timeout=0.01)
    # A fixed script with invalid arguments must fail and retain stderr/exit status.
    job = scripts.start('fail_region', ['INVALID'])
    # Argument diagnostics and deadline expiry are separate cases, not a 10 ms startup race.
    job['process'].wait(timeout=2)
    assert not scripts.wait(job) and job['returncode'] != 0
    assert Path(job['stderr']).read_text()
    with pytest.raises(ValueError):
        scripts.start('arbitrary-command', [])
    sleeper = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(10)'], start_new_session=True)
    job = dict(name='fake', process=sleeper, started=time.monotonic()-1, returncode=None, timedOut=False)
    scripts.jobs.append(job)
    scripts.poll()
    assert job['timedOut'] and job['returncode'] is not None


def test_manual_s1_default_coordinates_without_any_command_execution(api_server, tmp_path, monkeypatch):
    monkeypatch.setattr(Scripts, 'start', lambda *a, **k: pytest.fail('manual mode executed a command'))
    failures = []
    def operator():
        try:
            plan_path = until(lambda: next((tmp_path / 'runs').glob('*/coordination.json'), None))
            plan = until(lambda: read(plan_path.parent, 'coordination.json') if read(plan_path.parent, 'coordination.json')['ready'] else None)
            path = Path(plan['eventsFile'])
            append(path, dict(ts=time.time(),event='failure_injection_started',failureId='manual-failure'))
            request_json(api_server.url, '/__simulation__/failure', method='POST', data={'scenario':'S1'})
            append(path, dict(ts=time.time(),event='failure_injected',failureId='manual-failure'))
            until(lambda: 'cleanup_requested' in (plan_path.parent / 'client-events.jsonl').read_text())
            append(path, dict(ts=time.time(),event='cleanup_confirmed'))
        except Exception as exc:
            failures.append(exc)
    thread=threading.Thread(target=operator);thread.start()
    result=run_one(config(tmp_path,service_url=api_server.url))
    thread.join(5)
    assert not thread.is_alive() and not failures
    assert result['valid'] and result['cleanupConfirmed'], result['errors']
    assert not read(result['output'], 'scripts.json')


@pytest.mark.parametrize('reported_point', ['after_tool', 'before_intent'])
def test_s0_script_mode_arms_target_and_requires_worker_crash_evidence(api_server,tmp_path,monkeypatch,fake_aws,reported_point):
    conf=config(tmp_path,service_url=api_server.url,scenario='S0')
    conf['failure'].update(trigger='crash_point',crash_point='after_tool',iteration=2)
    failures=[]
    def worker():
        try:
            until(lambda: bool(api_server.tasks))
            task_id=next(iter(api_server.tasks))
            until(lambda: api_server.snapshot(api_server.tasks[task_id])['status']=='RUNNING')
            run_dir=until(lambda: next((tmp_path/'runs').glob('*/task-manifest.json'),None)).parent
            append(run_dir/'manual-events.jsonl',dict(ts=time.time(),event='failure_injected',runId='ec2-process',
                 taskId=task_id,iteration=2,details={'mechanism':'crash_point','crashPoint':reported_point}))
        except Exception as exc:failures.append(exc)
    thread=threading.Thread(target=worker);thread.start()
    result=run_one(conf,failure_mode='scripts',execute_scripts=True,allow_aws_changes=True,operator='Mazen')
    thread.join(5)
    assert not failures and not thread.is_alive()
    if reported_point != 'after_tool':
        assert not result['valid'] and any('matching the targeted S0' in e for e in result['errors'])
        return
    assert result['valid'] and result['simulation'],result['errors']
    jobs=read(result['output'],'scripts.json')
    assert [j['name'] for j in jobs]==['s0_arm','s0_reset']
    assert jobs[0]['command'][-1].startswith('after_tool:'+result['runId'])
    assert jobs[-1]['command'][-1]=='none'
    metrics=read(result['output'],'metrics.json')['runs'][result['runId']]['metrics']
    assert all(v['status']=='not_applicable' for v in metrics['failover_time_seconds']['value'].values())
    assert metrics['task_recovery_seconds']['value']


@pytest.mark.parametrize('scenario',['S0','S1'])
def test_local_complete_runs_are_unique_and_explicitly_synthetic(tmp_path,scenario):
    first=run_one(config(tmp_path,scenario=scenario),local=True)
    second=run_one(config(tmp_path,scenario=scenario),local=True)
    assert first['valid'] and second['valid'] and first['simulation'] and second['simulation']
    a=read(first['output'],'task-manifest.json')['taskIds'];b=read(second['output'],'task-manifest.json')['taskIds']
    assert not set(a)&set(b)
    assert all(x.startswith(first['runId']) for x in a)
    assert read(first['output'],'duplicate-evidence.json')['confirmedDuplicatePhysicalEffects'] is None


def test_transient_get_failures_are_retried_until_recovery(api_server,tmp_path):
    from experiments.local_api import Handler
    class Flaky(Handler):
        failures=0
        def do_GET(self):
            if self.path.startswith('/tasks/') and self.failures < 2:
                type(self).failures += 1
                self.reply(503,{'error':'temporary restart'})
            else:super().do_GET()
    api_server.RequestHandlerClass=Flaky
    conf=config(tmp_path,service_url=api_server.url);conf['failure']['trigger']='none'
    result=run_one(conf)
    assert result['valid'],result['errors']
    assert len([e for e in read(result['output'],'api-errors.json') if '/tasks/' in e['path']])==2


@pytest.mark.parametrize('kwargs',[
    {'failure_mode':'scripts'},
    {'failure_mode':'scripts','execute_scripts':True},
    {'failure_mode':'scripts','execute_scripts':True,'allow_aws_changes':True,'operator':'MI'},
    {'dry_run':True},
])
def test_mutation_modes_fail_before_any_artifact_or_api_call(tmp_path,kwargs):
    with pytest.raises(ValueError):run_one(config(tmp_path),**kwargs)
    assert not (tmp_path/'runs').exists()


def test_preexisting_manual_log_cannot_be_reused(tmp_path):
    path=tmp_path/'old.jsonl';path.write_text('{"event":"cleanup_confirmed"}\n')
    with pytest.raises(ValueError,match='empty and unique'):
        run_one(config(tmp_path),manual_events=path)


def test_expected_deployment_version_checked_before_submission(api_server,tmp_path):
    conf=config(tmp_path,service_url=api_server.url,expected_app_version='required-release')
    conf['failure']['trigger']='none'
    result=run_one(conf)
    assert not result['valid'] and not api_server.tasks
    assert any('appVersion' in e for e in result['errors'])


@pytest.mark.parametrize('setup', ['A', 'B'])
def test_actual_fastapi_s0_with_in_memory_crash_recovery_and_existing_t34_check(tmp_path,monkeypatch,fake_aws,setup):
    """Actual loop/lease/recovery code, accelerated local lease; no process/EC2 death."""
    from test_dashboard import fastapi_server
    from agent.loop import LocalToolClient, SimulatedCrash, run_iteration
    from scripts.crash_test import check
    from service.app import create_app
    from service.queue import LocalQueue
    from state import InMemoryStore
    monkeypatch.setenv('MODEL_MODE','stub')
    monkeypatch.setenv('SETUP',setup)
    monkeypatch.setenv('TOOL_CLIENT','local')
    monkeypatch.setenv('RUN_ID','worker-process-id')
    worker_log=tmp_path/'worker.jsonl';worker_log.touch()
    monkeypatch.setenv('EVENT_LOG_PATH',str(worker_log))
    monkeypatch.setenv('RECOVERY_INTERVAL_SECONDS','0.03')
    monkeypatch.setenv('RECOVERY_QUIET_MS','20')
    state=InMemoryStore(lease_ms=200,takeover_margin_ms=0,cross_region_margin_ms=0)
    tools=LocalToolClient(state);crashed=[]
    def step(task,i,session):
        time.sleep(0.02)
        point=(f"after_tool:{task['taskId']}:2" if setup=='A' else 'after_tool') if not crashed and (setup=='A' or i==2) else None
        try:return run_iteration(task,i,session,tools,crash_point=point,setup=setup)
        except SimulatedCrash:
            crashed.append(task['taskId'])
            session.closed=True  # simulate abrupt loss: leave the lease for RecoveryJob
            raise
    app=create_app(store=state,queue=LocalQueue(visibility_timeout=5),session_step=step)
    ticket=json.loads((ROOT/'data/tickets-v0.jsonl').read_text().splitlines()[0])
    dataset=tmp_path/'ticket.jsonl';dataset.write_text(json.dumps(ticket)+'\n')
    conf=config(tmp_path,scenario='S0',dataset=str(dataset),setup=setup)
    conf['failure'].update(trigger='crash_point',crash_point='after_tool',iteration=2)
    with fastapi_server(app) as base:
        conf['service_url']=base
        result=run_one(conf,failure_mode='scripts',execute_scripts=True,allow_aws_changes=True,
                       operator='Local-test-fixture',event_files=[worker_log])
    assert result['valid'],result['errors']
    assert len(crashed)==1
    if setup=='B':
        assert all(check(state,crashed[0],ticket['expectedOutcome']).values())
    else:
        from agent.outcome import actual_outcome
        assert actual_outcome(state,crashed[0])==ticket['expectedOutcome']
        assert state.get_intent(crashed[0],0) is None
    assert result['environment']=='local_service' and not result['awsVerified']
    metrics=read(result['output'],'metrics.json')['runs'][result['runId']]['metrics']
    assert metrics['completion_percent']['value']['correct_percent']==100
    evidence=read(result['output'],'duplicate-evidence.json')
    assert evidence['observedDuplicateOutboxRows']==0
    assert evidence['loggedDuplicateAttempts']==(3 if setup=='A' else 1)
    assert evidence['confirmedDuplicatePhysicalEffects'] is None
    assert metrics['duplicate_executions']['value']['side_effects'] is None
    combined=[json.loads(line) for line in (Path(result['output'])/'events.jsonl').read_text().splitlines()]
    resumed=[e for e in combined if e['eventType']=='task_resumed']
    if hasattr(app.state.worker, '_resumed'):
        # PR #108 is tested in an isolated checkout; main has no resume producer yet.
        assert len(resumed)==1 and resumed[0]['details']['failureCorrelation']=='inferred_task_region_window'
        assert resumed[0]['details']['failureId'] and resumed[0]['iteration']==(0 if setup=='A' else 2)
        raw=[json.loads(line) for line in (Path(result['output'])/'normalized-events.jsonl').read_text().splitlines()]
        assert next(e for e in raw if e['eventType']=='task_resumed')['details']['failureId'] is None
        import copy
        from experiments.metrics import calculate
        audited=copy.deepcopy(combined)
        # This fixture captures every iteration locally; production coverage stays unset.
        next(e for e in audited if e['eventType']=='run_finished')['details']['auditCoverage']['iterations']=True
        work=calculate(audited)['runs'][result['runId']]['metrics']['work_lost']['value']
        assert work['iterations']==(3 if setup=='A' else 1)
        assert work['seconds'] is not None
    else:
        assert not resumed


def test_interruption_after_script_launch_runs_cleanup(api_server,tmp_path,monkeypatch,fake_aws):
    import experiments.run_experiment as runner
    monkeypatch.setenv('FAKE_API',api_server.url)
    original=runner.request_json
    interrupted=[]
    def request(base,path,**kwargs):
        jobs=list((tmp_path/'runs').glob('*/scripts.json'))
        if path=='/status' and jobs and not interrupted and any(j['name']=='fail_region' for j in read(jobs[0].parent,'scripts.json')):
            interrupted.append(True)
            raise KeyboardInterrupt
        return original(base,path,**kwargs)
    monkeypatch.setattr(runner,'request_json',request)
    result=runner.run_one(config(tmp_path,service_url=api_server.url),failure_mode='scripts',
                          execute_scripts=True,allow_aws_changes=True,operator='Kamel')
    assert not result['valid'] and 'interrupted' in result['errors']
    jobs=read(result['output'],'scripts.json')
    assert [j['command'][2:] for j in jobs if j['name']=='restore_region']==[['A'],['B','0']]
    assert all(j['returncode'] is not None for j in jobs)


def test_unconfirmed_manual_cleanup_is_not_success(api_server,tmp_path):
    failures=[]
    def operator():
        try:
            plan_path=until(lambda:next((tmp_path/'runs').glob('*/coordination.json'),None))
            plan=until(lambda:read(plan_path.parent,'coordination.json') if read(plan_path.parent,'coordination.json')['ready'] else None)
            for kind in ('failure_injection_started','failure_injected'):
                append(plan['eventsFile'],dict(ts=time.time(),event=kind,failureId='f'))
                if kind=='failure_injection_started':request_json(api_server.url,'/__simulation__/failure',method='POST',data={'scenario':'S1'})
        except Exception as exc:failures.append(exc)
    thread=threading.Thread(target=operator);thread.start()
    result=run_one(config(tmp_path,service_url=api_server.url,cleanup_timeout_seconds=0.03))
    thread.join(5)
    assert not failures and not result['valid'] and not result['cleanupConfirmed']
    assert any('cleanup not confirmed' in e for e in result['errors'])


def test_unscoped_global_records_in_shared_logs_are_not_correlated(tmp_path):
    collector=EventCollector('run',['run-t'],tmp_path,{})
    collector.add(dict(ts=1,event='failure_injected',failureId='someone-elses-failure'),'shared')
    assert not collector.events
    collector.add(dict(ts=2,event='operation_finished',runId='run',exitStatus='0'),'operator',scoped=True)
    assert collector.events[0]['details']['exitStatus']==0


def test_timeline_excludes_pre_failure_outage_from_failover_markers():
    rows=[dict(timestamp=f'2026-11-24T00:00:0{i}+00:00',completedAt=f'2026-11-24T00:00:0{i}+00:00',
               success='false' if i in (1,3) else 'true',region='b',error='timeout' if i in (1,3) else '') for i in range(1,5)]
    events=[dict(eventType='failure_injected',timestamp=rows[2]['timestamp'],details={'probeWindowStart':rows[2]['timestamp']})]
    result=timeline(rows,events,'b')
    assert next(r for r in result if r['kind']=='first_failed_probe')['timestamp']==rows[2]['timestamp']
    assert next(r for r in result if r['kind']=='first_successful_b')['timestamp']==rows[3]['completedAt']
    assert duplicate_evidence([{'items':[None]}],[],set())['observedDuplicateOutboxRows'] is None


def test_partial_duplicate_evidence_does_not_invent_zero_for_missing_keys():
    events=[dict(eventType='tool_started',details={'attemptId':'one'})]
    assert duplicate_evidence([{'items':[{'key':'k'}]}],events,{'t'})['loggedDuplicateAttempts'] is None
    assert duplicate_evidence([{'items':[{'key':'k'}]}],events,{'t'})['observedDuplicateOutboxRows'] is None
    effects=[dict(eventType='side_effect_applied',details={'key':'k','effectId':eid}) for eid in ['a','a','b']]
    assert duplicate_evidence([],effects,{'t'})['confirmedDuplicatePhysicalEffects']==1
    assert duplicate_evidence([],effects[:1],{'t'})['confirmedDuplicatePhysicalEffects'] is None


def test_external_raw_records_survive_source_truncation(tmp_path):
    output=tmp_path/'run';output.mkdir()
    source=tmp_path/'shared.jsonl'
    original=b'{"ts":1,"event":"standby_start_requested"}\n'
    source.write_bytes(original)
    collector=EventCollector('run',[],output,{})
    collector.poll([source],scoped_paths=[source])
    source.write_bytes(b'')
    collector.poll([source],final=True,scoped_paths=[source])
    assert (output/'raw-tail-0.jsonl').read_bytes()==original
    assert collector.issues and (output/'raw-source-map.json').exists()


def test_dry_run_coordination_plan_cannot_advertise_live_commands(api_server,tmp_path,monkeypatch,fake_aws):
    result=run_one(config(tmp_path,service_url=api_server.url),failure_mode='scripts',execute_scripts=True,dry_run=True)
    assert read(result['output'],'coordination.json')['environment']['DRY_RUN']=='1'
    assert result['errors']==['dry-run: no experiment performed']


def test_cleanup_confirmation_before_request_is_not_accepted(api_server,tmp_path):
    failures=[]
    def operator():
        try:
            plan_path=until(lambda:next((tmp_path/'runs').glob('*/coordination.json'),None))
            plan=until(lambda:read(plan_path.parent,'coordination.json') if read(plan_path.parent,'coordination.json')['ready'] else None)
            append(plan['eventsFile'],dict(ts=time.time(),event='cleanup_confirmed'))
            append(plan['eventsFile'],dict(ts=time.time(),event='failure_injection_started',failureId='f'))
            request_json(api_server.url,'/__simulation__/failure',method='POST',data={'scenario':'S1'})
            append(plan['eventsFile'],dict(ts=time.time(),event='failure_injected',failureId='f'))
        except Exception as exc:failures.append(exc)
    thread=threading.Thread(target=operator);thread.start()
    result=run_one(config(tmp_path,service_url=api_server.url,cleanup_timeout_seconds=0.03))
    thread.join(5)
    assert not failures and not result['valid'] and not result['cleanupConfirmed']
    assert any('cleanup not confirmed' in e for e in result['errors'])


def test_running_readiness_requires_current_successful_observations(tmp_path,monkeypatch):
    import experiments.run_experiment as runner
    counts={}
    def request(base,path,**kwargs):
        if path=='/health':return {'region':'us-east-1','simulation':True}
        if path=='/region-health':return {'appVersion':'test'}
        if path=='/status':return {'region':'us-east-1','counts':{}}
        if path=='/outbox':return {'count':0,'items':[]}
        if path=='/tasks':return {'taskId':kwargs['data']['taskId'],'status':'NEW'}
        tid=path.split('/')[-1];n=counts.get(tid,0)+1;counts[tid]=n
        if tid.endswith('local-01') and n==2:raise RuntimeError('temporary outage')
        status=('RUNNING' if tid.endswith('local-01') else 'NEW') if n==1 else 'RUNNING' if n==2 else 'DONE'
        return {'taskId':tid,'status':status,'ownerRegion':'us-east-1'}
    monkeypatch.setattr(runner,'request_json',request)
    conf=config(tmp_path,task_timeout_seconds=0.25,cleanup_timeout_seconds=0.01)
    conf['failure']['after_seconds']=0
    result=runner.run_one(conf)
    events=[json.loads(line) for line in (Path(result['output'])/'client-events.jsonl').read_text().splitlines()]
    assert not any(e['eventType']=='failure_ready' for e in events)


def test_unreadable_event_source_is_reported_without_bypassing_s0_cleanup(api_server,tmp_path,monkeypatch,fake_aws):
    conf=config(tmp_path,scenario='S0',service_url=api_server.url,task_timeout_seconds=1)
    conf['failure'].update(trigger='crash_point',crash_point='after_tool')
    result=run_one(conf,failure_mode='scripts',execute_scripts=True,allow_aws_changes=True,operator='Local-test',event_files=[tmp_path])
    assert not result['valid']
    jobs=read(result['output'],'scripts.json')
    assert [j['name'] for j in jobs]==['s0_arm','s0_reset']
    assert any('event collection' in e for e in result['errors'])


@pytest.mark.parametrize('record',[
    dict(ts=1,event='standby_start_requested',eventType='standby_healthy',details={}),
    dict(ts=1,event='operation_finished',exitStatus=0.5),
    dict(ts=1,event='standby_healthy',instances=0.5),
    dict(ts=1,event='standby_healthy',secondsToHealthy=-1),
    dict(ts=1,event='operation_finished',exitStatus=False),
])
def test_invalid_event_aliases_and_fractional_exit_status_are_rejected(tmp_path,record):
    collector=EventCollector('run',[],tmp_path,{})
    with pytest.raises(ValueError):collector.add(dict(record,runId='run'),'operator',scoped=True)


def test_domain_unavailable_past_deadline_is_censored_and_still_cleans_up(api_server,tmp_path,monkeypatch,fake_aws):
    from experiments.local_api import Handler
    class UnavailableAfterFailure(Handler):
        def do_GET(self):
            if self.server.fail_until:
                self.reply(503,{'region':self.server.region,'simulation':True})
            else:super().do_GET()
    api_server.RequestHandlerClass=UnavailableAfterFailure
    monkeypatch.setenv('FAKE_API',api_server.url)
    started=time.monotonic()
    # 3 s run deadline and 5 s per script: fail_region.sh calls the fake aws (a Python process)
    # about 7 times, including the two failure-ID writes, which took over 1 s on macOS.
    result=run_one(config(tmp_path,service_url=api_server.url,task_timeout_seconds=3,script_timeout_seconds=5),
                   failure_mode='scripts',execute_scripts=True,allow_aws_changes=True,operator='Kamel')
    assert time.monotonic()-started < 10
    assert not result['valid'] and result['cleanupConfirmed']
    assert any('successful B response' in e for e in result['errors'])
    jobs=read(result['output'],'scripts.json')
    assert [j['name'] for j in jobs][-2:]==['restore_region','restore_region']
    assert all(j['returncode']==0 for j in jobs)
    metric=read(result['output'],'metrics.json')['runs'][result['runId']]['metrics']['failover_time_seconds']
    assert metric['value'] and all(m['status']=='censored' and m['lower_bound_seconds']>0 for m in metric['value'].values())
    assert not any(e['kind']=='first_successful_b' for e in read(result['output'],'timeline.json'))


def test_conflicting_failure_start_cannot_overwrite_the_original_window(tmp_path):
    collector=EventCollector('run',[],tmp_path,{})
    collector.add(dict(ts=1,event='failure_injection_started',failureId='f',runId='run'),'operator')
    with pytest.raises(ValueError,match='conflicting failure start'):
        collector.add(dict(ts=2,event='failure_injection_started',failureId='f',runId='run'),'operator')
    assert datetime.fromisoformat(collector.starts['f']['timestamp']).timestamp()==1


def test_manual_failure_after_all_tasks_finish_is_not_valid_recovery_evidence(api_server,tmp_path):
    failures=[]
    def operator():
        try:
            plan_path=until(lambda:next((tmp_path/'runs').glob('*/coordination.json'),None))
            plan=until(lambda:read(plan_path.parent,'coordination.json') if read(plan_path.parent,'coordination.json')['ready'] else None)
            client=plan_path.parent/'client-events.jsonl'
            until(lambda:len([json.loads(line) for line in client.read_text().splitlines() if '"eventType": "task_done"' in line])==2)
            append(plan['eventsFile'],dict(ts=time.time(),event='failure_injection_started',failureId='late'))
            request_json(api_server.url,'/__simulation__/failure',method='POST',data={'scenario':'S1'})
            append(plan['eventsFile'],dict(ts=time.time(),event='failure_injected',failureId='late'))
            until(lambda:'cleanup_requested' in client.read_text())
            append(plan['eventsFile'],dict(ts=time.time(),event='cleanup_confirmed'))
        except Exception as exc:failures.append(exc)
    thread=threading.Thread(target=operator);thread.start()
    result=run_one(config(tmp_path,service_url=api_server.url))
    thread.join(5)
    assert not failures and not result['valid']
    assert any('after all accepted tasks' in e for e in result['errors'])


@pytest.mark.parametrize('healthy', [True,False])
def test_cleanup_waits_for_domain_a_before_stopping_b(api_server,tmp_path,monkeypatch,fake_aws,healthy):
    import experiments.run_experiment as runner
    original=runner.request_json;observations=[]
    monkeypatch.setenv('FAKE_API',api_server.url)
    def request(base,path,**kwargs):
        calls=[json.loads(line) for line in fake_aws.read_text().splitlines()] if fake_aws.exists() else []
        if path=='/region-health' and any('/agents/slow-down-ms' in call for call in calls):
            jobs=read(next((tmp_path/'runs').glob('*/scripts.json')).parent,'scripts.json')
            assert len([j for j in jobs if j['name']=='restore_region'])==1
            observations.append(True)
            if healthy and len(observations)==2:
                return {'region':'us-east-1','ok':True,'worker':None,'recovery':{'ok':True}}
            return {'region':'us-east-1' if healthy and len(observations)>=3 else 'us-west-2',
                    'ok':True,'worker':{'running':True},'recovery':{'ok':True}}
        return original(base,path,**kwargs)
    monkeypatch.setattr(runner,'request_json',request)
    result=run_one(config(tmp_path,service_url=api_server.url,cleanup_timeout_seconds=0.12),
                   failure_mode='scripts',execute_scripts=True,allow_aws_changes=True,operator='Kamel')
    jobs=read(result['output'],'scripts.json')
    assert bool(result['cleanupConfirmed']) is healthy
    assert len([j for j in jobs if j['name']=='restore_region'])==(2 if healthy else 1)
    assert observations
    assert jobs[2]['command'][2:]==['A']


def test_restoration_uses_script_default_instance_count(api_server,tmp_path,monkeypatch,fake_aws):
    import experiments.orchestration as orchestration
    import shutil
    root=tmp_path/'repository';(root/'scripts').mkdir(parents=True)
    for name in ('_region','fail_region','start_standby','restore_region'):
        text=(ROOT/'scripts'/f'{name}.sh').read_text()
        if name=='restore_region':text=text.replace('DEFAULT=1;', 'DEFAULT=2;')
        (root/'scripts'/f'{name}.sh').write_text(text)
    monkeypatch.setattr(orchestration,'ROOT',root)
    monkeypatch.setenv('FAKE_API',api_server.url)
    result=run_one(config(tmp_path,service_url=api_server.url),failure_mode='scripts',execute_scripts=True,
                   allow_aws_changes=True,operator='Kamel')
    assert result['valid'],result['errors']
    calls=[json.loads(line) for line in fake_aws.read_text().splitlines()]
    restore=[c for c in calls if 'update-auto-scaling-group' in c and 'agent-asg-use1' in c and '--desired-capacity' in c]
    assert restore[-1][restore[-1].index('--desired-capacity')+1]=='2'


@pytest.mark.parametrize('setup,owner,partial', [('A','us-east-1',True),('B','us-west-2',False),('C',None,False)])
def test_s1_requires_all_tasks_running_in_a_even_with_lower_minimum(tmp_path,monkeypatch,setup,owner,partial):
    import experiments.run_experiment as runner
    def request(base,path,**kwargs):
        if path=='/health':return {'region':'us-east-1','simulation':True}
        if path=='/region-health':return {'appVersion':'test'}
        if path=='/status':return {'region':'us-east-1','counts':{}}
        if path=='/outbox':return {'count':0,'items':[]}
        if path=='/tasks':return {'taskId':kwargs['data']['taskId'],'status':'NEW'}
        tid=path.split('/')[-1]
        return {'taskId':tid,'status':'NEW' if partial and tid.endswith('local-02') else 'RUNNING','ownerRegion':owner}
    monkeypatch.setattr(runner,'request_json',request)
    conf=config(tmp_path,setup=setup,minimum_running=1,task_timeout_seconds=0.15,cleanup_timeout_seconds=0.01)
    conf['failure']['after_seconds']=0
    result=runner.run_one(conf)
    events=[json.loads(line) for line in (Path(result['output'])/'client-events.jsonl').read_text().splitlines()]
    assert not result['valid']
    assert not any(e['eventType']=='failure_ready' for e in events)
    assert read(result['output'],'coordination.json')['ready'] is False
