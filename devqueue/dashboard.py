"""Read-only loopback dashboard; mutations remain on the authenticated Unix socket."""
from __future__ import annotations

import hmac
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .common import rpc


def serve_dashboard(state_dir: Path, port: int = 8765) -> None:
    if not 1024 <= port <= 65535:
        raise ValueError("Choose a port from 1024 to 65535.")
    here = Path(__file__).parent
    assets = {
        "/": ("dashboard.html", "text/html; charset=utf-8"),
        "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
        "/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8"),
    }
    files = {path: ((here / name).read_bytes(), kind) for path, (name, kind) in assets.items()}
    # Static assets hold no data. The token (kept in the URL fragment, which
    # browsers never send) gates job commands and paths for other local users.
    token = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host", "") not in (f"localhost:{port}", f"127.0.0.1:{port}"):
                self.send_error(403, "Loopback Host required")
                return
            if self.path in files:
                (body, content_type), status = files[self.path], 200
            elif self.path == "/api/status":
                supplied = self.headers.get("X-DevQueue-Token", "")
                if not hmac.compare_digest(supplied.encode(), token.encode()):
                    self.send_error(401, "Dashboard token required")
                    return
                try:
                    body = json.dumps(rpc(state_dir, {"action": "status"}, timeout=5), ensure_ascii=False).encode()
                    status = 200
                except Exception as exc:
                    body = json.dumps({"error": str(exc)}).encode()
                    status = 503
                content_type = "application/json; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Read-only dashboard: http://localhost:{port}/#{token}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
