"""Count the assertion receipts of a recorded Jira requirement execution - READ-ONLY.

Settles how many assertions an execution really recorded (for example 184 vs 186 for EX-80540a9859) by counting them
on every basis a total could have been taken from, side by side:

  A  per case: the worker's recorded checks of the case's matched tests (what the execution report sums)
  B  per case: typed assertion receipts bound to the approved conditions (the requirement-coverage audit)
  C  per run folder: every test's recorded checks in results.json (case-matched or not)

It never changes historical data: the requirements database (and its -wal / -shm files, if any) is COPIED into a
temporary folder and only the copy is opened, read-only; the originals' SHA-256 digests are compared before and after.
It prints counts, statuses and case ids only - no requirement text, credentials, URLs or tokens.

Usage (from the repository root of the installation that ran the execution, e.g. on the Mac):

    python3 scripts/verify_jira_receipts.py EX-80540a9859
    python3 scripts/verify_jira_receipts.py EX-80540a9859 --root ~/pilot

--root   the Qpilot installation folder holding runs/.requirements.sqlite (default: this repository)
Exit status: 0 counted, 1 the database or execution was not found, 2 an original file changed while reading.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

DB_NAME = ".requirements.sqlite"
_SAFE_FOLDER = re.compile(r"^[A-Za-z0-9._-]{1,200}$")


def _digests(paths: list[Path]) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}


def count(root: Path, execution: str) -> dict:
    runs = root / "runs"
    originals = [runs / DB_NAME, runs / (DB_NAME + "-wal"), runs / (DB_NAME + "-shm")]
    if not originals[0].is_file():
        raise FileNotFoundError(f"no requirements database at {originals[0]}")
    before = _digests(originals)
    with tempfile.TemporaryDirectory(prefix="qpilot-receipts-") as tmp:
        for p in originals:
            if p.is_file():
                shutil.copy2(p, Path(tmp) / p.name)
        db = sqlite3.connect(f"file:{Path(tmp) / DB_NAME}?mode=ro", uri=True)
        try:
            ex = db.execute("SELECT status, created_at, data FROM req_executions WHERE id = ?", (execution,)).fetchone()
            if not ex:
                raise LookupError(f"{execution} is not in {originals[0]}")
            rows = [(cid, status, json.loads(data or "{}")) for cid, status, data in db.execute(
                "SELECT test_case_id, status, data FROM req_results WHERE execution_id = ? ORDER BY test_case_id",
                (execution,))]
        finally:
            db.close()
    ex_data = json.loads(ex[2] or "{}")
    out = {"execution": execution, "status": ex[0], "created": ex[1], "result_rows": len(rows),
           "selected_cases": len(ex_data.get("case_ids") or ex_data.get("cases") or []),
           "status_counts": {}, "cases": [], "run_folders": {}}
    total_checks = receipts = receipts_not_failed = 0
    no_count = []
    for cid, status, d in rows:
        out["status_counts"][status] = out["status_counts"].get(status, 0) + 1
        checks = d.get("checks")
        if isinstance(checks, int):
            total_checks += checks
        else:
            no_count.append(cid)
        conds = (d.get("requirement_coverage") or {}).get("conditions") or []
        bound = [a for c in conds for a in c.get("assertions") or []]
        held = sum(1 for a in bound if not (isinstance(a, dict) and a.get("passed") is False))
        receipts += len(bound)
        receipts_not_failed += held
        out["cases"].append({"case": cid, "status": status, "checks": checks, "receipts": len(bound),
                             "receipts_not_failed": held})
    out["A_sum_case_checks"], out["A_cases_without_count"] = total_checks, no_count
    out["B_receipts"], out["B_receipts_not_failed"] = receipts, receipts_not_failed
    for name in sorted({str(d.get("run_folder") or "") for _, _, d in rows} - {""}):
        if not _SAFE_FOLDER.match(name) or name in (".", ".."):
            out["run_folders"][name] = "skipped: not a plain run folder name"
            continue
        res = runs / name / "results.json"
        if not res.is_file():
            out["run_folders"][name] = "results.json not found"
            continue
        tests = [r for r in json.loads(res.read_text(encoding="utf-8")) if isinstance(r, dict)]
        counted = [r for r in tests if isinstance(r.get("checks"), int)]
        out["run_folders"][name] = {"tests": len(tests), "C_sum_checks_all_tests": sum(r["checks"] for r in counted),
                                    "C_sum_checks_passed_tests": sum(r["checks"] for r in counted
                                                                     if r.get("outcome") == "passed")}
    if _digests(originals) != before:
        raise RuntimeError("an original database file changed while it was being read")
    out["originals_unchanged"] = True
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("execution", help="the execution id, e.g. EX-80540a9859")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent),
                    help="the Qpilot installation folder (default: this repository)")
    ap.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = ap.parse_args(argv)
    try:
        out = count(Path(args.root).expanduser().resolve(), args.execution)
    except (FileNotFoundError, LookupError) as e:
        print(e, file=sys.stderr)
        return 1
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(out, indent=2))
        return 0
    print(f"execution {out['execution']}: status={out['status']} created={out['created']} "
          f"result rows={out['result_rows']} selected cases={out['selected_cases']}")
    print("result statuses:", out["status_counts"])
    print(f"A  sum of per-case worker checks: {out['A_sum_case_checks']} "
          f"(cases without a count: {out['A_cases_without_count'] or 'none'})")
    print(f"B  receipts bound to approved conditions: {out['B_receipts']} (not failed: {out['B_receipts_not_failed']})")
    for name, info in out["run_folders"].items():
        print(f"C  {name}: {info}")
    print("\ncase              status            checks  receipts  not-failed")
    for c in out["cases"]:
        print(f"  {c['case']:16} {c['status']:16} {c['checks']!s:>6}  {c['receipts']:>8}  {c['receipts_not_failed']:>10}")
    print("\noriginal database files unchanged (SHA-256 before == after)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
