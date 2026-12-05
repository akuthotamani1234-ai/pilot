"""W3: axe-core (pinned, hash-checked) + keyboard / focus checks find the planted defects of /bad and /trap, nothing on
/good, in every installed engine; the results carry rule ids, severity, elements and evidence, and never claim WCAG
conformance."""
import json

import pytest

from backend import a11y, browsers
from backend.config import settings
from backend.portfolio_gates import evaluate_a11y
from tests.a11y_site import A11ySite

BAD_RULES = {"image-alt", "label", "button-name", "color-contrast", "focus-not-visible", "keyboard-unreachable",
             "click-handler-not-keyboard"}
INSTALLED = browsers.installed()


@pytest.fixture(scope="module")
def site():
    with A11ySite() as s:
        yield s.url


@pytest.mark.parametrize("engine", ["chromium", "firefox", "webkit"])
def test_planted_defects_are_found_and_the_good_page_is_clean(site, engine):
    if not INSTALLED.get(engine):
        pytest.skip(f"{engine} not installed - not verified")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = getattr(pw, engine).launch()
        try:
            page = b.new_page()
            page.goto(site + "/good")
            good = a11y.audit_page(page)
            page.goto(site + "/bad")
            bad = a11y.audit_page(page)
            page.goto(site + "/trap")
            trap = a11y.audit_page(page)
        finally:
            b.close()
    assert good["findings"] == [] and good["cycle_complete"] and good["engine"] == "axe-core 4.14.1"
    assert {f["rule"] for f in bad["findings"]} == BAD_RULES
    assert [f["rule"] for f in trap["findings"]] == ["keyboard-trap"]
    for f in bad["findings"]:  # every finding: rule id, severity, affected elements with evidence
        assert f["impact"] in a11y.IMPACT_ORDER and f["help"] and f["elements"]
        assert all(e["target"] and e["html"] for e in f["elements"])
        assert any(t.startswith("wcag") for t in f["wcag"])
    by = {f["rule"]: f for f in bad["findings"]}
    assert by["image-alt"]["impact"] == "critical" and by["image-alt"]["help_url"].startswith("https://")
    assert "tabindex=\"-1\"" in by["keyboard-unreachable"]["elements"][0]["html"]
    # most severe first
    assert [a11y.IMPACT_ORDER[f["impact"]] for f in bad["findings"]] == sorted(
        a11y.IMPACT_ORDER[f["impact"]] for f in bad["findings"])


def test_a_changed_axe_file_is_never_run(monkeypatch):
    a11y.axe_source.cache_clear()
    monkeypatch.setattr(a11y, "AXE_SHA256", "0" * 64)
    try:
        out = a11y.run_axe(page=None)
        assert "changed" in out["unavailable"]
    finally:
        a11y.axe_source.cache_clear()


def test_the_vendored_file_matches_its_recorded_provenance():
    meta = json.loads((a11y.VENDOR / "VERSION.json").read_text())
    assert meta["version"] == a11y.AXE_VERSION and meta["axe_min_js_sha256"] == a11y.AXE_SHA256
    assert "MPL-2.0" in meta["license"] and (a11y.VENDOR / "LICENSE").is_file()
    a11y.axe_source.cache_clear()
    assert a11y.axe_source().startswith("/*! axe v4.14.1")


def test_element_excerpts_hide_typed_values():
    assert "hunter2" not in a11y._excerpt('<input type="password" value="hunter2">')


def test_summary_and_gate_never_claim_conformance():
    pages = [{"url": "/bad", "a11y": {"findings": [{"rule": "image-alt", "impact": "critical", "source": "axe-core",
                                                     "help": "Images must have alternate text", "count": 2,
                                                     "elements": [{"target": "img", "html": "<img>"}]}]}},
             {"url": "/good", "a11y": {"findings": []}}]
    s = a11y.summarize(pages)
    assert s["pages_audited"] == 2 and s["by_impact"]["critical"] == 1 and s["findings"][0]["pages"] == ["/bad"]
    assert "not WCAG conformance" in s["statement"] and s["scope"] == "automated"
    v = evaluate_a11y({"images": [], "inputs": [], "automated": s})
    assert v["verdict"] == "fail" and v["findings"][0]["kind"] == "image-alt" and "not WCAG" in v["statement"]
    clean = evaluate_a11y({"images": [], "inputs": [], "automated": a11y.summarize([pages[1]])})
    assert clean["verdict"] == "pass" and "not WCAG conformance" in clean["statement"]


def test_discovery_audits_pages_and_the_run_writes_accessibility_json(site, tmp_path, monkeypatch):
    from backend.agents import discovery
    monkeypatch.setattr(settings, "headless", True)
    monkeypatch.setattr(settings, "max_pages", 3)
    monkeypatch.setattr(settings, "swarm_sample", 0)
    out = discovery.discovery_agent({"url": site + "/bad", "run_dir": str(tmp_path), "site_key": "a11y", "log": []})
    pages = {p["url"].replace(site, ""): p for p in out["app_map"]}
    assert {f["rule"] for f in pages["/bad"]["a11y"]["findings"]} >= {"image-alt", "label", "keyboard-unreachable"}
    saved = json.loads((tmp_path / "accessibility.json").read_text())
    assert saved["pages_audited"] >= 1 and saved["rules_failed"] >= 3
    gate = json.loads((tmp_path / "a11y_page.json").read_text())
    assert gate["automated"]["engine"].startswith("axe-core 4.14.1")


def test_the_check_can_be_switched_off(site, tmp_path, monkeypatch):
    from backend.agents import discovery
    monkeypatch.setattr(settings, "headless", True)
    monkeypatch.setattr(settings, "max_pages", 1)
    monkeypatch.setattr(settings, "swarm_sample", 0)
    monkeypatch.setattr(settings, "a11y_check", False)
    out = discovery.discovery_agent({"url": site + "/good", "run_dir": str(tmp_path), "site_key": "a11y2", "log": []})
    assert not any(p.get("a11y") for p in out["app_map"]) and not (tmp_path / "accessibility.json").exists()
