"""Regression checks for path-aware properties and safe batch eligibility.

These are local logic checks, not independent browser acceptance.
"""
import json
from types import SimpleNamespace

import pytest

from backend import qa_web, web_objectives as web, web_state
from backend.approved_web import catalog_gap, flow_signature, freeze, reviewed_catalog_scope
from backend.qa_contracts import Flow, contract_cases, membership_control, parse_contract


URL = "https://example.test/store"


def step(action, locator, value=None, **extra):
    return dict(action=action, locator=dict(strategy="css", value=locator), value=value, **extra)


def prefix(path="/store/category"):
    anchor = f'a[href="{path}"]'
    return [step("assert_visible", anchor, "true"), step("tap", anchor), step("assert_url", "html", path)]


def options():
    return dict(fields=[], filters=[], radios=[], choices=[
        dict(id="first", values=["a", "c"], middle="b"),
        dict(id="second", values=["x", "z"], middle="y")],
        facets=[['input[name="brand_id"][value="a"]', 'input[name="brand_id"][value="b"]']],
        catalogs=[dict(titles="a h5", first='a[href="/store/item"]', term="Known item")])


def approved(flows):
    return parse_contract(dict(advanced_web=True, test_environment=True, flows=flows,
                               approved_web_ids=[flow["id"] for flow in flows]))


def test_destination_membership_is_bound_to_local_filter_and_route(monkeypatch):
    candidates = options()
    page = SimpleNamespace(url=URL)
    model = SimpleNamespace(data={"unknown": []}, previous="root", sample=lambda *_: None)

    def ready(page, url):
        page.url = url

    monkeypatch.setattr(web_state, "ready", ready)
    monkeypatch.setattr(web, "ready_candidates", lambda *_: candidates)
    monkeypatch.setattr(web, "record_edges", lambda *_: [])
    monkeypatch.setattr(web, "public_navigation_edges", lambda *_: [])
    edge = dict(url=URL + "/category", selector='a[href="/store/category"]', nav=True)
    results = web.walk_public_graph(page, model, URL, "root", [], [edge], 2, 4, 100)
    flows = [entry["contract"]["flows"][0] for entry in results]
    contract = approved(flows)
    membership, = [flow for flow in contract.flows if flow.basis == "Reviewed item membership"]
    assert membership.steps[2].value == "/store/category"
    assert membership_control(membership.steps).value == candidates["facets"][0][0]
    assert any(flow.basis == "Approved option retention" for flow in contract.flows)
    assert not model.data["record_gaps"]

    # A membership oracle cannot quietly point to a different control at restore.
    bad = membership.model_dump()
    bad["steps"][-2]["locator"]["value"] = "#elsewhere"
    with pytest.raises(ValueError, match="Membership requires"):
        approved([bad])
    bad = membership.model_dump()
    bad["steps"][2]["value"] = "/store/update"
    with pytest.raises(ValueError, match="Membership requires"):
        approved([bad])


def test_membership_observer_only_collects_from_destination():
    flow, = [f for f in web.relationship_flows(options(), {}) if f["basis"] == "Reviewed item membership"]
    flow["steps"] = prefix() + flow["steps"]
    flow = approved([flow]).flows[0]
    handlers = {}
    page = SimpleNamespace(url=URL, on=lambda event, fn: handlers.update({event: fn}))
    adapter = qa_web.BrowserContractAdapter(page, URL, approved([flow.model_dump()]))
    adapter.track_membership(flow)
    response = SimpleNamespace(request=SimpleNamespace(resource_type="xhr", method="GET"),
                               ok=True, headers={"content-type": "application/json"}, url=URL + "/data",
                               json=lambda: [dict(id="1", brand=dict(id="a"))])
    handlers["request"](response.request)
    page.url = URL + "/category"
    handlers["response"](response)
    assert adapter.item_metadata == {}
    handlers["request"](response.request)
    handlers["response"](response)
    assert adapter.item_metadata == {("1", "brand"): {"a"}}
    page.url = URL
    assert adapter.observe_membership(None, "mixed") is None


def test_mixed_followup_expands_options_without_repeating_verified_cases():
    base_model, next_model = {}, {}
    initial = web.relationship_flows(options(), base_model)
    expanded = web.relationship_flows(options(), next_model, expand_options=True)
    assert expanded[:len(initial)] == initial
    assert len(expanded) > len(initial)
    signatures = {flow_signature(Flow.model_validate(f)) for f in initial[:-1]}
    gap = catalog_gap(expanded, signatures)
    assert gap["verified"] == len(initial) - 1
    assert initial[-1]["id"] in gap["missing"]
    assert all(f["id"] in gap["missing"] for f in expanded[len(initial):])
    assert web.measure_pairs(next_model["combinations"], next_model["combinations"]["rows"])["remaining"] == 0
    # Planning rows has not counted them as executed or verified.
    assert gap["remaining"] == len(expanded) - len(initial) + 1


