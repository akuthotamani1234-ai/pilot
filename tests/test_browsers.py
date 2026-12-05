"""W1/W2: the generated tests really run in the chosen browser and screen size, the run records what it launched, and a
cross-browser comparison finds a defect that exists in one browser only. A browser not installed here is skipped and
reported as not verified (never a pass)."""
import http.server
import json
import shutil
import threading

import pytest

from backend import browsers
from backend.config import settings

# planted defect: the Buy button is hidden in Firefox only (a browser-specific bug a single-browser run never sees)
PAGE = b"""<!doctype html><meta name="viewport" content="width=device-width"><title>Shop</title><h1>Shop</h1><button id="buy">Buy</button>
<script>if (navigator.userAgent.includes('Firefox')) document.getElementById('buy').style.display = 'none';</script>"""
INSTALLED = browsers.installed()


def _need(name):
    if not INSTALLED.get(name):
        pytest.skip(f"{name} is not installed on this machine - not verified ({browsers.install_hint(name)})")


@pytest.fixture(scope="module")
def site():
    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _run(tmp_path, monkeypatch, url, browser, viewport="desktop", name=None):
    from backend.agents.executor import _read, _run_pytest
    from backend.agents.script_generator import TEMPLATES
    run = tmp_path / (name or f"run_{browser}_{viewport}")
    tests = run / "generated_tests"
    tests.mkdir(parents=True)
    shutil.copy(TEMPLATES / "conftest.py", tests / "conftest.py")
    shutil.copy(TEMPLATES / "pytest.ini", tests / "pytest.ini")
    engine = browsers.ENGINES[browser][0]
    (tests / "test_shop.py").write_text(
        "from playwright.sync_api import expect\n\n\n"
        # the test itself checks which engine and size it got: a pass proves the selection reached the test
        f"def test_runs_in_the_chosen_browser(page):\n    page.goto({url + '/'!r})\n"
        f"    assert page.context.browser.browser_type.name == {engine!r}\n"
        f"    assert page.evaluate('window.innerWidth') == {browsers.parse_viewport(viewport)['width']}\n\n\n"
        f"def test_buy_button_is_visible(page):\n    page.goto({url + '/'!r})\n"
        "    expect(page.locator('#buy')).to_be_visible(timeout=2000)\n", encoding="utf-8")
    monkeypatch.setattr(settings, "headless", True)
    monkeypatch.setattr(settings, "test_workers", 1)
    monkeypatch.setattr(settings, "test_browser", browser)
    monkeypatch.setattr(settings, "test_viewport", viewport)
    _run_pytest({"url": url + "/", "crawl": {"approved_hosts": ["127.0.0.1"]}, "app_map": [], "login": {}},
                tests, run / "results.jsonl", run / "shots", traces=False)
    return run, {r["test"]: r for r in _read(run / "results.jsonl")}


def test_unknown_browser_and_bad_sizes_are_refused():
    with pytest.raises(ValueError, match="Unknown browser"):
        browsers.spec("safari")
    for bad in ("huge", "10x10", "9999x9999", "1280"):
        with pytest.raises(ValueError):
            browsers.parse_viewport(bad)
    assert browsers.parse_viewport("1280x720") == {"name": "1280x720", "width": 1280, "height": 720, "mobile": False}
    assert browsers.spec("Edge")["browser"] == {"name": "msedge", "engine": "chromium", "channel": "msedge"}
    # Firefox has no mobile emulation: size and touch only (is_mobile would make Playwright raise)
    mob = browsers.parse_viewport("mobile")
    assert "is_mobile" not in browsers.context_options("firefox", mob)
    assert browsers.context_options("webkit", mob)["is_mobile"] is True


def test_executor_refuses_an_unknown_browser_before_any_test(monkeypatch):
    from backend.agents.executor import _browser_env
    monkeypatch.setattr(settings, "test_browser", "netscape")
    with pytest.raises(ValueError):
        _browser_env()


@pytest.mark.parametrize("browser", ["chromium", "firefox", "webkit"])
def test_generated_tests_run_in_the_selected_engine(tmp_path, monkeypatch, site, browser):
    _need(browser)
    run, got = _run(tmp_path, monkeypatch, site, browser)
    assert got["test_runs_in_the_chosen_browser"]["outcome"] == "passed", got["test_runs_in_the_chosen_browser"]
    assert got["test_runs_in_the_chosen_browser"]["browser"] == browser
    info = browsers.read_run_browser(run)
    assert info["engine"] == browsers.ENGINES[browser][0] and info["version"] and info["user_agent"]
    if browser == "webkit":  # (Playwright's WebKit is not Safari - the comparison and report say so)
        assert "not Safari" in browsers.compare([run, run])["note"]


