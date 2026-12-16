from types import SimpleNamespace

import pytest

from backend.qa_contracts import parse_contract, protected
from backend.qa_web import BrowserContractAdapter
from backend.web_objectives import relationship_flows


def test_properties_and_missing_result_metadata():
    candidates = dict(choices=[], filters=[], radios=[], pages=[dict(root="nav", n=2)],
                      lines=[["#qty", "#unit", "#subtotal"]],
                      sorts=[dict(selector="#sort", values=["price,asc", "price,desc"], items=None)])
    data = {}
    flows = relationship_flows(candidates, data)
    assert data["unknown"] and len(flows) == 3
    assert all(s["action"] != "assert_order" for f in flows for s in f["steps"])
    candidates["sorts"][0]["items"] = "a span"
    flows = relationship_flows(candidates, {})
    value = dict(advanced_web=True, test_environment=True, flows=flows, approved_web_ids=[f["id"] for f in flows])
    assert len(parse_contract(value).flows) == 3
    sort, = [f for f in flows if f["basis"] == "Declared numeric ordering"]
    assert [s["value"] for s in sort["steps"] if s["action"] == "assert_order"] == ["ascending", "descending", "ascending"]
    assert [s["value"] for s in sort["steps"] if s["action"] == "assert_value"] == ["price,asc", "price,desc", "price,asc"]
    assert not any(f["basis"] == "Reviewed price sort direction" for f in flows)
    assert protected("sort")
    flows[-1]["steps"][-1]["value"] = "arbitrary"
    with pytest.raises(ValueError):
        parse_contract(value)


@pytest.mark.parametrize("labels,actual", [
    ([], None), (["$1", "$1"], None), (["$1", "€2"], None),
    (["$2", "$10"], "ascending"), (["$20", "$3"], "descending"),
    (["$2", "$10", "$3"], "unordered")])
def test_order_needs_numeric_witnesses(labels, actual):
    adapter = SimpleNamespace(surface=SimpleNamespace(locator=lambda q: SimpleNamespace(all_inner_texts=lambda: labels)))
    step = SimpleNamespace(action="assert_order", locator=SimpleNamespace(value="span"))
    assert BrowserContractAdapter.observe_property(adapter, step) == actual


def test_native_state_includes_control_changes():
    from backend.android_dynamic import stable_fingerprint
    def key(**fields):
        return stable_fingerprint(dict(elements=[dict(resource_id="control", **fields)]))
    for field in ("checked", "selected", "enabled", "expanded"):
        assert key(**{field: True}) != key(**{field: False})


def test_linked_filters_require_positive_negative_and_restoration_checks():
    candidates = dict(choices=[], radios=[], filters=[dict(id="matches", term="Alpha", isList=True)],
                      memberships=[dict(field="#choice", body="#matches", attribute="data-brand", value="a")])
    flows = relationship_flows(candidates, {})
    assert len(flows) == 2
    parse_contract(dict(advanced_web=True, test_environment=True, flows=flows, approved_web_ids=[f["id"] for f in flows]))
    for flow in flows:
        steps = flow["steps"]
        excluded = next(i for i, s in enumerate(steps) if s["action"] == "assert_count")
        assert steps[excluded]["value"] == "0" and ":not(" in steps[excluded]["locator"]["value"]
        assert steps[excluded + 1]["action"] == "assert_visible"
        assert steps[-1]["action"] == "assert_same"


def test_record_walk_is_breadth_first_and_stable(monkeypatch):
    from backend import web_objectives as web

    home = "https://example.test/"
    def edge(name):
        return ("Open", name, {"url": home + name})

    page = SimpleNamespace(url=home, evaluate=lambda _: {})
    model = SimpleNamespace(data={}, previous="root")
    opened = []
    def record(page, model, url, title, action, name, source):
        opened.append(name)
        page.url = source["url"]
        model.previous = name
        steps = [{"action": "step", "value": i} for i in range(7)]
        return {"contract": {"flows": [{"id": "compare_record", "steps": steps}]},
                "review": [{"id": "compare_record", "steps": [title]}]}

    monkeypatch.setattr(web, "record_plan", record)
    monkeypatch.setattr(web, "record_edges", lambda _page, url, _data: [edge("child"), edge("child")]
                        if url.endswith("first") else [])
    result = web.walk_records(page, model, home, "root", [edge("first"), edge("sibling")], 3, 4, 100)
    assert opened == ["first", "sibling"]
    assert model.data["record_gaps"] == [{"path": "/child", "reason": "page_budget", "status": "Not tested"}]
    ids = {entry["review"][0]["steps"][-1]: entry["contract"]["flows"][0]["id"] for entry in result}
    page.url, model.data = home, {}
    result = web.walk_records(page, model, home, "root", [edge("sibling"), edge("first")], 3, 4, 100)
    assert ids == {entry["review"][0]["steps"][-1]: entry["contract"]["flows"][0]["id"] for entry in result}


@pytest.mark.parametrize("arrives, expected", [(6, "ready"), (100, "collection_unavailable")])
def test_candidate_readiness_waits_for_collection_not_shell(monkeypatch, arrives, expected):
    import time

    from backend.web_objectives import ready_candidates

    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    def observe(_):
        present = clock[0] >= arrives
        return {"sorts": [{"items": ".price" if present else None}], "records": ["item"] if present else []}

    def wait(ms):
        clock[0] += ms / 1000

    model = {}
    candidates = ready_candidates(SimpleNamespace(evaluate=observe, wait_for_timeout=wait), model,
                                  collection_s=8)
    assert model["candidate_readiness"]["status"] == expected
    assert clock[0] == (6 if expected == "ready" else 8)
    assert bool(candidates["records"]) == (expected == "ready")


