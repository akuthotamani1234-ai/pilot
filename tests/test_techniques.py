"""W10 test design techniques: boundary values, equivalence classes, decision tables and state transitions.

The boundary values are checked end to end on a local sign-up form (tests/technique_site.py): /good passes, /bad has
off-by-one limits (a nickname of exactly the minimum length and an age of exactly the maximum are refused) and those
tests must fail with their own words. The models (decision tables, state model) are checked on the designed cases."""
import json

import pytest

from backend import test_techniques as tt
from backend.agents.test_design import _variants
from backend.config import settings
from backend.testdata import values
from tests.technique_site import TechniqueSite


def test_boundary_values_come_only_from_the_limits_the_page_declares():
    box = {"type": "text", "minlength": 4, "maxlength": 12, "label": "Nickname"}
    got = {vid: (value, expect) for vid, value, _w, expect in _variants(box)}
    assert got["too_short"] == ("aaa", "invalid") and got["min_exact"] == ("aaaa", "valid")
    assert got["max_exact"] == ("a" * 12, "valid") and got["max_plus_1"] == ("a" * 13, "max:12")
    plain = {vid for vid, *_ in _variants({"type": "text", "label": "Nickname"})}
    assert not plain & tt.BOUNDARY_VARIANTS  # (no limit declared: no boundary invented)
    num = {vid: v for vid, v, _w, _e in _variants({"type": "number", "min": "18", "max": "65"})}
    assert (num["below_min"], num["at_min"], num["at_max"], num["above_max"]) == ("17", "18", "65", "66")


def test_form_values_mark_the_values_on_a_limit_and_both_sides_of_it():
    age = values({"type": "number", "min": "18", "max": "65", "label": "Age", "required": True})
    edge = {v["value"] for v in age if v.get("edge")}
    assert edge == {"18", "65"} and all(v["expect"] == "accept" for v in age if v.get("edge"))
    assert {"17", "66"} <= {v["value"] for v in age if v["expect"] == "reject"}
    nick = values({"type": "text", "minlength": "4", "maxlength": "12", "label": "Nickname", "name": "nick"})
    assert {v["value"] for v in nick if v.get("edge")} == {"xxxx", "x" * 12}
    assert "xxx" in {v["value"] for v in nick if v["expect"] == "reject"}


@pytest.mark.parametrize("case, want", [
    ({"id": "data_nick_min_exact", "type": "data", "variant": "min_exact"}, [tt.BVA]),
    ({"id": "data_age_above_max", "type": "data"}, [tt.BVA]),
    ({"id": "data_mail_no_at", "type": "data", "variant": "no_at"}, [tt.EP]),
    ({"id": "form_valid_1", "kind": "form"}, [tt.DT, tt.EP]),
    ({"id": "form_wrong_1_2", "kind": "form", "spec": {"edge": [{"value": "65"}]}}, [tt.DT, tt.EP, tt.BVA]),
    ({"id": "form_wrong_1_3", "kind": "form", "spec": {"wrong": [{"value": "a@", "why": "no domain"}]}},
     [tt.DT, tt.EP]),
    ({"id": "check_3", "kind": "check", "parts": [{"step": {"id": "form0_required_validation"}}]}, [tt.DT]),
    ({"id": "journey_2", "kind": "journey", "journey": "order"}, [tt.ST]),
    ({"id": "check_1", "kind": "check", "parts": [{"step": {"id": "search_finds_item"}}]}, []),
])
def test_each_case_names_the_technique_it_applies(case, want):
    assert tt.techniques_of(case) == want


def test_decision_table_rules_name_their_case_or_why_none_tests_them():
    spec = {"form": "#f", "url": "http://x/f", "boxes": [{"selector": "#a", "name": "A", "kind": "text"},
                                                         {"selector": "#b", "name": "B", "kind": ""}]}
    cases = [{"id": "form_valid_1", "kind": "form", "page": "f", "tc_id": "TC-1", "spec": spec},
             {"id": "form_wrong_1_1", "kind": "form", "page": "f", "tc_id": "TC-2",
              "spec": dict(spec, box="#a", wrong=[{"value": ""}], edge=[{"value": "xxxx"}])}]
    (table,) = tt.decision_tables(cases)
    r0, r1, r2 = table["rules"]
    assert r0["when"] == {"A": "valid", "B": "valid"} and r0["then"] == "accepted" and r0["case"] == "TC-1"
    assert r1["when"] == {"A": "wrong", "B": "valid"} and r1["case"] == "TC-2"
    assert r1["boundary_values_accepted"] == ["xxxx"]
    assert r2["case"] is None and "purpose is not known" in r2["not_covered"]
    assert (table["rules_covered"], table["rules_total"]) == (2, 3)


