from types import SimpleNamespace

import pytest

from backend.qa_contracts import parse_contract, retrieval_destination
from backend.qa_web import BrowserContractAdapter
from backend.web_objectives import relationship_flows


@pytest.mark.parametrize("route", [
    "/search?q=unrelated", "/cart/delete/search?q=Red+Shoes", "//example.com/search?q=Red+Shoes",
    "/search?q=Red+Shoes&x=1", "/search?q=Red+Shoes#ignored", "/find?token=Red+Shoes",
])
def test_retrieval_destination_is_exact(route):
    assert retrieval_destination("/en/search/?term=Red+Shoes", "Red Shoes")
    assert not retrieval_destination(route, "Red Shoes")


def test_get_needs_matching_top_level_document():
    url = "https://example.test/search?q=Red+Shoes"
    page = SimpleNamespace(main_frame=object())
    adapter = BrowserContractAdapter(page, "https://example.test/", parse_contract(dict(test_environment=True)))
    adapter.search_destination = adapter.approved_destination = url
    req = SimpleNamespace(url=url, frame=page.main_frame, is_navigation_request=lambda: True,
                          method="POST", redirected_from=None)
    res = SimpleNamespace(status=200, request=req)
    adapter.observe_document_response(res)
    assert adapter.search_status is None
    req.method = "GET"
    req.redirected_from = object()
    adapter.observe_document_response(res)
    assert adapter.search_status is None
    req.redirected_from = None
    adapter.observe_document_response(res)
    assert adapter.search_status == 200


def test_required_pair_matrix_and_cleanup():
    candidates = dict(choices=[], filters=[], radios=[], pairs=[["label", "day"]])
    flow, = relationship_flows(candidates, {})
    parse_contract(dict(advanced_web=True, test_environment=True, flows=[flow], approved_web_ids=[flow["id"]]))
    steps = flow["steps"]
    assert [s["value"] for s in steps if s["action"] == "assert_count" and
            s["locator"]["value"].endswith(":invalid")] == ["2", "1", "0", "1", "2"]
    assert not any(s["action"] == "tap" for s in steps)
    candidates["pairs"] = [["label", "x] button"]]
    assert not relationship_flows(candidates, {})


def test_export_is_bound_to_the_approved_typed_steps():
    import hashlib
    import json
    from backend.approved_web import manifest, review_export
    flow, = relationship_flows(dict(choices=[], filters=[], radios=[], pairs=[["label", "day"]]), {})
    raw = dict(advanced_web=True, test_environment=True, flows=[flow], approved_web_ids=[flow["id"]])
    url = "https://example.test/form"
    packet = review_export(raw, url)
    text = manifest(parse_contract(packet["contract"]), url)
    assert packet["cases"] == json.loads(text)
    assert packet["manifest_sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert len(packet["cases"][0]["assertion_ids"]) == 16
    assert "approval" not in packet
    assert review_export(raw, url+"?private=yes") is None


def test_single_result_endpoint_retains_exact_query_and_route_policy():
    assert retrieval_destination("/public/result/?q=Blue+Hat", "Blue Hat")
    for path in ("/public/result/?q=Other", "/cancel/result/?q=Blue+Hat&next=1",
                 "/account/delete/result/?q=Blue+Hat", "//external/result/?q=Blue+Hat",
                 "/public/previewresult/?q=Blue+Hat"):
        assert not retrieval_destination(path, "Blue Hat")
