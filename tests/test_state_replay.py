"""Focused engineering checks. These are not live-application acceptance."""
from types import SimpleNamespace

import pytest

from backend.browser_lifecycle import close_guarded_browser, close_guarded_context
from backend.qa_contracts import parse_contract, property_start
from backend.qa_runtime import assertion_phase
from backend.web_objectives import plan_dependent_properties, schedule_autonomous_cases
from backend.web_state import reveal_steps


class Context:
    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail

    def invoke(self, stage, *args):
        self.calls.append((stage, *args))
        if stage == self.fail:
            raise RuntimeError("private failure text")

    def set_offline(self, value):
        self.invoke("offline", value)

    def unroute_all(self, *, behavior):
        self.invoke("drain", behavior)

    def close(self):
        self.invoke("close")


@pytest.mark.parametrize("fail,stages", [
    (None, [("offline", True), ("drain", "wait"), ("close",)]),
    ("offline", [("offline", True), ("close",)]),
    ("drain", [("offline", True), ("drain", "wait"), ("close",)]),
    ("close", [("offline", True), ("drain", "wait"), ("close",)]),
])
def test_guards_are_drained_only_after_offline(fail, stages):
    context = Context(fail)
    diagnostics = close_guarded_context(context)
    assert context.calls == stages
    assert bool(diagnostics) == bool(fail)
    assert "private failure text" not in str(diagnostics)


def test_browser_closes_even_when_a_context_cannot_drain():
    first, second = Context("drain"), Context()
    closed = []
    close_guarded_browser(SimpleNamespace(contexts=[first, second], close=lambda: closed.append(True)))
    assert first.calls[-1] == second.calls[-1] == ("close",)
    assert closed == [True]


@pytest.mark.parametrize("identity", [None, [], ["same", "same"], ["bad selector", "panel"], ["x", "a,b"]])
def test_no_ambiguous_replay_prefix(identity):
    assert reveal_steps(identity) is None


FIELD = dict(id="length", label="Length", type="number", min="2", max="5", step="1")
FILTER = dict(id="results", term="Alpha", isList=True)
ARITHMETIC = ["#qty", "#amount", "#subtotal"]


def test_reached_panel_becomes_executable_not_verified():
    prefix = reveal_steps(["more", "panel"])
    initial = {"fields": [], "filters": [], "lines": [], "records": []}
    current = {"fields": [FIELD], "filters": [FILTER], "lines": [ARITHMETIC],
               "records": [["Item", "Item"]]}
    data, flows = {}, []
    plan_dependent_properties(current, initial, prefix, data, "state", flows,
                              lambda panel, selectors: panel == "#panel")
    assert len(flows) == 3
    contract = parse_contract(dict(test_environment=True, advanced_web=True,
                                   flows=flows, approved_web_ids=[f["id"] for f in flows]))
    for flow in contract.flows:
        assert property_start(flow.steps) == 3
        assert flow.steps[0].value == "false" and flow.steps[2].value == "true"
        assert flow.steps[-1].action.startswith("assert_")
    assert all(row["status"] == "Not tested" for row in data["dependent_candidates"].values())
    assert sum(bool(row.get("case_ids")) for row in data["dependent_candidates"].values()) == 3
    # Repeated discovery must not append duplicate cases.
    plan_dependent_properties(current, initial, prefix, data, "state", flows, lambda *_: True)
    assert len(flows) == 3
    schedule_autonomous_cases(flows, [{"id": f["id"]} for f in flows], data, set())
    assert data["closure"]["verified"] == 0
    assert data["closure"]["discovery_gaps"] == 1


@pytest.mark.parametrize("path,inside,expected", [(None, True, 0), ((), True, 0),
    (reveal_steps(["more", "panel"]), False, 0)])
def test_unreplayable_or_unscoped_candidate_remains_gap(path, inside, expected):
    data, flows = {}, []
    plan_dependent_properties({"fields": [FIELD]}, {"fields": []}, path, data, "s", flows,
                              lambda *_: inside)
    assert len(flows) == expected
    row, = data["dependent_candidates"].values()
    assert row["status"] == "Not tested" and "case_ids" not in row


def test_nested_disclosures_classify_local_preconditions():
    data, flows = {}, []
    path = reveal_steps(["first", "panel"]) + reveal_steps(["second", "inner"])
    plan_dependent_properties({"fields": [FIELD]}, {}, path, data, "state", flows, lambda *_: True)
    contract = parse_contract(dict(test_environment=True, advanced_web=True,
                                   flows=flows, approved_web_ids=[flows[0]["id"]]))
    flow, = contract.flows
    assert property_start(flow.steps) == 6
    assert assertion_phase(flow.steps, 1, destination_aware=True) == "precondition"
    assert assertion_phase(flow.steps, 3, destination_aware=True) == "postcondition"
    assert assertion_phase(flow.steps, 4, destination_aware=True) == "precondition"
    assert assertion_phase(flow.steps, 6, destination_aware=True) == "postcondition"
    assert assertion_phase(flow.steps, 8, destination_aware=True) == "postcondition"


def test_disclosure_binding_is_rechecked_on_the_live_element():
    from backend.qa_web import BrowserContractAdapter

    adapter = SimpleNamespace(contract=SimpleNamespace(advanced_web=True, approved_web_ids=["test"]),
                              page=SimpleNamespace(url="https://example.test/catalog"))
    for identity in (None, ["more", "other"], ["different", "panel"]):
        with pytest.raises(ValueError):
            BrowserContractAdapter.validate_disclosure(adapter, SimpleNamespace(evaluate=lambda _: identity), "#more", "#panel")
    BrowserContractAdapter.validate_disclosure(adapter, SimpleNamespace(evaluate=lambda _: ["more", "panel"]),
                                               "#more", "#panel")
    assert adapter.local_disclosure_url == adapter.page.url


