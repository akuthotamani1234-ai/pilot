from types import SimpleNamespace
import pytest

from backend.android_dynamic import local_record_contract
from backend.qa_web import BrowserContractAdapter
from backend.safety import private_cart_target, read_only_request


def test_query_is_scoped_and_cart_requires_opt_in(monkeypatch):
    req = SimpleNamespace(method="QUERY", url="https://api.example.org/products",
                          resource_type="xhr", is_navigation_request=lambda: False)
    assert read_only_request(req, "https://example.org")
    for url in ("https://otherexample.org", "https://example.org:8443", "http://example.org"):
        assert not read_only_request(req, url)
    req.method = "POST"
    assert not read_only_request(req, "https://example.org")
    monkeypatch.setenv("QPILOT_LOCAL_CART_ORIGIN", "http://127.0.0.1:8000")
    assert private_cart_target("http://127.0.0.1:8000/store")
    assert not private_cart_target("http://127.0.0.1:8001/store")
    assert not private_cart_target("https://example.org")


def test_one_shot_form_gate():
    frame = object()
    url = "http://127.0.0.1:8000/cart/"
    adapter = SimpleNamespace(page=SimpleNamespace(main_frame=frame), cart_post=url,
                              expected_form={"row-0-quantity": ["2"]})
    req = SimpleNamespace(url=url, method="POST", resource_type="xhr", frame=frame, redirected_from=None,
                          headers={"content-type": "application/x-www-form-urlencoded; charset=UTF-8"},
                          is_navigation_request=lambda: False)
    for payload in ("row-0-quantity=3", "row-0-quantity=2&extra=", "row-0-quantity=2&row-0-quantity=2"):
        req.post_data = payload
        assert not BrowserContractAdapter.consume_cart_post(adapter, req)
    req.post_data = "row-0-quantity=2"
    assert BrowserContractAdapter.consume_cart_post(adapter, req)
    assert not BrowserContractAdapter.consume_cart_post(adapter, req)


def test_native_editor_requires_approval_and_empty_record():
    package = "org.example.records"
    config = dict(package_name=package, interaction_testing=True, device_id="emulator-5554", app_mode="installed")
    field = dict(visible=True, enabled=True, text="", resource_id=package+":id/title", type="input", accessibility_id="")
    save = dict(visible=True, enabled=True, text="Save", accessibility_id="", type="button")
    screen = dict(package_name=package, elements=[field, save])
    with pytest.raises(ValueError):
        local_record_contract(screen, config)
    contract = local_record_contract(screen, config, approved_offline_create=True)
    steps = contract.flows[0].steps
    assert steps[0].value == steps[-1].value and steps[-2].action == "relaunch"
    field["text"] = "existing"
    with pytest.raises(ValueError):
        local_record_contract(screen, config, approved_offline_create=True)


def test_live_repeated_actions_are_bound_to_distinct_records():
    """Opt-in read-only probe. Never substitutes a fixture if the local catalog is unavailable."""
    import os
    from urllib.parse import urlsplit
    from playwright.sync_api import sync_playwright
    from backend.qa_contracts import Locator, parse_contract
    from backend.web_objectives import public_context, CANDIDATES, record_edges, private_cart_flow

    url = os.getenv("QPILOT_PRIVATE_CATALOG", "")
    if not url or not private_cart_target(url):
        pytest.skip("Requires an opted-in loopback catalog")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = public_context(browser, url).new_page()
            page.goto(url)
            edges = record_edges(page, url, page.evaluate(CANDIDATES))
            paths = list(dict.fromkeys(urlsplit(hit["url"]).path for _, _, hit in edges))
            assert len(paths) >= 2
            flow = private_cart_flow(page, page.evaluate(CANDIDATES))
            contract = parse_contract(dict(test_environment=True, advanced_web=True, flows=[flow],
                                           approved_web_ids=[flow["id"]]))
            adapter = BrowserContractAdapter(page, url, contract)
            query = dict(strategy="css", value="article form button[type=submit]", component_tag="button")
            with pytest.raises(ValueError, match="ambiguous"):
                adapter.find(Locator(**query))
            actions = []
            for path in paths[:2]:
                node = adapter.find(Locator(**query, item_path=path))
                assert node.evaluate("e=>e.closest('article').querySelector('a[href]').pathname") == path
                actions.append(node.evaluate("e=>e.form.action"))
            assert len(set(actions)) == 2
            assert adapter.find(Locator(**query, item_path="/unavailable"), optional=True) is None
            print(adapter.component_trace)
        finally:
            browser.close()


def test_exact_scope_ignores_worker_isolation_but_not_component_identity():
    from backend.approved_web import catalog_gap, flow_signature
    from backend.qa_contracts import Flow
    raw = dict(id="case1", title="Check the selected entry", approved=True,
               steps=[dict(action="assert_visible", value="true",
                           locator=dict(strategy="css", value="button", item_path="/one"))])
    verified = {flow_signature(Flow.model_validate(raw))}
    assert catalog_gap([dict(raw, isolated=True)], verified)["verified"] == 1
    renamed = catalog_gap([dict(raw, id="case_renamed")], verified)
    assert renamed["verified"] == 1 and renamed["outside_current_scope"] == 0
    assert "current application version not established" in renamed["evidence_scope"]
    raw["steps"][0]["locator"]["item_path"] = "/two"
    gap = catalog_gap([raw], verified)
    assert gap["missing"] == ["case1"] and gap["outside_current_scope"] == 1
    with pytest.raises(ValueError):
        catalog_gap([raw, raw], verified)


def test_native_probe_rejects_physical_device_before_inspection():
    from backend.android_dynamic import run_local_record_probe
    with pytest.raises(ValueError):
        run_local_record_probe(None, dict(interaction_testing=True, app_mode="installed",
                                         device_id="physical"), approved_offline_create=True)


@pytest.mark.parametrize("override", [
    {"device_id": "physical123"}, {"account_mode": "existing"},
    {"interaction_testing": False}, {"thorough": True}, {"fresh_start": True},
    {"test_all_discovered": True}, {"requirements": "unrelated scope"},
])
def test_offline_record_requires_disposable_exclusive_scope(override):
    from backend.android import validate_mobile_config, AndroidEnvironmentError
    config = dict(app_mode="installed", package_name="example.notes", device_id="emulator-5554",
                  interaction_testing=True, offline_record=True, account_mode="none",
                  appium_url="http://127.0.0.1:4723")
    assert validate_mobile_config(config)["offline_record"]
    with pytest.raises(AndroidEnvironmentError):
        validate_mobile_config({**config, **override})


def test_uncertain_record_creation_never_replays(tmp_path, monkeypatch):
    from backend.android_runtime import MobileRuntime
    from backend import android_dynamic
    monkeypatch.setattr(android_dynamic, "require_offline_editor", lambda *args: None)
    marker = tmp_path / ".private" / "record_started"
    marker.parent.mkdir()
    marker.write_text("uncertain")
    runtime = SimpleNamespace(config={"offline_record": True, "contract_only": True},
                              driver=None, run_dir=tmp_path)
    with pytest.raises(FileExistsError):
        MobileRuntime.assert_contract(runtime, "record_persistence")
    assert marker.read_text() == "uncertain"
