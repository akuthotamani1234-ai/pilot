"""C2: the Studio's opt-in checks - one catalog for the controls, strict validation, authorization gates, the run's
environment and the effective configuration (secrets only 'set' / 'not set'). No browser, no network, no AI."""
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import run_options, server

STAGED = {"environment": "staging", "writes_confirmed": True, "test_payment": True}
TOKEN = "role-secret-token-9876"


def _launch(monkeypatch, **req):
    seen = {}

    def launch(command, **opts):
        seen.update(env=dict(opts["env"]))
        return SimpleNamespace(stdout=[])
    with monkeypatch.context() as m:
        m.setattr(server.subprocess, "Popen", launch)
        m.setattr(server, "_reader", lambda job: None)
        m.setattr(server, "_audit", lambda *a, **k: None)
        m.setattr(server, "jobs", {})
        job = server._launch_run(server.RunRequest(source="https://example.test", authorized=True,
                                                   llm_provider="none", **req), None)
    return seen.get("env"), job


def test_every_named_setting_has_a_control_with_description_default_and_capability():
    keys = {o["key"]: o for o in run_options.OPTIONS}
    for env in ("TEST_STOCK_ORDER", "TEST_COD_ORDERS", "TEST_PROMO_RULES", "TEST_SHOP_RULES", "API_AUTH_MATRIX",
                "API_LIMITED_TOKEN", "ANDROID_NETWORK_CHECK", "VISUAL_BROWSERS", "VISUAL_MASK", "PERF_BUDGETS",
                "TEST_DUPLICATE_SUBMIT", "TEST_AFTER_SALES"):
        assert any(o["env"] == env for o in keys.values()), env
    for o in run_options.catalog():
        assert o["label"] and o["help"] and "default" in o and o["capability"]["status"] in (
            "available", "partial", "unsupported"), o["key"]
    by_target = {t: {o["key"] for o in run_options.catalog(t)} for t in ("web", "api", "android", "ios")}
    assert "api_limited_token" in by_target["api"] and "api_limited_token" not in by_target["web"]
    assert by_target["ios"] == {"ios_network_check"}


def test_a_secret_never_leaves_the_server(monkeypatch):
    monkeypatch.setenv("API_LIMITED_TOKEN", TOKEN)
    listed = json.dumps(run_options.catalog("api"))
    assert TOKEN not in listed and '"env_set": true' in listed
    eff = run_options.effective("api", {"api_role_tokens": json.dumps({"viewer": TOKEN})})
    assert TOKEN not in json.dumps(eff)
    rows = {r["key"]: r for r in eff["options"]}
    assert rows["api_role_tokens"]["value"] == "set" and rows["api_role_tokens"]["source"] == "this run"
    assert rows["api_limited_token"] == dict(rows["api_limited_token"], value="set", source=".env")
    bad = run_options.validate("api", {"api_role_tokens": '{"viewer": "' + TOKEN + '"'})[1]
    assert bad and TOKEN not in json.dumps(bad)


@pytest.mark.parametrize("key, value, error", [
    ("promo_rules", '{"percent": {"code": "X", "percent": 150}}', "not in the documented shape: percent"),
    ("promo_rules", "{not json", "not valid JSON"),
    ("shop_rules", '{"max_qty": 0, "compare_limit": 4}', "not in the documented shape: max_qty"),
    ("visual_browsers", "firefox, opera", "Unknown browser 'opera'"),
    ("visual_browsers", "chromium", "the crawl's own browser"),
    ("visual_devices", "Pixel 7, No Such Phone", "'No Such Phone' is not a device profile"),
    ("network_device", "iPhone 13", "not a Chromium profile"),
    ("perf_budgets", "lcp_ms=fast", "needs a number"),
    ("api_role_access", '{"viewer": {"allow": "GET /x"}}', "must be a list of operations"),
    ("android_network_action", '{"tap": "Delete account", "result": "Deleted"}', "protected action"),
    ("stock_order", "yes", "on or off"),
    ("nonsense", True, "unknown option 'nonsense'")])
def test_a_value_that_would_be_dropped_is_an_error_not_silently_ignored(key, value, error):
    target = "android" if key.startswith("android") else "api" if key.startswith("api") else "web"
    chosen, errors = run_options.validate(target, {key: value}, STAGED)
    assert key not in chosen and any(error in e for e in errors), errors


