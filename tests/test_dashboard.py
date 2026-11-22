import subprocess
from pathlib import Path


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
