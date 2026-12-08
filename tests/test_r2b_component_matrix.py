"""R2-b: the component capability matrix. Every kind found is a row with its support level; what was not tested is
disclosed with a reason (inaccessible / safety-blocked / sampled out / limits); a virtualized list reads
'partially supported: N of M items seen'. 0 silent omissions: each kind in the inventory appears in the matrix."""
import html

from backend import component_matrix
from backend.page_inventory import DOM_COMPONENTS_JS


def _page(url, rows, **extra):
    return {"url": url, "component_inventory": {"components": rows}, **extra}


def test_every_kind_found_is_a_row_with_a_support_level():
    pages = [_page("https://a.test/", [{"kind": "button"}, {"kind": "button"}, {"kind": "canvas"},
                                       {"kind": "date_picker"}, {"kind": "strange_widget"}]),
             _page("https://a.test/x", [{"kind": "button"}, {"kind": "tabs"}])]
    m = component_matrix.build(pages, {})
    by = {r["kind"]: r for r in m["rows"]}
    assert set(by) == {"button", "canvas", "date_picker", "strange_widget", "tabs"}  # (0 silent omissions)
    assert by["button"]["found"] == 3 and by["button"]["pages"] == 2 and by["button"]["support"] == "supported"
    assert by["canvas"]["support"] == "unsupported"
    assert by["date_picker"]["support"] == "partially supported"
    assert by["strange_widget"]["support"] == "partially supported"  # (unknown: disclosed, never 'supported')
    assert m["totals"] == {"kinds": 5, "components": 7, "supported": 4, "partially supported": 2, "unsupported": 1}


def test_a_virtualized_list_says_n_of_m_items_seen():
    pages = [_page("https://a.test/", [{"kind": "listbox", "name": "Results", "virtualized": True,
                                        "rendered_items": 20, "declared_items": 1000}])]
    row = component_matrix.build(pages, {})["rows"][0]
    assert row["kind"] == "virtualized_list"
    assert row["how"] == "partially supported: 20 of 1000 items seen"


def test_what_was_not_tested_is_disclosed_with_reasons():
    crawl = {"actions": {"blocked": 2, "blocked_list": [{"why": "protected: pay"}], "not_tried_limit": 4,
                         "limit_per_page": 15},
             "needs_login": ["https://a.test/account"], "sampled_out": {"total": 9, "listing": 9, "pattern": 0},
             "swarm": {"sample": 3}, "not_visited_count": 1}
    pages = [_page("https://a.test/", [{"kind": "pagination"}], lazy=True,
                   frames=[{"status": "external"}, {"status": "testable"}])]
    d = component_matrix.build(pages, crawl)["disclosed"]
    assert d["inaccessible"] == {"frames_not_inspected": 1, "login_pages_not_reached": 1, "needs_permission": 0}
    assert d["safety_blocked"]["controls"] == 2 and d["sampled_out"] == {"addresses": 9, "sample_per_listing": 3}
    assert d["not_tried_limit"] == 4
    assert d["bounds"]["lazy_load_pages"] == 1 and d["bounds"]["pagination_pages"] == 1


def test_the_report_section_lists_each_row_and_each_disclosure():
    m = component_matrix.build([_page("https://a.test/", [{"kind": "canvas"}])], {})
    out = component_matrix.html_section(m, lambda s: html.escape(str(s)))
    assert 'id="component-support"' in out and "canvas" in out and "unsupported" in out
    for word in ("Inaccessible", "Safety-blocked", "Sampled out", "Not tried", "Bounds"):
        assert word in out


VIRTUAL_PAGE = """<!doctype html><html><body>
<div role="listbox" aria-label="Results" style="height:120px;overflow:auto">
  <div role="option" aria-setsize="500" aria-posinset="1">one</div>
  <div role="option" aria-setsize="500" aria-posinset="2">two</div>
  <div role="option" aria-setsize="500" aria-posinset="3">three</div>
</div>
<ul role="list"><li>a</li><li>b</li></ul>
<canvas width="10" height="10"></canvas>
</body></html>"""


def test_the_dom_inventory_detects_a_virtualized_list_in_a_real_browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            page = b.new_page()
            page.set_content(VIRTUAL_PAGE)
            snap = page.evaluate(DOM_COMPONENTS_JS)
        finally:
            b.close()
    rows = snap["components"]
    virtual = [r for r in rows if r.get("virtualized")]
    assert len(virtual) == 1 and virtual[0]["rendered_items"] == 3 and virtual[0]["declared_items"] == 500
    m = component_matrix.build([_page("http://fixture/", rows)], {})
    by = {r["kind"]: r for r in m["rows"]}
    assert by["virtualized_list"]["how"] == "partially supported: 3 of 500 items seen"
    assert by["canvas"]["support"] == "unsupported"
