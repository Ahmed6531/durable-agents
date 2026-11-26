"""T35 operator coordination, fixed commands and evidence adapters. No AWS SDK."""
import json
import os
import signal
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from experiments.metrics import canonical, normalize_event, read_json, timestamp

ROOT = Path(__file__).resolve().parents[1]


def utc():
    return datetime.now(timezone.utc).isoformat()


class EventCollector:
    """Tail complete JSONL records; retain originals separately, never retimestamp facts."""
    def __init__(self, run_id, task_ids, output, regions):
        self.run_id, self.task_ids, self.output, self.regions = run_id, set(task_ids), Path(output), regions
        self.offsets, self.events, self.issues, self.starts = {}, [], [], {}
        self.seen = set()
        self.raw_paths = {}
        self.affected_task_ids = list(task_ids)
        (self.output / 'normalized-events.jsonl').touch()

    def add(self, record, source, *, scoped=False):
        record = dict(record)
        kind = record.get('eventType', record.get('event'))
        original_run = record.get('runId')
        task = record.get('taskId')
        if kind in ('run_started', 'run_finished'):
            return  # the runner owns its manifest and collection boundary
        # A worker's process RUN_ID is not the runner's. Unique task IDs are the join.
        if task is not None and task not in self.task_ids:
            return
        if original_run not in (None, '', self.run_id) and task not in self.task_ids:
            return
        if original_run in (None, '') and task is None and not scoped:
            return  # unlabelled global records in a shared worker log cannot be joined
        if original_run != self.run_id and task is None and not str(kind).startswith(('failure_', 'standby_', 'region_restore', 'slow_', 's0_armed', 'clean_start_confirmed', 'cleanup_confirmed')):
            return
        if 'event' in record and 'eventType' in record and record['event'] != kind:
            raise ValueError('conflicting event aliases')
        if not isinstance(record.get('details', {}), dict):
            raise ValueError('event details must be an object')
        details = dict(record.get('details', {}))
        for key, value in record.items():
            if key not in {'timestamp', 'ts', 'runId', 'region', 'taskId', 'iteration', 'eventType', 'event', 'details'}:
                details[key] = value
        details.update(source=str(source), sourceRunId=original_run)
        if 'timestamp' not in record:
            if isinstance(record.get('ts'), bool):
                raise ValueError('ts must be epoch seconds, not boolean')
            record['timestamp'] = datetime.fromtimestamp(float(record['ts']), timezone.utc).isoformat()
        record['region'] = self.regions.get(record.get('region'), record.get('region'))
        record.update(runId=self.run_id, eventType=kind, details=details)
        record.pop('event', None)
        for key in ('instances', 'secondsToHealthy'):
            if key in details:
                value = details[key]
                if isinstance(value, bool) or (key == 'instances' and not isinstance(value, (int, str))):
                    raise ValueError(f'invalid {key}')
                details[key] = int(value) if key == 'instances' else float(value)
                if details[key] < 0:
                    raise ValueError(f'invalid {key}')
        if 'exitStatus' in details:
            if type(details['exitStatus']) not in (int, str):
                raise ValueError('exitStatus must be an integer')
            details['exitStatus'] = int(details['exitStatus'])
        if 'affectedRegions' in details and isinstance(details['affectedRegions'], str):
            details['affectedRegions'] = [x for x in details['affectedRegions'].split(',') if x]
        if kind in ('failure_injection_started', 'failure_injected'):
            details.setdefault('failureId', f's0-{task}-{record["timestamp"]}' if task else None)
            if not isinstance(details['failureId'], str) or not details['failureId']:
                raise ValueError('failure event requires failureId or a correlated taskId')
            affected = details.get('affectedTaskIds', [task] if task else list(self.affected_task_ids))
            if not isinstance(affected, list) or not set(affected) <= self.task_ids:
                raise ValueError('affectedTaskIds outside run manifest')
            details['affectedTaskIds'] = affected
        event = normalize_event(record)
        key = canonical(dict(event, details={k: v for k, v in details.items() if k not in ('source', 'sourceRunId')}))
        if key in self.seen:
            return
        if kind == 'failure_injection_started' and details['failureId'] in self.starts:
            raise ValueError('conflicting failure start for one failureId')
        self.seen.add(key)
        self.events.append(event)
        with (self.output / 'normalized-events.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(event, allow_nan=False) + '\n')
        if kind == 'failure_injection_started':
            self.starts[details['failureId']] = event

    def poll(self, paths, *, final=False, scoped_paths=()):
        scoped_paths = set(map(Path, scoped_paths))
        for path in dict.fromkeys(map(Path, paths)):
            try:
                if not path.exists():
                    if final:
                        self.issues.append(f'event collection failed: {path} not found')
                    continue
                offset = self.offsets.get(path, 0)
                if not path.resolve().is_relative_to(self.output.resolve()) and path not in self.raw_paths:
                    self.raw_paths[path] = self.output / f'raw-tail-{len(self.raw_paths)}.jsonl'
                    (self.output / 'raw-source-map.json').write_text(json.dumps({str(k): str(v) for k, v in self.raw_paths.items()}, indent=2) + '\n')
                with path.open('rb') as stream:
                    if path.stat().st_size < offset:
                        self.issues.append(f'{path}: log was truncated during observation')
                        continue
                    stream.seek(offset)
                    while True:
                        line = stream.readline()
                        if not line:
                            break
                        if not line.endswith(b'\n'):
                            if final:
                                self.issues.append(f'{path}: incomplete final JSONL record')
                                if path in self.raw_paths:
                                    with self.raw_paths[path].open('ab') as raw:
                                        raw.write(line)
                            break
                        offset += len(line)
                        if path in self.raw_paths:
                            with self.raw_paths[path].open('ab') as raw:
                                raw.write(line)
                        if not line.strip():
                            continue
                        try:
                            record = read_json(line)
                            if not isinstance(record, dict):
                                raise ValueError('event must be an object')
                            self.add(record, path, scoped=path in scoped_paths)
                        except (ValueError, TypeError, KeyError, OverflowError, OSError, RecursionError) as exc:
                            self.issues.append(f'{path}:{offset}: {exc}')
                    self.offsets[path] = offset
            except OSError as exc:
                self.issues.append(f'event collection failed: {path}: {exc}')

    def failures(self, affected):
        """Keep confirmation time; provide the earlier availability window separately."""
        result = []
        for event in self.events:
            if event['eventType'] != 'failure_injected':
                continue
            event = dict(event, details=dict(event['details']))
            d = event['details']
            if event['taskId'] is None:
                start = self.starts.get(d['failureId'])
                if start is None:
                    continue  # confirmed time alone may miss the first outage probe
                d.update(probeWindowStart=start['timestamp'],
                         probeWindowBasis='failure_injection_started',
                         affectedTaskIds=start['details']['affectedTaskIds'])
            if not d['affectedTaskIds']:
                d['affectedTaskIds'] = list(affected)
            result.append(event)
        return result

class Scripts:
    """Fixed repository operations only. stdout/stderr go directly to retained files."""
    def __init__(self, output, run_id, scenario, dry_run=False, timeout=660):
        self.output, self.run_id, self.scenario = Path(output), run_id, scenario
        self.dry_run, self.timeout, self.jobs = dry_run, timeout, []
        self.save()

    def start(self, name, args):
        if name not in ('fail_region', 'start_standby', 'restore_region', 'slow_region', 's2_freeze', 's0_arm', 's0_reset'):
            raise ValueError('unapproved operation')
        if name.startswith('s0_') or name == 's2_freeze':
            from agent.loop import SSM_CRASH_PARAM, SSM_SLOW_PARAM
            region, value = args
            command = ['aws', '--region', region, 'ssm', 'put-parameter', '--name', SSM_SLOW_PARAM if name == 's2_freeze' else SSM_CRASH_PARAM,
                       '--type', 'String', '--overwrite', '--value', value]
        else:
            command = ['bash', str(ROOT / 'scripts' / (name + '.sh')), *args]
        index = len(self.jobs)
        job = dict(name=name, command=command, startedAt=utc(), started=time.monotonic(), returncode=None,
                   stdout=str(self.output / f'script-{index}-{name}.jsonl'),
                   stderr=str(self.output / f'script-{index}-{name}.stderr'), timedOut=False)
        self.jobs.append(job)
        env = dict(os.environ, RUN_ID=self.run_id, SCENARIO=self.scenario, DRY_RUN='1' if self.dry_run else '0')
        with open(job['stdout'], 'wb') as stdout, open(job['stderr'], 'wb') as stderr:
            if self.dry_run and (name.startswith('s0_') or name == 's2_freeze'):
                job.update(returncode=0, finishedAt=utc(), dryRun=True)
            else:
                try:
                    job['process'] = subprocess.Popen(command, stdout=stdout, stderr=stderr, env=env, start_new_session=True)
                except OSError as exc:
                    job.update(returncode=-1, error=str(exc), finishedAt=utc())
        self.save()
        return job

    def poll(self):
        changed = False
        for job in self.jobs:
            process = job.get('process')
            if process is None or job['returncode'] is not None:
                continue
            if process.poll() is None and time.monotonic() - job['started'] >= self.timeout:
                job['timedOut'] = True
                self.stop(job)
            code = process.poll()
            if code is not None:
                job.update(returncode=code, finishedAt=utc())
                changed = True
        if changed:
            self.save()

    def stop(self, job):
        process = job.get('process')
        if process is not None and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=2)
        if process is not None:
            job.update(returncode=process.poll(), finishedAt=utc(), stopped=True)
            self.save()

    def wait(self, job):
        while job['returncode'] is None:
            self.poll()
            time.sleep(0.02)
        return job['returncode'] == 0 and not job['timedOut']

    def save(self):
        records = [{k: v for k, v in job.items() if k not in ('process', 'started')} for job in self.jobs]
        (self.output / 'scripts.json').write_text(json.dumps(records, indent=2) + '\n')

    def paths(self):
        # SSM put-parameter returns a JSON summary, not an event stream.
        return [job['stdout'] for job in self.jobs if not job['name'].startswith('s0_') and job['name'] != 's2_freeze']


