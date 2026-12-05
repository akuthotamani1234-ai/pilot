"""A local webhook receiver for API tests (W9): the API under test calls back, Qpilot records what arrived and checks it.

  WebhookReceiver   a small HTTP server on 127.0.0.1 (a free port) that records every POST / PUT it receives: its
                    path, headers (secrets redacted in evidence) and JSON body. Only the API under test can reach it
                    when that API runs on this machine / network - a public API cannot call 127.0.0.1, so for those
                    a webhook test reports that it could not be delivered (never a pass).
  signature_ok      an HMAC-SHA256 signature of the raw body with the run's shared secret ("sha256=<hex>" or
                    "<hex>", compared in constant time). The secret is never written to evidence.
  spec_webhooks     the documented webhook payloads of an OpenAPI 3.1 document ("webhooks") and of operation
                    callbacks: name -> JSON schema (for the payload schema check).
Limits: at most 200 deliveries of at most 1 MB each are kept; the receiver answers 204 and does nothing else.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 1_000_000
MAX_DELIVERIES = 200


class WebhookReceiver:
    def __init__(self, host: str = "127.0.0.1"):
        self.host = host
        self.deliveries: list[dict] = []
        self._lock = threading.Lock()
        self._srv = None
        self.url = ""

    def __enter__(self):
        receiver = self

        class H(BaseHTTPRequestHandler):
            def _take(self):
                n = min(int(self.headers.get("Content-Length") or 0), MAX_BODY)
                raw = self.rfile.read(n) if n else b""
                try:
                    data = json.loads(raw or b"null")
                except ValueError:
                    data = None
                with receiver._lock:
                    if len(receiver.deliveries) < MAX_DELIVERIES:
                        receiver.deliveries.append({"method": self.command, "path": self.path, "raw": raw,
                                                    "headers": dict(self.headers.items()),
                                                    "json": data, "at": time.time()})
                self.send_response(204)
                self.end_headers()

            do_POST = do_PUT = _take

            def log_message(self, *a):
                pass

        self._srv = ThreadingHTTPServer((self.host, 0), H)
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        self.url = f"http://{self.host}:{self._srv.server_address[1]}/hook"
        return self

    def __exit__(self, *a):
        if self._srv:
            self._srv.shutdown()
            self._srv.server_close()

    def wait(self, since: float, within_ms: int, match=None) -> dict | None:
        """The first delivery that arrived after `since` (and that `match(delivery)` accepts) within the time."""
        end = time.time() + within_ms / 1000
        while True:
            with self._lock:
                got = next((d for d in self.deliveries if d["at"] >= since and (match is None or match(d))), None)
            if got or time.time() >= end:
                return got
            time.sleep(0.05)


def signature_ok(raw: bytes, header_value: str, secret: str) -> bool:
    if not (header_value and secret):
        return False
    want = hmac.new(secret.encode(), raw or b"", hashlib.sha256).hexdigest()
    got = header_value.strip()
    if got.lower().startswith("sha256="):
        got = got[7:]
    return hmac.compare_digest(want, got.lower())


def spec_webhooks(spec: dict) -> dict[str, dict]:
    """name -> the JSON schema of its payload (OpenAPI 3.1 'webhooks', and the callbacks of operations)."""
    from .api_testing import _ref
    out: dict[str, dict] = {}

    def body_schema(item) -> dict:
        for method in ("post", "put"):
            op = (item or {}).get(method) if isinstance(item, dict) else None
            if isinstance(op, dict):
                rb = _ref(spec, op.get("requestBody") or {})
                return _ref(spec, ((rb.get("content") or {}).get("application/json") or {}).get("schema")) or {}
        return {}
    for name, item in (spec.get("webhooks") or {}).items():
        out[str(name)] = body_schema(_ref(spec, item))
    for item in (spec.get("paths") or {}).values():
        for op in (item or {}).values() if isinstance(item, dict) else []:
            for name, cb in ((op or {}).get("callbacks") or {}).items() if isinstance(op, dict) else []:
                for expr in (_ref(spec, cb) or {}).values():
                    out.setdefault(str(name), body_schema(_ref(spec, expr)))
    return out
