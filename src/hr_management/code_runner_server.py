"""The code-runner service: runs interview code for the portal, and nothing else.

    python -m hr_management code-runner [--host 127.0.0.1] [--port 8090]

On AWS it runs as a sidecar container in the same ECS task as the portal, started with
**no secrets** (no database URL, no API keys, no app secret key), a read-only root file
system and no Linux capabilities. ECS gives every container of a task the address of the
task role's credentials; the service removes it (and every other ``AWS_*`` variable) from
its own environment at start, and candidate programs always run with an empty environment.
For the strictest setup, run the code runner as its own ECS service with no task role and
point ``HRM_CODE_RUNNER_URL`` at it. The portal sends ``POST /run`` with ``X-Runner-Token``; the service answers
with the program's outputs (it never receives expected answers) — see ``engines/sandbox.py``.

Only the Python standard library is used here, so the service starts in well under a
second and imports nothing from the portal that could hold configuration.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .engines.code_runner import execute_request

log = logging.getLogger("hr_management.code_runner")
MAX_BODY = 8 * 1024 * 1024
MAX_PARALLEL = max(1, int(os.getenv("HRM_CODE_RUNNER_PARALLEL", "4") or 4))
_slots = threading.BoundedSemaphore(MAX_PARALLEL)


class Handler(BaseHTTPRequestHandler):
    server_version = "hrm-code-runner"

    def log_message(self, format: str, *args) -> None:  # noqa: A002 - stdlib signature
        log.info("%s %s", self.address_string(), format % args)

    def _send(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 - stdlib name
        if self.path == "/health":
            self._send(200, {"ok": True})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802 - stdlib name
        if self.path != "/run":
            self._send(404, {"error": "not found"})
            return
        token = os.getenv("HRM_CODE_RUNNER_TOKEN", "")
        if not token or not hmac.compare_digest(self.headers.get("X-Runner-Token", ""), token):
            self._send(401, {"error": "unauthorised"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_BODY:
            self._send(413, {"error": "request too large"})
            return
        try:
            request = json.loads(self.rfile.read(length))
        except json.JSONDecodeError:
            self._send(400, {"error": "bad json"})
            return
        if not _slots.acquire(timeout=30):
            self._send(503, {"supported": False, "error": "busy"})
            return
        try:
            self._send(200, execute_request(request if isinstance(request, dict) else {}))
        finally:
            _slots.release()


def _drop_cloud_credentials() -> None:
    """Nothing in this service needs AWS: forget the task-role credential address and keys."""
    for name in list(os.environ):
        if name.startswith(("AWS_", "ECS_CONTAINER_METADATA")):
            os.environ.pop(name, None)


def serve(host: str, port: int) -> None:
    _drop_cloud_credentials()
    if not os.getenv("HRM_CODE_RUNNER_TOKEN"):
        raise SystemExit("Set HRM_CODE_RUNNER_TOKEN (the same value as the portal) before starting the code runner.")
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"  Code runner listening on http://{host}:{port}  (parallel runs: {MAX_PARALLEL})")
    server.serve_forever()
