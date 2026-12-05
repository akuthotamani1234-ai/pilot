"""The generic checkout / order-lifecycle journey and its structured workflow context.

Fast tests: the context's parsing and comparisons (Decimal, to the cent), the generated script (validated, website-
neutral, no environment access), the click guard (cancel / return only the order THIS test placed, only on an
authorized demo / sandbox run), and test design (the journey only on test / staging; placing only when authorized).
Slow tests (tests/order_shop.py, the whole tester, rules only - no AI): the complete lifecycle passes with every value
compared across pages, and each planted business defect FAILS the journey.
"""
import ast
import json
import os
import re
from decimal import Decimal
from pathlib import Path

import pytest

from backend import workflow_context as wc
from backend.order_journey import ORDER_FILE, ORDER_HELPERS, order_journey_script
from tests.test_checkout_flow import _control


# ------------------------------------------------------------------ workflow context
@pytest.mark.parametrize("text, value", [
    ("$1,234.50", "1234.50"), ("1.234,50 €", "1234.50"), ("Rs. 500", "500"), ("₹240", "240"), ("-$5.00", "-5.00"),
    ("USD 12.00", "12.00"), ("49.90", "49.90"), ("Qty 2", None), ("Order 1042", None),
    # a number BEFORE a price is not that price (the regression found on the DemoStore / ClassicShop carts)
    ("Item 141 $12.00", "12.00"), ("Mug −1 $18.50 $18.50", "18.50"), ("SKU 7 £4.99", "4.99"),
    ("500 € 2 pcs 1000 €", "500"), ("12.50 USD 3 items", "12.50")])
def test_money_is_read_as_decimal_in_common_currency_formats(text, value):
    got = wc.parse_money(text)
    assert got == (Decimal(value) if value else None)
    assert got is None or isinstance(got, Decimal)


def test_labelled_amounts_and_their_arithmetic():
    text = "Product\tQty\tLine total\nBackpack\t2\t$99.80\nSubtotal\t$99.80\nDiscount\t-$9.98\nShipping\t$5.00\n" \
           "Tax\t$7.19\nTotal\t$102.01"
    parts = wc.amounts(text)
    assert parts == {"subtotal": Decimal("99.80"), "discount": Decimal("9.98"), "shipping": Decimal("5.00"),
                     "tax": Decimal("7.19"), "total": Decimal("102.01")}
    ctx = wc.WorkflowContext()
    ok, msg, want = ctx.arithmetic(parts, "checkout")
    assert ok and want == Decimal("102.01"), msg
    wrong, msg, _ = ctx.arithmetic(dict(parts, total=Decimal("97.01")), "checkout")  # (the shipping left out)
    assert wrong is False and "102.01" in msg
    assert wc.amounts("Total\n360") == {"total": Decimal("360")}  # (a label alone, a bare amount on the next line)
    assert wc.amounts("Price  Qty  Total\nLamp $10.00 2 $20.00") == {}  # (a heading row is no total)


def test_order_number_and_statuses_are_read_from_the_page_words():
    assert wc.order_id("Thank you! Your order number is OS-7001.") == "OS-7001"
    assert wc.order_id("Order #1042 was placed") == "1042"
    assert wc.order_id("Order placed in 2026") is None and wc.order_id("Thank you for your order!") is None
    assert wc.statuses("Order status: Processing\nPayment status: Paid") == {"order": "Processing", "payment": "Paid"}
    assert wc.statuses("Payment: Paid") == {"payment": "Paid"}


def test_the_context_compares_what_was_captured_and_records_every_comparison():
    ctx = wc.WorkflowContext()
    ctx.capture("total", Decimal("124.16"), "checkout")
    ctx.capture("order_id", "OS-7001", "confirmation")
    assert ctx.compare("total", Decimal("124.16"), "history")[0]
    ok, msg = ctx.compare("total", Decimal("124.15"), "invoice")
    assert not ok and "124.15" in msg and "checkout" in msg
    assert not ctx.compare("order_id", "XS-7001", "history")[0]
    assert not ctx.compare("tax", Decimal("1"), "details")[0]  # (nothing captured: never a pass)
    assert not ctx.compare("total", None, "details")[0]  # (the page does not show it: never a pass)
    assert [c["ok"] for c in json.loads(ctx.as_json())["comparisons"]] == [True, False, False, False, False]


