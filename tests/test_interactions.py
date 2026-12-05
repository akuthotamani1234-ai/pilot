"""W6: a question box's Cancel must change nothing; an upload gets a file of a type the box lists; a wrong file type the
page keeps silently is INCONCLUSIVE (it may be checked only when the form is sent), never a false failure. Full
pipeline on a local fixture: discovery -> test design (no AI) -> generated scripts -> real browser."""
import pytest

from backend.agents.script_generator import RESULT_HELPERS, validate_script
from backend.agents.test_design import _accept_excludes_text
from backend.config import settings
from tests.interaction_site import InteractionSite


def _pipeline(tmp_path, monkeypatch, path):
    from backend.agents.discovery import discovery_agent
    from backend.agents.executor import _read, _run_pytest
    from backend.agents.script_generator import script_generator_agent
    from backend.agents.test_design import test_design_agent
    for k, v in {"headless": True, "max_pages": 1, "swarm_sample": 0, "a11y_check": False, "reuse_tests": False,
                 "incremental": False, "test_workers": 1, "visual_check": False}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr("backend.agents.test_design.llm_enabled", lambda: False)
    with InteractionSite() as s:
        run = tmp_path / path.strip("/")
        st = {"url": s.url + path, "run_dir": str(run), "site_key": "ix" + path.strip("/"), "log": [], "run_id": run.name}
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
    return titles


def test_cancel_and_upload_checks_on_the_correct_page(tmp_path, monkeypatch):
    got = _pipeline(tmp_path, monkeypatch, "/good")
    assert {t: r["outcome"] for t, r in got.items()} == {
        "Cancel on the question of 'Reset filters' changes nothing": "passed",
        "'Your picture (PNG)' accepts a file": "passed",
        "'Your picture (PNG)' refuses a file type it does not take": "passed"}


def test_planted_defects_fail_or_are_reported_inconclusive(tmp_path, monkeypatch):
    got = _pipeline(tmp_path, monkeypatch, "/bad")
    cancel = got["Cancel on the question of 'Reset filters' changes nothing"]
    assert cancel["outcome"] == "failed" and "the action ran without a yes" in cancel["error"]
    assert got["'Your picture (PNG)' accepts a file"]["outcome"] == "passed"  # (a real PNG: the box lists image/png)
    wrong = got["'Your picture (PNG)' refuses a file type it does not take"]
    assert wrong["outcome"] == "inconclusive" and "only when the form is sent" in wrong["error"]


def test_upload_file_follows_the_accept_list():
    ns = {}
    exec(compile("import re\n" + RESULT_HELPERS, "helpers", "exec"), ns)
    pick = ns["_qa_upload_file"]
    assert pick("")["name"].endswith(".txt") and pick("image/*")["buffer"].startswith(b"\x89PNG")
    assert pick(".pdf,.doc")["mimeType"] == "application/pdf" and pick(".docx")["name"].endswith(".docx")
    assert _accept_excludes_text("image/png,.jpg") and not _accept_excludes_text("") \
        and not _accept_excludes_text("*/*") and not _accept_excludes_text(".txt,.csv")


@pytest.mark.parametrize("call", ["box.set_input_files('/etc/passwd')", "box.set_input_files(path)"])
def test_uploads_still_never_use_a_file_from_disk(call):
    assert "in-memory file" in validate_script(f"def test_x(page):\n    box = page\n    {call}\n")
