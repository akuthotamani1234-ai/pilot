"""C6-C9 e-commerce completion on the local OrderShop (its C6-C9 options), the whole tester, rules only - no AI, sandbox
test cards only, nothing leaves this PC:

  C6 inventory    an out-of-stock product and an out-of-stock option never reach the cart; an option's own stock caps
                  its line; the DECLARED maximum quantity caps a line; the product list states the product page's stock;
                  a returned test order restocks exactly as DECLARED (TEST_SHOP_RULES return_restocks), never assumed
  C7 cod_rules    the DECLARED cash-on-delivery limits (min / max order amount, allowed / blocked regions); a
                  cash-on-delivery order is listed in the history, never Paid there, with the same status
  C8 compare      the comparison's specifications and options match the product pages; the DECLARED limit; the empty
                  state after removing everything (the menu counts nothing)
  C9 promo_math   DECLARED coupons: known-invalid codes, percentage, fixed amount, capped percentage, product- and
                  category-only codes (eligible and ineligible products), the final total, removing a code
The clean shop passes each one; every planted defect fails its own journey with its own words; a rule that is not
declared is reported as needing configuration, never assumed."""
import json
import re

import pytest

from backend.features import page_features
from tests.test_order_journey import _account_orders, _result_of, _run_all

C69 = {"stock": True, "inventory": True, "cod": True, "cod_limits": True, "compare": True, "compare_more": True,
       "promos": True, "promo_more": True}
SHOP = {"max_qty": 5, "compare_limit": 3,
        "cod": {"min": 10, "max": 500, "regions_blocked": ["Canada"], "regions_allowed": ["United States"]}}
PROMO = {"invalid": ["NOPE"], "percent": {"code": "SAVE10", "percent": 10}, "fixed": {"code": "FIVE", "amount": 5},
         "cap": {"code": "HALF", "percent": 50, "max": 15},
         "product_only": {"code": "SOCKS15", "percent": 15, "products": ["Wool Hiking Socks"]},
         "category_only": {"code": "CAMP10", "percent": 10, "categories": ["Camping"]}}
ENV = {"TEST_COD_ORDERS": "1", "TEST_SHOP_RULES": json.dumps(SHOP), "TEST_PROMO_RULES": json.dumps(PROMO)}
KINDS = ("inventory", "cod", "cod_rules", "compare", "promo_math")


def _steps(case, results):
    res = _result_of(case, results)
    return " | ".join(res["steps"]), res.get("note") or ""


@pytest.mark.slow
def test_every_c6_to_c9_check_passes_on_the_clean_shop(tmp_path_factory):
    cases, results, shop = _run_all(tmp_path_factory, "c69_clean", extra_env=ENV, **C69)
    by_kind = {c["journey"]: c for c in cases if c.get("journey")}
    for kind in KINDS:
        assert kind in by_kind, (kind, sorted(by_kind))
        assert by_kind[kind]["execution_status"] == "Passed", (kind, by_kind[kind].get("actual_result"),
                                                                _steps(by_kind[kind], results))
    for kind, words in {
            "inventory": ("says it is out of stock and its Add to cart is disabled",
                          "'L - out of stock' of 'Rain Jacket' says it is out of stock and cannot be chosen",
                          "states a stock per option: M 2, XL 6", "asking for 3 of 'M' put 2 in the cart",
                          "asking for 6 put 5 in the cart (the declared maximum is 5)",
                          "both state 3 in stock for 'Trail Water Bottle'", "both state 0 in stock for 'Camping"),
            "cod": ("its payment is not shown as paid (Due on delivery)", "the order history lists",
                    "its details say payment 'Due on delivery', status 'Processing'", "was cancelled again"),
            "cod_rules": ("for an order of 8.75 (below the declared minimum 10.0) cash on delivery is not offered",
                          "for an order of 640.00 (above the declared maximum 500.0) cash on delivery is not offered",
                          "inside the declared limits) cash on delivery is offered",
                          "in 'United States' (declared as allowed) cash on delivery is offered",
                          "choosing 'Canada' takes cash on delivery away"),
            "compare": ("the comparison states what the product pages state: Sizes of 'Canvas Backpack', Weight of "
                        "'Canvas Backpack', Weight of 'Trail Water Bottle'",
                        "a product over the declared limit of 3 was not added (3 compared)",
                        "after removing every product the comparison shows its empty state"),
            "promo_math": ("the invalid code 'NOPE' gives no discount", "'SAVE10' gave 4.99 on 49.90",
                           "'FIVE' gave 5.00 on 49.90", "'HALF' gave 15.00 on 160.00",
                           "'SOCKS15' gives nothing for 'Canvas Backpack'", "'SOCKS15' gave 1.31",
                           "'CAMP10' gave 16.00", "removing 'SAVE10' took its discount away",
                           "the total 44.91 adds up")}.items():
        done, _note = _steps(by_kind[kind], results)
        for w in words:
            assert w in done, (kind, w, done)
    assert shop.stock[102] == 3 and shop.vstock[(105, "M")] == 2  # (no inventory order was placed)
    assert not [o for o in _account_orders(shop) if o.get("payment") == "Due on delivery" and o["status"] != "Cancelled"]