def test_valid_values_are_normalised_and_mapped_to_the_environment():
    chosen, errors = run_options.validate("web", {
        "visual_browsers": "Firefox, edge, firefox", "visual_devices": "pixel 7", "network_checks": True,
        "promo_rules": '{"fixed": {"code": "FIVE", "amount": 5}}', "perf_budgets": "lcp_ms=2500,inp_ms=200",
        "stock_order": True}, STAGED)
    assert errors == []
    assert chosen["visual_browsers"] == "firefox,msedge" and chosen["visual_devices"] == "Pixel 7"
    env = run_options.env_for(chosen)
    assert env == {"VISUAL_BROWSERS": "firefox,msedge", "VISUAL_DEVICES": "Pixel 7", "NETWORK_CHECKS": "true",
                   "TEST_PROMO_RULES": '{"fixed": {"code": "FIVE", "amount": 5}}',
                   "PERF_BUDGETS": "lcp_ms=2500,inp_ms=200", "TEST_STOCK_ORDER": "1"}


@pytest.mark.parametrize("context, why", [
    ({"environment": "test"}, "only on a staging / test copy"),
    ({"environment": "staging"}, "confirm 'This really is a test copy'"),
    ({"environment": "staging", "writes_confirmed": True}, "test mode")])
def test_test_orders_need_the_runs_authorization(context, why):
    for key in ("stock_order", "cod_orders", "duplicate_submit", "after_sales"):
        chosen, errors = run_options.validate("web", {key: True}, context)
        assert key not in chosen and any(why in e for e in errors), (key, errors)
    rows = {r["key"]: r for r in run_options.effective("web", {}, context)["options"]}
    assert rows["stock_order"]["status"] == "off"  # (off by default - dangerous operations never on quietly)


def test_the_run_gets_the_options_and_a_refused_one_stops_the_start(monkeypatch):
    env, _job = _launch(monkeypatch, environment="staging", writes_confirmed=True, allow_actions="pay",
                        test_payment=True, payment_sandbox="stripe",
                        options={"stock_order": True, "visual_mask": "#clock", "shop_rules": '{"max_qty": 5}'})
    assert env["TEST_STOCK_ORDER"] == "1" and env["VISUAL_MASK"] == "#clock" and env["TEST_SHOP_RULES"] == \
        '{"max_qty": 5}'
    with pytest.raises(HTTPException) as e:
        _launch(monkeypatch, options={"cod_orders": True})
    assert e.value.status_code == 400 and "only on a staging / test copy" in e.value.detail
    env, _job = _launch(monkeypatch)  # (no options: .env stays the default - nothing is set here)
    assert "VISUAL_MASK" not in env or env["VISUAL_MASK"] == __import__("os").environ.get("VISUAL_MASK", "")


def test_the_endpoints_list_the_controls_and_preview_the_effective_configuration(monkeypatch):
    monkeypatch.setenv("API_EXPIRED_TOKEN", TOKEN)
    client = TestClient(server.app, base_url="http://127.0.0.1")
    listed = client.get("/api/run-options", params={"target": "api"}, headers={"X-Agentic-QA": "1"})
    assert listed.status_code == 200 and TOKEN not in listed.text
    assert {o["key"] for o in listed.json()["options"]} >= {"api_auth_matrix", "api_expired_token"}
    preview = client.post("/api/run-options/preview", headers={"X-Agentic-QA": "1"},
                          json={"target": "web", "environment": "test", "values": {"cod_orders": True,
                                                                                     "visual_mask": ".ad"}})
    data = preview.json()
    assert preview.status_code == 200 and any("only on a staging" in e for e in data["errors"])
    rows = {r["key"]: r for r in data["options"]}
    assert rows["visual_mask"]["value"] == ".ad" and rows["visual_mask"]["source"] == "this run"
    assert rows["cod_orders"]["status"] == "off"
    assert client.get("/api/run-options", params={"target": "nope"}).status_code == 422


def test_a_jira_target_hides_its_option_tokens(monkeypatch):
    from backend.requirements_api import ExecutionTarget
    t = ExecutionTarget(type="api", options={"api_limited_token": TOKEN, "api_auth_matrix": True})
    shown = t.public()
    assert shown["options"] == {"api_limited_token": "[set]", "api_auth_matrix": True}
    assert TOKEN not in json.dumps(shown)
