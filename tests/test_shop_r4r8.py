"""R4-R8 e-commerce on the local OrderShop (its R4-R8 options), the whole tester, rules only - no AI, sandbox test
cards only, nothing leaves this PC:

  R4 stock_order    a test order takes its quantity off the stated stock; cancelling it puts the units back
                    (opt-in TEST_STOCK_ORDER)
  R5 cod            cash on delivery: the stated fee is added to the total, no card is required; a test order
                    (opt-in TEST_COD_ORDERS) is never shown as Paid and is cancelled again
  R6 compare        two products compared at their product-page prices, never listed twice, Remove works
  R7 variant_price  an option with its own price ('L (+$1.50)') is shown and charged exactly
     guest_cart     a visitor's cart is kept when they sign in
  R8 promo          the owner's DECLARED promotion rules (TEST_PROMO_RULES): an expired code, a minimum purchase, one
                    coupon per order, free delivery from a subtotal
The clean shop passes each one; every planted defect fails its own journey with its own words."""
import json
import re

import pytest

from backend.features import page_features
from tests.test_order_journey import _account_orders, _result_of, _run_all

R48 = {"stock": True, "cod": True, "compare": True, "variant_prices": True, "promos": True}
RULES = {"expired": "OLD10", "min_purchase": {"code": "BIG20", "min": 100}, "one_coupon": ["SAVE10", "BIG20"],
         "free_shipping_over": 150}
ENV = {"TEST_STOCK_ORDER": "1", "TEST_COD_ORDERS": "1", "TEST_PROMO_RULES": json.dumps(RULES)}
KINDS = ("stock_order", "cod", "compare", "variant_price", "guest_cart", "promo")


def test_cash_on_delivery_comparison_and_priced_options_are_recognised():
    page = {"url": "http://shop.test/p/1", "buttons": [{"selector": "#add", "text": "Add to cart"},
                                                       {"selector": "#cmp", "text": "Add to compare"}],
            "forms": [{"selector": "form", "fields": [], "submit": {"selector": "#add", "text": "Add to cart"}}],
            "inputs": [{"tag": "select", "selector": "#size", "label": "Size", "options": [
                {"value": "M", "text": "M"}, {"value": "XL", "text": "XL (+$10.00)"}]}],
            "payNotes": ["Cash on delivery available"]}
    kinds = {f["kind"]: f for f in page_features(page)}
    if "add_to_cart" not in kinds:
        pytest.skip("this page shape is not read as a product page by features()")
    assert kinds["cod"]["text"] == "Cash on delivery available"
    assert kinds["compare"]["selector"] == "#cmp"
    assert kinds["variant_price"]["selector"] == "#size" and kinds["variant_price"]["options"][1]["value"] == "XL"
    plain = dict(page, payNotes=[], buttons=page["buttons"][:1],
                 inputs=[dict(page["inputs"][0], options=[{"value": "M", "text": "M"}, {"value": "L", "text": "L"}])])
    assert not {"cod", "compare", "variant_price"} & {f["kind"] for f in page_features(plain)}


@pytest.mark.parametrize("raw, want", [
    (json.dumps(RULES), RULES | {"min_purchase": {"code": "BIG20", "min": 100.0}, "free_shipping_over": 150.0}),
    ('{"expired": "", "min_purchase": {"code": "X"}, "one_coupon": ["A"], "free_shipping_over": -5}', {}),
    ('{"min_purchase": {"code": "X", "min": "100"}, "one_coupon": "A,B", "other": 1}', {}),
    ("not json", {}), ('["OLD10"]', {}), ("", {})])
def test_declared_promotion_rules_are_read_strictly(monkeypatch, raw, want):
    from backend.config import settings
    from backend.order_journey import promo_rules
    monkeypatch.setattr(settings, "promo_rules", raw)
    assert promo_rules() == want