def test_state_model_lists_invalid_transitions_and_what_is_not_covered():
    cases = [{"id": "journey_1", "journey": "order", "pages": ["home", "product", "cart", "checkout"]},
             {"id": "journey_2", "journey": "empty_cart", "pages": ["cart"]}]
    m = tt.state_model(cases)
    assert {"from": "product", "to": "cart", "cases": ["journey_1"]} in m["navigation"]
    bad = [t for t in m["order_lifecycle"] if not t["valid"]]
    assert {t["action"].split(" (")[0]: bool(t["cases"]) for t in bad} == {
        "check out an EMPTY cart": True, "place the SAME order twice": True, "cancel a CANCELLED order again": True,
        "put MORE than the stock in the cart": False}
    assert (m["invalid_transitions_covered"], m["invalid_transitions_total"]) == (3, 4)
    assert "not found, or not allowed" in next(t for t in bad if not t["cases"])["not_covered"]
    assert tt.state_model([{"id": "journey_1", "journey": "login", "pages": ["a", "b"]}])["order_lifecycle"] == []


def _pipeline(tmp_path, monkeypatch, path):
    from backend.agents.discovery import discovery_agent
    from backend.agents.executor import _read, _run_pytest
    from backend.agents.script_generator import script_generator_agent
    from backend.agents.test_design import test_design_agent
    for k, v in {"headless": True, "max_pages": 1, "swarm_sample": 0, "a11y_check": False, "reuse_tests": False,
                 "incremental": False, "test_workers": 1, "visual_check": False}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr("backend.agents.test_design.llm_enabled", lambda: False)
    with TechniqueSite() as s:
        run = tmp_path / path.strip("/")
        st = {"url": s.url + path, "run_dir": str(run), "site_key": "tq" + path.strip("/"), "log": [],
              "run_id": run.name}
        st.update(discovery_agent(st))
        st.update(test_design_agent(st))
        st.update(script_generator_agent(st))
        _run_pytest(st, run / "generated_tests", run / "results.jsonl", run / "shots")
    results = {r["test"]: r for r in _read(run / "results.jsonl") if r["file"] == "test_forms.py"}
    return results, json.loads((run / "test_design_techniques.json").read_text()), \
        json.loads((run / "test_cases.json").read_text())


@pytest.mark.slow
def test_the_limits_of_a_correct_form_pass_and_the_models_are_written(tmp_path, monkeypatch):
    results, tech, cases = _pipeline(tmp_path, monkeypatch, "/good")
    assert {t: r["outcome"] for t, r in results.items()} == {
        "test_form_valid_1": "passed", "test_form_wrong_1_1": "passed", "test_form_wrong_1_2": "passed",
        "test_form_wrong_1_3": "passed"}
    assert all("technique" in c for c in cases)
    (table,) = tech["decision_tables"]
    assert table["conditions"] == ["Nickname", "Age", "Email"]
    assert [r["then"] for r in table["rules"]] == ["accepted", "refused", "refused", "refused", "refused"]
    assert table["rules"][-1]["when"] == {"Nickname": "empty", "Age": "empty", "Email": "empty"}
    assert table["rules_covered"] == table["rules_total"] == 5
    by_box = {r["rule"]: r for r in table["rules"]}
    assert by_box["R1"]["boundary_values_accepted"] == ["x" * 12, "xxxx"]
    assert by_box["R2"]["boundary_values_accepted"] == ["18", "65"] and {"17", "66"} <= set(by_box["R2"]["values"])
    s = tech["summary"]
    assert s[tt.BVA] >= 2 and s[tt.DT] >= 4 and s[tt.ST] >= 1 and "not results" in tech["note"]


@pytest.mark.slow
def test_off_by_one_limits_fail_with_their_own_words(tmp_path, monkeypatch):
    results, _tech, _cases = _pipeline(tmp_path, monkeypatch, "/bad")
    nick, age = results["test_form_wrong_1_1"], results["test_form_wrong_1_2"]
    assert nick["outcome"] == "failed" and "Boundary value refused: 'Nickname' = 'xxxx'" in nick["error"]
    assert "exactly the minimum length (4)" in nick["error"]
    assert age["outcome"] == "failed" and "Boundary value refused: 'Age' = '65'" in age["error"]
    assert results["test_form_valid_1"]["outcome"] == "passed"  # (a mid-range value: the defect is only on the limit)
    assert results["test_form_wrong_1_3"]["outcome"] == "passed"
