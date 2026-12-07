"""Offline regressions for the discovered workflow, generator and evidence failures."""
import ast
from decimal import Decimal

import pytest
from playwright.sync_api import sync_playwright

from backend import ai_grounding, order_journey, registry
from backend.agents import script_generator as gen, self_healing as heal, test_design as design
from backend.agents.failure_analysis import _rule_classify, _short_error
from backend.observe import DIALOG_INIT_JS


def script(body):
    return "def test_flow(page):\n" + "\n".join("    " + line for line in body.splitlines())


@pytest.mark.parametrize("body", [
    "expect(page).to_have_alert('done')",
    "value = page.locator('#total').inner_text()\nexpect(value).to_match('40')",
    "items = page.locator('article')\nexpect(items).to_have_title('wrong receiver')",
    "page.locator('article').nonexistent_operation()",
])
def test_preflight_rejects_unsupported_playwright_apis(body):
    assert "Unsupported Playwright" in gen.validate_script(script(body))
    assert gen.validate_script(script("expect(page.locator('article')).to_have_count(2)")) is None


@pytest.mark.parametrize(("body", "reason"), [
    ("expect(page.locator(\"h2:has-text('Books')\")).to_be_visible()", "heading"),
    ("expect(page.locator('article')).to_be_visible()", "collection"),
    ("expect(page.locator('body')).to_contain_text('The account is rejected')", "feedback"),
    ("expect(page.locator('body')).to_contain_text('Missing fields')", "feedback"),
    ("page.locator('div#sum').inner_text()", "tag conflicts"),
])
def test_oracles_require_grounded_element_type_cardinality_and_feedback(body, reason):
    evidence = {"headings": ["Catalog"], "itemLinks": {"selector": "article", "links": [{}, {}]},
                "behaviour": [{"message": "alert: Missing fields"}],
                "dom_tokens": ai_grounding.dom_tokens('<output id="sum">45</output>')}
    assert reason in ai_grounding.grounding_problem(script(body), [evidence])


def test_visible_price_heading_from_component_inventory_is_grounded():
    page = {"headings": ["Chair"], "component_inventory": {"components": [
        {"kind": "heading", "name": "$25", "visible": True}]}}
    assert ai_grounding.grounding_problem(script("""expect(page.locator("h3:has-text('$25')")).to_be_visible()"""), [page]) is None


@pytest.mark.parametrize(("title", "body", "expected"), [
    ("Check cart after adding two products", "page.goto('/cart')", "own session"),
    ("Next page of items", "page.locator('#rotate').click()", "picture control"),
    ("Navigate categories", "page.locator('article').all_inner_texts()", "category-specific"),
])
def test_generated_workflows_must_establish_state_and_measure_the_right_transition(title, body, expected):
    page = {"behaviour": [{"selector": "#rotate", "effect": "picture"}]}
    assert expected in gen._flow_evidence_problem(script(body), [{"id": "flow", "title": title}], [page])


def test_cart_setup_requires_an_observed_add_action_and_total_requires_arithmetic():
    flow = {"id": "flow", "title": "Check cart after adding items", "expected": "Correct total"}
    page = {"buttons": [{"selector": "#buy", "text": "Add to basket"}]}
    assert gen._flow_evidence_problem(script("page.locator('#nav').click()"), [flow], [page])
    source = script("button = page.locator('#buy')\nbutton.click()\nassert page.locator('#sum').inner_text()")
    assert not gen._flow_evidence_problem(source, [flow], [page])
    assert gen._missing_calculation(source, [flow])
    assert not gen._missing_calculation(source + "\n    assert total == price * quantity", [flow])


