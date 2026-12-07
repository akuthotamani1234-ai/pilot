"""H9: scripts/tia.py selects the tests a change can affect (symbols, indirect, templates, config, contracts)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tia  # noqa: E402


def test_a_module_change_selects_the_tests_that_use_its_symbols():
    out = tia.select(files="backend/safe_url.py")
    assert "tests/test_s1_safe_url.py" in out["selected"]
    assert out["share"] < 0.35


def test_a_configuration_change_selects_by_key_name():
    out = tia.select(files="backend/profiles.py")
    assert "tests/test_phase5_execution_profiles.py" in out["selected"]
    assert any(w.startswith(("config:", "symbol:")) for w in out["why"]["tests/test_phase5_execution_profiles.py"])


def test_a_template_change_selects_the_tests_that_read_or_run_it():
    out = tia.select(files="backend/templates/conftest.py")
    assert any(w.startswith("template:") for ws in out["why"].values() for w in ws)


def test_a_truth_file_selects_its_readers_and_documentation_selects_nothing():
    out = tia.select(files="tests/truth/travel_site.json")
    assert "tests/test_h7_benchmark_gates.py" in out["selected"]
    assert tia.select(files="README.md")["selected"] == []


def test_a_cached_pass_is_not_run_again(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(tia, "CACHE", tmp_path / "cache.json")
    monkeypatch.setattr(tia, "cache_key", lambda selected: "k1")
    monkeypatch.setattr(tia.subprocess, "call", lambda *a, **k: calls.append(a) or 0)
    assert tia.run(["tests/test_x.py"], ["-q"], force=False) == 0
    assert tia.run(["tests/test_x.py"], ["-q"], force=False) == 0
    assert len(calls) == 1  # (the second, identical one was reported as a cached pass)
    tia.run(["tests/test_x.py"], ["-q"], force=True)
    assert len(calls) == 2


def test_comments_and_docstrings_are_not_behaviour_changes():
    before = 'def f(x):\n    """Old words."""\n    # a note\n    return x + 1\n\nLIMIT = 3\n'
    reworded = 'def f(x):\n    """New words."""\n    # another note\n    return x + 1  # same code\n\nLIMIT = 3\n'
    changed = 'def f(x):\n    """Old words."""\n    return x + 2\n\nLIMIT = 3\n'
    assert tia._shapes(before) == tia._shapes(reworded)
    old, new = tia._shapes(before), tia._shapes(changed)
    assert old["f"] != new["f"] and old["LIMIT"] == new["LIMIT"] and old[""] == new[""]
    assert tia._shapes("def (") is None  # (not parseable: judged as a real change by the caller)
    assert tia._code(["    x = 1  # a shop"]) == tia._code(["    x = 1  # an app"])
    assert tia._code(['"""an unfinished docstring']) is None