def timeline(probes, events, region_b=None):
    rows, previous = [], None
    windows = [timestamp(e['details'].get('probeWindowStart', e['timestamp'])) for e in events if e['eventType'] == 'failure_injected']
    window_start = min(windows) if windows else None
    for probe in sorted(probes, key=lambda p: timestamp(p['timestamp'])):
        if probe['success'] == 'false':
            if (window_start is None or timestamp(probe['timestamp']) >= window_start) and not any(r['kind'] == 'first_failed_probe' for r in rows):
                rows.append(dict(kind='first_failed_probe', timestamp=probe['timestamp'], error=probe['error']))
        elif probe['region'] != previous:
            rows.append(dict(kind='responding_region', timestamp=probe['completedAt'], region=probe['region']))
            previous = probe['region']
        if (probe['success'] == 'true' and probe['region'] == region_b
                and any(r['kind'] == 'first_failed_probe' for r in rows)
                and not any(r['kind'] == 'first_successful_b' for r in rows)):
            rows.append(dict(kind='first_successful_b', timestamp=probe['completedAt'], region=probe['region']))
    rows += [dict(kind=e['eventType'], timestamp=e['timestamp'], details=e['details']) for e in events
             if e['eventType'].startswith(('failure_', 'standby_', 'region_restore', 'task_resumed', 'task_observed', 'cleanup_'))]
    return sorted(rows, key=lambda r: timestamp(r['timestamp']))