def test_empty_input_matrix_and_evidence_healing_links():
    page = {"url": "https://fixture.test", "slug": "home"}
    assert "site_input_values" not in {c["id"] for c in design.small_checks([page], [])}
    case = {"files": ["test_flows_ai.py"], "tests": ["test_flow"]}
    assert heal._case_for("test_flow", [case]) is case
    assert heal._case_for("test_flow", [case, dict(case)]) is None
    assert heal._function_source("def test_flow(", "test_flow") is None
    assert "field is hidden" in _short_error("E   AssertionError: field is hidden\n" + "E   - footer\n" * 30)
    merged = gen._merge_flows([gen._with_said(script("assert page.url"))] * 2)
    assert sum(isinstance(fn, ast.FunctionDef) and fn.name == "_expect_new_message"
               for fn in ast.parse(merged).body) == 1


def test_skipped_features_do_not_earn_execution_credit():
    def feature(status):
        return {"status": status, "level": "feature", "tests": ["case"]}
    reg = {"pages": {}, "features": {s: feature(s) for s in ("smoke", "verified", "skipped", "needs_login")}}
    counts = registry.counts(reg)["features"]
    assert (counts["discovered"], counts["tested"], counts["verified"]) == (4, 2, 1)


@pytest.mark.parametrize(("result", "category"), [
    ({"contract_id": "C", "error_type": "AssertionError", "error": "strict mode violation: 2 elements"}, "locator"),
    ({"error_type": "AttributeError", "error": "unknown assertion"}, "test_defect"),
    ({"contract_id": "C", "outcome": "error", "error_type": "AttributeError", "error": "unknown assertion"}, "test_defect"),
    ({"contract_id": "C", "outcome": "failed", "error_type": "AssertionError", "error": "net::ERR_CONNECTION_RESET"}, "infrastructure"),
    ({"error": "net::ERR_CONNECTION_RESET"}, "infrastructure"),
    ({"outcome": "inconclusive", "error": "Inconclusive: no quantity evidence"}, "inconclusive"),
    ({"contract_id": "C", "outcome": "failed", "error_type": "AssertionError", "error": "12 != 13"}, "product_defect"),
])
def test_result_attribution(result, category):
    assert _rule_classify(result)[0] == category


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        with playwright.chromium.launch() as chromium:
            yield chromium


def local_page(browser, html):
    page = browser.new_page()
    page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=html))
    page.goto("https://fixture.test/")
    return page


def test_cart_row_price_quantity_and_protected_checkout(browser):
    page = local_page(browser, """
      <div class="row"><table><tr><th>Title</th><th>Price</th><th>Quantity</th></tr>
      <tr><td>Desk</td><td>45</td><td>2</td></tr></table><h2>Total</h2>90
      <button data-bs-target="#panel" onclick="window.used=true">Place order</button></div>
      <div id="panel" role="dialog" hidden><input><button>Purchase</button></div>""")
    ns = {}
    exec(order_journey.order_journey_script([]), ns)
    row = ns["_cart_row"](page, "Desk")
    assert row.evaluate("e => e.tagName") == "TR"
    assert ns["_line_unit"](row) == Decimal("45")
    assert ns["_line_qty"](row) == 2
    with pytest.raises(pytest.skip.Exception, match="Blocked: checkout form found"):
        ns["_checkout_entry"](page)
    assert page.evaluate("window.used === undefined")
    page.locator("#panel").evaluate("e => e.hidden=false")
    place, panel = ns["_checkout_form"](page)
    assert place.inner_text() == "Purchase" and panel.get_attribute("id") == "panel"
    page.close()


def test_generated_pager_uses_item_identities_not_recorded_starting_page(browser):
    page = local_page(browser, """<a class=item>First</a>
      <button id=next onclick="setTimeout(() => document.querySelector('.item').textContent='Second',120)">More</button>
      <button id=prev onclick="document.querySelector('.item').textContent='First'">Previous</button>""")
    ns = {"URL": page.url}
    exec(gen.learned_script([]), ns)
    source = "\n".join(gen._next_test("paging", "More items", {"selector": "#next", "previous": "#prev",
                                                              "items": ".item", "seen": ["First"]}))
    exec(source, ns)
    ns["test_paging"](page, [])
    assert page.locator(".item").inner_text() == "First"
    page.close()


