"""W5: offline / slow network / interrupted request + recovery find the planted defects of /bad and nothing on /good, in
every installed engine; never on production; discovery adds the findings to the crawl issues."""
import json

import pytest

from backend import browsers, network_checks
from backend.config import settings
from tests.network_site import NetworkSite

BAD_RULES = {"content-lost-offline", "content-lost-slow-network", "blank-after-failed-request",
             "uncaught-error-failed-request", "uncaught-error-slow-network"}
INSTALLED = browsers.installed()


@pytest.fixture(scope="module")
def site():
    with NetworkSite() as s:
        yield s.url


@pytest.mark.parametrize("engine", ["chromium", "firefox", "webkit"])
def test_planted_network_defects_are_found_and_the_resilient_page_is_clean(site, engine):
    if not INSTALLED.get(engine):
        pytest.skip(f"{engine} not installed - not verified")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = getattr(pw, engine).launch()
        try:
            good = network_checks.check_page(b, site + "/good", slow_ms=900)
            bad = network_checks.check_page(b, site + "/bad", slow_ms=900)
        finally:
            b.close()
    assert good["findings"] == [] and good["baseline"]["text_chars"] > 50
    assert {c["check"] for c in good["checks"]} == {"offline", "slow", "interrupted"}
    assert all(c.get("recovered", True) for c in good["checks"])
    interrupted = next(c for c in good["checks"] if c["check"] == "interrupted")
    assert interrupted["aborted"].endswith("/api/items")  # (the page's own data request, not the page itself)
    assert {f["rule"] for f in bad["findings"]} == BAD_RULES
    for f in bad["findings"]:  # evidence with every finding
        assert f["evidence"] and f["detail"] and f["url"].endswith("/bad")


def test_never_on_production(tmp_path):
    out = network_checks.run(browser=None, urls=["https://shop.example/"], run_dir=tmp_path, environment="production")
    assert out["skipped"] == "network checks are never run on production" and out["pages"] == []
    assert json.loads((tmp_path / "network.json").read_text())["skipped"]


def test_a_page_without_data_requests_skips_the_interruption_check():
    class _Ctx:
        def __init__(self):
            self.handlers = []

        def new_page(self):
            return _Page()

        def route(self, pattern, handler):
            self.handlers.append(handler)

        def unroute(self, pattern):
            pass

        def set_offline(self, flag):
            pass

        def close(self):
            pass

    class _Page:
        def on(self, *a):
            pass

        def goto(self, *a, **k):
            pass

        def wait_for_timeout(self, ms):
            pass

        def reload(self, **k):
            pass

        def evaluate(self, js):
            return {"text": "A static page with plenty of text and no scripts at all.", "title": "Static"}

    class _Browser:
        def new_context(self):
            return _Ctx()
    out = network_checks.check_page(_Browser(), "http://x.test/", slow_ms=1)
    assert out["findings"] == []
    assert next(c for c in out["checks"] if c["check"] == "interrupted")["skipped"].startswith("the page made no")


def test_discovery_runs_the_checks_only_when_asked(site, tmp_path, monkeypatch):
    from backend.agents import discovery
    for k, v in {"headless": True, "max_pages": 1, "swarm_sample": 0, "a11y_check": False, "network_checks": True,
                 "network_slow_ms": 900, "environment": "test"}.items():
        monkeypatch.setattr(settings, k, v)
    out = discovery.discovery_agent({"url": site + "/bad", "run_dir": str(tmp_path), "site_key": "net", "log": []})
    rules = {i["rule"] for i in out["crawl_issues"] if i["type"] == "network"}
    assert rules == BAD_RULES
    assert json.loads((tmp_path / "network.json").read_text())["pages"][0]["url"].endswith("/bad")
    monkeypatch.setattr(settings, "network_checks", False)
    off = tmp_path / "off"
    out = discovery.discovery_agent({"url": site + "/bad", "run_dir": str(off), "site_key": "net2", "log": []})
    assert not [i for i in out["crawl_issues"] if i["type"] == "network"] and not (off / "network.json").exists()


def test_a_page_still_saying_offline_after_the_network_came_back_is_found(site):
    """C11: back online, the page is looked at WITHOUT a reload first."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        try:
            aware = network_checks.check_page(b, site + "/aware", slow_ms=300)
            stale = network_checks.check_page(b, site + "/stale", slow_ms=300)
        finally:
            b.close()
    off = next(c for c in aware["checks"] if c["check"] == "offline")
    assert aware["findings"] == [] and off["said_offline"] and off["recovered_without_reload"]
    assert [f["rule"] for f in stale["findings"]] == ["stale-offline-message"]
    assert stale["findings"][0]["evidence"] == {"says": "You are offline"}
    assert next(c for c in stale["checks"] if c["check"] == "offline")["recovered_without_reload"] is False


def test_android_chrome_is_simulated_with_a_device_profile_and_labelled_so(site, tmp_path):
    """C11 (NETWORK_DEVICE): the checks run with a phone profile - the page sees a phone's screen and user agent - and
    network.json says it is a simulation, never a real Android Chrome."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        descriptor = dict(pw.devices["Pixel 7"])
        b = pw.chromium.launch()
        try:
            network_checks.run(b, [site + "/stale"], tmp_path, environment="test", slow_ms=300,
                               device="Pixel 7", descriptor=descriptor)
            ctx = b.new_context(**{k: v for k, v in descriptor.items() if k != "default_browser_type"})
            page = ctx.new_page()
            page.goto(site + "/good")
            seen = page.evaluate("() => [screen.width, navigator.userAgent, devicePixelRatio]")
            ctx.close()
        finally:
            b.close()
    assert seen[0] == descriptor["viewport"]["width"] and "Android" in seen[1] and seen[2] == descriptor[
        "device_scale_factor"]
    saved = json.loads((tmp_path / "network.json").read_text())
    assert saved["device"] == "Pixel 7" and saved["verification"].startswith("simulated: Playwright Chromium with the "
                                                                              "'Pixel 7' device profile")
    assert "not a real Android Chrome" in saved["verification"]
    assert [f["rule"] for f in saved["findings"]] == ["stale-offline-message"]
    plain = network_checks.verification("")
    assert plain == "simulated: Playwright Chromium on this computer (desktop)"


def test_discovery_refuses_an_unknown_or_non_chromium_network_device(site, tmp_path, monkeypatch, capsys):
    from backend.agents import discovery
    for k, v in {"headless": True, "max_pages": 1, "swarm_sample": 0, "a11y_check": False, "network_checks": True,
                 "network_slow_ms": 300, "environment": "test"}.items():
        monkeypatch.setattr(settings, k, v)
    for device, said in (("No Such Phone", "is not a device profile Playwright knows - not run (blocked)"),
                         ("iPhone 13", "is not a Chromium profile")):
        monkeypatch.setattr(settings, "network_device", device)
        run = tmp_path / device.replace(" ", "_")
        out = discovery.discovery_agent({"url": site + "/stale", "run_dir": str(run), "site_key": "n" + device[:3],
                                         "log": []})
        assert not [i for i in out["crawl_issues"] if i["type"] == "network"] and not (run / "network.json").exists()
        assert said in capsys.readouterr().out