def test_mixed_and_destination_option_receipts_do_not_invoke_root_only_closure(tmp_path):
    def save(name, flows):
        root = tmp_path / name
        root.mkdir()
        contract = approved(flows)
        cases = contract_cases(contract)
        for case in cases:
            case["tests"] = ["test_" + case["id"]]
        freeze(contract, URL, root, cases)
        receipts = []
        for flow in contract.flows:
            evidence = [dict(case_id="contract_" + flow.id, assertion_id=f"{flow.id}:{index}",
                             type=s.action, expected=s.value, actual=s.value, comparison="passed",
                             timestamp_ns=index, state="postcondition")
                        for index, s in enumerate(flow.steps, 1) if s.action.startswith("assert_")]
            receipts.append(dict(id="contract_" + flow.id, contract_id=flow.id,
                                 outcome="passed", checks=len(evidence), contract_evidence=evidence, document_statuses=[200]))
        for path, data in (("qa_contracts.json", contract.model_dump()), ("test_cases.json", cases), ("results.json", receipts)):
            (root / path).write_text(json.dumps(data))
        return root

    flows = web.relationship_flows(options(), {})
    # Use only direct simple check receipts; membership test data is not fabricated for live acceptance.
    opts = [f for f in flows if f["basis"] == "Approved option retention"]
    local = next(f for f in flows if f["basis"] == "Independent checkbox states")
    root = save("mixed", [opts[0], local])
    expected = {flow_signature(Flow.model_validate(f)) for f in [opts[0], local]}
    assert reviewed_catalog_scope([root], URL) == expected
    destination = dict(opts[1], steps=prefix() + opts[1]["steps"])
    other = save("destination", [destination])
    assert reviewed_catalog_scope([other], URL) == {flow_signature(Flow.model_validate(destination))}
    assert reviewed_catalog_scope([root, other], URL) == expected | {flow_signature(Flow.model_validate(destination))}
    pure = save("current-option", opts)
    assert reviewed_catalog_scope([pure], URL) is None
    legacy = save("pre-document-gate", [local])
    old_receipts = json.loads((legacy / "results.json").read_text())
    old_receipts[0].pop("document_statuses")
    (legacy / "results.json").write_text(json.dumps(old_receipts))
    assert reviewed_catalog_scope([legacy], URL) == set()
    assert reviewed_catalog_scope([legacy, root], URL) == expected


def test_parallel_accepts_only_path_asserted_navigation_with_safe_live_anchor():
    flows = [dict(id=f"case{i}", title="Read-only comparison", approved=True, isolated=True,
                  steps=prefix(f"/store/category{i}") + [step("assert_text", "h1", "Category")])
             for i in (1, 2)]
    contract = approved(flows)
    assert qa_web.parallel_eligible(contract)
    for unsafe in ("/store/create", "/store/update", "/store/delete", "/store/category?q=x", "//outside.test"):
        changed = contract.model_copy(deep=True)
        changed.flows[0].steps[2].value = unsafe
        assert not qa_web.parallel_eligible(changed)
    changed = contract.model_copy(deep=True)
    changed.flows[0].steps[1].purpose = "test_form"
    assert not qa_web.parallel_eligible(changed)
    adapter = qa_web.BrowserContractAdapter(None, URL, contract)
    good = SimpleNamespace(evaluate=lambda _: URL + "/category1")
    adapter.validate_isolated_navigation(good, "/store/category1")
    for address in (None, URL + "/other", "https://outside.test/store/category1",
                    URL + "/category1?write=1", URL + "/category1#hidden"):
        bad = SimpleNamespace(evaluate=lambda _: address)
        with pytest.raises(ValueError):
            adapter.validate_isolated_navigation(bad, "/store/category1")


