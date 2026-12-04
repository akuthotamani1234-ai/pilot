"""The shop journeys (empty cart, checkout abandonment, wishlist, product discount, guest checkout, order) under each
testing strategy, through the real test-design agent with a DETERMINISTIC stub AI (no AI call, no credits):

  autonomous    the crawler's own journeys: every shop journey is generated, only on a test / staging environment
  requirement   ONLY the approved requirement cases: no shop journey (or any other autonomous case) is added
  hybrid        the approved requirement cases first, then the autonomous suite with the shop journeys
  production    no shop journey at all (each one changes a cart, a wishlist or the orders)

The app map is a trimmed copy of what the crawler found on tests/order_shop.py (OrderShop), its port replaced.
"""
import json
from pathlib import Path

import pytest

from backend import objective as objective_mod, requirement_tests
from backend.agents import test_design
from backend.agents.script_generator import validate_script
from backend.order_journey import ORDER_FILE, SHOP_JOURNEYS, order_journey_script

MAP = json.loads((Path(__file__).parent / "fixtures" / "order_shop_app_map.json").read_text(encoding="utf-8"))
SHOP = {"order", "empty_cart", "abandon", "wishlist", "discount", "guest"}
REQ = [{"id": "rq_tc_qpl_9_1", "text": "Add the Canvas Backpack in size M to the cart. Expected: the cart lists it.",
        "tc": "TC-QPL-9-1", "requirement": "QPL-9", "criteria": ["QPL-9#AC-1"], "title": "Add a backpack"}]


def _stub_ai(prompt, model, **kw):  # (the same answer every time: no provider is called)
    return [test_design.AICase(title="Add a backpack", pages=["product_101"], test_data="size M",
                               preconditions=["the product page is open"],
                               steps=["Choose 'M' in 'Size'", "Click 'Add to cart'"], expected="the cart lists it",
                               assertions=["the cart lists 'Canvas Backpack'"])]


def _design(tmp_path, monkeypatch, env="staging", req=None, only=False, ai=False):
    monkeypatch.setattr(test_design.settings, "environment", env)
    monkeypatch.delenv(requirement_tests.ENV, raising=False)
    if req:
        monkeypatch.setenv(requirement_tests.ENV, json.dumps(req))
        monkeypatch.setenv(requirement_tests.ONLY_ENV, "1" if only else "0")
    monkeypatch.setattr(test_design, "llm_enabled", lambda: ai)
    monkeypatch.setattr(test_design, "ask_structured", _stub_ai)
    objective_mod.start(tmp_path, "site", "", ai=ai)
    out = test_design.test_design_agent({"app_map": [dict(p) for p in MAP], "run_dir": str(tmp_path),
                                         "site_key": "shop.test", "url": "http://shop.test/"})
    return out["test_cases"]


def _shop(cases):
    return [c for c in cases if c.get("journey") in SHOP]


def test_autonomous_generates_every_shop_journey_with_its_own_specs(tmp_path, monkeypatch):
    cases = _design(tmp_path, monkeypatch)
    shop = {c["journey"]: c for c in _shop(cases)}
    assert set(shop) == SHOP
    assert all(c["files"] == [ORDER_FILE] for c in shop.values())
    w = shop["wishlist"]["spec"]
    assert w["wish"] and w["wishlist_url"].endswith("/wishlist") and w["add"]  # (found by the crawler)
    assert shop["empty_cart"]["spec"]["guest"] is True  # (a visitor's own cart - never the test account's)
    assert "placing" in shop["guest"]["spec"] and "placing" not in shop["discount"]["spec"]
    # one file, every journey's driver; the sandbox rules hold (no new browser, no data sent by the test itself)
    code = order_journey_script(list(shop.values()))
    assert validate_script(code) is None
    for kind, driver in SHOP_JOURNEYS.items():
        assert f"{driver}(page, console_errors, J)" in code, kind
    assert code.count("@pytest.mark.guest") == 2  # (the guest checkout and the empty cart)


def test_requirement_based_runs_only_the_approved_cases_never_a_shop_journey(tmp_path, monkeypatch):
    cases = _design(tmp_path, monkeypatch, req=REQ, only=True, ai=True)
    assert [c.get("requirement_test") for c in cases] == ["TC-QPL-9-1"]
    assert not _shop(cases) and all(c.get("origin") == "requirement" for c in cases)
    assert cases[0]["steps"][-1] == "Click 'Add to cart'"  # (the approved steps, as the stub AI wrote them)
    assert cases[0]["assertions"] == ["the cart lists 'Canvas Backpack'"]  # (its assertion is kept for enforcement)


def test_hybrid_puts_the_approved_case_first_then_the_shop_journeys(tmp_path, monkeypatch):
    cases = _design(tmp_path, monkeypatch, req=REQ, only=False, ai=True)
    assert cases[0].get("requirement_test") == "TC-QPL-9-1"
    assert {c["journey"] for c in _shop(cases)} == SHOP
    assert all(not c.get("requirement_test") and c.get("origin") != "requirement" for c in _shop(cases))
    assert sum(1 for c in cases if c.get("requirement_test")) == 1  # (no autonomous case is added as approved)


@pytest.mark.parametrize("env", ["production", ""])
def test_no_shop_journey_outside_a_test_or_staging_environment(tmp_path, monkeypatch, env):
    assert not _shop(_design(tmp_path, monkeypatch, env=env))