def test_disclosure_path_does_not_turn_a_smoke_check_into_parallel_eligibility():
    from backend.qa_web import parallel_eligible
    data, flows = {}, []
    plan_dependent_properties({"fields": [FIELD], "lines": [ARITHMETIC]}, {},
                              reveal_steps(["more", "panel"]), data, "state", flows, lambda *_: True)
    contract = parse_contract(dict(test_environment=True, advanced_web=True,
                                   flows=flows, approved_web_ids=[f["id"] for f in flows]))
    assert not parallel_eligible(contract)


def test_disclosure_transition_rejects_unexpected_url():
    from backend.qa_web import BrowserContractAdapter

    from backend.qa_contracts import origin
    adapter = SimpleNamespace(stop_path=None, page=SimpleNamespace(url="https://example.test/other"),
                              origins={origin("https://example.test")}, local_disclosure_url="https://example.test/")
    with pytest.raises(ValueError, match="Disclosure flow"):
        BrowserContractAdapter.guard(adapter)


def test_dependent_drill_reports_no_measurement_instead_of_a_smoke_pass(tmp_path, monkeypatch):
    from tests import live_destination_batch as drill

    monkeypatch.setattr(drill, "autonomous_plan", lambda *a, **kw: {"contract": None, "model": {}})
    args = SimpleNamespace(url="https://example.test", output=tmp_path, actions=2, depth=1, pages=2, cases=1)
    assert drill.dependent_acceptance(args, {"commit": "revision"}) == 2
    import json
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["verdict"] == "not measured"
    assert summary["planned"] == 0


def test_dependent_drill_not_accepted_on_cleanup_failure(tmp_path, monkeypatch):
    from tests import live_destination_batch as drill

    data, flows = {}, []
    plan_dependent_properties({"fields": [FIELD]}, {}, reveal_steps(["more", "panel"]),
                              data, "state", flows, lambda *_: True)
    monkeypatch.setattr(drill, "autonomous_plan", lambda *a, **kw: {"contract": {"flows": flows}})
    monkeypatch.setattr(drill, "run_batch", lambda *a, **kw: {"cleanup_errors": [{"id": flows[0]["id"]}]})
    monkeypatch.setattr(drill, "reviewed_catalog_scope", lambda *a, **kw: {"signature"})
    args = SimpleNamespace(url="https://example.test", output=tmp_path, actions=2, depth=1, pages=2, cases=1)
    assert drill.dependent_acceptance(args, {"commit": "revision"}) == 1


def test_ordinary_visibility_sequence_remains_ordinary():
    path = reveal_steps(["more", "panel"])
    path[1].pop("reveal_panel")
    data, flows = {}, []
    plan_dependent_properties({"fields": [FIELD]}, {}, path, data, "state", flows, lambda *_: True)
    contract = parse_contract(dict(test_environment=True, advanced_web=True,
                                   flows=flows, approved_web_ids=[flows[0]["id"]]))
    assert property_start(contract.flows[0].steps) == 0


def test_declared_replay_cannot_be_approved_without_exact_panel_path():
    data, flows = {}, []
    plan_dependent_properties({"fields": [FIELD]}, {}, reveal_steps(["more", "panel"]),
                              data, "state", flows, lambda *_: True)
    document = dict(test_environment=True, advanced_web=True, flows=flows, approved_web_ids=[flows[0]["id"]])
    flows[0]["steps"][1]["reveal_panel"] = "#somewhere"
    with pytest.raises(ValueError, match="disclosure path"):
        parse_contract(document)


def test_exploration_waits_for_the_declared_panel_and_observes_depth_boundary():
    from backend.web_state import REPLAY_REVEAL, explore_states
    from backend.qa_contracts import origin

    ticks = [0]
    clicked = []
    observed = []
    registered = []

    def evaluate(script):
        return ["more", "panel"] if script == REPLAY_REVEAL else "More options"

    element = SimpleNamespace(is_visible=lambda: True, is_enabled=lambda: True, evaluate=evaluate,
                              click=lambda **kw: clicked.append(True))
    frame = SimpleNamespace(url="https://example.test/", is_detached=lambda: False,
                            evaluate_handle=lambda script, spec: SimpleNamespace(as_element=lambda: element))
    panel = SimpleNamespace(count=lambda: 1, is_visible=lambda: ticks[0] > 0)
    page = SimpleNamespace(url=frame.url, main_frame=frame, locator=lambda _: panel,
                           context=SimpleNamespace(route=lambda url, fn: registered.append(fn)),
                           wait_for_timeout=lambda _: ticks.__setitem__(0, ticks[0] + 1))
    graph = dict(states={state: {"frames": [{"components": []}]} for state in ("root", "intermediate", "panel")},
                 features={"more": {}})
    model = SimpleNamespace(page=page, origin=origin(frame.url), data=graph,
                            candidates=[("more", frame, dict(action="reveal", key="more", index=0))])

    def sample(_event):
        model.previous = ("panel" if ticks[0] else "intermediate") if clicked else "root"
        return model.previous

    model.sample = sample
    explore_states(model, budget=2, depth=1, observe=lambda path: observed.append(path))
    assert len(clicked) == 1 and ticks[0] > 0
    assert observed[0] == () and observed[1] == tuple(reveal_steps(["more", "panel"]))
    assert graph["exploration"][0]["after"] == "panel"
    # When discovery has ended the retained route delegates to the underlying guards.
    delegated = []
    registered[0](SimpleNamespace(request=SimpleNamespace(is_navigation_request=lambda: True),
                                 fallback=lambda: delegated.append(True)))
    assert delegated == [True]