GROUPS = [  # (one planted defect per journey and run - a journey stops at its first failure)
    {"oos_add": ("inventory", r"'Camping Lantern' says it is out of stock, but Add to cart put it in the cart"),
     "cod_history_paid": ("cod", r"The order details of cash-on-delivery order OS-\d+ say its payment is Paid"),
     "compare_spec": ("compare", r"The comparison says Weight '9\.9 kg' for 'Canvas Backpack'; its product page shows "
                                 r"no '9\.9 kg'"),
     "invalid_ok": ("promo_math", r"The code 'NOPE', declared invalid, was accepted: a discount of 4\.99")},
    {"oos_variant": ("inventory", r"The option 'L - out of stock' of 'Rain Jacket' says it is out of stock, but it "
                                  r"could be chosen"),
     "cod_min_ignored": ("cod_rules", r"Cash on delivery is offered for an order of 8\.75; the declared minimum is 10"),
     "compare_variant": ("compare", r"The comparison says Sizes 'S, M, L, XXL' for 'Canvas Backpack'; its product "
                                    r"page shows no 'XXL'"),
     "fixed_wrong": ("promo_math", r"'FIVE' gave a discount of 2\.50 on a subtotal of 49\.90; a fixed 5\.0 \(at most "
                                   r"the subtotal\) = 5")},
    {"variant_stock_ignored": ("inventory", r"The cart took 3(\.0)? of 'Rain Jacket' \(M\) although that option "
                                            r"states only 2 in stock"),
     "cod_region_ignored": ("cod_rules", r"A cash-on-delivery order to 'Canada' was placed \(order OS-\d+\)"),
     "compare_limit_ignored": ("compare", r"The comparison lists 4 products .*; the declared limit is 3"),
     "cap_ignored": ("promo_math", r"'HALF' gave a discount of 80\.00 on a subtotal of 160\.00")},
    {"max_qty_ignored": ("inventory", r"The cart took 6(\.0)? of 'Canvas Backpack'; the declared maximum is 5"),
     "compare_count": ("compare", r"After removing every product the menu still says 'Compare \(1\)'"),
     "product_scope_ignored": ("promo_math", r"'SOCKS15' is declared for Wool Hiking Socks only, but with only 'Canvas "
                                             r"Backpack' in the cart it gave a discount of 7\.49")},
    {"listing_stock": ("inventory", r"The product list says 4 in stock for 'Trail Water Bottle'; its product page "
                                    r"says 3"),
     "category_scope_ignored": ("promo_math", r"'CAMP10' is declared for Camping only, but with only 'Canvas "
                                              r"Backpack' in the cart it gave a discount of 4\.99")},
    {"coupon_not_removed": ("promo_math", r"After removing the coupon 'SAVE10' the cart still shows a discount of "
                                          r"4\.99")}]


@pytest.mark.slow
@pytest.mark.parametrize("group", GROUPS, ids=["+".join(g) for g in GROUPS])
def test_each_planted_c6_to_c9_defect_fails_its_own_journey(tmp_path_factory, group):
    cases, results, _shop = _run_all(tmp_path_factory, "c69_bugs", bugs=list(group), extra_env=ENV, **C69)
    by_kind = {c["journey"]: c for c in cases if c.get("journey")}
    for bug, (kind, why) in group.items():
        case = by_kind[kind]
        assert case["execution_status"] == "Failed", (bug, case.get("actual_result"), _steps(case, results))
        assert re.search(why, case.get("actual_result") or ""), (bug, case.get("actual_result"))
    for kind in set(KINDS) - {k for k, _w in group.values()}:  # (the other journeys are not disturbed)
        assert by_kind[kind]["execution_status"] == "Passed", (kind, by_kind[kind].get("actual_result"))


RESTOCK = {"deliver": True, "stock": True, "restock_returns": True}


@pytest.mark.slow
@pytest.mark.parametrize("declared, bugs, status, why", [
    (True, [], "Passed", r"returning order OS-\d+ left the stock at 3, as declared \(a return restocks\)"),
    (True, ["return_not_restocked"], "Failed", r"the declared rule is that a return puts the 1 unit\(s\) back \(3\)"),
    (False, [], "Failed", r"the declared rule is that a return does not restock \(2\)")])