def test_verified_cases_do_not_consume_new_batch_slots():
    flows = [dict(id=f"c{i}", title=f"Independent property {i}", approved=True,
                  steps=[step("assert_text", "h1", str(i))]) for i in range(125)]
    review = [dict(id=f["id"]) for f in flows]
    data = {}
    first, _ = web.schedule_autonomous_cases(flows, review, data)
    assert len(first) == 100 and data["batch"]["deferred"] == 25
    assert len(data["batch"]["deferred_ids"]) == 25
    covered = {flow_signature(Flow.model_validate(f)) for f in first}
    data = {"record_gaps": [{"reason": "page_or_path_budget"}]}
    follow, follow_review = web.schedule_autonomous_cases(flows, review, data, covered)
    assert follow == flows[100:] and follow_review == review[100:]
    assert data["closure"]["verified"] == 100 and data["closure"]["remaining"] == 25
    assert data["closure"]["discovery_gaps"] == 1
    assert data["closure"]["complete_site_claim"] is False
    assert data["batch"]["deferred"] == 0
    web.schedule_autonomous_cases(follow, follow_review, data, covered)
    assert data["closure"]["total"] == 125
    assert data["closure"]["by_expectation_basis"] == {
        "unspecified": {"proposed": 125, "matched_receipts": 100, "pending": 25}}
    assert data["closure"]["verified"] == 100
    covered.update(flow_signature(Flow.model_validate(f)) for f in follow)
    assert web.schedule_autonomous_cases(follow, follow_review, data, covered) == ([], [])
    web.schedule_autonomous_cases([], [], data, covered)
    assert data["closure"]["verified"] == 25
    assert data["closure"]["historical_receipts"] == 125
    changed = dict(follow[0], steps=[step("assert_text", "h1", "changed")])
    assert web.schedule_autonomous_cases([changed], follow_review, data, covered)[0] == [changed]
    assert data["closure"]["verified"] == 0


def test_destination_initial_conditions_are_not_reported_as_defects():
    from backend.qa_runtime import assertion_phase

    flow, = [f for f in web.relationship_flows(options(), {}) if f["basis"] == "Reviewed item membership"]
    flow["steps"] = prefix() + flow["steps"]
    steps = approved([flow]).flows[0].steps
    assert assertion_phase(steps, 1, destination_aware=True) == "precondition"
    assert assertion_phase(steps, 3, destination_aware=True) == "postcondition"
    # Unavailable original filter or mixed-list witness is a prerequisite failure,
    # not evidence of a broken filter after dispatch.
    assert assertion_phase(steps, 4, destination_aware=True) == "precondition"
    assert assertion_phase(steps, 5, destination_aware=True) == "precondition"
    assert assertion_phase(steps, 7, destination_aware=True) == "postcondition"
    assert assertion_phase(steps, len(steps), destination_aware=True) == "postcondition"


def test_prior_navigation_is_only_a_scheduling_hint():
    from backend.approved_web import prior_navigation_paths
    prior = {"id": "old", "title": "Previously bound path", "approved": True,
             "steps": [{"action": "assert_url", "value": "/catalog",
                        "locator": {"strategy": "css", "value": "html"}}]}
    signatures = {flow_signature(Flow.model_validate(prior))}
    assert prior_navigation_paths(signatures) == {"/catalog"}
    changed = dict(prior, id="new", steps=[dict(prior["steps"][0], value="/different")])
    gap = catalog_gap([changed], signatures)
    assert gap["historical_receipts"] == gap["outside_current_scope"] == 1
    assert gap["distinct_scenarios_seen"] == 2
    assert gap["verified"] == 0 and gap["missing"] == ["new"]
    empty = catalog_gap([], signatures)
    assert empty["historical_receipts"] == 1 and empty["verified"] == 0


def test_changed_title_keeps_an_existing_route_open_for_review():
    raw = dict(id="offer", title="First outcome", approved=True,
               steps=[dict(action="assert_url", value="/catalog",
                           locator=dict(strategy="css", value="html"))])
    prior = {flow_signature(Flow.model_validate(raw))}
    current = [dict(raw, title="Revised outcome")]
    gap = catalog_gap(current, prior)
    assert gap["verified"] == 0 and gap["remaining"] == 1
    assert gap["historical_receipts"] == 1 and gap["distinct_scenarios_seen"] == 2


@pytest.mark.parametrize("route", [
    "/catalog?route=product/delete", "/?view=account", "/?route=product/list&token=abc",
    "/?route=page&item_id=4", "/?route=product%2Fdetail", "/?route=item&item_id=-1",
    "/?route=blog#fragment", "//host/?route=home", "/?route=home&route=home",
    "/?route=catalog&sort=price", "/?route=product&next=https://host/",
])
def test_public_document_routes_reject_opaque_or_mutating_parameters(route):
    from backend.qa_contracts import public_destination
    assert not public_destination(route)
    assert public_destination("/browse?view=article&article_id=7")
    assert public_destination("/?route=catalog/list&language=fr-ca")


