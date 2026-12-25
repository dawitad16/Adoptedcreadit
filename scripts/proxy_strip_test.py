"""Reproduces the live-preview problem: a reverse proxy that STRIPS the Authorization header.
Usage: python3 scripts/proxy_strip_test.py  (runs a proxy on :8123 -> :8000, stripping Authorization)
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.request
import urllib.error

UPSTREAM = "http://localhost:8000"
# Worst case: a host proxy that strips ALL auth transports (Authorization, X-Auth-Token, Cookie)
DROP = {"authorization", "x-auth-token", "cookie"}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _forward(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {}
        for k, v in self.headers.items():
            if k.lower() in DROP or k.lower() in ("host", "connection", "content-length"):
                continue
            headers[k] = v
        req = urllib.request.Request(UPSTREAM + self.path, data=body, headers=headers, method=self.command)
        try:
            resp = urllib.request.urlopen(req, timeout=20)
            status, resp_headers, data = resp.status, resp.getheaders(), resp.read()
        except urllib.error.HTTPError as e:
            status, resp_headers, data = e.code, e.headers.items(), e.read()
        except Exception as e:
            status, resp_headers, data = 502, [], str(e).encode()
        self.send_response(status)
        for k, v in resp_headers:
            if k.lower() in ("transfer-encoding", "connection", "content-length"):
                continue
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = _forward
    do_POST = _forward
    do_PUT = _forward
    do_DELETE = _forward


if __name__ == "__main__":
    print("Proxy on http://127.0.0.1:8123 -> http://localhost:8000 (drops Authorization header)")
    ThreadingHTTPServer(("127.0.0.1", 8123), Handler).serve_forever()