def duplicate_evidence(snapshots, events, task_ids):
    counts = []
    for snapshot in snapshots:
        raw = snapshot.get('items')
        if not isinstance(raw, list) or any(not isinstance(r, dict) or not isinstance(r.get('taskId'), str) for r in raw):
            continue
        items = [r for r in raw if r.get('taskId') in task_ids]
        keys = [r.get('idempotencyKey', r.get('key')) for r in items]
        if all(isinstance(k, str) and k for k in keys):
            counts.append(sum(n - 1 for n in Counter(keys).values()))
    attempts, effects = {}, {}
    for event in events:
        d = event['details']
        key = d.get('key')
        if not isinstance(key, str) or not key:
            continue
        if event['eventType'] == 'tool_started' and isinstance(d.get('attemptId'), str) and d['attemptId']:
            attempts.setdefault(key, set()).add(d['attemptId'])
        if event['eventType'] == 'side_effect_applied' and isinstance(d.get('effectId'), str) and d['effectId']:
            effects.setdefault(key, set()).add(d['effectId'])
    physical_duplicates = sum(max(0, len(ids) - 1) for ids in effects.values())
    return dict(observedDuplicateOutboxRows=max(counts) if counts else None,
                loggedDuplicateAttempts=sum(max(0, len(ids) - 1) for key, ids in attempts.items() if key) if attempts else None,
                confirmedDuplicatePhysicalEffects=physical_duplicates or None, coverageComplete=False,
                note='Snapshot rows and logged attempts are lower bounds, not a physical side-effect audit.')