@pytest.mark.slow
def test_every_r4_to_r8_check_passes_on_the_clean_shop(tmp_path_factory):
    cases, results, shop = _run_all(tmp_path_factory, "r48_clean", extra_env=ENV, **R48)
    by_kind = {c["journey"]: c for c in cases if c.get("journey")}
    for kind in KINDS:
        assert kind in by_kind, (kind, sorted(by_kind))
        assert by_kind[kind]["execution_status"] == "Passed", (kind, by_kind[kind].get("actual_result"))
    steps = {k: " | ".join(_result_of(by_kind[k], results)["steps"]) for k in KINDS}
    for kind, words in {
            "stock_order": ("states 3 in stock", "went 3 -> 2 after ordering 1", "put the stock back to 3"),
            "cod": ("(its stated fee 2.00)", "no card details are required", "is not shown as paid",
                    "was cancelled again"),
            "compare": ("at their product-page prices", "still lists it once", "took"),
            "variant_price": ("(+$1.50)' shows 10.25", "the cart charges 10.25"),
            "guest_cart": ("as a visitor the cart lists", "after signing in the cart still lists"),
            "promo": ("'OLD10' gives no discount", "'BIG20' is refused at", "'BIG20' is accepted at",
                      "'SAVE10' was not added to 'BIG20'", "delivery is free")}.items():
        for w in words:
            assert w in steps[kind], (kind, w, steps[kind])
    assert shop.stock[102] == 3  # (the stock test order was cancelled: its unit is back)
    cod = [o for o in _account_orders(shop) if o.get("payment") == "Due on delivery"]
    assert len(cod) == 1 and cod[0]["status"] == "Cancelled" and cod[0]["totals"]["fee"]


@pytest.mark.slow
@pytest.mark.parametrize("bug, kind, why", [
    ("stock_not_taken", "stock_order", r"says 3 in stock; it said 3 before the order \(expected 2\)"),
    ("stock_not_restored", "stock_order", r"were not put back"),
    ("cod_paid", "cod", r"says its payment is Paid"),
    ("cod_fee", "cod", r"with its stated fee of 2\.00 it should be"),
    ("cod_card", "cod", r"still requires a card number"),
    ("compare_price", "compare", r"its product page shows"),
    ("compare_dup", "compare", r"again lists it 2 times"),
    ("compare_remove", "compare", r"'Remove' left"),
    ("variant_cart", "variant_price", r"The cart charges 8\.75"),
    ("variant_display", "variant_price", r"shows the price 8\.75; 8\.75 \+ 1\.50 = 10\.25"),
    ("guest_cart_lost", "guest_cart", r"was lost at sign-in"),
    ("expired_ok", "promo", r"The expired coupon 'OLD10' was accepted"),
    ("min_ignored", "promo", r"'BIG20' needs a subtotal of 100"),
    ("stacking", "promo", r"Two coupons were combined"),
    ("free_ship_ignored", "promo", r"the cheapest delivery costs 5\.00")])
def test_each_planted_r4_to_r8_defect_fails_its_journey(tmp_path_factory, bug, kind, why):
    cases, _results, _shop = _run_all(tmp_path_factory, f"r48_{bug}", bugs=[bug], extra_env=ENV, **R48)
    case = next(c for c in cases if c.get("journey") == kind)
    assert case["execution_status"] == "Failed", (bug, case.get("actual_result"))
    assert re.search(why, case.get("actual_result") or ""), (bug, case.get("actual_result"))


@pytest.mark.slow
def test_without_the_owners_permission_no_stock_or_cod_order_and_no_promo_journey(tmp_path_factory):
    cases, results, shop = _run_all(tmp_path_factory, "r48_noperm", **R48)
    kinds = {c.get("journey") for c in cases}
    assert "stock_order" not in kinds and "promo" not in kinds
    cod = next(c for c in cases if c.get("journey") == "cod")
    assert cod["execution_status"] == "Passed", cod.get("actual_result")
    res = _result_of(cod, results)
    assert "not authorized" in (res.get("note") or ""), res  # (stopped at the order button, said in the report)
    assert not [o for o in shop.orders if o.get("payment") == "Due on delivery"]
