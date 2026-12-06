"""C12: the opt-in checks of a run (C2: stock / COD / duplicate / after-sales / promotion rules ...) under each testing
strategy, through the one test-design agent (the same engine for every strategy) with a deterministic stub AI:

  requirement   ONLY the approved cases - an opt-in check never adds an unapproved case, whatever is switched on
  hybrid        the approved cases first and unchanged, then the autonomous suite with the opted-in journeys
  autonomous    the opted-in journeys are designed (when the run may perform them)
"""
import json

import pytest

import backend.actions as actions
from backend.agents import test_design
from tests.test_shop_journey_strategies import REQ, _design

OPT_INS = ("stock_order", "cod_orders", "after_sales", "duplicate_submit", "test_payment", "confirm_writes")


@pytest.fixture()
def everything_on(monkeypatch):
    for k in OPT_INS:
        monkeypatch.setattr(test_design.settings, k, True)
    monkeypatch.setattr(actions, "allowed", lambda kind: True)  # (as if the run were authorized for orders)
    monkeypatch.setenv("TEST_PROMO_RULES", json.dumps({"coupon": "SAVE10", "percent": 10}))
    monkeypatch.setenv("TEST_SHOP_RULES", json.dumps({"return_restocks": True}))


def test_requirement_only_never_adds_an_opted_in_case(tmp_path, monkeypatch, everything_on):
    cases = _design(tmp_path, monkeypatch, req=REQ, only=True)
    assert [c.get("requirement_test") for c in cases] == ["TC-QPL-9-1"]
    assert [c.get("journey") for c in cases if c.get("journey")] == []
    assert all(c.get("kind") not in ("drag", "drag_invalid", "drag_reorder") for c in cases)


def test_hybrid_keeps_the_approved_case_first_then_adds_the_opted_in_journeys(tmp_path, monkeypatch, everything_on):
    (tmp_path / "r").mkdir()
    alone = _design(tmp_path / "r", monkeypatch, req=REQ, only=True)
    cases = _design(tmp_path, monkeypatch, req=REQ, only=False)
    assert cases[0].get("requirement_test") == "TC-QPL-9-1"
    assert {k: cases[0].get(k) for k in ("title", "steps", "expected")} == \
           {k: alone[0].get(k) for k in ("title", "steps", "expected")}  # (unchanged by the hybrid suite)
    assert [c for c in cases if c.get("requirement_test")] == cases[:1]
    assert "after_sales" in {c.get("journey") for c in cases}


def test_autonomous_designs_the_opted_in_journey_and_not_without_it(tmp_path, monkeypatch, everything_on):
    on = {c.get("journey") for c in _design(tmp_path, monkeypatch)}
    assert "after_sales" in on
    monkeypatch.setattr(test_design.settings, "after_sales", False)
    (tmp_path / "off").mkdir()
    off = {c.get("journey") for c in _design(tmp_path / "off", monkeypatch)}
    assert "after_sales" not in off and on - {"after_sales"} == off
