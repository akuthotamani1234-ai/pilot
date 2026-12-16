"""Regression guards for independent findings; not live application acceptance."""
import json
from types import SimpleNamespace

import pytest

from backend import approved_web, web_objectives
from backend.qa_contracts import parse_contract
from backend.qa_web import BrowserContractAdapter, range_rejection


def document_adapter():
    callbacks = {}
    page = SimpleNamespace(url="https://example.test/catalog", main_frame=object(),
                           on=lambda name, cb: callbacks.update({name: cb}))
    contract = parse_contract({"test_environment": True})
    return BrowserContractAdapter(page, page.url, contract), page, callbacks


@pytest.mark.parametrize("status,exception", [(500, ConnectionError), (404, ConnectionError), (403, ValueError)])
def test_document_failure_cannot_be_verified(status, exception):
    adapter, page, callbacks = document_adapter()
    request = SimpleNamespace(frame=page.main_frame, is_navigation_request=lambda: True)
    callbacks["response"](SimpleNamespace(request=request, status=status))
    with pytest.raises(exception):
        adapter.guard()
    callbacks["response"](SimpleNamespace(request=request, status=200))
    with pytest.raises(exception):
        adapter.guard()
    row = {"outcome": "passed", "document_response_error": adapter.document_error}
    assert approved_web.classify(row, SimpleNamespace(steps=[])) == "inconclusive"
    assert not approved_web.consistent_pass(row)


def test_subresource_error_and_redirect_do_not_fail_document_gate():
    adapter, page, callbacks = document_adapter()
    for status, frame, navigation in [(500, page.main_frame, False), (500, object(), True),
                                      (302, page.main_frame, True), (200, page.main_frame, True)]:
        callbacks["response"](SimpleNamespace(status=status, request=SimpleNamespace(
            frame=frame, is_navigation_request=lambda navigation=navigation: navigation)))
    adapter.guard()
    assert adapter.document_error is None


def observation(value, **kwargs):
    return {"type": "number", "min": "1", "max": "99", "value": value, "valid": True,
                "underflow": False, "overflow": False, "required": True} | kwargs


@pytest.mark.parametrize("observed,expected", [
    (observation("1"), "rejected"),
    (observation("0", valid=False, underflow=True), "rejected"),
    (observation("0"), "accepted"),
    (observation("", valid=False), "rejected"),
    (observation("", required=False), None),
    (observation("1", min="0"), None),
    (observation("100", valid=False, overflow=True), None),
])
def test_range_accepts_both_rejection_and_normalization(observed, expected):
    assert range_rejection(observed, "0:1:99") == expected


def test_range_generated_contract_has_no_exact_invalid_value_expectation():
    flow, = web_objectives.property_flows([{"id": "quantity", "label": "Quantity", "type": "number",
                                                    "min": "1", "max": "99", "step": "1"}])
    value = {"advanced_web": True, "test_environment": True, "approved_web_ids": [flow["id"]], "flows": [flow]}
    contract = parse_contract(value)
    assert [s.value for s in contract.flows[0].steps if s.action == "assert_range_rejected"] == ["0:1:99", "100:1:99"]
    assert [s.value for s in contract.flows[0].steps if s.action == "assert_value"] == ["1", "99"]
    flow["steps"].pop(0)
    with pytest.raises(ValueError, match="Range rejection"):
        parse_contract(value)


def test_inventory_is_not_contract_coverage():
    data = {"features": {"button A": {"action": "activate"}, "input B": {"action": "validate"},
                         "link C": {"action": "navigate", "status": "Blocked"}, "list": {"action": "inspect"}}}
    web_objectives.schedule_autonomous_cases([], [], data, set())
    assert data["closure"]["total"] == 0
    assert data["closure"]["discovery_gaps"] == 3
    assert data["feature_coverage"]["unresolved_interactive"] == 3
    assert data["feature_coverage"]["blocked"] == 1
    assert not data["closure"]["complete_site_claim"]


def test_planner_timeout_returns_incomplete_model(monkeypatch):
    from playwright import sync_api

    from backend import web_state

    page = SimpleNamespace(on=lambda *_: None)
    browser = SimpleNamespace()
    class PW:
        chromium = SimpleNamespace(launch=lambda: browser)
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
    monkeypatch.setattr(sync_api, "sync_playwright", PW)
    monkeypatch.setattr(web_objectives, "public_context", lambda *_: SimpleNamespace(new_page=lambda: page))
    monkeypatch.setattr(web_objectives, "close_guarded_browser", lambda _: [])
    def timeout(*_):
        raise sync_api.TimeoutError("private detail")
    monkeypatch.setattr(web_state, "ready", timeout)
    plan = web_objectives.autonomous_plan("https://example.test", verified_scope=set())
    assert plan["contract"] is None
    assert plan["model"]["discovery_error"]["status"] == "inconclusive"
    assert plan["model"]["closure"]["discovery_gaps"] == 1
    assert "private detail" not in str(plan)


def test_context_payment_guard_does_not_install_temporary_route():
    from backend.payment_nav import open_falling_back
    context = SimpleNamespace(_qpilot_payment_guarded=True)
    page = SimpleNamespace(context=context, route=lambda *_: pytest.fail("temporary route installed"),
                           goto=lambda *_a, **_kw: "response")
    assert open_falling_back(page, "https://example.test/products", timeout=20) == ("response", "")
    assert open_falling_back(page, "https://example.test/checkout", timeout=20)[0] is None


