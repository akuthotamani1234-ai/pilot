"""R2 + C4: drag and drop - an item dragged onto a drop area must land there once and not be lost; dropped onto a drop
area that says it takes nothing, or outside every drop area, it stays in its own list exactly once; a sortable list
dragged first onto last must change its order with every item still there exactly once and the others in their order.
Before / after screenshots are kept as evidence. HTML5 drag events and pointer-following lists (drag libraries) are both
handled. Full pipeline on a local fixture: discovery -> test design (no AI) -> generated scripts -> real browser."""
import json

import pytest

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
    return {t: r for t, r in titles.items() if "drag" in t.lower() or "dropped" in t.lower()}


DROP = "'Task A' can be dragged onto 'Drop finished tasks here'"
REORDER = "Dragging 'Apples' to the end of its list reorders it"
LOCKED = "'Task A' dropped onto 'Archive (locked)' (it says it takes no drops) stays where it was"
OUTSIDE = "'Task A' dropped outside every drop area stays where it was"


def test_drop_and_reorder_pass_on_the_correct_page(tmp_path, monkeypatch):
    got = _pipeline(tmp_path, monkeypatch, "/good")
    assert {t: r["outcome"] for t, r in got.items()} == {DROP: "passed", REORDER: "passed", LOCKED: "passed",
                                                         OUTSIDE: "passed"}, got
    assert "'Task A' moved into the drop area, once" in " ".join(got[DROP]["steps"])
    assert "every item once, the others in their order" in " ".join(got[REORDER]["steps"])
    assert "stayed in its list, exactly once: ['Task A']" in " ".join(got[LOCKED]["steps"])
    for title, r in got.items():  # (before / after screenshots: listed in the result, saved next to the run)
        assert [e.split(":")[0] for e in r["evidence"]] == ["before", "after"], (title, r.get("evidence"))
        for e in r["evidence"]:
            assert (tmp_path / "good" / "shots" / e.split(": ", 1)[1]).is_file(), e


def test_a_lost_item_and_a_duplicated_item_fail(tmp_path, monkeypatch):
    got = _pipeline(tmp_path, monkeypatch, "/bad")
    drop = got["'Task A' can be dragged onto 'Drop finished tasks here'"]
    assert drop["outcome"] == "failed" and "'Task A' vanished from the page" in drop["error"]
    reorder = got["Dragging 'Apples' to the end of its list reorders it"]
    assert reorder["outcome"] == "failed" and "lost or duplicated items" in reorder["error"]


@pytest.mark.parametrize("path, failing", [
    ("/badlock", {LOCKED: "Dropped onto 'Archive (locked)' (it says it takes no drops), 'Task A' was received there"}),
    ("/badlose", {  # (the planted loss deletes the item on ANY refused drop: the locked area refuses it too)
        OUTSIDE: "After dropping 'Task A' outside every drop area it is on the page 0 time(s); before: 1",
        LOCKED: "After dropping 'Task A' onto 'Archive (locked)' (it says it takes no drops) it is on the page 0 "
                "time(s); before: 1"}),
    ("/badorder", {REORDER: "Moving 'Apples' changed the order of the other items"})])
def test_an_accepted_invalid_drop_a_lost_item_and_a_shuffled_order_fail(tmp_path, monkeypatch, path, failing):
    got = _pipeline(tmp_path, monkeypatch, path)
    for title, why in failing.items():
        assert got[title]["outcome"] == "failed" and why in got[title]["error"], json.dumps(got[title])[:800]
    others = {t: r["outcome"] for t, r in got.items() if t not in failing}
    assert set(others.values()) == {"passed"}, others  # (each planted defect fails its own check only)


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
