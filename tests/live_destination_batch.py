"""Opt-in real application acceptance for read-only multi-page batch scheduling.

Run on a machine with working Chromium. No synthetic server or expected product
values are built into this drill. It samples the actual public catalog, executes
the same discovered cross-page consistency contracts in fresh contexts, and
compares the one- and two-worker receipts. It never declares release readiness.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from backend.approved_web import classify, freeze, reconcile, reviewed_catalog_scope
from backend.qa_contracts import contract_cases, parse_contract
from backend.qa_web import parallel_eligible, run_contracts
from backend.web_objectives import autonomous_plan


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def run_batch(root, url, contract, workers):
    root.mkdir()
    cases = contract_cases(contract)
    for case in cases:
        case["tests"] = ["test_" + case["id"]]
    freeze(contract, url, root, cases)
    write(root / "test_cases.json", cases)
    started = time.monotonic()
    result = run_contracts(root, url, contract, workers=workers)
    elapsed = time.monotonic() - started
    rows = reconcile(cases, result["results"])
    write(root / "results.json", rows)
    return dict(seconds=round(elapsed, 3), cases=[
        dict(id=row["contract_id"], outcome=row["outcome"], evidence_status=classify(row, flow),
             checks=row.get("checks", 0),
             assertions=[{k: item.get(k) for k in ("assertion_id", "type", "expected", "actual", "comparison")}
                         for item in row.get("contract_evidence", [])])
        for flow, row in zip(contract.flows, rows)], intervals=[
        [row["assertions_started_ns"], row["assertions_finished_ns"]]
        for row in rows if "assertions_started_ns" in row and "assertions_finished_ns" in row],
        cleanup_errors=[{"id": row["contract_id"], "errors": row["browser_cleanup"]}
                        for row in rows if row.get("browser_cleanup")])


def overlapping(intervals):
    return any(max(a[0], b[0]) < min(a[1], b[1]) for i, a in enumerate(intervals) for b in intervals[i+1:])


def dependent_acceptance(args, provenance):
    """Execute only independently specified properties behind proved disclosures."""
    plan = autonomous_plan(args.url, exploration_budget=args.actions,
                           exploration_depth=args.depth, page_budget=args.pages)
    write(args.output / "plan.json", plan)
    bases = {"Declared field constraints", "Approved filter and restoration property", "Reviewed line arithmetic"}
    flows = [f for f in (plan["contract"] or {}).get("flows", [])
             if f["id"].startswith("dependent_") and f.get("basis") in bases][:args.cases]
    cleanup = plan.get("model", {}).get("browser_cleanup", [])
    summary = dict(**provenance, planned=len(flows), discovery_cleanup=cleanup,
                   scope="Selected disclosed panel properties; not whole-application coverage")
    if not flows:
        summary.update(verdict="not measured", reason="No independently specified replayable property was discovered")
    else:
        contract = parse_contract(dict(advanced_web=True, test_environment=True, flows=flows,
                                       approved_web_ids=[f["id"] for f in flows]))
        serial = run_batch(args.output / "serial", args.url, contract, 1)
        verified = reviewed_catalog_scope([args.output / "serial"], args.url)
        accepted = len(verified or set()) == len(flows) and not serial["cleanup_errors"] and not cleanup
        summary.update(verdict="pass" if accepted else "not accepted",
                       verified=len(verified or set()), serial=serial)
    write(args.output / "summary.json", summary)
    print(json.dumps({k: v for k, v in summary.items() if k != "serial"}, indent=2))
    return {"pass": 0, "not accepted": 1, "not measured": 2}[summary["verdict"]]


def shutdown_trace_counts(stderr):
    """Count asynchronous callback failures even when the browser close call returned."""
    return {name: stderr.count(name) for name in ("CancelledError", "Exception in callback",
                                                  "Task exception was never retrieved")
            if name in stderr}


def monitored_run(args):
    # A separate process captures shutdown errors that occur even after the
    # final Python receipt, including callbacks during Playwright.__exit__.
    if args.output.exists():
        raise FileExistsError("Use a new evidence directory")
    completed = subprocess.run([sys.executable, "-m", "tests.live_destination_batch",
                                *sys.argv[1:], "--inner"], capture_output=True, text=True, check=False)
    counts = shutdown_trace_counts(completed.stderr)
    target = args.output / "summary.json"
    if target.is_file():
        summary = json.loads(target.read_text(encoding="utf-8"))
        summary["asynchronous_shutdown_errors"] = counts
        if counts or completed.returncode != {"pass": 0, "not accepted": 1, "not measured": 2}.get(summary["verdict"]):
            summary.update(verdict="not accepted", reason="Asynchronous browser or process failure")
        write(target, summary)
        print(json.dumps({k: v for k, v in summary.items() if k not in ("serial", "parallel")}, indent=2))
        return {"pass": 0, "not accepted": 1, "not measured": 2}[summary["verdict"]]
    print("No terminal summary was produced. Child return code:", completed.returncode,
          "Callback errors:", counts, file=sys.stderr)
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Authorized public catalog URL")
    parser.add_argument("--authorized-read-only", action="store_true")
    parser.add_argument("--output", type=Path, required=True, help="New local evidence directory")
    parser.add_argument("--pages", type=int, default=12)
    parser.add_argument("--cases", type=int, default=3)
    parser.add_argument("--dependent", action="store_true", help="Serial validation of proved disclosure-dependent properties")
    parser.add_argument("--actions", type=int, default=10)
    parser.add_argument("--depth", type=int, default=5)
    parser.add_argument("--inner", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if (not args.authorized_read_only or not (1 if args.dependent else 2) <= args.cases <= 8
            or not 2 <= args.pages <= 30 or not 1 <= args.actions <= 100 or not 1 <= args.depth <= 12):
        parser.error("Confirm authorized read-only testing and choose bounded cases, pages, actions and depth")
    if not args.inner:
        return monitored_run(args)
    args.output.mkdir(parents=True, exist_ok=False)
    provenance = {key: subprocess.check_output(["git", *command], text=True).strip()
                  for key, command in (("commit", ["rev-parse", "HEAD"]), ("status", ["status", "--short"]))}
    if args.dependent:
        return dependent_acceptance(args, provenance)
    plan = autonomous_plan(args.url, exploration_budget=1, exploration_depth=4, page_budget=args.pages)
    write(args.output / "plan.json", plan)
    flows = sorted([f for f in (plan["contract"] or {}).get("flows", [])
                    if f.get("basis") == "Approved cross-page consistency"],
                   key=lambda f: -sum(s["action"] == "assert_url" for s in f["steps"]))[:args.cases]
    for flow in flows:
        flow["isolated"] = True
    if len(flows) < 2:
        write(args.output / "summary.json", dict(verdict="not measured", reason="Fewer than two eligible properties", **provenance))
        return 2
    contract = parse_contract(dict(advanced_web=True, test_environment=True, flows=flows,
                                   approved_web_ids=[f["id"] for f in flows]))
    if not parallel_eligible(contract):
        write(args.output / "summary.json", dict(verdict="not measured", reason="Read-only batch not eligible", **provenance))
        return 2
    serial = run_batch(args.output / "serial", args.url, contract, 1)
    parallel = run_batch(args.output / "parallel", args.url, contract, 2)
    parity = serial["cases"] == parallel["cases"]
    verified = len(reviewed_catalog_scope([args.output / "serial", args.output / "parallel"], args.url))
    overlap = overlapping(parallel["intervals"])
    cleanup = plan.get("model", {}).get("browser_cleanup", [])
    accepted = (parity and overlap and verified == len(flows)
                and not cleanup and not serial["cleanup_errors"] and not parallel["cleanup_errors"])
    summary = dict(verdict="pass" if accepted else "not accepted", **provenance, parity=parity,
                   overlapping_execution=overlap, verified=verified, planned=len(flows),
                   serial=serial, parallel=parallel, discovery_cleanup=cleanup,
                   scope="Selected observed catalog properties, not site-wide acceptance")
    write(args.output / "summary.json", summary)
    print(json.dumps({k: v for k, v in summary.items() if k not in ("serial", "parallel")}, indent=2))
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
