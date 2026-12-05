"""D1: lab performance metrics are measured by the browser, never substituted (a load time is never an LCP)."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.perf_metrics import collect, summarize
from backend.portfolio_capture import _performance
from backend.portfolio_gates import evaluate_performance

STABLE = b"""<!doctype html><html><body><h1>Stable page</h1>
<p style="font-size:40px">A large paragraph of text that is the largest contentful element of this page.</p></body></html>"""
# planted defect: a banner inserted above the content after load pushes everything down (a layout shift)
SHIFTING = b"""<!doctype html><html><body><div id="top"></div><h1>Shifting page</h1>
<p style="font-size:40px">A large paragraph of text that moves down when the late banner appears above it.</p>
<script>setTimeout(() => { const d = document.createElement('div'); d.style.height = '400px';
d.textContent = 'late banner'; document.getElementById('top').appendChild(d); }, 150);</script></body></html>"""


class _H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = SHIFTING if self.path.startswith("/shift") else STABLE
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api").sync_playwright().start()
    browser = pw.chromium.launch()
    pg = browser.new_page()
    yield pg
    browser.close()
    pw.stop()


def test_chromium_measures_lcp_cls_and_navigation_on_a_stable_page(site, page):
    page.goto(site + "/stable", wait_until="load")
    page.wait_for_timeout(300)
    m = collect(page)
    assert m["measurement"] == "lab"
    assert m["lcp_ms"] > 0
    assert m["cls"] == 0
    assert m["navigation"]["load_ms"] >= m["navigation"]["dom_content_loaded_ms"] > 0
    assert "largest-contentful-paint" in m["supported"]


def test_planted_layout_shift_is_measured_and_breaks_the_cls_budget(site, page):
    page.goto(site + "/shift", wait_until="load")
    page.wait_for_timeout(600)
    m = collect(page)
    assert m["cls"] > 0.1
    timings = summarize([{"load_time_ms": 50, "perf": m}])
    verdict = evaluate_performance(timings)
    assert verdict["verdict"] == "fail"
    assert [f["metric"] for f in verdict["findings"]] == ["cumulative_layout_shift"]


def test_load_time_is_never_reported_as_lcp():
    # pages with only the tester's own clock (an older run): no LCP, no DOMContentLoaded invented
    t = _performance([{"load_time_ms": 900}, {"load_time_ms": 1100}])
    assert t["page_open_ms"] == 1000
    assert "largest_contentful_paint_ms" not in t
    assert "dom_content_loaded_ms" not in t
    assert set(t["unavailable"]) >= {"largest_contentful_paint_ms", "cumulative_layout_shift", "dom_content_loaded_ms"}
    verdict = evaluate_performance(t)
    assert verdict["verdict"] == "unknown"  # nothing budgeted was measured: never a pass


def test_a_browser_without_the_apis_reports_them_unavailable():
    perf = {"supported": ["navigation", "resource"], "unavailable": ["largest-contentful-paint", "layout-shift"],
            "navigation": {"ttfb_ms": 10, "dom_content_loaded_ms": 120, "load_ms": 200}}
    t = summarize([{"load_time_ms": 210, "perf": perf}])
    assert t["dom_content_loaded_ms"] == 120 and t["load_ms"] == 200
    assert "largest_contentful_paint_ms" in t["unavailable"]
    assert t["browser_unsupported"] == ["largest-contentful-paint", "layout-shift"]
    v = evaluate_performance(t)
    assert v["verdict"] == "pass"
    # (no resource list either: the slow-resource budget is not measured - never a pass)
    # (interaction latency comes from the executed tests, not from the crawl: also not measured here)
    assert set(v["not_measured"]) == {"largest_contentful_paint_ms", "cumulative_layout_shift", "slow_resource_ms",
                                      "interaction_latency_ms"}


def test_nothing_measured_gives_no_summary():
    assert summarize([]) is None
    assert summarize([{"perf": None}]) is None

