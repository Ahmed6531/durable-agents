"""S0–S3 HTTP experiments. Live failures default to manual operator coordination."""
import argparse
import contextlib
import hashlib
import json
import signal
import subprocess
import sys
import threading
import time
import uuid
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.events import log_event
from experiments.config import load_config, s1_pacing
from experiments.local_api import LocalAPI
from experiments.metrics import calculate, correlate_recoveries, canonical, read_events, read_json, read_probes, timestamp, write_results
from experiments.probe import health_url

ROOT = Path(__file__).resolve().parents[1]


def request_json(base, path, *, method="GET", data=None, timeout=2):
    health_url(base)
    body = json.dumps(data, allow_nan=False).encode("utf-8") if data is not None else None
    request = Request(base.rstrip("/") + path, data=body, method=method,
                      headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(1_048_577)
            if len(raw) > 1_048_576 or getattr(response, "length", 0):
                raise ValueError("oversized or incomplete API response")
            payload = read_json(raw)
            if not isinstance(payload, dict):
                raise ValueError("API response must be an object")
            return payload
    except (HTTPError, URLError, OSError, HTTPException, ValueError, RecursionError) as exc:
        raise RuntimeError(f"{method} {path}: {exc}") from exc


def stop_probe(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)


def load_dataset(path):
    data = Path(path).read_bytes()
    tickets = [read_json(line) for line in data.decode("utf-8").splitlines() if line.strip()]
    ids = set()
    for ticket in tickets:
        if not isinstance(ticket, dict) or any(not isinstance(ticket.get(k), str) or not ticket[k].strip() for k in ("taskId", "ticketText")):
            raise ValueError("dataset needs taskId and ticketText strings")
        if ticket["taskId"] in ids:
            raise ValueError("duplicate dataset taskId")
        ids.add(ticket["taskId"])
    if not tickets:
        raise ValueError("dataset is empty")
    return tickets, hashlib.sha256(data).hexdigest()


def run_one(config, *, local=False, event_files=(), cost_file=None, repetition=0,
            failure_mode='manual', execute_scripts=False, allow_aws_changes=False,
            operator=None, dry_run=False, manual_events=None, check_outcomes=False,
            cost_rates=None, run_id=None):
    from experiments.orchestration import EventCollector, Scripts, duplicate_evidence, timeline, utc
    import os
    import re
    import shutil

    tickets, dataset_hash = load_dataset(config['dataset'])
    failure = config['failure']
    pacing = s1_pacing(failure)
    inject = failure['trigger'] != 'none'
    if cost_rates is not None:
        from experiments.evidence import validate_cost_rates
        validate_cost_rates(cost_rates, config)
    if cost_rates is not None and cost_file:
        raise ValueError('use allocated cost rates OR imported cost events, never both')
    dry_run = dry_run or os.environ.get('DRY_RUN') == '1'
    if failure_mode not in ('manual', 'scripts'):
        raise ValueError('failure_mode must be manual or scripts')
    if inject and not local and config['scenario'] == 'S3' and failure.get('slow_seconds', 0) <= 0:
        raise ValueError('live S3 requires a positive slow_seconds observation window')
    if inject and config['scenario'] == 'S2' and config['setup'] == 'A':
        raise ValueError('S2/setup A is not applicable: no intermediate checkpoint exists')
    if not local and inject and ((config['scenario'] == 'S0' and failure['trigger'] != 'crash_point')
                                or (config['scenario'] in ('S1', 'S3') and failure['trigger'] != 'after_seconds')
                                or (config['scenario'] == 'S2' and failure['trigger'] != 'after_checkpoint')):
        raise ValueError('S0 requires crash_point, S1/S3 after_seconds, S2 after_checkpoint')
    if failure_mode == 'scripts' and (not execute_scripts or (not dry_run and not allow_aws_changes)):
        raise ValueError('script mode requires --execute-scripts and, unless dry-run, --allow-aws-changes')
    if failure_mode == 'scripts' and not dry_run and config['scenario'] != 'S0' and operator != 'Kamel':
        raise ValueError('only Kamel is authorized for live regional scripts (--operator Kamel)')
    if not local and inject and config['scenario'] != 'S0' and config['regions'] != {'A': 'us-east-1', 'B': 'us-west-2'}:
        raise ValueError('repository regional scripts fix A=us-east-1 and B=us-west-2; configuration must agree')
    if local and failure_mode != 'manual':
        raise ValueError('--local uses synthetic failures, never scripts')
    if dry_run and failure_mode != 'scripts':
        raise ValueError('dry-run requires explicitly enabled script mode')
    if failure_mode == 'scripts' and not dry_run and not operator:
        raise ValueError('script mode requires a named authorized operator')
    if local and config['model_mode'] != 'stub':
        raise ValueError('local simulation supports stub mode only; it does not call Bedrock')
    if any(not re.fullmatch(r'[A-Za-z0-9_-]+', t['taskId']) for t in tickets):
        raise ValueError('dataset taskIds must match the real service task ID syntax')
    if manual_events and Path(manual_events).exists() and Path(manual_events).stat().st_size:
        raise ValueError('manual event file must be empty and unique to this run')
    run_id = run_id or f"{config['scenario'].lower()}-{config['setup'].lower()}-{uuid.uuid4().hex[:12]}"
    if not isinstance(run_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', run_id):
        raise ValueError('run_id must contain only letters, digits, underscores or hyphens')
    tickets = [dict(t, sourceTaskId=t['taskId'], taskId=f"{run_id}-{t['taskId']}") for t in tickets]
    expected = {t['taskId']: t for t in tickets}
    output = Path(config['output_dir']) / run_id
    output.mkdir(parents=True, exist_ok=False)
    event_path = output / 'client-events.jsonl'
    def save(name, value):
        target = output / name
        temporary = target.with_suffix(target.suffix + '.tmp')
        temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        temporary.replace(target)
    def emit(event, task=None, region=None, **details):
        return log_event(run_id, region, task, None, event, jsonl_path=event_path, **details)
    try:
        revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        code_dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip())
    except (OSError, subprocess.CalledProcessError):
        revision, code_dirty = 'unknown', True
    saved_config = dict(config, simulation=local, repetition=repetition, runId=run_id,
                        datasetHash=dataset_hash, codeRevision=revision, codeDirty=code_dirty,
                        failureMode=failure_mode, operator=operator, dryRun=dry_run)
    save('config.json', saved_config)
    (output / 'dataset.jsonl').write_bytes(Path(config['dataset']).read_bytes())
    save('task-manifest.json', dict(runId=run_id, taskIds=list(expected), tickets=tickets))
    manual_path = Path(manual_events) if manual_events else output / 'manual-events.jsonl'
    manual_path.parent.mkdir(parents=True, exist_ok=True)
    manual_path.touch(exist_ok=True)
    (output / 'manual.stderr').touch()
    commands = {
        'S1': ['bash scripts/fail_region.sh A'] + (['bash scripts/start_standby.sh B 1'] if config['setup'] != 'C' else []),
        'cleanup': ['bash scripts/restore_region.sh A', 'Wait for healthy /region-health on the failover domain in us-east-1', f"bash scripts/restore_region.sh B {1 if config['setup'] == 'C' else 0}"],
        'slowDown': dict(region=config['regions']['A'], parameter='/agents/slow-down-ms', requiredMilliseconds=pacing,
                         instructions='Kamel verifies/sets this before S1; runner never changes it'),
        'S0': dict(parameter='/agents/crash-point', value=f"{failure.get('crash_point')}:{tickets[0]['taskId']}:{failure.get('iteration', 2)}",
                   reset='none', cacheSeconds=config.get('s0_cache_seconds', 6)),
        'S2': dict(minimumIteration=failure.get('iteration', 2), freezeMilliseconds=300000,
                   instructions='After readiness, observe a new checkpoint; Kamel paces/freezes A and fails it. HTTP polling is approximate, not an exact crash hook.'),
        'S3': dict(slowMilliseconds=failure.get('slow_ms', 40000), slowSeconds=failure.get('slow_seconds', 0),
                   instructions='Kamel confirms pacing applied, then slow_region.sh; start cold B at failure_injection_started, not at slow-phase start.'),
    }
    save('coordination.json', dict(runId=run_id, scenario=config['scenario'], operator=operator,
         eventsFile=str(manual_path), stderrFile=str(output / 'manual.stderr'), ready=False, commands=commands,
         environment=dict(RUN_ID=run_id, SCENARIO=config['scenario'], DRY_RUN='1' if dry_run else '0'),
         instructions='Manual mode executes no commands. Append operator JSONL with original timestamps. S1: start B immediately after launching fail A, without waiting for its health-down loop. Confirm cleanup explicitly.'))
    print(f'Run {run_id}: {output}; operator events: {manual_path}', flush=True)
    tasks, accepted, errors, statuses, snapshots = {}, [], [], [], []
    start_done, failed_tasks = set(), set()
    probe, manifest_written, failure_sent, simulation = None, False, False, local
    scripts = Scripts(output, run_id, config['scenario'], dry_run, config.get('script_timeout_seconds', 660))
    collector = EventCollector(run_id, list(expected), output, config['regions'])
    collector.affected_task_ids = list(expected)
    paths = [manual_path, *event_files, *([cost_file] if cost_file else [])]
    deadline = time.monotonic() + config['task_timeout_seconds']
    launch_started, operation_started, cleanup_ok, observed_b = False, False, not inject or local or dry_run, False
    transient_errors = []
    checkpoint_baseline, slow_started = {}, None
    sampled_at = 0
    def ingest(final=False):
        scripts.poll()
        collector.poll([*paths, *scripts.paths()], final=final, scoped_paths=[manual_path, *scripts.paths()])
    def wait_until(predicate, label):
        while time.monotonic() < deadline:
            ingest()
            if predicate():
                return
            time.sleep(min(config['poll_interval_seconds'], max(0, deadline - time.monotonic())))
        raise RuntimeError(f'timeout waiting for {label}')
    with contextlib.ExitStack() as cleanup:
        if local:
            server = LocalAPI(regions=config['regions'])
            server.progress_checkpoints = config['scenario'] == 'S2'
            cleanup.callback(server.server_close)
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
            thread.start()
            cleanup.callback(thread.join)
            cleanup.callback(server.shutdown)
            base = server.url
        else:
            base = config['service_url']
        saved_config['resolved_service_url'] = base
        save('config.json', saved_config)
        def api(path, **kwargs):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError('observation deadline exceeded')
            return request_json(base, path, timeout=min(config['request_timeout_seconds'], remaining), **kwargs)
        def read(path):
            try:
                return api(path)
            except RuntimeError as exc:
                transient_errors.append(dict(timestamp=utc(), path=path, error=str(exc)))
                return None
        def start_probe():
            nonlocal probe
            log = cleanup.enter_context((output / 'probe-process.log').open('w'))
            duration = max(config['probe']['duration_seconds'], config['task_timeout_seconds']) if not local else config['probe']['duration_seconds']
            probe = subprocess.Popen([sys.executable, str(ROOT / 'experiments/probe.py'), '--url', base,
                '--interval', str(config['probe']['interval_seconds']), '--timeout', str(config['probe']['timeout_seconds']),
                '--duration', str(duration), '--run-id', run_id, '--output', str(output / 'probe.csv')], stdout=log, stderr=log)
            cleanup.callback(stop_probe, probe)
        try:
            if dry_run:
                # No API calls, task submissions or SSM writes in dry-run.
                if config['scenario'] in ('S1', 'S2'):
                    if config['scenario'] == 'S2':
                        scripts.start('s2_freeze', [config['regions']['A'], '300000'])
                    scripts.start('fail_region', ['A'])
                    if config['setup'] != 'C':
                        scripts.start('start_standby', ['B', '1'])
                elif config['scenario'] == 'S0':
                    scripts.start('s0_arm', [config['regions']['A'], commands['S0']['value']])
                elif config['scenario'] == 'S3':
                    scripts.start('slow_region', ['A', str(failure.get('slow_ms', 40000)), str(failure['slow_seconds'])])
                else:
                    raise ValueError('dry-run supports S0/S1')
                for job in list(scripts.jobs):
                    if not scripts.wait(job):
                        errors.append(f"dry-run script failed: {job['name']}")
            else:
                health = None
                while time.monotonic() < deadline and health is None:
                    health = read('/health')
                    if health is None:
                        time.sleep(min(config['poll_interval_seconds'], max(0, deadline - time.monotonic())))
                if not health or not isinstance(health.get('region'), str) or not health['region'].strip():
                    reason = transient_errors[-1]['error'] if transient_errors else 'invalid response'
                    raise RuntimeError(f'/health requires region; unavailable or observation timeout: {reason}')
                simulation = simulation or health.get('simulation') is True
                saved_config['simulation'] = simulation
                save('config.json', saved_config)
                service_health = read('/region-health')
                save('service-health.json', service_health)
                if config.get('expected_app_version') and (not service_health or service_health.get('appVersion') != config['expected_app_version']):
                    raise RuntimeError('deployed appVersion does not match expected_app_version; no tasks submitted')
                from urllib.parse import urlsplit
                real_target = not local and not simulation and urlsplit(base).hostname not in ('127.0.0.1', 'localhost', '::1')
                if real_target:
                    from experiments.batch import confirmation, topology_for
                    topology = config.get('expected_topology')
                    topology_for({'topology': {config['setup']: topology}}, config['setup'])
                    if not config.get('expected_app_version'):
                        raise RuntimeError('real runs require an expected deployment version before submission')
                    requested = config.get('preflight_requested_at') or utc()
                    save('preflight.json', dict(requestedAt=requested, setup=config['setup'], expectedTopology=topology,
                                               expectedAppVersion=config['expected_app_version'], ready=False))
                    approved = config.get('operator_preflight')
                    if approved is None:
                        wait_until(lambda: any(e['eventType'] == 'clean_start_confirmed' for e in collector.events), 'fresh clean-start confirmation')
                        approved = next(e for e in reversed(collector.events) if e['eventType'] == 'clean_start_confirmed')
                        approved = dict(approved, operator=approved['details'].get('operator'), setup=approved['details'].get('setup'))
                    confirmation([approved], 'clean_start_confirmed', requested, setup=config['setup'],
                                 expected_version=config['expected_app_version'], topology=topology,
                                 slow_ms=pacing if config['scenario'] == 'S1' else None, expected_run_id=run_id)
                    service_health = read('/region-health')
                    if (not service_health or service_health.get('region') != config['regions']['A']
                            or service_health.get('appVersion') != config['expected_app_version']
                            or service_health.get('setup') != config['setup'] or service_health.get('ok') is not True
                            or not isinstance(service_health.get('worker'), dict)
                            or not isinstance(service_health.get('recovery'), dict)
                            or service_health['worker'].get('running') is not True
                            or service_health['recovery'].get('ok') is not True):
                        raise RuntimeError('deployment/setup/A health preflight failed; no tasks submitted')
                    status_before = read('/status')
                    if not status_before or any(status_before.get('counts', {}).get(s) != 0 for s in ('NEW', 'RUNNING')):
                        raise RuntimeError('unconfirmed idle service before submission')
                    save('preflight.json', dict(requestedAt=requested, confirmation=approved, health=service_health,
                                               topology=topology, ready=True, topologySource='Kamel attestation; not independently queried'))
                start_probe()  # observe submissions, arming and outage; never start after injection
                if inject and not local and config['scenario'] == 'S0':
                    operation_started = True
                    if failure_mode == 'scripts':
                        job = scripts.start('s0_arm', [config['regions']['A'], commands['S0']['value']])
                        if not scripts.wait(job):
                            raise RuntimeError('S0 arming failed')
                        time.sleep(config.get('s0_cache_seconds', 6))
                    else:
                        wait_until(lambda: any(e['eventType'] == 's0_armed' and e['details'].get('value') == commands['S0']['value'] for e in collector.events), 'operator S0 arming confirmation')
                for ticket in tickets:
                    payload = {k: ticket[k] for k in ('taskId', 'ticketText')}
                    if local:
                        payload['simulation'] = dict(outcome=ticket.get('simulatedOutcome', {'message': 'simulated completion'}),
                                                     completion_seconds=ticket.get('completionSeconds', 0.5))
                    try:
                        task = api('/tasks', method='POST', data=payload)
                    except RuntimeError as exc:
                        # A POST may have committed despite a timeout; reconcile the unique ID, never blindly resubmit.
                        cause = exc.__cause__
                        task = None if isinstance(cause, HTTPError) and 400 <= cause.code < 500 and cause.code not in (408, 429) else read('/tasks/' + quote(ticket['taskId'], safe=''))
                        if task is not None and task.get('ticketText') != ticket['ticketText']:
                            task = None
                        if task is None:
                            errors.append(str(exc))
                            emit('task_submission_failed', task=ticket['taskId'], error=str(exc))
                            continue
                    if task.get('taskId') != ticket['taskId'] or task.get('status') not in ('NEW', 'RUNNING', 'DONE', 'FAILED'):
                        errors.append(f"invalid task submission response: {ticket['taskId']}")
                        continue
                    accepted.append(task['taskId'])
                    emit('task_submitted', task=task['taskId'], region=health['region'])
            emit('run_started', taskIds=accepted, scenario=config['scenario'], setup=config['setup'],
                 seed=config['seed'], modelMode=config['model_mode'], dataset=config['dataset'], datasetHash=dataset_hash,
                 regions=config['regions'], config=saved_config, codeRevision=revision, simulation=simulation)
            manifest_written = True
            started = time.monotonic()
            while not dry_run and accepted and time.monotonic() < deadline:
                ingest()
                if config.get('regional_urls') and time.monotonic() - sampled_at >= config.get('sample_interval_seconds', 1):
                    sampled_at = time.monotonic()
                    for letter, regional_base in config['regional_urls'].items():
                        replica = config['regions'][letter]
                        try:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                break
                            rh = request_json(regional_base, '/region-health', timeout=min(config['request_timeout_seconds'], remaining))
                            if rh.get('region') != replica or rh.get('setup') != config['setup'] or (config.get('expected_app_version') and rh.get('appVersion') != config['expected_app_version']):
                                errors.append('regional sample deployment/setup mismatch; comparison invalid')
                                raise RuntimeError('regional sample deployment/setup mismatch')
                            for task_id in accepted:
                                remaining = deadline - time.monotonic()
                                if remaining <= 0:
                                    break
                                observed = request_json(regional_base, '/tasks/' + quote(task_id, safe=''), timeout=min(config['request_timeout_seconds'], remaining))
                                with (output / 'samples.jsonl').open('a') as samples:
                                    samples.write(json.dumps(dict(ts=time.time(), replica=replica, source='regional API',
                                        **{k:observed.get(k) for k in ('taskId','status','iteration','version','ownerRegion','leaseEpoch')})) + '\n')
                        except RuntimeError as exc:
                            transient_errors.append(dict(timestamp=utc(), phase='sampling', replica=replica, error=str(exc)))
                current_status = read('/status')
                if current_status is not None:
                    statuses.append(dict(timestamp=utc(), response=current_status))
                running = set()  # readiness must use this poll, never stale task reads
                for task_id in accepted:
                    task = read('/tasks/' + quote(task_id, safe=''))
                    if task is None:
                        continue
                    if task.get('taskId') != task_id or task.get('status') not in ('NEW', 'RUNNING', 'DONE', 'FAILED'):
                        errors.append(f'invalid task response for {task_id}')
                        continue
                    previous = tasks.get(task_id, {})
                    observed_fields = ('status', 'iteration', 'ownerRegion', 'leaseEpoch', 'version')
                    if any(previous.get(k) != task.get(k) for k in observed_fields):
                        emit('task_observed', task=task_id, region=task.get('ownerRegion'), status=task['status'],
                             observedIteration=task.get('iteration'), leaseEpoch=task.get('leaseEpoch'), version=task.get('version'),
                             source='GET /tasks/{id}; observation, not proof of resume')
                    tasks[task_id] = task
                    if config['scenario'] in ('S2', 'S3'):
                        with (output / 'samples.jsonl').open('a') as samples:
                            samples.write(json.dumps(dict(ts=time.time(), taskId=task_id,
                                replica=None, respondingRegion=(current_status or {}).get('region'),
                                source='HTTP domain observation; replica attribution unavailable', **{k: task.get(k) for k in observed_fields})) + '\n')
                    if task['status'] == 'RUNNING' and (config['scenario'] != 'S1' or task.get('ownerRegion') == config['regions']['A']):
                        running.add(task_id)
                    if task['status'] == 'DONE' and task_id not in start_done:
                        start_done.add(task_id)
                        emit('task_done', task=task_id, region=task.get('ownerRegion'), actualOutcome=task.get('actualOutcome'))
                        target = expected[task_id]
                        if (local or task.get('outcomeEvidenceComplete') is True) and 'expectedOutcome' in target and 'actualOutcome' in task:
                            emit('outcome_verified', task=task_id, region=task.get('ownerRegion'),
                                 correct=canonical(target['expectedOutcome']) == canonical(task['actualOutcome']),
                                 expectedOutcome=target['expectedOutcome'], actualOutcome=task['actualOutcome'], datasetHash=dataset_hash)
                    if task['status'] == 'FAILED' and task_id not in failed_tasks:
                        failed_tasks.add(task_id)
                        emit('task_failed', task=task_id, region=task.get('ownerRegion'), error=task.get('error', 'API marked FAILED'))
                minimum = len(accepted) if config['scenario'] == 'S1' else config.get('minimum_running', 1 if config['setup'] == 'A' else len(accepted))
                ready = bool(accepted) and len(running) >= minimum and not start_done and not failed_tasks
                checkpoint_ready = config['scenario'] != 'S2'
                if config['scenario'] == 'S2' and ready:
                    if not checkpoint_baseline:
                        checkpoint_baseline = {tid: t.get('iteration') for tid, t in tasks.items()}
                    checkpoint_ready = any(type(t.get('iteration')) is int and type(checkpoint_baseline.get(tid)) is int
                        and t['iteration'] >= failure.get('iteration', 2) and t['iteration'] > checkpoint_baseline[tid]
                        for tid, t in tasks.items())
                if config['scenario'] == 'S3' and ready and slow_started is None:
                    slow_started = time.monotonic()
                    emit('slow_phase_ready', slowMilliseconds=failure.get('slow_ms', 40000), slowSeconds=failure.get('slow_seconds', 0))
                trigger_delay = failure.get('after_seconds', 0)
                if config['scenario'] == 'S3' and local:
                    checkpoint_ready = slow_started is not None and time.monotonic() - slow_started >= failure.get('slow_seconds', 0)
                if inject and ready and checkpoint_ready and not launch_started and time.monotonic() - started >= trigger_delay:
                    launch_started = True
                    collector.affected_task_ids = list(accepted)
                    plan = read_json((output / 'coordination.json').read_text())
                    plan.update(ready=True, readyAt=utc(), affectedTaskIds=list(accepted))
                    save('coordination.json', plan)
                    emit('failure_ready', taskIds=accepted, scenario=config['scenario'])
                    snapshot = read('/outbox')
                    if snapshot and isinstance(snapshot.get('items'), list) and snapshot.get('count') == len(snapshot['items']):
                        snapshots.append(dict(timestamp=utc(), phase='readiness', **snapshot))
                    if inject and local:
                        api('/__simulation__/failure', method='POST', data={'scenario': config['scenario']})
                        emit('failure_injected', failureId='local-failure', mechanism='synthetic_availability_only',
                             affectedRegions=[config['regions']['A']], affectedTaskIds=list(accepted))
                        failure_sent = True
                    elif inject and config['scenario'] in ('S1', 'S2') and failure_mode == 'scripts':
                        operation_started = True
                        if config['scenario'] == 'S2':
                            emit('checkpoint_trigger_observed', iterations={tid:t.get('iteration') for tid,t in tasks.items()},
                                 basis='HTTP checkpoint pointer increase; Kamel must confirm the actual failure window')
                            if not scripts.wait(scripts.start('s2_freeze', [config['regions']['A'], '300000'])):
                                raise RuntimeError('S2 pacing freeze failed; operator cleanup required')
                            fresh = {tid: read('/tasks/' + quote(tid, safe='')) for tid in accepted}
                            save('injection-task-snapshot.json', dict(timestamp=utc(), tasks=fresh))
                            if not all(t and t.get('status') == 'RUNNING' for t in fresh.values()):
                                raise RuntimeError('S2 tasks no longer confirmed RUNNING before failure; operator cleanup required')
                        scripts.start('fail_region', ['A'])
                        if config['setup'] != 'C':
                            scripts.start('start_standby', ['B', '1'])  # cold standby starts immediately
                    elif inject and config['scenario'] == 'S3' and failure_mode == 'scripts':
                        operation_started = True
                        scripts.start('slow_region', ['A', str(failure.get('slow_ms', 40000)), str(failure['slow_seconds'])])
                if config['scenario'] == 'S3' and failure_mode == 'scripts' and config['setup'] != 'C' and collector.starts:
                    if not any(j['name'] == 'start_standby' for j in scripts.jobs):
                        scripts.start('start_standby', ['B', '1'])
                failure_sent = failure_sent or bool(collector.failures(accepted))
                terminal = len(tasks) == len(accepted) and all(t['status'] in ('DONE', 'FAILED') for t in tasks.values())
                if inject and config['scenario'] != 'S0' and failure_sent and terminal:
                    rows, _ = read_probes(output / 'probe.csv')
                    failures = collector.failures(accepted)
                    failure_at = failures[0]['details'].get('probeWindowStart', failures[0]['timestamp']) if failures else next(e['timestamp'] for e in read_events([event_path])[0] if e['eventType'] == 'failure_injected')
                    failed = [r for r in rows if r['success'] == 'false' and timestamp(r['timestamp']) >= timestamp(failure_at)]
                    availability_boundary = failure_at if config['setup'] == 'C' else failed[0]['timestamp'] if failed else None
                    observed_b = availability_boundary is not None and any(r['success'] == 'true' and r['region'] == config['regions']['B']
                                                     and timestamp(r['completedAt']) >= timestamp(availability_boundary) for r in rows)
                if terminal and (not inject or (failure_sent and (config['scenario'] == 'S0' or observed_b))):
                    break
                time.sleep(min(config['poll_interval_seconds'], max(0, deadline - time.monotonic())))
            if not dry_run and (not accepted or len(tasks) != len(accepted) or any(t['status'] not in ('DONE', 'FAILED') for t in tasks.values())):
                errors.append('no accepted tasks or observation timeout with unfinished tasks')
            if inject and not dry_run and not failure_sent:
                errors.append('failure trigger not reached or no correlated failure confirmation')
            if inject and not dry_run and config['scenario'] != 'S0' and failure_sent and not observed_b:
                errors.append('no first failed probe followed by a successful B response within observation deadline')
        except (RuntimeError, OSError, ValueError, KeyboardInterrupt) as exc:
            errors.append('interrupted' if isinstance(exc, KeyboardInterrupt) else str(exc))
        finally:
            observation_end = utc()
            ingest()
            if probe is not None:
                if local and not errors:
                    try:
                        probe.wait(timeout=config['probe']['duration_seconds'] + config['probe']['timeout_seconds'] + 2)
                    except (subprocess.TimeoutExpired, KeyboardInterrupt):
                        errors.append('probe interrupted or exceeded bounded shutdown deadline')
                was_running = probe.poll() is None
                stop_probe(probe)
                if probe.returncode not in ((0, 130, -signal.SIGINT) if was_running else (0,)):
                    errors.append(f'probe exit {probe.returncode}')
            if not dry_run:
                # Capture outbox before restoration changes the responding region.
                try:
                    snapshot = request_json(base, '/outbox', timeout=config['request_timeout_seconds'])
                    if isinstance(snapshot.get('items'), list) and snapshot.get('count') == len(snapshot['items']):
                        snapshots.append(dict(timestamp=utc(), phase='observation_end', **snapshot))
                except (RuntimeError, KeyboardInterrupt) as exc:
                    transient_errors.append(dict(timestamp=utc(), path='/outbox', error=str(exc)))
            if failure_mode == 'scripts' and (operation_started or dry_run):
                try:
                    for job in list(scripts.jobs):
                        if job['returncode'] is None:
                            if errors:
                                scripts.stop(job)
                            elif not scripts.wait(job):
                                errors.append(f"script failed: {job['name']}")
                    if config['scenario'] == 'S0':
                        cleanup_ok = scripts.wait(scripts.start('s0_reset', [config['regions']['A'], 'none']))
                    else:
                        cleanup_ok = scripts.wait(scripts.start('restore_region', ['A']))
                        confirmed_a = dry_run
                        cleanup_deadline = time.monotonic() + config.get('cleanup_timeout_seconds', 660)
                        while cleanup_ok and not confirmed_a and time.monotonic() < cleanup_deadline:
                            try:
                                response = request_json(base, '/region-health', timeout=min(config['request_timeout_seconds'], max(0.001, cleanup_deadline-time.monotonic())))
                                save('cleanup-health.json', dict(timestamp=utc(), response=response))
                                confirmed_a = (response.get('region') == config['regions']['A'] and response.get('ok') is True
                                               and isinstance(response.get('worker'), dict)
                                               and isinstance(response.get('recovery'), dict)
                                               and response.get('worker', {}).get('running') is True
                                               and response.get('recovery', {}).get('ok') is True)
                            except RuntimeError as exc:
                                transient_errors.append(dict(timestamp=utc(), path='/region-health', phase='cleanup', error=str(exc)))
                            if not confirmed_a:
                                time.sleep(min(config['poll_interval_seconds'], max(0, cleanup_deadline-time.monotonic())))
                        cleanup_ok = cleanup_ok and confirmed_a
                        if cleanup_ok:
                            cleanup_ok = scripts.wait(scripts.start('restore_region', ['B', '1' if config['setup'] == 'C' else '0']))
                        else:
                            errors.append('restore A failed or failover-domain A health unconfirmed; B intentionally left available for operator recovery')
                    if not cleanup_ok:
                        errors.append('cleanup failed; operator action required')
                except (OSError, RuntimeError, KeyboardInterrupt) as exc:
                    errors.append(f'cleanup failed: {exc}; operator action required')
            elif inject and not local and not dry_run and (launch_started or operation_started or failure_sent or collector.starts):
                cleanup_requested = emit('cleanup_requested', scenario=config['scenario'], instructions='Operator must restore service, retain run data for metrics/audit, and append cleanup_confirmed')['timestamp']
                cleanup_deadline = time.monotonic() + config.get('cleanup_timeout_seconds', 660)
                try:
                    while time.monotonic() < cleanup_deadline:
                        ingest()
                        cleanup_ok = any(e['eventType'] == 'cleanup_confirmed'
                                         and timestamp(e['timestamp']) >= timestamp(cleanup_requested) for e in collector.events)
                        if cleanup_ok:
                            break
                        time.sleep(min(config['poll_interval_seconds'], max(0, cleanup_deadline - time.monotonic())))
                except KeyboardInterrupt:
                    cleanup_ok = False
                if not cleanup_ok:
                    errors.append('manual cleanup not confirmed; operator must restore service without clearing run data and record cleanup_confirmed')
            else:
                cleanup_ok = True  # no failure operation was reached
            for job in scripts.jobs:
                if job['returncode'] is None:
                    scripts.stop(job)
                    errors.append(f"unfinished command stopped: {job['name']}; operator must verify state")
            if manifest_written and not local and not dry_run and config.get('evidence_timeout_seconds', 0) and not any('interrupted' in e for e in errors):
                requested = emit('evidence_requested', instructions='Export both worker streams, then append evidence_ready with this runId')['timestamp']
                evidence_end = time.monotonic() + config['evidence_timeout_seconds']
                try:
                    while time.monotonic() < evidence_end:
                        ingest()
                        if any(e['eventType'] == 'evidence_ready' and timestamp(e['timestamp']) >= timestamp(requested) for e in collector.events):
                            break
                        time.sleep(min(config['poll_interval_seconds'], max(0, evidence_end-time.monotonic())))
                    else:
                        errors.append('timeout waiting for evidence_ready; worker coverage remains incomplete')
                except KeyboardInterrupt:
                    errors.append('interrupted during evidence handoff; collection incomplete')
            ingest(final=True)
            if config.get('expected_topology') and any(e['eventType'] == 'topology_observed'
                    and e['details'].get('topology') != config['expected_topology'] for e in collector.events):
                errors.append('topology changed during run; comparison invalid')
            if inject and not local and not dry_run and config['scenario'] == 'S0':
                target = tickets[0]['taskId']
                matching = [e for e in collector.events if e['eventType'] == 'failure_injected'
                            and e['taskId'] == target and e['iteration'] == failure.get('iteration', 2)
                            and e['details'].get('crashPoint') == failure['crash_point']]
                if not matching:
                    errors.append('no worker crash evidence matching the targeted S0 task, point and iteration')
            if inject and not local and not dry_run and config['scenario'] != 'S0':
                plan = read_json((output / 'coordination.json').read_text())
                if collector.starts and (not plan['ready'] or any(timestamp(e['timestamp']) < timestamp(plan['readyAt']) for e in collector.starts.values())):
                    errors.append(f"{config['scenario']} failure started before all submitted tasks were observed RUNNING")
                client_observations, _ = read_events([event_path])
                for start in collector.starts.values():
                    terminal_before = {e['taskId'] for e in client_observations
                                       if e['eventType'] in ('task_done', 'task_failed')
                                       and timestamp(e['timestamp']) <= timestamp(start['timestamp'])}
                    if accepted and set(accepted) <= terminal_before:
                        errors.append(f"{config['scenario']} failure began after all accepted tasks were already observed terminal")
                if config['scenario'] == 'S3' and collector.starts:
                    slow = [e for e in collector.events if e['eventType'] == 'slow_started']
                    for start in collector.starts.values():
                        eligible = [e for e in slow if timestamp(e['timestamp']) >= timestamp(plan['readyAt'])
                                    and (timestamp(start['timestamp']) - timestamp(e['timestamp'])).total_seconds() >= failure.get('slow_seconds', 0)
                                    and str(e['details'].get('slowMs')) == str(failure.get('slow_ms', 40000))]
                        if not eligible:
                            errors.append('S3 failure lacks matching slow_started and completed slow interval evidence')
            if not manifest_written:
                emit('run_started', taskIds=accepted, scenario=config['scenario'], setup=config['setup'], regions=config['regions'], simulation=simulation)
            script_errors = [j['name'] for j in scripts.jobs if j['returncode'] != 0 or j['timedOut']]
            errors.extend(f'script failed or interrupted: {name}' for name in script_errors)
            errors.extend(collector.issues)
            errors.extend('operator command failed: ' + str(e['details']) for e in collector.events
                          if e['eventType'] == 'operation_finished' and e['details'].get('exitStatus') != 0)
            if dry_run:
                errors.append('dry-run: no experiment performed')
            save('tasks.json', tasks)
            save('status.json', statuses)
            save('outbox.json', snapshots)
            save('api-errors.json', transient_errors)
    for index, path in enumerate(paths):
        try:
            shutil.copyfile(path, output / f'raw-input-{index}.jsonl')
        except OSError as exc:
            errors.append(f'event collection failed: {exc}')
        except KeyboardInterrupt:
            errors.append('interrupted during raw event collection')
            break
    from experiments.evidence import outcome_check, allocated_cost
    checker = outcome_check(output, output / 'dataset.jsonl', run_id + '-', execute=check_outcomes and not local and not dry_run and bool(accepted),
                            region=config['regions']['A'])
    if check_outcomes and not local and checker['status'] != 'valid':
        errors.append('outcome checker ' + checker['status'] + ': ' + str(checker.get('reason')))
    if check_outcomes and not local and set(checker.get('taskIds', [])) != set(accepted):
        errors.append('outcome checker task set differs from the accepted manifest')
    if config.get('require_correct_outcomes') or config['scenario'] in ('S2', 'S3'):
        if not accepted or any(tid not in tasks or tasks[tid].get('status') != 'DONE'
                or 'expectedOutcome' not in expected[tid] or 'actualOutcome' not in tasks[tid]
                or (not local and tasks[tid].get('outcomeEvidenceComplete') is not True)
                or canonical(expected[tid]['expectedOutcome']) != canonical(tasks[tid]['actualOutcome']) for tid in accepted):
            errors.append('incomplete, unverified or incorrect task outcomes')
    emit('run_finished', valid=not errors, invalidReason='; '.join(errors) or None,
         observationEnd=observation_end, collectionComplete=not errors, auditCoverage={}, simulation=simulation, dryRun=dry_run)
    client_events, issues = read_events([event_path])
    # Preserve confirmed timestamps; only the availability window starts earlier.
    events = [e for e in collector.events if e['eventType'] not in ('failure_injected', 'run_started', 'run_finished')]
    events += collector.failures(accepted) + client_events
    if cost_rates:
        try:
            start = next(e['timestamp'] for e in client_events if e['eventType'] == 'run_started')
            allocation = allocated_cost(cost_rates, config, run_id, start, observation_end)
            allocation['details']['allocatedUsdPerAcceptedTask'] = allocation['details']['amountUsd'] / len(accepted) if accepted else None
            correct = sum(t.get('status') == 'DONE' and (local or t.get('outcomeEvidenceComplete') is True)
                          and 'expectedOutcome' in expected[tid] and 'actualOutcome' in t
                          and canonical(expected[tid]['expectedOutcome']) == canonical(t['actualOutcome']) for tid,t in tasks.items())
            allocation['details']['allocatedUsdPerVerifiedCorrectTask'] = allocation['details']['amountUsd'] / correct if correct else None
            events.append(allocation)
            save('cost-allocation.json', allocation)
        except (ValueError, KeyError, StopIteration) as exc:
            errors.append('invalid cost allocation: ' + str(exc))
    events = correlate_recoveries(events)
    (output / 'events.jsonl').write_text(''.join(json.dumps(e, allow_nan=False) + '\n' for e in events))
    probes, probe_issues = read_probes(output / 'probe.csv' if probe else None)
    issues += probe_issues + list(dict.fromkeys(collector.issues)) + [e for e in errors if 'event collection failed' in e]
    result = calculate(events, probes, config, issues + [e for e in errors if e.startswith('invalid cost allocation')])
    write_results(result, output / 'metrics.json')
    save('timeline.json', timeline(probes, events, config['regions']['B']))
    save('duplicate-evidence.json', duplicate_evidence(snapshots, events, set(accepted)))
    metric_errors = [f'metrics: {rid}: {run["error"]}' for rid, run in result['runs'].items() if 'error' in run]
    from urllib.parse import urlsplit
    environment = 'synthetic' if simulation else 'local_service' if urlsplit(base).hostname in ('127.0.0.1', 'localhost', '::1') else 'external_service'
    summary = dict(runId=run_id, simulation=simulation, environment=environment, awsVerified=False, dryRun=dry_run, valid=not errors and not issues and not any('error' in r for r in result['runs'].values()),
                   errors=list(dict.fromkeys(errors + issues + metric_errors)), output=str(output), apiUrl=base, cleanupConfirmed=cleanup_ok,
                   limitations=['Synthetic availability and task timing only; no AWS durability evidence.'] if simulation else
                   ['Model/setup/seed are labels until deployment is verified.', 'Missing worker, physical-effect and cost audits remain unknown.'])
    save('summary.json', summary)
    return summary

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    parser.add_argument("--local", action="store_true")
    parser.add_argument("--scenario", choices=("S0", "S1", "S2", "S3"))
    parser.add_argument("--setup", choices=("A", "B", "C"))
    parser.add_argument("--runs", type=int)
    parser.add_argument("--url")
    parser.add_argument("--output-dir", type=lambda p: str(Path(p).resolve()))
    parser.add_argument("--seed", type=int)
    parser.add_argument("--events", nargs="*", default=[])
    parser.add_argument("--cost-events")
    parser.add_argument('--failure-mode', choices=('manual', 'scripts'), default='manual')
    parser.add_argument('--manual-events', help='operator JSONL file (one run only); default inside run directory')
    parser.add_argument('--execute-scripts', action='store_true', help='explicitly enable fixed operator commands')
    parser.add_argument('--allow-aws-changes', action='store_true', help='operator attestation authorizing mutations; S1 is Kamel only')
    parser.add_argument('--operator', help='operator name; live S1 script mode requires Kamel')
    parser.add_argument('--dry-run', action='store_true', help='scripts get DRY_RUN=1; never submit tasks or change SSM')
    parser.add_argument('--dataset', type=lambda p: str(Path(p).resolve()))
    parser.add_argument('--expected-app-version', help='require /region-health appVersion before any submission')
    parser.add_argument('--crash-point', choices=('before_intent', 'after_intent', 'after_tool', 'before_checkpoint'))
    parser.add_argument('--crash-iteration', type=int, default=2)
    parser.add_argument('--grid', help='version 1 grid YAML; uses this same runner for every cell')
    parser.add_argument('--plan', action='store_true', help='write grid ledger and summary without network calls')
    parser.add_argument('--offline-grid', action='store_true', help='fully offline synthetic one-run-per-applicable-cell grid')
    parser.add_argument('--resume', action='store_true', help='continue an existing grid without overwriting artifacts')
    parser.add_argument('--batch', choices=('C', 'B', 'A'), help='execute only this setup batch, respecting C→B→A')
    parser.add_argument('--setups', nargs='+', choices=('A', 'B', 'C'), help='select grid setup scope at creation')
    parser.add_argument('--scenarios', nargs='+', choices=('S0', 'S1', 'S2', 'S3'), help='select grid scenario scope at creation')
    parser.add_argument('--confirmations', help='operator JSONL batch and per-run clean-start confirmations')
    parser.add_argument('--retry-incomplete', action='store_true', help='explicitly retry invalid/incomplete slots with new run IDs')
    parser.add_argument('--verify-outcomes', action='store_true', help='explicitly run the read-only AWS outcome checker after each real run')
    parser.add_argument('--cost-rates', help='explicit JSON hourly allocations with source, topology and coverage')
    parser.add_argument('--import-run', help='offline evidence manifest; never contacts a service or AWS')
    args = parser.parse_args(argv)
    try:
        from experiments.evidence import import_run
        if args.import_run:
            if not args.output_dir:
                raise ValueError('--import-run requires a separate --output-dir')
            result = import_run(args.import_run, args.output_dir)
            print(json.dumps(result, indent=2))
            return 0 if result['valid'] else 1
        offline = args.local or args.offline_grid
        config = load_config(args.config or Path(__file__).with_name("local.yaml" if offline else "example.yaml"),
                             scenario=args.scenario, setup=args.setup, runs=args.runs, service_url=args.url,
                             output_dir=args.output_dir, seed=args.seed, dataset=args.dataset,
                             expected_app_version=args.expected_app_version)
        rates = read_json(Path(args.cost_rates).read_text()) if args.cost_rates else None
        if args.grid:
            from experiments.batch import load_grid, run_grid
            if not args.output_dir:
                raise ValueError('grid requires a dedicated --output-dir')
            if args.failure_mode != 'manual' or args.execute_scripts or args.dry_run:
                raise ValueError('grid uses manual coordination only; --offline-grid is the offline test mode')
            if args.manual_events or args.crash_point or args.scenario or args.setup:
                raise ValueError('grid uses --scenarios/--setups and per-run manual-events.jsonl, not single-run options')
            grid = load_grid(args.grid)
            if args.setups:
                grid['setups'] = [s for s in ('C', 'B', 'A') if s in args.setups]
            if args.scenarios:
                grid['counts'] = {s: grid['counts'].get(s, 1) for s in args.scenarios}
            if args.runs:
                grid['counts'] = {s: args.runs for s in grid['counts']}
            if args.offline_grid:
                grid['counts'] = {s: 1 for s in grid['counts']}
                if not args.dataset:
                    config['dataset'] = grid['offline_dataset']
            result = run_grid(grid, config, args.output_dir, offline=offline, plan=args.plan,
                              resume=args.resume, setup_batch=args.batch, confirmations=args.confirmations,
                              retry=args.retry_incomplete, outcome_checker=args.verify_outcomes, cost_rates=rates,
                              event_files=args.events, cost_file=args.cost_events)
            print(json.dumps(result['counts'], indent=2))
            return 0 if args.plan or not (not result['counts']['planned'] or result['counts']['invalid'] or result['counts']['incomplete'] or result['counts']['missing']) else 1
        if args.plan or args.offline_grid or args.resume or args.batch or args.confirmations or args.retry_incomplete or args.setups or args.scenarios:
            raise ValueError('grid options require --grid')
        if args.crash_point:
            if config['scenario'] != 'S0' or args.crash_iteration < 0:
                raise ValueError('--crash-point needs S0 and a nonnegative --crash-iteration')
            config['failure'] = dict(config['failure'], trigger='crash_point', crash_point=args.crash_point, iteration=args.crash_iteration)
        if args.manual_events and config['runs'] != 1:
            raise ValueError('--manual-events requires --runs 1 to avoid mixing operator logs')
        summaries = [run_one(config, local=args.local, event_files=args.events, cost_file=args.cost_events, repetition=i,
                            failure_mode=args.failure_mode, execute_scripts=args.execute_scripts,
                            allow_aws_changes=args.allow_aws_changes, operator=args.operator,
                             dry_run=args.dry_run, manual_events=args.manual_events,
                             check_outcomes=args.verify_outcomes, cost_rates=rates)
                     for i in range(config["runs"])]
        print(json.dumps(summaries, indent=2))
        return 0 if all(s["valid"] for s in summaries) else 1
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
