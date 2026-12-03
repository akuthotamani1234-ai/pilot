"""scripts/verify_jira_receipts.py counts receipts on every basis and never changes the historical database."""
import hashlib
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "verify_jira_receipts.py"
spec = importlib.util.spec_from_file_location("verify_jira_receipts", SCRIPT)
vjr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vjr)


def _install(tmp_path, wal=False):
    runs = tmp_path / "runs"
    (runs / "run1").mkdir(parents=True)
    db = sqlite3.connect(str(runs / ".requirements.sqlite"))
    if wal:
        db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE req_executions (tenant_id, id, status, run_id, created_at, data)")
    db.execute("CREATE TABLE req_results (tenant_id, execution_id, test_case_id, status, at, data)")
    db.execute("INSERT INTO req_executions VALUES ('t', 'EX-1', 'completed', 'r', '2026-11-30', ?)",
               (json.dumps({"case_ids": ["TC-A", "TC-B", "TC-C"]}),))
    rows = [("TC-A", "Passed", {"checks": 3, "run_folder": "run1", "requirement_coverage": {"conditions": [
                {"assertions": [{"passed": True}, {"passed": True}]}]}}),
            ("TC-B", "Passed", {"checks": 4, "run_folder": "run1", "requirement_coverage": {"conditions": [
                {"assertions": [{"passed": True}]}, {"assertions": [{"passed": False}]}]}}),
            ("TC-C", "Blocked", {"checks": None, "run_folder": "../escape"})]
    for cid, status, data in rows:
        db.execute("INSERT INTO req_results VALUES ('t', 'EX-1', ?, ?, 'x', ?)", (cid, status, json.dumps(data)))
    db.commit()
    (runs / "run1" / "results.json").write_text(json.dumps([
        {"file": "f", "test": "t1", "outcome": "passed", "checks": 7},
        {"file": "f", "test": "t2", "outcome": "failed", "checks": 2}]))
    return db, runs


def _hashes(runs):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in runs.iterdir() if p.is_file()}


@pytest.mark.parametrize("wal", [False, True])
def test_counts_every_basis_and_leaves_the_database_unchanged(tmp_path, wal):
    db, runs = _install(tmp_path, wal)
    before = _hashes(runs)  # (with WAL the writer stays open: -wal / -shm exist and must not change either)
    out = vjr.count(tmp_path, "EX-1")
    files_after = sorted(p.name for p in runs.iterdir() if p.is_file())
    db.close()  # (closing the test's own writer checkpoints WAL - so the files are listed before it)
    assert out["A_sum_case_checks"] == 7 and out["A_cases_without_count"] == ["TC-C"]
    assert out["B_receipts"] == 4 and out["B_receipts_not_failed"] == 3
    assert out["run_folders"]["run1"] == {"tests": 2, "C_sum_checks_all_tests": 9, "C_sum_checks_passed_tests": 7}
    assert out["run_folders"]["../escape"].startswith("skipped")  # (never followed outside runs/)
    assert out["status_counts"] == {"Passed": 2, "Blocked": 1} and out["originals_unchanged"]
    assert files_after == sorted(before)  # (no new file beside it)


def test_cli_reports_a_missing_execution_or_database(tmp_path, capsys):
    assert vjr.main(["EX-1", "--root", str(tmp_path)]) == 1
    db, _ = _install(tmp_path)
    db.close()
    assert vjr.main(["EX-404", "--root", str(tmp_path)]) == 1
    assert vjr.main(["EX-1", "--root", str(tmp_path)]) == 0
    assert "original database files unchanged" in capsys.readouterr().out
