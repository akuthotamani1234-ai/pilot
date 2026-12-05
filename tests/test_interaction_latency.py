"""R1: interaction latency (lab, INP-style) from the generated tests' own clicks, read from the browser's Event Timing.

  real browser  the real generated-test conftest (backend/templates/conftest.py) on a local page with a planted slow
                click handler (it blocks the page for 300 ms): the slow click is measured above 250 ms, the fast one is
                not; WebKit (no Event Timing) says "not measured", never a number
  run summary   the executor joins the worst interaction to performance.json; the inp_ms budget flags it
"""
import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import pytest

from backend.perf_metrics import summarize_interactions
from backend.portfolio_gates import evaluate_performance, perf_budgets

ROOT = Path(__file__).resolve().parent.parent
PAGE = b"""<html><head><title>Latency</title></head><body>
<button id="fast" onclick="document.getElementById('out').textContent='fast done'">Fast</button>
<button id="slow" onclick="const t=performance.now(); while (performance.now()-t < 300) {};
 document.getElementById('out').textContent='slow done'">Slow</button>
<p id="out"></p></body></html>"""

TESTS = '''from playwright.sync_api import expect


def test_fast(page):
    page.goto(BASE)
    page.click("#fast")
    expect(page.locator("#out")).to_have_text("fast done")


def test_slow(page):
    page.goto(BASE)
    page.click("#slow")
    expect(page.locator("#out")).to_have_text("slow done")
'''


class Quiet(SimpleHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)

    def log_message(self, *a):
        pass


@pytest.fixture
def site():
    srv = HTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/"
    srv.shutdown()


def _run(tmp_path, site, engine):
    tests = tmp_path / "generated_tests"
    tests.mkdir()
    shutil.copy(ROOT / "backend" / "templates" / "conftest.py", tests / "conftest.py")
    shutil.copy(ROOT / "backend" / "templates" / "pytest.ini", tests / "pytest.ini")
    (tests / "test_site.py").write_text(TESTS.replace("BASE", repr(site)))
    results = tmp_path / "results.jsonl"
    env = {**{k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_XDIST", "PYTEST_CURRENT"))},
           "QA_RESULTS_FILE": str(results), "QA_RUN_DIR": str(tmp_path), "QA_BASE_URL": site,
           "QA_TARGET_LOCAL": "1", "QA_ALLOWED_HOSTS": "127.0.0.1", "QA_LIVE_FRAMES": "false", "QA_TRACES": "false",
           "QA_SCREENSHOT_DIR": str(tmp_path / "shots"), "PYTHONPATH": "",
           "QA_BROWSER": json.dumps({"name": engine, "engine": engine, "channel": ""})}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", "."],
                          cwd=tests, env=env, capture_output=True, text=True, timeout=300, check=False)
    assert results.exists(), done.stdout[-2000:] + done.stderr[-2000:]
    return {json.loads(ln)["test"]: json.loads(ln) for ln in results.read_text().splitlines()}


@pytest.mark.parametrize("engine", ["chromium", "firefox"])
def test_a_slow_click_handler_is_measured_from_the_tests_own_click(tmp_path, site, engine):
    got = _run(tmp_path, site, engine)
    assert got["test_fast"]["outcome"] == got["test_slow"]["outcome"] == "passed"
    slow, fast = got["test_slow"]["interaction"], got["test_fast"]["interaction"]
    assert slow["measured"] and slow["worst_ms"] >= 250, slow  # (the planted 300 ms handler)
    assert fast["measured"] and fast.get("worst_ms", 0) < 250, fast
    summary = summarize_interactions(list(got.values()))
    assert summary["interaction_latency_ms"] == slow["worst_ms"] and summary["slowest"][0]["test"] == "test_slow"
    v = evaluate_performance({"interaction_latency_ms": summary["interaction_latency_ms"]}, perf_budgets("inp_ms=200"))
    assert v["verdict"] == "fail" and v["findings"][0]["metric"] == "interaction_latency_ms"


def test_webkit_without_event_timing_says_not_measured(tmp_path, site):
    got = _run(tmp_path, site, "webkit")
    assert got["test_slow"]["outcome"] == "passed"
    inter = got["test_slow"].get("interaction")
    if inter and inter.get("measured"):  # (a WebKit build that gained Event Timing: then it must see the slow click)
        assert inter["worst_ms"] >= 250
    else:
        assert inter == {"measured": False, "why": "this browser does not expose Event Timing"}
        summary = summarize_interactions(list(got.values()))
        assert summary["tests_unsupported"] == 2 and "interaction_latency_ms" not in summary


def test_the_executor_joins_interaction_latency_to_the_lab_timings(tmp_path):
    from backend.agents.executor import _merge_interaction_latency
    (tmp_path / "performance.json").write_text(json.dumps({"measurement": "lab", "load_ms": 100, "unavailable": {}}))
    results = [{"test": "t1", "interaction": {"measured": True, "interactions": 2, "worst_ms": 320.0,
                                               "worst_event": "click", "worst_page": "/cart"}},
               {"test": "t2", "interaction": {"measured": False, "why": "x"}}, {"test": "t3"}]
    _merge_interaction_latency(tmp_path, results)
    perf = json.loads((tmp_path / "performance.json").read_text())
    assert perf["load_ms"] == 100 and perf["interaction_latency_ms"] == 320.0
    assert perf["interaction"]["tests_measured"] == 1 and perf["interaction"]["tests_unsupported"] == 1
    assert evaluate_performance(perf)["verdict"] == "pass"  # (default budget 500 ms)
    assert evaluate_performance(perf, perf_budgets("inp_ms=200"))["findings"][0]["observed"] == 320.0


def test_no_measurement_never_reads_as_fast(tmp_path):
    from backend.agents.executor import _merge_interaction_latency
    _merge_interaction_latency(tmp_path, [{"test": "t", "interaction": {"measured": False, "why": "x"}}])
    perf = json.loads((tmp_path / "performance.json").read_text())
    assert "interaction_latency_ms" not in perf and "interaction_latency_ms" in perf["unavailable"]
    assert "interaction_latency_ms" in evaluate_performance({"load_ms": 1, **perf})["not_measured"]
    _merge_interaction_latency(tmp_path / "none", [{"test": "t"}])  # (no test recorded anything: nothing written)
    assert not (tmp_path / "none").exists()