def test_declared_document_needs_real_get_witness():
    from backend.approved_web import classify
    flow = SimpleNamespace(basis="Declared document destination")
    for witness in ({}, {"method": "GET", "status": 302}, {"method": "POST", "status": 200}):
        assert classify(dict(outcome="passed", document_statuses=[200], retrieval_response=witness),
                        flow) == "inconclusive"


def test_prioritize_distinct_workflow_before_repeated_entities():
    def case(key, basis):
        return dict(id=key, title="Approved property " + key, basis=basis, approved=True,
                    steps=[step("assert_text", "h1", key)])
    records = [case(f"row{i}", "Approved cross-page consistency") for i in range(102)]
    page = case("next_page", "Reviewed page transition")
    rows = records + [page]
    scope = {flow_signature(Flow.model_validate(records[0]))}
    data = {}
    selected, review = web.schedule_autonomous_cases(rows, rows, data, scope)
    assert selected[:2] == [page, records[1]]
    web.schedule_autonomous_cases(selected, review, data, scope)
    assert data["outcome_inventory"][records[0]["basis"]] == dict(pending=101, prior_receipts=1)


@pytest.mark.parametrize("route", ["/store?page=3", "/store?page=2&write=1", "/other?page=2"])
def test_numbered_pager_cannot_expand_route_scope(route):
    adapter = object.__new__(qa_web.BrowserContractAdapter)
    adapter.page = SimpleNamespace(url=URL)
    with pytest.raises(ValueError, match="Numbered destination"):
        adapter.validate_isolated_navigation(None, route, numbered=True)


def test_calculation_lineage_excludes_navigation_evidence():
    scenario = web.scenario_info(dict(id="total", title="Check total", basis="Reviewed line arithmetic",
        steps=[step("capture_number", ".unit", "unit"), step("assert_visible", ".line", "true"),
               step("assert_number", ".total", "unit * 2")]))
    assert scenario["outcome_checks"] == [dict(assertion_id="total:3", operation="assert_number",
                                              expected="unit * 2", capture_steps=[1])]


def test_empty_frontier_with_unresolved_features_fails_even_with_empty_scope():
    data = dict(features={"a": {"action": "navigate"}}, navigation_walk={"attempts": 0})
    web.schedule_autonomous_cases([], [], data, set())
    assert data["verification"] == "failed_no_executable_contracts"
    assert data["generation_diagnostic"]["reason"] == "no_eligible_frontier"
    assert data["incomplete"]
    previous = Flow.model_validate(dict(id="example", title="Previous case", approved=True,
                                        steps=[step("assert_text", "h1", "Name")]))
    web.schedule_autonomous_cases([], [], data, {flow_signature(previous)})
    assert data["verification"] == "unresolved_coverage"
    assert data["closure"]["historical_receipts"] == 1
    assert not data["closure"]["complete_site_claim"]


def test_trace_separates_duplicate_pager_links_and_never_exports_query():
    from backend.web_state import candidate_evidence, digest
    def row(ref, number):
        audit = dict(url=URL + ref, raw=ref, label="2", unsafe=False, number=number)
        return candidate_evidence(dict(key="", tag="a", visible=True, enabled=True, risky=False, shadow=False),
                                  audit, URL, "/store", 0)
    trace = {"next": row("?page=2", True), "arrow": row("?page=2", False),
             "private": row("?token=shouldneverleave", False)}
    data = dict(entry_path="/store", candidate_trace=trace, features={k: {} for k in trace})
    flow = dict(id="nextpage", steps=[step("assert_url", "html", "/store?page=2")])
    web.account_candidates(data, [flow], [flow])
    assert trace["next"]["scheduled"] == ["nextpage"]
    assert trace["arrow"]["decision"] == "not_numbered_pager_target"
    assert trace["private"]["scheduled"] == []
    assert "shouldneverleave" not in json.dumps(trace)
    assert trace["private"]["document"] == digest("/store")


def test_identity_and_price_prefixes_do_not_transfer_captures():
    for captures in [1, 2]:
        steps = [step("assert_text", "a", "Name")] + [step("capture_text", "a", "name")]*captures
        steps.extend([step("tap", "a"), step("assert_url", "html", "/item")])
        steps.extend([step("assert_same", "h1", "name")]*captures)
        assert [s["action"] for s in web.record_prefix(steps)] == ["assert_text", "tap", "assert_url"]


def test_no_rankable_frontier_explains_missing_model_usage():
    data = dict(reasoning={"calls": 0}, navigation_walk={"attempts": 0})
    web.account_candidates(data, [], [])
    assert data["reasoning"]["no_call_reason"] == "no_eligible_frontier"
    assert not data["candidate_trace"]