def test_mobile_and_custom_sizes_reach_the_tests(tmp_path, monkeypatch, site):
    run, got = _run(tmp_path, monkeypatch, site, "chromium", "mobile")
    assert got["test_runs_in_the_chosen_browser"]["outcome"] == "passed"
    info = browsers.read_run_browser(run)
    assert info["viewport"]["width"] == 390 and info["mobile_emulation"] is True and info["touch"] is True
    _, got = _run(tmp_path, monkeypatch, site, "chromium", "1024x700")
    assert got["test_runs_in_the_chosen_browser"]["outcome"] == "passed"


def test_firefox_mobile_size_is_recorded_without_mobile_emulation(tmp_path, monkeypatch, site):
    _need("firefox")
    run, got = _run(tmp_path, monkeypatch, site, "firefox", "mobile")
    assert got["test_runs_in_the_chosen_browser"]["outcome"] == "passed"
    info = browsers.read_run_browser(run)
    assert info["mobile_emulation"] is False and info["touch"] is True


def test_cross_browser_comparison_finds_the_firefox_only_defect(tmp_path, monkeypatch, site):
    _need("firefox")
    chrome_run, c = _run(tmp_path, monkeypatch, site, "chromium")
    fox_run, f = _run(tmp_path, monkeypatch, site, "firefox")
    assert c["test_buy_button_is_visible"]["outcome"] == "passed"
    assert f["test_buy_button_is_visible"]["outcome"] == "failed"
    # browser-specific screenshot names: the Firefox picture says it is one
    assert f["test_buy_button_is_visible"].get("screenshot") and "firefox" in f["test_buy_button_is_visible"]["screenshot"]
    out = browsers.compare([chrome_run, fox_run])
    assert out["browsers"] == ["chromium@desktop", "firefox@desktop"]
    (row,) = out["browser_specific"]
    assert row["test"] == "test_buy_button_is_visible" and row["failed_in"] == ["firefox@desktop"]
    assert out["same_everywhere"] == 1 and out["unverified_runs"] == []


def test_a_run_without_browser_record_is_not_compared(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    (old / "results.jsonl").write_text(json.dumps({"test": "t", "outcome": "passed"}) + "\n")
    out = browsers.compare([old])
    assert out["unverified_runs"] == ["old"] and out["compared"] == 0


def test_studio_lists_browsers_and_refuses_unknown_ones(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.server import app
    client = TestClient(app, base_url="http://127.0.0.1:8000")
    r = client.get("/api/browsers")
    assert r.status_code == 200
    names = {b["name"]: b for b in r.json()["browsers"]}
    assert set(names) == set(browsers.ENGINES)
    assert names["chromium"]["installed"] is INSTALLED["chromium"]
    assert "not Safari" in r.json()["note"]
    assert client.post("/api/compare-browsers", json={"runs": ["../x", "y"]},
                       headers={"X-Agentic-QA": "1"}).status_code in (400, 404)


# W2: a layout defect at tablet width only (a 1000px block between 700 and 830px) - the phone pass alone never sees it
RESPONSIVE = b"""<!doctype html><meta name="viewport" content="width=device-width"><title>Plans</title><h1>Plans</h1>
<style>@media (min-width: 700px) and (max-width: 830px) { .table { width: 1000px; } }</style>
<div class="table">Price table</div><a href="/">Home</a>"""


def test_extra_screen_sizes_find_a_tablet_only_layout_defect(tmp_path, monkeypatch):
    from backend.agents import discovery
    from backend.device_matrix import viewport_evidence_from_app_map

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(RESPONSIVE)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    for k, v in {"headless": True, "max_pages": 1, "swarm_sample": 0, "a11y_check": False, "mobile_check": True,
                 "responsive_viewports": "tablet,laptop,mobile-landscape"}.items():
        monkeypatch.setattr(settings, k, v)
    try:
        out = discovery.discovery_agent({"url": url, "run_dir": str(tmp_path), "site_key": "resp", "log": []})
    finally:
        srv.shutdown()
    (page,) = out["app_map"]
    assert not page.get("layout")  # (phone width: fine)
    assert [p["kind"] for p in page["layouts"]["tablet"]["problems"]] == ["horizontal scroll"]
    assert page["layouts"]["laptop"]["problems"] == [] and page["layouts"]["mobile-landscape"]["problems"] == []
    layout_issues = [i for i in out["crawl_issues"] if i["type"] == "layout"]
    assert [i["viewport"] for i in layout_issues] == ["tablet"] and "820x1180" in layout_issues[0]["detail"]
    sizes = {row["viewport"] for row in viewport_evidence_from_app_map(out["app_map"])}
    assert {"820x1180", "1280x800", "844x390"} <= sizes


def test_an_unknown_extra_size_is_reported_not_guessed(capsys, monkeypatch):
    from backend.agents import discovery
    monkeypatch.setattr(settings, "responsive_viewports", "tablet,giant")
    monkeypatch.delattr(discovery._responsive_sizes, "warned", raising=False)
    assert discovery._responsive_sizes() == []
    assert "RESPONSIVE_VIEWPORTS ignored" in capsys.readouterr().out
    assert [v["name"] for v in browsers.parse_viewports("laptop, mobile-landscape,laptop")] == ["laptop",
                                                                                              "mobile-landscape"]
