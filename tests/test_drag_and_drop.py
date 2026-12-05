"""R2: drag and drop - an item dragged onto a drop area must land there and not be lost; a sortable list dragged first
onto last must change its order with every item still there exactly once. HTML5 drag events and pointer-following
lists (drag libraries) are both handled. Full pipeline on a local fixture: discovery -> test design (no AI) ->
generated scripts -> real browser."""
from backend.agents.script_generator import RESULT_HELPERS
from backend.config import settings
from tests.drag_site import DragSite


def _pipeline(tmp_path, monkeypatch, path):
    from backend.agents.discovery import discovery_agent
    from backend.agents.executor import _read, _run_pytest
    from backend.agents.script_generator import script_generator_agent
    from backend.agents.test_design import test_design_agent
    for k, v in {"headless": True, "max_pages": 1, "swarm_sample": 0, "a11y_check": False, "reuse_tests": False,
                 "incremental": False, "test_workers": 1, "visual_check": False}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr("backend.agents.test_design.llm_enabled", lambda: False)
    with DragSite() as s:
        run = tmp_path / path.strip("/")
        st = {"url": s.url + path, "run_dir": str(run), "site_key": "dd" + path.strip("/"), "log": [], "run_id": run.name}
        st.update(discovery_agent(st))
        st.update(test_design_agent(st))
        st.update(script_generator_agent(st))
        _run_pytest(st, run / "generated_tests", run / "results.jsonl", run / "shots")
    code = (run / "generated_tests" / "test_checks.py").read_text()
    titles = {}
    for r in _read(run / "results.jsonl"):
        if r["file"] == "test_checks.py":
            doc = code.split(f"def {r['test']}(", 1)[1].split('"""')[1]
            titles[doc.rsplit(" (", 1)[0]] = r
    return {t: r for t, r in titles.items() if "drag" in t.lower()}


def test_drop_and_reorder_pass_on_the_correct_page(tmp_path, monkeypatch):
    got = _pipeline(tmp_path, monkeypatch, "/good")
    assert {t: r["outcome"] for t, r in got.items()} == {
        "'Task A' can be dragged onto 'Drop finished tasks here'": "passed",
        "Dragging 'Apples' to the end of its list reorders it": "passed"}, got


def test_a_lost_item_and_a_duplicated_item_fail(tmp_path, monkeypatch):
    got = _pipeline(tmp_path, monkeypatch, "/bad")
    drop = got["'Task A' can be dragged onto 'Drop finished tasks here'"]
    assert drop["outcome"] == "failed" and "'Task A' vanished from the page" in drop["error"]
    reorder = got["Dragging 'Apples' to the end of its list reorders it"]
    assert reorder["outcome"] == "failed" and "lost or duplicated items" in reorder["error"]


def test_list_items_are_the_draggable_children():
    from playwright.sync_api import sync_playwright
    ns = {}
    exec(compile("import re\n" + RESULT_HELPERS, "helpers", "exec"), ns)
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        p = b.new_page()
        p.set_content("<ul id=l><li class=hint>drag to sort</li><li draggable=true>One</li>"
                      "<li draggable=true>Two</li><li draggable=true>Three</li></ul>")
        assert p.locator("#l").evaluate(ns["QA_LIST_ITEMS_JS"]) == ["One", "Two", "Three"]
        b.close()
