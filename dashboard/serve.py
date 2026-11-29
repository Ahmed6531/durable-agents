"""Loopback dashboard and fixed, read-only same-origin API proxy (no AWS SDK)."""
import argparse
import json
import re
from functools import partial
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
LIMIT = 1_048_576


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api_url(value):
    parts = urlsplit(value)
    if (parts.scheme not in ('http', 'https') or not parts.hostname
            or parts.username is not None or parts.password is not None
            or parts.path not in ('', '/') or parts.query or parts.fragment):
        raise argparse.ArgumentTypeError('API must be an HTTP(S) origin without credentials, path, query or fragment')
    try:
        parts.port
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return value.rstrip('/')


class Handler(BaseHTTPRequestHandler):
    def __init__(self, *args, upstream, **kwargs):
        self.upstream = upstream
        super().__init__(*args, **kwargs)

    def reply(self, status, body, content_type='application/json'):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; connect-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        origin = f'http://127.0.0.1:{self.server.server_port}'
        # Reject DNS rebinding and cross-origin browser reads of the local proxy.
        if (self.headers.get('Host') != origin.removeprefix('http://')
                or self.headers.get('Origin', origin) != origin
                or (self.path.startswith('/api/') and self.headers.get('Sec-Fetch-Site') == 'cross-site')):
            self.reply(403, b'{"error":"Use the printed loopback URL"}')
            return
        if self.path.startswith('/api/'):
            path = self.path[4:]
            if not re.fullmatch(r'/(health|region-health|status|outbox|tasks/[A-Za-z0-9_-]+)', path):
                self.reply(404, b'{"error":"Read-only route not allowed"}')
                return
            try:
                # Do not forward browser credentials, proxy settings or redirects.
                opener = build_opener(ProxyHandler({}), NoRedirect())
                try:
                    response = opener.open(Request(self.upstream + path, headers={'Accept': 'application/json'}), timeout=3)
                except HTTPError as exc:
                    response = exc
                with response:
                    body = response.read(LIMIT + 1)
                    if len(body) > LIMIT:
                        raise ValueError('API response exceeds 1 MiB')
                    if getattr(response, 'length', 0):
                        raise ValueError('Incomplete API response')
                    json.loads(body)
                    self.reply(response.code, body)
            except (URLError, OSError, HTTPException, ValueError, RecursionError) as exc:
                self.reply(502, json.dumps({'error': f'API unavailable: {exc}'}).encode())
            return
        files = {'/': ('index.html', 'text/html; charset=utf-8'),
                 '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                 '/data.js': ('data.js', 'text/javascript; charset=utf-8'),
                 '/evidence.js': ('evidence.js', 'text/javascript; charset=utf-8'),
                 '/presentation.js': ('presentation.js', 'text/javascript; charset=utf-8'),
                 '/replay.json': ('replay.json', 'application/json'),
                 '/results.json': ('../docs/t53-final-results/results.json', 'application/json'),
                 '/results.schema.json': ('../docs/t53-results.schema.json', 'application/json'),
                 '/style.css': ('style.css', 'text/css; charset=utf-8')}
        for chart in ('failover_time_seconds', 'task_recovery_seconds', 'work_lost', 'duplicate_executions', 'cost_per_task_usd'):
            files[f'/charts/{chart}.png'] = (f'../docs/t53-final-results/{chart}.png', 'image/png')
        name, content_type = files.get(self.path.split('?')[0], (None, None))
        if name is None:
            self.reply(404, b'{"error":"Not found"}')
        else:
            try:
                body = (ROOT / name).read_bytes()
            except OSError:
                self.reply(404, b'{"error":"Saved dashboard asset unavailable"}')
                return
            self.reply(200, body, content_type)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api', type=api_url, default='http://durable-agents.click')
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    with ThreadingHTTPServer(('127.0.0.1', args.port), partial(Handler, upstream=args.api)) as server:
        print(f'Dashboard: http://127.0.0.1:{server.server_port} (API: {args.api})', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
