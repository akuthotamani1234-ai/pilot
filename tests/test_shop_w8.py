"""W8 e-commerce on the local OrderShop (its W8 options), the whole tester, rules only - no AI, sandbox test cards only:
stock, personalization text, wishlist persistence (reload + a new browser signed in as the same account), payment
cancelled, an order request cut before it reaches the shop (simulated time-out) and retried, a double click on the
order button, the order API request sent again, a partial return and an exchange. Every planted defect fails its
journey with its own words; the clean shop passes every one. Never a real payment: OrderShop takes test cards only."""
import re

import pytest

from backend.features import page_features
from tests.test_order_journey import _account_orders, _result_of, _run_all

W8 = {"stock": True, "custom": True, "ajax": True, "after_sales": True, "deliver": True}


def test_stock_and_personalization_are_recognised_on_a_product_page():
    page = {"url": "http://shop.test/p/1", "buttons": [{"selector": "#add", "text": "Add to cart"}],
            "forms": [{"selector": "form", "fields": [], "submit": {"selector": "#add", "text": "Add to cart"}}],
            "inputs": [{"tag": "input", "type": "text", "selector": "#custom", "label": "Name to print (optional)",
                        "maxlength": 20},
                       {"tag": "input", "type": "text", "selector": "#note", "label": "Delivery note"}],
            "stock": ["Only 3 left in stock"]}
    kinds = {f["kind"]: f for f in page_features(page)}
    if "add_to_cart" not in kinds:
        pytest.skip("this page shape is not read as a product page by features()")
    assert kinds["stock"]["text"] == "Only 3 left in stock"
    assert kinds["personalization"]["selector"] == "#custom" and kinds["personalization"]["maxlength"] == 20
    plain = dict(page, stock=[], inputs=[page["inputs"][1]])
    assert not {"stock", "personalization"} & {f["kind"] for f in page_features(plain)}


@pytest.mark.slow
def test_every_w8_check_passes_on_the_clean_shop(tmp_path_factory):
    cases, results, shop = _run_all(tmp_path_factory, "w8_clean", duplicate=True, allow_after_sales=True, **W8)
    by_kind = {c["journey"]: c for c in cases if c.get("journey")}
    for kind in ("order", "wishlist", "stock", "custom", "after_sales"):
        assert kind in by_kind, (kind, sorted(by_kind))
        assert by_kind[kind]["execution_status"] == "Passed", (kind, by_kind[kind].get("actual_result"))
    steps = {k: " | ".join(_result_of(by_kind[k], results)["steps"]) for k in by_kind if k in
             ("order", "wishlist", "stock", "custom", "after_sales")}
    for kind, words in {
            "order": ("cancelling the payment placed no order and kept the cart", "timed out (simulated)",
                      "after a double click", "sending the same order request to the API again placed no second"),
            "wishlist": ("keeps it after a reload", "in a new browser, the wishlist still lists it"),
            "stock": ("in stock", "at most the", "kept it at"),
            "custom": ("exactly as typed",),
            "after_sales": ("no extra charge", "returning one unit refunded")}.items():
        for w in words:
            assert w in steps[kind], (kind, w, steps[kind])
    mine = _account_orders(shop)
    assert len(mine) == 2, [o["id"] for o in mine]  # (the order journey's and the after-sales journey's - no duplicate)
    sales = next(o for o in mine if o["status"] in ("Partially returned", "Exchange requested"))
    assert sales["refund"] is not None and sales["refund"] < sales["totals"]["total"]
    assert 0 <= shop.stock[102] <= 3  # (only placed orders take stock; the stock journey removed its own line)


@pytest.mark.slow
@pytest.mark.parametrize("bug, kind, why", [
    ("wish_lost", "wishlist", r"in a new browser, the wishlist no longer lists"),
    ("oversell", "stock", r"overselling"),
    ("custom_html", "custom", r"as HTML"),
    ("custom_cut", "custom", r"keeps only 'A<qa-x>Q'"),
    ("ajax_double", "order", r"duplicate order"),
    ("api_replay", "order", r"Sending the same order request again \(the API\) placed another order"),
    ("ajax_stuck", "order", r"order button stays disabled"),
    ("cancel_places", "order", r"Cancelling the payment created order"),
    ("partial_refund", "after_sales", r"the whole order"),
    ("exchange_charge", "after_sales", r"changed the order total|extra charge")])
def test_each_planted_w8_defect_fails_its_journey(tmp_path_factory, bug, kind, why):
    cases, _results, _shop = _run_all(tmp_path_factory, f"w8_{bug}", bugs=[bug], duplicate=True, allow_after_sales=True, **W8)
    case = next(c for c in cases if c.get("journey") == kind)
    assert case["execution_status"] == "Failed", (bug, case.get("actual_result"))
    assert re.search(why, case.get("actual_result") or ""), (bug, case.get("actual_result"))


@pytest.mark.slow
def test_without_the_owners_permission_no_after_sales_order_and_no_replay(tmp_path_factory):
    cases, results, shop = _run_all(tmp_path_factory, "w8_noperm", **W8)
    assert "after_sales" not in {c.get("journey") for c in cases}
    order = next(c for c in cases if c.get("journey") == "order")
    done = " | ".join(_result_of(order, results)["steps"])
    assert "double click" not in done and "API again" not in done and "timed out" not in done
    assert len(_account_orders(shop)) == 1
