"""The R4 harness's resume rules: a saved round counts only when it finished with every test and the
conditions it was measured under (generated suite, harness, templates, site fixture, workers) are unchanged."""
import json

from tests.parallel_equivalence import complete, conditions, verdicts


def _round(d, ids, marker=True):
    d.mkdir(parents=True)
    (d / "results.gw0.jsonl").write_text("".join(json.dumps({"nodeid": i, "outcome": "passed"}) + "\n" for i in ids))
    if marker:
        (d / "round.json").write_text("{}")


def test_grouped_ids_are_the_same_test(tmp_path):
    _round(tmp_path / "r", ["a.py::t1@cart", "a.py::t2"])
    assert verdicts(tmp_path / "r" / "results.jsonl") == {"a.py::t1": "passed", "a.py::t2": "passed"}


def test_only_finished_rounds_are_reused(tmp_path):
    _round(tmp_path / "full", ["a::1", "a::2"])
    _round(tmp_path / "short", ["a::1"])
    _round(tmp_path / "unmarked", ["a::1", "a::2"], marker=False)  # (stopped before its end was recorded)
    assert complete(tmp_path / "full", 2)
    assert complete(tmp_path / "short", 2) is None
    assert complete(tmp_path / "unmarked", 2) is None


def test_conditions_change_with_the_suite_and_workers(tmp_path):
    gen = tmp_path / "generated_tests"
    gen.mkdir()
    (gen / "test_a.py").write_text("def test_a(): pass\n")
    one = conditions(tmp_path, "demo", 4)
    assert one == conditions(tmp_path, "demo", 4)
    assert one != conditions(tmp_path, "demo", 2)
    (gen / "test_a.py").write_text("def test_a(): assert 1\n")
    assert one != conditions(tmp_path, "demo", 4)