def test_shutdown_async_trace_is_visible_to_acceptance():
    from tests.live_destination_batch import shutdown_trace_counts
    assert shutdown_trace_counts("Exception in callback\nasyncio.exceptions.CancelledError\n") == {
        "Exception in callback": 1, "CancelledError": 1}


def test_device_lock_quarantines_unclean_teardown(tmp_path, monkeypatch):
    from backend import android
    monkeypatch.setattr(android.tempfile, "gettempdir", lambda: str(tmp_path))
    lock = android.DeviceLock("fixture")
    lock.__enter__()
    lock.session_state("1:owned")
    calls = []
    client = SimpleNamespace(timeout=20)
    def quit():
        calls.append(client.timeout)
        raise TimeoutError("uncertain")
    driver = android._LockedDriver(SimpleNamespace(quit=quit), lock, client, 120)
    assert "cleanup failed" in android.close_session(driver)
    assert "cleanup failed" in android.close_session(driver)
    assert calls == [120]
    with pytest.raises(android.AndroidEnvironmentError, match="teardown"):
        with android.DeviceLock("fixture"):
            pass
    with android.DeviceLock("fixture", recovery=True) as recovery:
        recovery.clear_confirmed("other")
    with pytest.raises(android.AndroidEnvironmentError, match="teardown"):
        with android.DeviceLock("fixture"):
            pass
    with android.DeviceLock("fixture", recovery=True) as recovery:
        recovery.clear_confirmed("owned")
    with android.DeviceLock("fixture"):
        pass


def test_worker_never_repeats_dispatched_delete(tmp_path, monkeypatch):
    from backend import android_pipeline
    session = tmp_path / ".private" / "active_appium_session.json"
    session.parent.mkdir()
    session.write_text(json.dumps({"session_id": "owned", "cleanup_attempted": True}))
    monkeypatch.setattr(android_pipeline.requests, "Session", lambda: pytest.fail("duplicate DELETE"))
    assert "unconfirmed" in android_pipeline._cleanup_worker_session(tmp_path, {})
    assert session.exists()


def test_real_browser_http_500_with_normal_content_is_not_a_pass(tmp_path, monkeypatch):
    """Existing local fixture regression; no claim about an external site."""
    from playwright.sync_api import BrowserContext

    from backend.qa_web import run_contracts
    from tests.qa_contract_fixture import ContractFixture

    new_page = BrowserContext.new_page

    def fault_page(context):
        page = new_page(context)
        def inject(route):
            response = route.fetch()
            route.fulfill(response=response, status=500)
        page.route("**/mug", inject)
        return page

    monkeypatch.setattr(BrowserContext, "new_page", fault_page)
    def step(action, selector, value=None):
        return {"action": action, "locator": {"strategy": "css", "value": selector}, "value": value}
    flow = {"id": "catalog_http", "title": "Verify product navigation", "approved": True, "steps": [
        step("tap", "a[href='/mug']"), step("assert_url", "html", "/mug"),
        step("assert_visible", "p", "true")]}
    contract = {"advanced_web": True, "test_environment": True, "approved_web_ids": [flow["id"]], "flows": [flow]}
    with ContractFixture(tmp_path / "state.sqlite", demo_links=True) as site:
        row, = run_contracts(tmp_path, site.url + "/catalog", contract)["results"]
    assert row["outcome"] == "failed"
    assert row["document_response_error"] == {"status": 500, "scope": "main_document", "context": "approved_navigation"}
    assert row["failure_kind"] == "observed_server_error"


def test_prioritizes_outcome_over_control_readback():
    controls = web_objectives.relationship_flows(
        {"choices": [{"id": "size", "values": ["small", "large"]}], "filters": [], "radios": []}, {})
    local = next(f for f in controls if f["basis"] == "Approved option retention")
    functional = dict(local, id="functional", basis="Approved cross-page consistency")
    data = {}
    scheduled, review = web_objectives.schedule_autonomous_cases(
        [local, functional], [{"id": f["id"]} for f in (local, functional)], data, set())
    assert [f["id"] for f in scheduled] == [functional["id"], local["id"]]
    assert [r["id"] for r in review] == [functional["id"], local["id"]]
    assert web_objectives.proof_scope(local) == "control_property"


def test_operator_recovery_requires_confirmation_and_local_readiness(tmp_path, monkeypatch):
    from backend import android, android_session_recovery
    monkeypatch.setattr(android.tempfile, "gettempdir", lambda: str(tmp_path))
    with android.DeviceLock("emulator-5554") as lock:
        lock.session_state("creating")
    with pytest.raises(android.AndroidEnvironmentError):
        android_session_recovery.recover("emulator-5554", "http://127.0.0.1:4723")
    class Client:
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
        def get(self, url, **_):
            assert url == "http://127.0.0.1:4723/status" and not self.trust_env
            return SimpleNamespace(status_code=200, json=lambda: {"value": {"ready": True}})
    monkeypatch.setattr(android_session_recovery.requests, "Session", Client)
    assert android_session_recovery.recover("emulator-5554", "http://127.0.0.1:4723", confirmed=True)
    with android.DeviceLock("emulator-5554"):
        pass