# ------------------------------------------------------------------ the generated script
CASE = {"id": "journey_3", "title": "Checkout and order journey", "spec": {
    "url": "http://shop.test/list", "search": "", "word": "", "hints": [], "add": "#add", "add_text": "Add",
    "cart": "a.cart", "cart_url": "", "orders_url": "", "guest": False, "placing": False}}


def test_the_generated_order_journey_is_valid_neutral_and_reads_no_environment():
    from backend.agents.script_generator import validate_script
    code = order_journey_script([CASE])
    assert validate_script(code) is None
    ast.parse(code)
    assert "def test_journey_3(page, console_errors):" in code and wc.SOURCE.strip()[:40] in code
    assert "os.environ" not in ORDER_HELPERS and "import os" not in ORDER_HELPERS
    # nothing of a particular website: no known shop's name, no fixture product / order / card value
    banned = re.compile(r"saucedemo|demoblaze|nopcommerce|orangehrm|automationexercise|OrderShop|OS-70|Canvas Backpack|"
                        r"4242424242424242|SAVE10", re.I)
    assert not banned.search(ORDER_HELPERS), banned.findall(ORDER_HELPERS)


def test_every_comparison_of_the_journey_is_asserted_by_the_test_itself():
    """The helpers return (ok, message); the journey asserts them - pytest counts each assert as an executed check,
    and self-healing (which may only repair locators) cannot drop one."""
    tree = ast.parse(ORDER_HELPERS)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_order_journey")
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "compare"]
    asserts = [n for n in ast.walk(fn) if isinstance(n, ast.Assert)]
    assert len(calls) >= 10 and len(asserts) >= len(calls), (len(calls), len(asserts))
    ctx_class = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "WorkflowContext")
    assert not [n for n in ast.walk(ctx_class) if isinstance(n, ast.Assert)]  # (never asserts on its own behalf)


# ------------------------------------------------------------------ the click guard
def _guard(monkeypatch, mode):
    from backend.actions import PROTECTED, SAFE_TEXT, WRITE
    monkeypatch.setenv("QA_PROTECTED_RX", PROTECTED.pattern)
    monkeypatch.setenv("QA_SAFE_TEXT_RX", SAFE_TEXT.pattern)
    monkeypatch.setenv("QA_WRITE_RX", WRITE.pattern)
    monkeypatch.setenv("QA_CHECKOUT_FLOW", mode)
    tree = ast.parse(Path("backend/templates/conftest.py").read_text(encoding="utf-8"))
    want = {"PROTECTED_RX", "TEST_ACCOUNT_RX", "SAFE_TEXT_RX", "UNSAFE_LINK_RX", "MONEY_RX", "WRITE_RX",
            "CONTROL_TEXT_JS", "CHECKOUT_FLOW", "CHECKOUT_WORDS", "ORDER_SUBMIT", "_checkout_open",
            "_payment_target_any", "_pay_bits", "_payment_target", "_risky", "_redirects_to_payment",
            "_refuse_protected", "CART_PAGE", "_cart_line_remove", "OWN_ORDER_CTL", "_qa_own_order",
            "_own_order_action"}
    nodes = [n for n in tree.body if (isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in want)
             or (isinstance(n, ast.FunctionDef) and n.name in want)]
    item = type("Item", (), {})()
    from urllib.parse import urljoin, urlparse
    ns = {"re": re, "os": os, "pytest": pytest, "_CURRENT": {"item": item}, "urlparse": urlparse, "urljoin": urljoin,
          "Locator": type("Locator", (), {"_qa_guard": True, "_qa_strict": False, "_qa_checkout": True})}
    exec(compile(ast.Module(nodes, []), "conftest.py", "exec"), ns)
    return ns


def _order_page(url, text, page_text):
    loc = _control(url, text)
    loc.page.locator = staticmethod(lambda _s: type("B", (), {"inner_text": staticmethod(lambda **_k: page_text)})())
    return loc


