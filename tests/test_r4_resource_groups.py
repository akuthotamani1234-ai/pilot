"""R4: generated tests are grouped by the resources their own actions touch (read from the AST); a test that changes
the account's cart / orders runs in the 'cart' group, an allowed write in 'writes', a read-only test stays parallel.
Marks already set are kept."""
import ast

from backend import resource_groups

AI_FLOWS = '''
from playwright.sync_api import expect


def test_flow_add_two_items(page):
    page.goto("/")
    page.get_by_role("button", name="Add to cart").first.click()
    expect(page.locator(".cart-count")).to_have_text("1")


def test_flow_search(page):
    page.goto("/")
    page.get_by_placeholder("Search").fill("lamp")
    page.get_by_role("button", name="Search").click()


def test_flow_bound_name(page):
    add = page.get_by_role("button", name="Add to wishlist")
    add.click()


@pytest.mark.xdist_group("custom")
def test_flow_already_grouped(page):
    page.get_by_role("button", name="Add to cart").click()
'''


def test_the_plan_reads_resources_from_each_tests_actions():
    plan = resource_groups.plan(AI_FLOWS)
    assert plan["test_flow_add_two_items"]["group"] == "cart"
    assert plan["test_flow_search"]["group"] is None  # (reads only: parallel)
    assert plan["test_flow_bound_name"]["group"] == "cart"  # (through a local name)
    assert plan["test_flow_already_grouped"]["declared"] is True


def test_apply_marks_only_the_tests_that_need_it_and_keeps_existing_marks():
    code, plan = resource_groups.apply(AI_FLOWS)
    tree = ast.parse(code)
    marks = {fn.name: [ast.unparse(d) for d in fn.decorator_list] for fn in tree.body if isinstance(fn, ast.FunctionDef)}
    assert marks["test_flow_add_two_items"] == ["pytest.mark.xdist_group('cart')"]
    assert marks["test_flow_bound_name"] == ["pytest.mark.xdist_group('cart')"]
    assert marks["test_flow_search"] == []
    assert marks["test_flow_already_grouped"] == ["pytest.mark.xdist_group('custom')"]
    assert code.startswith("import pytest\n")  # (the mark needs it)
    again, _ = resource_groups.apply(code)
    assert again == code  # (idempotent)


def test_an_allowed_write_is_grouped_as_writes(monkeypatch):
    monkeypatch.setattr(resource_groups, "action_risk", lambda text, sel: "write" if "Save" in text else "safe")
    plan = resource_groups.plan('def test_x(page):\n    page.get_by_role("button", name="Save").click()\n')
    assert plan["test_x"]["group"] == "writes"


def test_unparseable_code_is_left_alone():
    assert resource_groups.apply("def broken(:\n") == ("def broken(:\n", {})


def test_the_summary_counts_parallel_and_grouped_tests():
    _, plan = resource_groups.apply(AI_FLOWS)
    s = resource_groups.summary({"test_flows_ai.py": plan})
    assert s == {"tests": 4, "groups": {"cart": 2, "parallel": 1, "declared": 1}}
