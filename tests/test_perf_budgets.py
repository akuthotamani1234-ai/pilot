"""W4: configurable performance budgets; the crawl measures a planted slow resource, layout shift and failed request."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.portfolio_gates import evaluate_performance

# W4: a page with a planted slow script, a late layout shift and a missing picture - the crawl measures all three
SLOW_PAGE = b"""<!doctype html><html><body><div id="top"></div><h1>Catalogue</h1>
<p style="font-size:40px">The largest text block of the catalogue page, moved down by a late banner.</p>
<img src="/missing.png" alt="missing picture"><script src="/slow.js"></script>
<script>setTimeout(() => { const d = document.createElement('div'); d.style.height = '300px';
document.getElementById('top').appendChild(d); }, 100);</script></body></html>"""


class _Slow(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/slow.js"):
            time.sleep(0.9)
            body, kind, code = b"window.loaded = 1;", "application/javascript", 200
        elif self.path.startswith("/missing"):
            body, kind, code = b"", "image/png", 404
        else:
            body, kind, code = SLOW_PAGE, "text/html", 200
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_budgets_are_configurable_and_checked():
    from backend.portfolio_gates import DEFAULT_PERF_BUDGETS, perf_budgets
    b = perf_budgets("lcp_ms=2500, cls=0.05,slow_resource_ms=500")
    assert b["largest_contentful_paint_ms"] == 2500 and b["cumulative_layout_shift"] == 0.05
    assert b["load_ms"] == DEFAULT_PERF_BUDGETS["load_ms"]
    for bad in ("speed=3", "lcp_ms=fast", "cls=0"):
        with pytest.raises(ValueError):
            perf_budgets(bad)


def test_crawl_finds_the_planted_slow_resource_layout_shift_and_failed_request(tmp_path, monkeypatch):
    from backend.agents import discovery
    from backend.config import settings
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    for k, v in {"headless": True, "max_pages": 1, "swarm_sample": 0, "a11y_check": False,
                 "perf_budgets": "slow_resource_ms=500,cls=0.1"}.items():
        monkeypatch.setattr(settings, k, v)
    try:
        discovery.discovery_agent({"url": url, "run_dir": str(tmp_path), "site_key": "perf", "log": []})
    finally:
        srv.shutdown()
    t = json.loads((tmp_path / "performance.json").read_text())
    assert t["measurement"] == "lab" and t["slow_resource_threshold_ms"] == 500
    assert [r["url"].rsplit("/", 1)[-1] for r in t["slow_resources"]] == ["slow.js"] and t["slow_resources"][0]["ms"] >= 800
    assert t["failed_requests"] >= 1 and "missing.png" in t["failed_request_examples"][0]["url"]
    from backend.portfolio_capture import _budgets
    v = evaluate_performance(t, _budgets())
    kinds = {f["kind"] for f in v["findings"]}
    assert "slow_resource" in kinds and v["verdict"] == "fail"
    assert any(f["metric"] == "cumulative_layout_shift" for f in v["findings"])
    from backend.agents.reporter import _perf_html
    html = _perf_html(tmp_path)
    assert "slow.js" in html and "over budget" in html and "not real-user data" in html