def test_a_returned_test_order_restocks_exactly_as_declared(tmp_path_factory, declared, bugs, status, why):
    env = {"TEST_STOCK_ORDER": "1", "TEST_SHOP_RULES": json.dumps({"return_restocks": declared})}
    cases, results, _shop = _run_all(tmp_path_factory, "c6_return", bugs=bugs, extra_env=env, **RESTOCK)
    case = next(c for c in cases if c.get("journey") == "stock_order")
    assert case["execution_status"] == status, (case.get("actual_result"), _steps(case, results))
    text = case.get("actual_result") if status == "Failed" else _steps(case, results)[0]
    assert re.search(why, text or ""), text


@pytest.mark.slow
def test_undeclared_rules_are_reported_as_needing_configuration_never_assumed(tmp_path_factory):
    cases, results, shop = _run_all(tmp_path_factory, "c69_undeclared", extra_env={"TEST_STOCK_ORDER": "1"},
                                    **dict(C69, **RESTOCK))
    by_kind = {c["journey"]: c for c in cases if c.get("journey")}
    assert "cod_rules" not in by_kind and "promo_math" not in by_kind  # (no declared limits / coupons: no journey)
    notes = {k: _steps(by_kind[k], results)[1] for k in ("inventory", "compare", "stock_order")}
    assert "no maximum quantity per order was declared" in notes["inventory"], notes
    assert "requires configuration" in notes["inventory"], notes
    assert "no comparison limit was declared" in notes["compare"], notes
    assert "whether a return puts the units back in stock was not declared" in notes["stock_order"], notes
    assert by_kind["stock_order"]["execution_status"] == "Passed", by_kind["stock_order"].get("actual_result")
    steps = " ".join(_steps(by_kind["stock_order"], results))
    stock_oid = re.search(r"test order (OS-\d+) placed", steps).group(1)
    returned = [o["id"] for o in _account_orders(shop) if o["status"] == "Return requested"]
    assert stock_oid not in returned, (stock_oid, returned)  # (an undeclared rule is not exercised: the stock
    # journey's own order was not returned - the order-lifecycle journey may still return ITS order, as before)
    cod = by_kind["cod"]
    assert "not authorized" in _steps(cod, results)[1]
    assert not [o for o in shop.orders if o.get("payment") == "Due on delivery"]


@pytest.mark.parametrize("raw, want", [
    (json.dumps(PROMO), {"invalid": ["NOPE"], "percent": {"code": "SAVE10", "percent": 10.0},
                         "fixed": {"code": "FIVE", "amount": 5.0}, "cap": {"code": "HALF", "percent": 50.0, "max": 15.0},
                         "product_only": {"code": "SOCKS15", "percent": 15.0, "products": ["Wool Hiking Socks"]},
                         "category_only": {"code": "CAMP10", "percent": 10.0, "categories": ["Camping"]}}),
    ('{"percent": {"code": "X", "percent": 0}, "fixed": {"code": "Y"}, "cap": {"code": "Z", "percent": 150, "max": 5},'
     ' "product_only": {"code": "P", "percent": 10, "products": []}, "category_only": {"code": "C", "percent": 10},'
     ' "invalid": "NOPE"}', {}),
    ('{"percent": {"code": "X", "percent": true}, "fixed": {"code": "", "amount": 5}}', {})])
def test_declared_coupon_amounts_and_scopes_are_read_strictly(monkeypatch, raw, want):
    from backend.config import settings
    from backend.order_journey import promo_rules
    monkeypatch.setattr(settings, "promo_rules", raw)
    assert promo_rules() == want


@pytest.mark.parametrize("raw, want", [
    (json.dumps(dict(SHOP, return_restocks=False)), dict(SHOP, return_restocks=False,
                                                         cod={"min": 10.0, "max": 500.0, "regions_blocked": ["Canada"],
                                                              "regions_allowed": ["United States"]})),
    ('{"return_restocks": "yes", "max_qty": 0, "compare_limit": true, "cod": {"min": 50, "max": 10}}',
     {"cod": {"min": 50.0}}),
    ('{"max_qty": 5.5, "cod": {"regions_blocked": "Canada"}}', {}), ("[1]", {}), ("not json", {}), ("", {})])
def test_declared_shop_rules_are_read_strictly(monkeypatch, raw, want):
    from backend.config import settings
    from backend.order_journey import shop_rules
    monkeypatch.setattr(settings, "shop_rules", raw)
    assert shop_rules() == want


def test_sold_out_products_and_options_are_recognised():
    page = {"url": "http://shop.test/p/9", "buttons": [{"selector": "#add", "text": "Add to cart", "disabled": True}],
            "soldOut": ["Out of stock"], "inputs": [], "forms": []}
    kinds = {f["kind"]: f for f in page_features(page)}
    assert kinds["sold_out"] == {"kind": "sold_out", "text": "Out of stock", "add": "#add"}
    listing = dict(page, buttons=[{"selector": ".add", "text": "Add to cart", "count": 6}])
    assert "sold_out" not in {f["kind"] for f in page_features(listing)}  # (a list of products is not one product)
    assert "sold_out" not in {f["kind"] for f in page_features(dict(page, soldOut=[]))}