def test_generated_modal_login_rejection_uses_fresh_feedback(browser):
    page = local_page(browser, """
      <button id=open onclick="document.querySelector('#panel').hidden=false">Account</button>
      <div id=panel hidden><form><input id=user><input type=password id=pw></form>
      <button id=submit onclick="setTimeout(()=>document.querySelector('[role=alert]').textContent='Wrong password',80)">Login</button></div>
      <div role=alert></div>""")
    case = {"selector": "#open", "user": "#user", "password": "#pw", "submit": "#submit",
            "form": "#panel form", "openers": [{"selector": "#open", "action": "click"}]}
    ns = {"URL": page.url}
    exec(order_journey.order_journey_script([]), ns)
    exec("\n".join(gen._login_wrong_test("reject", "Reject wrong password", case)), ns)
    ns["test_reject"](page)
    assert page.locator("[role=alert]").inner_text() == "Wrong password"
    page.close()


def test_native_dialog_test_accepts_only_new_observed_feedback(browser):
    page = local_page(browser, "<button onclick=\"setTimeout(()=>alert('Missing field'),150)\">Check</button>")
    page.evaluate(DIALOG_INIT_JS)
    page.evaluate("alert('Old feedback')")
    ns = {}
    exec(gen.SAID_HELPER, ns)
    before = ns["_said"](page)
    page.locator("button").click()
    ns["_expect_new_message"](page, before, "Missing field")
    with pytest.raises(AssertionError, match="No new feedback"):
        ns["_expect_new_message"](page, before, "Old feedback")
    page.close()


def test_carousel_detects_a_change_before_autorotation_restores_first_slide(browser):
    page = local_page(browser, """<div>
      <img width=20 height=20 src="a.png"><img hidden width=20 height=20 src="b.png">
      <button id=rotate onclick="const imgs=document.images; imgs[0].hidden=true; imgs[1].hidden=false;
      setTimeout(()=>{imgs[0].hidden=false;imgs[1].hidden=true},650)">Rotate</button></div>""")
    ns = {}
    exec(gen.learned_script([]), ns)
    ns["_check_learned"](page, [], {"url": page.url, "name": "Rotate", "selector": "#rotate",
                                    "effect": "picture", "tone": "", "action": "click", "guest": True})
    assert page.locator("img").first.is_visible()
    page.close()


def test_async_category_verifies_every_expected_item_in_the_list(browser):
    page = local_page(browser, """<article>Old</article><button id=books onclick="setTimeout(()=>{
      document.querySelector('article').textContent='Paper';document.body.appendChild(document.createElement('article')).textContent='Ink'
    },160)">Books</button>""")
    ns = {}
    exec(gen.learned_script([]), ns)
    spec = {"url": page.url, "name": "Books", "selector": "#books", "effect": "list", "tone": "",
            "action": "click", "guest": True, "item_selector": "article", "revealed": ["Paper", "Ink"]}
    ns["_check_learned"](page, [], spec)
    with pytest.raises(AssertionError, match="Expected list items missing"):
        ns["_check_learned"](page, [], dict(spec, revealed=["Paper", "Missing"]))
    page.close()


def test_an_approved_cases_quoted_wording_is_evidence_but_an_ai_designed_cases_is_not():
    code = script("page.locator('#add').click()\nexpect(page.locator('body')).to_contain_text('Sauce Labs Backpack')")
    pages = [{"buttons": [{"selector": "#add"}]}]
    approved = {"id": "f", "my_test": "rq_1", "expected": "the cart shows 'Sauce Labs Backpack'"}
    designed = {"id": "f", "expected": "the cart shows 'Sauce Labs Backpack'"}
    assert ai_grounding.grounding_problem(code, pages, gen._approved_wording([approved])) is None
    assert "Body text is not evidence" in ai_grounding.grounding_problem(code, pages, gen._approved_wording([designed]))
