import argparse
import contextlib
import functools
import json
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from dashboard.serve import Handler, api_url


def test_dashboard_javascript_checks():
    for script in ("dashboard/data.js", "dashboard/app.js", "dashboard/evidence.js", "dashboard/presentation.js"):
        result = subprocess.run(["node", "--check", script], capture_output=True, text=True, timeout=5)
        assert result.returncode == 0, result.stderr
    result = subprocess.run(["node", "--test", "tests/dashboard.test.cjs", "tests/t55.test.cjs"], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


def test_dashboard_data_against_real_localhost_http(api_server):
    script = '''
const assert = require('node:assert/strict');
const {normalize} = require('./dashboard/data.js');
(async()=>{
  const base=process.argv[1];
  const get=async path=>{const r=await fetch(base+path); assert(r.ok); assert.equal(r.headers.get('Access-Control-Allow-Origin'),'*'); return r.json();};
  let status=await get('/status'), tasks=await get('/tasks');
  assert.equal(normalize(status,tasks).counts.total,0);
  const response=await fetch(base+'/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({taskId:'js-http',ticketText:'Local dashboard test'})});
  assert.equal(response.status,201);
  status=await get('/status'); tasks=await get('/tasks');
  const result=normalize(status,tasks);
  assert.equal(result.tasks[0].taskId,'js-http'); assert.equal(result.region,'us-east-1');
  assert.equal(result.counts.total,1); assert(result.simulation);
  console.log('Real HTTP dashboard data/CORS checks passed:',base);
})().catch(error=>{console.error(error); process.exitCode=1;});
'''
    result = subprocess.run(["node", "-e", script, api_server.url], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "checks passed" in result.stdout


def test_static_dashboard_served_over_http(api_server):
    import functools
    import threading
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from urllib.request import urlopen
    root = Path(__file__).resolve().parents[1] / "dashboard"
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            for path, expected in (("/", b'Multi-Region Durable'), ("/app.js", b'fetch('), ("/data.js", b'normalize'), ("/style.css", b'@media')):
                with urlopen(f"http://127.0.0.1:{server.server_port}{path}", timeout=1) as response:
                    assert response.status == 200 and expected in response.read()
        finally:
            server.shutdown()
            thread.join()


@contextlib.contextmanager
def http_server(handler):
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


@contextlib.contextmanager
def fastapi_server(app):
    import uvicorn
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level='error'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]})
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started:
                assert thread.is_alive() and time.monotonic() < deadline, 'FastAPI failed to start'
                time.sleep(0.01)
            yield f'http://127.0.0.1:{sock.getsockname()[1]}'
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()