@pytest.mark.parametrize("label", ["Cancel order", "Request return"])
def test_only_the_order_this_test_placed_may_be_cancelled_or_returned(monkeypatch, label):
    g = _guard(monkeypatch, "sandbox")
    mine = _order_page("https://shop.test/orders/OS-7001", label, "Order OS-7001 Processing")
    other = _order_page("https://shop.test/orders/OS-6999", label, "Order OS-6999 Processing")
    with pytest.raises(pytest.skip.Exception):  # (nothing placed by this test yet)
        g["_refuse_protected"](mine)
    g["_qa_own_order"]("OS-7001")
    g["_refuse_protected"](mine)  # its own order: allowed
    with pytest.raises(pytest.skip.Exception):  # another (maybe a real customer's) order: never
        g["_refuse_protected"](other)
    with pytest.raises(pytest.skip.Exception):  # 'Delete account' stays protected on its own order page
        g["_refuse_protected"](_order_page("https://shop.test/orders/OS-7001", "Delete account", "OS-7001"))


def test_without_payment_authorization_even_its_own_order_is_never_cancelled(monkeypatch):
    g = _guard(monkeypatch, "form")
    g["_qa_own_order"]("OS-7001")
    with pytest.raises(pytest.skip.Exception):
        g["_refuse_protected"](_order_page("https://shop.test/orders/OS-7001", "Cancel order", "OS-7001"))


def test_return_and_refund_controls_are_protected_actions_by_default():
    from backend.actions import PROTECTED
    for label in ("Request return", "Return this item", "Start a return", "Cancel this order", "Request a refund"):
        assert PROTECTED.search(label), label
    for label in ("Returns policy", "Return to shop", "Continue shopping"):
        assert not PROTECTED.search(label), label


