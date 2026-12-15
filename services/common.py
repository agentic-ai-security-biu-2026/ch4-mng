"""Small helpers shared by the services. Standard library only."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_write_lock = threading.Lock()


class JSONHandler(BaseHTTPRequestHandler):
    """Request handler that speaks JSON and keeps the console quiet."""

    def log_message(self, *args: object) -> None:
        return

    def reply(self, code: int, obj: object) -> None:
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def body(self) -> object:
        """The parsed JSON body. Raises ValueError if it is not valid JSON."""
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode() or "{}")

    def bearer(self) -> str:
        auth = self.headers.get("Authorization", "")
        return auth[len("Bearer "):] if auth.startswith("Bearer ") else ""


def token_is(given: str, expected: str) -> bool:
    """Constant-time token compare. An empty expected token never matches."""
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def args_sha256(args: dict) -> str:
    """Hash of the call's arguments in canonical JSON, so equal arguments always hash equal."""
    canon = json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def append_jsonl(path: str, obj: dict) -> None:
    """Append one JSON line and flush it to disk before returning."""
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    with _write_lock, open(path, "a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())


def call_json(method: str, url: str, token: str, body: object = None,
              timeout: float = 5, headers: dict | None = None) -> tuple[int, object]:
    """Send a JSON request. Returns (status, parsed body).
    Raises OSError when the service cannot be reached."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status, raw = resp.status, resp.read()
    except urllib.error.HTTPError as err:
        status, raw = err.code, err.read()
    try:
        return status, json.loads(raw or b"null")
    except ValueError:
        return status, None


def serve(handler: type[BaseHTTPRequestHandler], port: int) -> None:
    ThreadingHTTPServer(("0.0.0.0", port), handler).serve_forever()