def test_real_fastapi_dashboard_and_probe_end_to_end(tmp_path, monkeypatch):
    """Real HTTP via loopback proxy; execute only in-memory stub tools, never AWS."""
    import sys
    from service.app import create_app
    from service.queue import LocalQueue
    from state import InMemoryStore

    monkeypatch.setenv('TOOL_CLIENT', 'local')
    monkeypatch.setenv('MODEL_MODE', 'stub')
    store, queue = InMemoryStore(), LocalQueue()
    app = create_app(store=store, queue=queue, start_worker=False)
    store.create_task('t29-local', 'Please refund the $45.00 I paid for the headphones in order ORD-1001.')
    queue.send({'taskId': 't29-local', 'iteration': 0})
    for _ in range(12):
        if store.get_task('t29-local').status == 'DONE':
            break
        app.state.worker.process(*queue.receive(wait_seconds=0)[0])
    assert store.get_task('t29-local').status == 'DONE'
    with fastapi_server(app) as api, http_server(functools.partial(Handler, upstream=api)) as dashboard:
        script = '''
const assert = require('node:assert/strict');
const data = require('./dashboard/data.js');
(async()=>{
 const base=process.argv[1];
 const manifest=data.manifest('{"taskIds":["t29-local","missing"]}');
 const result=await data.load(async path=>{
  const r=await fetch(base+'/api'+path); return {status:r.status,body:await r.json()};
 },manifest);
 assert.equal(result.counts.total,1);
 assert.equal(result.tasks.length,2);
 assert.equal(result.tasks[0].status,'DONE');
 assert.equal(result.tasks[0].outcome,'{"finalAction":"refunded","reason":"ok","refund":{"orderId":"ORD-1001","amount":45},"notified":true}');
 assert.equal(result.outboxCount,2);
 assert.equal(result.tasks[1].status,'Unknown');
 assert.equal(result.health.ok,false); // worker deliberately disabled
 assert(result.warnings.some(w=>w.includes('503')));
 const page=await fetch(base+'/'); assert(page.ok);
 assert((await page.text()).includes('Monitored tasks'));
 console.log('FastAPI dashboard integration passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
        result = subprocess.run(['node', '-e', script, dashboard], capture_output=True, text=True, timeout=15)
        assert result.returncode == 0, result.stdout + result.stderr
        result = subprocess.run([sys.executable, 'experiments/probe.py', '--url', api, '--count', '3',
                                 '--interval', '0.01', '--run-id', 't29-local', '--output', str(tmp_path / 'probe.csv')],
                                capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr
        import csv
        with (tmp_path / 'probe.csv').open() as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 3
        assert all(r['statusCode'] == '200' and r['success'] == 'true' and r['region'] for r in rows)
        assert all(r['timestamp'] and r['completedAt'] and float(r['latencyMs']) >= 0 and not r['error'] for r in rows)
        from experiments.metrics import read_probes
        parsed, issues = read_probes(tmp_path / 'probe.csv')
        assert not issues and parsed == rows


def test_proxy_restricts_routes_origins_credentials_and_redirects():
    seen = []
    class Upstream(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, dict(self.headers)))
            if self.path == '/health':
                self.send_response(302)
                self.send_header('Location', '/status')
                self.end_headers()
                return
            if self.path == '/region-health':
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b'{"ok":false}')
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"counts":{}}')
    with http_server(Upstream) as api, http_server(functools.partial(Handler, upstream=api)) as dashboard:
        with urlopen(Request(dashboard + '/', headers={'Sec-Fetch-Site': 'cross-site', 'Sec-Fetch-Mode': 'navigate'})) as response:
            assert response.status == 200  # opening a link must load the public UI
            assert b'Multi-Region Durable' in response.read()
        with urlopen(Request(dashboard + '/api/status', headers={'Authorization':'secret', 'Cookie':'secret'})) as response:
            assert response.status == 200
            assert response.headers['X-Content-Type-Options'] == 'nosniff'
            assert response.headers['Access-Control-Allow-Origin'] is None
            assert "connect-src 'self'" in response.headers['Content-Security-Policy']
        assert not any(k.lower() in ('authorization', 'cookie') for k in seen[0][1])
        for path in ['/api/tasks', '/api/tasks/../status', '/api/status?url=http://elsewhere', '/api//elsewhere', '/api/%2e%2e/status', '/serve.py']:
            with pytest.raises(HTTPError) as error:
                urlopen(dashboard + path)
            assert error.value.code == 404
        for headers in [{'Host':'evil.example'}, {'Origin':'https://evil.example'}, {'Origin':'null'}, {'Sec-Fetch-Site':'cross-site'}]:
            with pytest.raises(HTTPError) as error:
                urlopen(Request(dashboard + '/api/status', headers=headers))
            assert error.value.code == 403
        with pytest.raises(HTTPError) as error:
            urlopen(Request(dashboard + '/api/status', data=b'{}'))
        assert error.value.code == 501
        before = len(seen)
        with pytest.raises(HTTPError) as error:
            urlopen(dashboard + '/api/health')
        assert error.value.code == 502
        assert len(seen) == before + 1  # redirect was not followed
        with pytest.raises(HTTPError) as error:
            urlopen(dashboard + '/api/region-health')
        assert error.value.code == 503
        assert json.loads(error.value.read()) == {'ok': False}


@pytest.mark.parametrize('body, truncated', [(b'not JSON', False), (b'x' * 1_048_577, False), (b'{}', True)])
def test_proxy_rejects_malformed_oversized_or_truncated_upstream(body, truncated):
    class Upstream(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            if truncated:
                self.send_header('Content-Length', str(len(body) + 10))
            self.end_headers()
            self.wfile.write(body)
    with http_server(Upstream) as api, http_server(functools.partial(Handler, upstream=api)) as dashboard:
        with pytest.raises(HTTPError) as error:
            urlopen(dashboard + '/api/status')
        assert error.value.code == 502


def test_proxy_unreachable_api_and_url_validation():
    for url in ['ftp://example.com', 'http://user:secret@example.com', 'http://example.com/path', 'http://example.com/?q=1', 'http://example.com/#fragment', 'http://example.com:bad']:
        with pytest.raises(argparse.ArgumentTypeError):
            api_url(url)
    assert api_url('https://durable-agents.click/') == 'https://durable-agents.click'
    with socket.socket() as unused:
        unused.bind(('127.0.0.1', 0))
        api = f'http://127.0.0.1:{unused.getsockname()[1]}'
    with http_server(functools.partial(Handler, upstream=api)) as dashboard:
        with pytest.raises(HTTPError) as error:
            urlopen(dashboard + '/api/status')
        assert error.value.code == 502


def test_t55_fixed_assets_do_not_expose_arbitrary_evidence():
    with http_server(functools.partial(Handler, upstream='http://127.0.0.1:1')) as dashboard:
        for route in ['/evidence.js', '/presentation.js', '/replay.json', '/results.json',
                      '/results.schema.json', '/charts/work_lost.png', '/charts/task_recovery_seconds.png']:
            with urlopen(dashboard + route) as response:
                assert response.status == 200
                assert response.read()
        with urlopen(dashboard + '/results.json') as response:
            data = json.load(response)
            assert data['status'] == 'final'
            assert (data['counts']['completed'], data['counts']['omitted'], data['counts']['pending']) == (28, 2, 0)
        for route in ['/../docs/t53-results/results.json', '/replay.json/../../infra/deploy.auto.tfvars',
                      '/docs/t53-results/results.json', '/charts/../results.json', '/charts/no.png']:
            with pytest.raises(HTTPError) as exc:
                urlopen(dashboard + route)
            assert exc.value.code == 404


def test_t55_replay_provenance_and_corrected_calculator():
    import hashlib
    replay = json.loads(Path('dashboard/replay.json').read_text())
    assert replay['schemaVersion'] == 't55.replay.v1'
    assert replay['qualification'].startswith('experiments.metrics.regional_resume')
    assert len(replay['taskIds']) == 5
    resumes = [e for e in replay['events'] if e['eventType'] == 'task_resumed']
    assert len(resumes) == 5
    assert {e['recovery'] for e in resumes} == {'verified_cross_region'}
    assert all(e['region'] == 'us-west-2' for e in resumes)
    assert sum(e['eventType'] == 'terminal_snapshot' for e in replay['events']) == 5
    assert all(len(s['sha256']) == 64 for s in replay['sources'])
    text = json.dumps(replay)
    assert '/Users/' not in text and 'arn:aws:' not in text and 'i-09ce' not in text
    assert 'No genuine external probe CSV' in text
    assert replay['metrics']['task_recovery_seconds']['regional_takeovers']
    assert replay['duplicates']['confirmedDuplicatePhysicalEffects'] is None


def test_t55_missing_fixed_asset_is_a_clear_404(tmp_path, monkeypatch):
    import dashboard.serve
    monkeypatch.setattr(dashboard.serve, 'ROOT', tmp_path)
    with http_server(functools.partial(Handler, upstream='http://127.0.0.1:1')) as dashboard:
        with pytest.raises(HTTPError) as exc:
            urlopen(dashboard + '/replay.json')
        assert exc.value.code == 404
        assert json.loads(exc.value.read()) == {'error': 'Saved dashboard asset unavailable'}


def test_t55_builder_preserves_checkpoint_versions_and_rejects_cross_run_sources(tmp_path):
    from scripts.prepare_dashboard_replay import build
    # Synthetic test packet exercises the real shared calculator, never an AWS source.
    run = 'fixture'
    folder = tmp_path / run
    folder.mkdir()
    events = []
    def event(time, kind, region='us-east-1', task='t', **details):
        events.append({'timestamp': f'2026-01-01T00:00:{time:02d}+00:00', 'runId': run,
                       'eventType': kind, 'region': region, 'taskId': task, 'iteration': 0,
                       'details': details})
    event(0, 'iteration_started', attemptId='fixture-attempt')
    event(1, 'checkpoint_saved', version=3)
    event(2, 'failure_injected', task=None, failureId='f', affectedTaskIds=['t'])
    event(3, 'task_resumed', region='us-west-2', previousRegion='us-east-1', failureId='f', resumeIteration=0)
    (folder / 'calculator-events.jsonl').write_text('\n'.join(map(json.dumps, events)))
    context = {'runId': run, 'setup': 'C', 'scenario': 'S1', 'regions': {'A': 'us-east-1', 'B': 'us-west-2'},
               'taskIds': ['t'], 'observationEnd': '2026-01-01T00:00:05+00:00', 'provenance': {'fixture': 'synthetic test packet'},
               'tasks': {'t': {'status': 'DONE', 'observedAt': '2026-01-01T00:00:05+00:00',
                               'expectedOutcome': {'finalAction': 'refunded'}, 'actualOutcome': {'finalAction': 'refunded'}}}}
    (folder / 'snapshot-context.json').write_text(json.dumps(context))
    (folder / 'offline-outcome-check.jsonl').write_text(json.dumps({'taskId': 't', 'correct': True}))
    (folder / 'offline-table-history-audit.json').write_text(json.dumps({'moneyExecutions': 0, 'moneyKeys': 0, 'duplicates': 0, 'duplicateKeys': {}}))
    (folder / 'duplicate-observations.json').write_text(json.dumps({'observedDuplicateOutboxRows': 0, 'loggedDuplicateAttempts': 0, 'confirmedDuplicatePhysicalEffects': None, 'coverageComplete': False}))
    raw = tmp_path / 'portable-evidence' / 'raw' / run
    raw.mkdir(parents=True)
    (raw / 'agent_state_us-west-2.json').write_text('[]')
    replay = build(tmp_path, run)
    assert next(e for e in replay['events'] if e['eventType'] == 'checkpoint_saved')['checkpointVersion'] == 3
    assert next(e for e in replay['events'] if e['eventType'] == 'task_resumed')['recovery'] == 'verified_cross_region'
    events[-1]['region'] = 'us-east-1'
    (folder / 'calculator-events.jsonl').write_text('\n'.join(map(json.dumps, events)))
    assert next(e for e in build(tmp_path, run)['events'] if e['eventType'] == 'task_resumed')['recovery'] == 'unknown'
    context['scenario'] = 'S0'
    (folder / 'snapshot-context.json').write_text(json.dumps(context))
    assert next(e for e in build(tmp_path, run)['events'] if e['eventType'] == 'task_resumed')['recovery'] == 'same_region'
    events[-1]['runId'] = 'another-run'
    (folder / 'calculator-events.jsonl').write_text('\n'.join(map(json.dumps, events)))
    with pytest.raises(ValueError, match='run identity'):
        build(tmp_path, run)
    with pytest.raises(ValueError, match='Invalid run ID'):
        build(tmp_path, '../fixture')