@pytest.mark.parametrize("observations,ready", [([None, None, "unordered"], True), ([None] * 10, False)])
def test_order_witness_before_select(monkeypatch, observations, ready):
    import time

    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    values = iter(observations)

    def wait(ms):
        clock[0] += ms / 1000

    adapter = SimpleNamespace(
        guard=lambda: None, observe_property=lambda _: next(values),
        page=SimpleNamespace(wait_for_timeout=wait),
    )
    if ready:
        BrowserContractAdapter.wait_for_order_witness(adapter, None, timeout_s=.45)
        assert clock[0] == .3
    else:
        with pytest.raises(ConnectionError, match="Comparable collection unavailable"):
            BrowserContractAdapter.wait_for_order_witness(adapter, None, timeout_s=.45)


def test_public_navigation_scope_deduplicates_and_rejects_sensitive_routes():
    from backend.web_objectives import public_navigation_edges

    entry = "https://example.test/store"
    def link(path, **kwargs):
        return dict(href=path, url="https://example.test"+path, text="Browse", nav=False, **kwargs)

    records = [("Open", "Item", {"url": entry+"/item"})]
    safe = link("/store/category")
    page = SimpleNamespace(url=entry, evaluate=lambda _: [
        safe, dict(safe), link("/store/item"), link("/store/delete"),
        link("/store/find?token=abc"), link("/store/page#panel"),
        link("/elsewhere"), dict(safe, href="/store/../private"),
        dict(safe, text="Log in"), dict(safe, url="https://outside.test/store/category"),
        dict(link("/store/catalog"), nav=True),
    ])
    assert [e["url"] for e in public_navigation_edges(page, entry, records)] == [
        entry+"/catalog", entry+"/category"]


@pytest.mark.parametrize("siblings", [False, True])
def test_public_graph_replays_multihop_before_child_property(monkeypatch, siblings):
    from backend import web_objectives as web
    from backend import web_state

    entry = "https://example.test/store"
    opened = []
    page = SimpleNamespace(url=entry)
    def edge(path):
        return dict(url=entry+path, selector=f'a[href="/store{path}"]', nav=True)

    def navigate(page, url):
        opened.append(url)
        page.url = url

    def sample(_):
        model.previous = page.url

    model = SimpleNamespace(data={"unknown":[]}, previous="root", sample=sample)
    monkeypatch.setattr(web_state, "ready", navigate)
    monkeypatch.setattr(web, "ready_candidates", lambda *_: {
        "fields": [{"id":"quantity"}] if page.url.endswith("/nested") else []})
    monkeypatch.setattr(web, "property_flows", lambda fields: [
        dict(id="prop", title="Quantity enabled", basis="Declared field constraints", approved=True,
             steps=[dict(action="assert_enabled", locator=dict(strategy="css",value="#quantity"),value="true")])]
        if fields else [])
    monkeypatch.setattr(web, "relationship_flows", lambda *_: [])
    monkeypatch.setattr(web, "record_edges", lambda *_: [])
    monkeypatch.setattr(web, "public_navigation_edges", lambda *_: [edge("/nested")] if page.url.endswith("/category") else [])
    links = [edge("/category")]
    if siblings:
        links.append(edge("/sibling"))
    result = web.walk_public_graph(page, model, entry, "root", [], links, 3, 4, 10)
    if siblings:
        assert any(g["path"] == "/store/sibling" and g["reason"] == "page_or_path_budget"
                   for g in model.data["record_gaps"])
    assert opened==[entry+"/category", entry+"/nested"]
    flow, = result[0]["contract"]["flows"]
    assert [s["action"] for s in flow["steps"]]==[
        "assert_visible","tap","assert_url","assert_visible","tap","assert_url","assert_enabled"]
    assert [s["value"] for s in flow["steps"] if s["action"]=="assert_url"]==["/store/category","/store/nested"]
    assert model.data["navigation_walk"]["route_cases"] == 1
    assert model.data["navigation_walk"]["routes_resolved"] == 2
    assert parse_contract(dict(test_environment=True, advanced_web=True,flows=[flow],approved_web_ids=[flow["id"]]))


@pytest.mark.parametrize("reply", [{"index": True}, {"index": -2}, {"index": 2},
                                  {"index": 0, "url": "/unexpected"}, "0", {}])
def test_model_cannot_supply_navigation_or_expectations(reply):
    from backend.llm import validated_choice
    with pytest.raises(ValueError):
        validated_choice(reply, 2)
    assert validated_choice({"index": -1}, 2) == -1
    assert validated_choice({"index": 1}, 2) == 1


def test_navigation_budget_stops_before_model_contact():
    import time
    from backend.llm import choose_navigation
    budget = {"calls": 1, "max_calls": 1}
    with pytest.raises(TimeoutError):
        choose_navigation("local", "verify", ["a", "b"], [], budget, time.monotonic()+10)
    budget["calls"] = 0
    with pytest.raises(TimeoutError):
        choose_navigation("local", "verify", ["a", "b"], [], budget, time.monotonic()-1)
    with pytest.raises(ValueError):
        choose_navigation("name:cloud", "verify", ["a", "b"], [], budget, time.monotonic()+10)
    assert budget["calls"] == 0


def test_target_scope_refuses_missing_or_ambiguous_navigation():
    from backend.web_objectives import walk_public_graph
    entry = "https://example.test/store"
    links = [dict(url=entry+path, label="Catalog", nav=True) for path in ("/1", "/2")]
    for via in ("Catalog", "Missing", None):
        model = SimpleNamespace(data={"unknown": []})
        assert not walk_public_graph(SimpleNamespace(url=entry), model, entry, "initial",
                                     [], links, 3, 2, 3, target="Book", section=via)
        assert model.data["navigation_walk"]["attempts"] == 0
        assert model.data["unknown"]
