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
    for script in ("dashboard/data.js", "dashboard/app.js"):
        result = subprocess.run(["node", "--check", script], capture_output=True, text=True, timeout=5)
        assert result.returncode == 0, result.stderr
    result = subprocess.run(["node", "--test", "tests/dashboard.test.cjs"], capture_output=True, text=True, timeout=10)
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
            for path, expected in (("/", b'Durable agents'), ("/app.js", b'fetch('), ("/data.js", b'normalize'), ("/style.css", b'@media')):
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
            assert b'Durable agents' in response.read()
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
