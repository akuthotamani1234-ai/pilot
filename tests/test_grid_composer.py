"""compose_grid: emits a sound subset workflow for a product-card grid, and refuses to
emit when the invariant would be unsafe. The subset relationship it checks was confirmed
live on automationexercise.com (every category/brand page is a subset of /products, which
is unpaginated)."""

from backend.web_grid_workflows import compose_grid


def _sample(n=8):
    rows = [["Blue Top", "Rs. 500"], ["Men Tshirt", "Rs. 400"], ["Sleeveless Dress", "Rs. 1000"],
            ["Stylish Dress", "Rs. 1500"], ["Winter Top", "Rs. 600"], ["Summer White Top", "Rs. 400"],
            ["Madame Top", "Rs. 1000"], ["Fancy Green Top", "Rs. 700"]][:n]
    return {"columns": ["name", "price"], "rows": rows, "keys": [str(i) for i in range(1, n + 1)],
            "keysSource": "card", "reported": None}


def _controls(pager=False):
    return {"hasPager": pager, "categories": [
        {"label": "POLO", "href": "/brand_products/Polo"},
        {"label": "Dress", "href": "/category_products/1"},
    ]}


def test_emits_subset_workflow_per_category_capped():
    model = {}
    flows = compose_grid(_sample(), _controls(), model)
    assert len(flows) == 2
    f = flows[0]
    assert f["approved"] and f["workflow"] and f["basis"] == "Observed product grid"
    actions = [s["action"] for s in f["steps"]]
    assert actions == ["snapshot_collection", "tap", "snapshot_collection", "assert_relation"]
    rel = f["steps"][-1]
    assert rel["relation"] == "subset" and rel["operands"] == ["entry", "categorised"]
    # collection snapshots route to the grid sampler
    assert f["steps"][0]["locator"]["value"] == "grid:visible"
    assert f["steps"][2]["locator"]["value"] == "grid:visible"
    # the tap targets the category link by its stable href
    assert f["steps"][1]["locator"]["value"] == 'a[href="/brand_products/Polo"]'
    # registered for coverage/reporting
    assert len(model["workflow_candidates"]) == 2
    assert model["workflow_candidates"][0]["operations"] == ["grid_category"]


def test_no_emit_when_listing_is_paginated():
    # a paginated entry page is a partial view -> subset would be unsound
    assert compose_grid(_sample(), _controls(pager=True), {}) == []


def test_no_emit_without_a_valid_grid():
    bad = {**_sample(), "rows": _sample().rows if False else _sample()["rows"][:2]}
    bad["keys"] = bad["keys"][:2]
    assert compose_grid(bad, _controls(), {}) == []


def test_no_emit_without_eligible_categories():
    assert compose_grid(_sample(), {"hasPager": False, "categories": []}, {}) == []


def test_skips_protected_or_malformed_category_links():
    controls = {"hasPager": False, "categories": [
        {"label": "My Account", "href": "/account/orders"},     # protected label
        {"label": "Logout", "href": "/logout"},                  # protected label
        {"label": "Men", "href": "https://evil.example/x"},      # not same-origin (no leading /)
        {"label": "Bad", "href": '/brand_products/a"b'},         # quote in href
        {"label": "Shoes", "href": "/collection/shoes"},         # the one good link
    ]}
    flows = compose_grid(_sample(), controls, {})
    assert len(flows) == 1
    assert flows[0]["steps"][1]["locator"]["value"] == 'a[href="/collection/shoes"]'


def test_caps_at_three_categories():
    controls = {"hasPager": False, "categories": [
        {"label": f"C{i}", "href": f"/category_products/{i}"} for i in range(1, 9)]}
    assert len(compose_grid(_sample(), controls, {})) == 3
