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