def test_order_settings_never_hand_out_cards_without_a_sandbox_run(monkeypatch):
    tree = ast.parse(Path("backend/templates/conftest.py").read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_qa_order_settings")
    for mode, cards in (("form", []), ("sandbox", ["4000000000000002", "4242424242424242"])):
        ns = {"os": os, "json": json, "CHECKOUT_FLOW": mode, "SANDBOX_CARDS": {"4242424242424242", "4000000000000002"}}
        monkeypatch.setenv("QA_SANDBOX_CARD_KINDS", json.dumps({"4242424242424242": "succeeds"}))
        exec(compile(ast.Module([fn], []), "conftest.py", "exec"), ns)
        got = ns["_qa_order_settings"]()
        assert got["cards"] == cards and got["mode"] == mode
        assert (got["card_kinds"] == {}) == (mode == "form")


# ------------------------------------------------------------------ the whole tester on OrderShop (no AI)
def _run_all(tmp_path_factory, name, deliver=False, bugs=(), authorized=True, steps=False, duplicate=False,
             allow_after_sales=False, extra_env=None, **shop_options):
    """The whole tester on OrderShop: (every case, every result, the shop). shop_options: OrderShop's W8 options."""
    from tests.accuracy_benchmark import run_agent
    from tests.order_shop import EMAIL, PASSWORD, OrderShop
    env = {"TEST_ENVIRONMENT": "staging", "CONFIRM_WRITES": "1", "TEST_COUPON": "SAVE10", "TEST_TAX_RATE": "0.08"}
    if authorized:
        env.update({"ALLOW_ACTIONS": "pay", "TEST_PAYMENT": "1", "QA_PAYMENT_SANDBOX": "stripe"})
    if duplicate:
        env["TEST_DUPLICATE_SUBMIT"] = "1"
    if allow_after_sales:
        env["TEST_AFTER_SALES"] = "1"
    env.update(extra_env or {})
    shop = OrderShop(deliver=deliver, bugs=bugs, steps=steps, **shop_options).start()
    try:
        run, _ = run_agent(shop, tmp_path_factory.mktemp(name), env, account=(EMAIL, PASSWORD))
    finally:
        shop.stop()
    cases = json.loads((run / "test_cases.json").read_text(encoding="utf-8"))
    results = json.loads((run / "results.json").read_text(encoding="utf-8"))
    return cases, results, shop


def _result_of(case, results):
    return next(r for r in results if r["file"] == ORDER_FILE and r.get("test") in case["tests"])


def _run(tmp_path_factory, name, **kw):
    cases, results, shop = _run_all(tmp_path_factory, name, **kw)
    journey = next(c for c in cases if c.get("journey") == "order")
    return journey, _result_of(journey, results), shop


def _account_orders(shop):  # (the order journey's; the guest checkout journey places its own visitor order)
    return [o for o in shop.orders if o.get("user")]


@pytest.mark.slow
def test_the_complete_order_lifecycle_is_verified_across_pages(tmp_path_factory):
    journey, result, shop = _run(tmp_path_factory, "order_clean")
    assert journey["execution_status"] == "Passed", journey.get("actual_result")
    done = " | ".join(result["steps"])
    for step in ("cart line total", "the sum of its lines", "test coupon gave a discount", "costs",
                 "subtotal - discount + shipping + tax", "tax ", "declined sandbox card placed no order",
                 "the test order was placed: order number", "total: the confirmation", "total: the order history",
                 "quantity: the order details", "tax: the order details", "payment_status", "the tracking page",
                 "total: the invoice", "is now 'Cancelled'", "the refunded amount",
                 "offers no second cancellation"):
        assert step in done, (step, result["steps"])
    assert result["checks"] >= 30
    (order,) = _account_orders(shop)  # exactly ONE order was placed (the declined card placed none), and it was cancelled
    assert order["status"] == "Cancelled" and order["refund"] == order["totals"]["total"]


@pytest.mark.slow
def test_the_return_path_is_verified_when_the_order_is_delivered(tmp_path_factory):
    journey, result, shop = _run(tmp_path_factory, "order_return", deliver=True)
    assert journey["execution_status"] == "Passed", journey.get("actual_result")
    assert any("'Return Requested'" in s for s in result["steps"]), result["steps"]
    assert _account_orders(shop)[0]["status"] == "Return requested"


@pytest.mark.slow
def test_without_authorization_no_order_is_placed_and_the_checkout_is_still_verified(tmp_path_factory):
    journey, result, shop = _run(tmp_path_factory, "order_form", authorized=False)
    assert journey["execution_status"] == "Passed", journey.get("actual_result")
    assert not shop.orders and ("POST", "/order") not in shop.requests
    assert any("subtotal - discount + shipping + tax" in s for s in result["steps"])


@pytest.mark.slow
@pytest.mark.parametrize("bug, deliver, why", [
    ("cart_total", False, r"subtotal"), ("total", False, r"subtotal - discount \+ shipping \+ tax"),
    ("tax", False, r"tax"), ("order_id", False, r"does not list order"), ("history", False, r"does not list order"),
    ("status", False, r"history_status"), ("refund", False, r"refund|total"), ("refund", True, r"refund|total"),
    ("recancel", False, r"Invalid state transition: .*second refund")])
def test_each_business_defect_fails_the_journey(tmp_path_factory, bug, deliver, why):
    journey, result, _shop = _run(tmp_path_factory, f"order_{bug}", deliver=deliver, bugs=[bug])
    assert journey["execution_status"] == "Failed", (bug, journey.get("actual_result"))
    assert re.search(why, journey.get("actual_result") or "", re.I), (bug, journey.get("actual_result"))


# ------------------------------------------------------------------ the other shop journeys (real browser, OrderShop)
SHOP_KINDS = {"order", "empty_cart", "abandon", "wishlist", "discount", "guest"}


@pytest.mark.slow
def test_every_shop_journey_passes_on_the_clean_shop_and_nothing_fails_for_a_required_size(tmp_path_factory):
    cases, results, shop = _run_all(tmp_path_factory, "shop_clean")
    by_kind = {c["journey"]: c for c in cases if c.get("journey") in SHOP_KINDS}
    assert set(by_kind) == SHOP_KINDS
    for kind, case in by_kind.items():
        assert case["execution_status"] == "Passed", (kind, case.get("actual_result"))
    # required options (Size is `required` on OrderShop): no per-product check fails for want of a chosen size
    failed = [(c["tc_id"], c.get("actual_result")) for c in cases if c["execution_status"] == "Failed"]
    assert not failed, failed
    steps = {k: " | ".join(_result_of(c, results)["steps"]) for k, c in by_kind.items()}
    for kind, words in {
            "empty_cart": ("says it is empty", "badge shows 0", "offers no checkout"),
            "abandon": ("still holds", "no order was created by leaving"),
            "wishlist": ("the wishlist lists", "wishlist price is the product price", "count went",
                         "does not list it twice", "moved from the wishlist to the cart at the same price",
                         "'Remove' took"),
            "discount": ("struck price", "stated discount of 20% matches 200.00 -> 160.00", "cart line shows 160.00",
                         "checkout charges the sale price"),
            "guest": ("a visitor reaches the checkout", "empty guest checkout is refused", "guest test order"),
            "order": ("Size:", "exactly one new order")}.items():
        for w in words:
            assert w in steps[kind], (kind, w, steps[kind])
    (order,) = _account_orders(shop)
    assert order["status"] == "Cancelled"
    assert [o["status"] for o in shop.orders if not o.get("user")] == ["Processing"]  # (the one guest order)


@pytest.mark.slow
@pytest.mark.parametrize("bug, kinds, why", [
    ("variant", {"product", "order"}, r"Size S was chosen, the cart line shows L"),
    ("size_ignored", {"product", "order", "empty_cart", "abandon", "guest"}, r"was chosen, yet the website says"),
    ("add_ignored", {"product", "order", "empty_cart", "abandon", "discount", "guest"}, r"does not list"),
    ("wish_dup", {"wishlist"}, r"twice lists it 2 times"),
    # (the shop keeps an account's wishlist: a failed attempt leaves its product saved, so a re-run uses the next
    # product - the planted bug is the same on each: the wishlist shows the price + 1.00, checked below)
    ("wish_price", {"wishlist"}, r"The wishlist shows '[^']+' for (\d+\.\d\d), the product list showed (\d+\.\d\d)"),
    ("wish_remove", {"wishlist"}, r"After 'Remove' the wishlist still lists"),
    ("wish_move", {"wishlist"}, r"After 'Move to cart'|does not list it|changed its item count \d+ -> \d+"),
    ("empty_badge", {"empty_cart"}, r"badge still shows"),
    ("abandon_cart", {"abandon"}, r"After leaving the checkout the cart no longer lists"),
    ("abandon_order", {"abandon"}, r"Leaving the checkout created order"),
    ("no_validation", {"guest"}, r"required boxes EMPTY|no validation"),
    ("sale_price", {"discount"}, r"unit_price: the cart line shows 200\.00"),
    ("sale_badge", {"discount"}, r"says -25%"),
    ("double_order", {"order"}, r"duplicate order")])
def test_each_planted_shop_defect_fails_its_journey(tmp_path_factory, bug, kinds, why):
    cases, _results, _shop = _run_all(tmp_path_factory, f"shop_{bug}", bugs=[bug], duplicate=bug == "double_order")
    by_kind = {c["journey"]: c for c in cases if c.get("journey")}
    for kind in kinds:
        case = by_kind[kind]
        assert case["execution_status"] == "Failed", (bug, kind, case.get("actual_result"))
        m = re.search(why, case.get("actual_result") or "")
        assert m, (bug, kind, case.get("actual_result"))
        if bug == "wish_price":
            assert Decimal(m.group(1)) - Decimal(m.group(2)) == Decimal("1.00"), m.group(0)


def test_self_healing_rejects_a_repair_that_drops_an_order_comparison():
    from backend.agents.self_healing import _checks_unchanged, _safe_repair
    code = order_journey_script([CASE])
    weaker = code.replace("    assert _ctx_step(ok, msg), msg\n", "    _ctx_step(ok, msg)\n", 1)
    assert weaker != code
    assert _safe_repair(code, weaker) or _checks_unchanged(code, weaker)
    relabelled = code.replace("'#add'", "'#add-to-cart'")  # (a locator repair alone is acceptable)
    assert not _checks_unchanged(code, relabelled)


@pytest.mark.slow
def test_a_checkout_of_several_steps_is_followed_to_the_order(tmp_path_factory):
    journey, result, shop = _run(tmp_path_factory, "order_steps", steps=True)
    assert journey["execution_status"] == "Passed", journey.get("actual_result")
    assert any("total: the order history" in s for s in result["steps"]), result["steps"]
    assert len(_account_orders(shop)) == 1 and _account_orders(shop)[0]["status"] == "Cancelled"
