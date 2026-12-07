"""The accuracy benchmark: the WHOLE agent (main.py: discovery -> tests -> execution -> report) against a practice shop
whose pages, features and planted bugs are known - first clean, then with its planted bugs - measured against its
truth manifest (backend/accuracy.py). No AI, hidden browser, its own runs/ and baseline/ folders (your runs/ is not
touched). Takes several minutes:

    .venv\\Scripts\\python.exe -m tests.accuracy_benchmark --out runs/accuracy/after.json
    .venv\\Scripts\\python.exe -m tests.accuracy_benchmark --site classic --out runs/accuracy/classic_after.json

  demo     tests/demo_store.py    a modern shop behind a two-step login (6 planted bugs)
  classic  tests/classic_shop.py  an older template shop: index.php?rt=<route>, plain-list menus (3 planted bugs)
  big      tests/big_store.py     2,000 products by page type, slug addresses (3 planted bugs)
  modal    tests/modal_shop.py    a single-page shop: hash routes, modal login / checkout, a JS cart (6 planted bugs)
  admin    tests/admin_portal.py  an admin / HR-style portal (7 planted bugs; measured on staging)
  travel   tests/travel_site.py   flight search and booking rules (6 planted bugs)
  crm      tests/crm_app.py       a records app: list, detail, edit, notes, role-restricted delete (6 planted bugs)

AI modes (H7), written into every result:  --ai deterministic (default; LLM_PROVIDER=none)
  --ai recorded --replay <folder>   answers from an approved run's recordings; a missing one is an error, never live
  --ai live --approval <id>         a real provider - only with the owner's approval recorded in runs/validation/<id>.json

Baselines and gates (R0-c):
    python -m tests.accuracy_benchmark --site all --out runs/accuracy/now.json
    python -m tests.accuracy_benchmark --gate tests/benchmarks/baselines.json --result runs/accuracy/now.json
the second fails (exit 1) when any gate of any site dropped below its committed baseline.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# (hermetic: a benchmark measures the engine, never the owner's .env - its caps, sampling and actions stay out, as in
#  tests/conftest.py; set QPILOT_IGNORE_DOTENV=0 to measure an installation's own settings on purpose)
os.environ.setdefault("QPILOT_IGNORE_DOTENV", "1")

from backend.accuracy import compare, gates, measure, run_quality, summary_line

ROOT = Path(__file__).resolve().parent.parent


def _site(name: str):
    """(site class, its test account, its truth manifest)."""
    if name == "classic":
        from tests.classic_shop import EMAIL, PASSWORD, ClassicShop
        return ClassicShop, (EMAIL, PASSWORD), "classic_shop_truth.json"
    if name == "big":
        from functools import partial

        from tests.big_store import EMAIL, PASSWORD, BigStore
        return partial(BigStore, slugs=True), (EMAIL, PASSWORD), "truth/big_store.json"
    if name == "modal":
        from tests.modal_shop import PASSWORD, USERNAME, ModalShop
        return ModalShop, (USERNAME, PASSWORD), "truth/modal_shop.json"
    if name == "crm":
        from tests.crm_app import EMAIL, PASSWORD, CrmApp
        return CrmApp, (EMAIL, PASSWORD), "truth/crm_app.json"
    if name == "admin":
        from tests.admin_portal import AdminPortal
        return AdminPortal, (), "truth/admin_portal.json"
    if name == "travel":
        from tests.travel_site import TravelSite
        return TravelSite, (), "truth/travel_site.json"
    from tests.demo_store import EMAIL, PASSWORD, DemoStore
    return DemoStore, (EMAIL, PASSWORD), "demo_store_truth.json"


# the environment each site is measured on: AdminPortal's B7 (an edited name is not saved) needs the form really sent.
# REVIEW=off: staging would otherwise wait REVIEW_TIMEOUT_S (900s) on observed-behavior questions.
SITE_ENV = {
    "admin": {
        "TEST_ENVIRONMENT": "staging",
        "ALLOW_ACTIONS": "delete",
        "REVIEW": "off",
    },
    # CrmApp's C3 / C6 (an edited phone, a note) are only seen when the forms are really sent; no delete is allowed
    "crm": {
        "TEST_ENVIRONMENT": "staging",
        "REVIEW": "off",
    },
}


def _visited(store) -> list:
    return list(store.visited) + [f"POST {p['path']}" for p in getattr(store, "posts", [])]


def _run_metrics(measurement: dict, run: Path, wall_seconds: float) -> None:
    """Attach reproducible wall time and the run's recorded AI cost to benchmark results."""
    measurement["execution_seconds"] = round(wall_seconds, 2)
    cost_path = run / "cost.json"
    if not cost_path.is_file():
        measurement["cost"] = {"available": False, "reason": "run cost report was not written"}
        return
    try:
        cost = json.loads(cost_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        measurement["cost"] = {"available": False, "reason": "run cost report could not be read"}
        return
    measurement["cost"] = {
        "available": True,
        "provider": cost.get("provider", ""),
        "model": cost.get("model", ""),
        "cost_usd": cost.get("cost_usd", 0),
        "calls": cost.get("calls", 0),
        "tokens_in": cost.get("tokens_in", 0),
        "tokens_out": cost.get("tokens_out", 0),
        "run_seconds": cost.get("run_seconds"),
    }


def truth(name: str = "demo") -> dict:
    return json.loads((ROOT / "tests" / _site(name)[2]).read_text(encoding="utf-8"))


TRUTH = truth("demo")


def run_agent(store, work: Path, extra_env: dict | None = None, account: tuple | None = None) -> tuple[Path, str]:
    """main.py against the store (logged in with `account`, default: DemoStore's test account; () = no account).
    Returns (run folder, its output)."""
    if account is None:
        from tests.demo_store import EMAIL, PASSWORD
        account = (EMAIL, PASSWORD)
    from backend.profiles import DEFAULT_PRODUCT_SAMPLE
    env = os.environ.copy()
    env.update({"LLM_PROVIDER": (extra_env or {}).get("LLM_PROVIDER", "none"), "HEADLESS": "true", "SLOW_MO_MS": "0", "TEST_WORKERS": "3",
                "QPILOT_IGNORE_DOTENV": os.environ["QPILOT_IGNORE_DOTENV"],
                # (the Standard profile's items per listing: what a Studio run uses unless the person changes it)
                "SWARM_SAMPLE": str(DEFAULT_PRODUCT_SAMPLE),
                "RUNS_DIR": str(work / "runs"), "BASELINE_DIR": str(work / "baseline"),
                "WORKSPACE_DIR": str(work / "ws"), "TEST_USERNAME": account[0] if account else "",
                "TEST_PASSWORD": account[1] if account else "",
                "AUTO_REGISTER": "false", "RECORD_VIDEO": "false", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
                **(extra_env or {})})
    r = subprocess.run([sys.executable, "main.py", store.url, "--no-open", "--max-pages", "0", "--max-depth", "0"],
                       check=False, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=3600)
    if r.returncode != 0:
        raise RuntimeError(f"main.py failed ({r.returncode}):\n{r.stdout[-3000:]}\n{r.stderr[-2000:]}")
    runs = sorted((work / "runs").iterdir(), key=lambda p: p.stat().st_mtime)
    return runs[-1], r.stdout


def benchmark(work: Path, extra_env: dict | None = None, site: str = "demo", mode: str = "first") -> dict:
    """first: a fresh run on the clean site and one on the buggy site. regression: the clean site's run is the
    baseline, then ITS tests run again (REUSE_TESTS) on the buggy site - as a regression suite would. both: all three."""
    shop, account, _ = _site(site)
    env = dict(SITE_ENV.get(site, {}), **(extra_env or {}))
    out = {"site": site, "mode": mode}
    for bugs in (False, True):
        if mode == "regression" and bugs:
            break
        store = shop(bugs=bugs).start()
        try:
            started = time.perf_counter()
            run, _ = run_agent(store, work / ("buggy" if bugs else "clean"), env, account)
            elapsed = time.perf_counter() - started
            out["buggy" if bugs else "clean"] = measure(run, truth(site), bugs, _visited(store))
            _run_metrics(out["buggy" if bugs else "clean"], run, elapsed)
            out["buggy" if bugs else "clean"]["run_quality"] = run_quality(run)
            out["buggy" if bugs else "clean"]["run_dir"] = str(run)
        finally:
            store.stop()
    if mode in ("regression", "both"):  # the clean run's baseline + scripts, run again on the buggy site
        store = shop(bugs=True).start()
        try:
            base = work / "clean"
            started = time.perf_counter()
            run, _ = run_agent(store, base, dict(env, REUSE_TESTS="true"), account)
            out["regression"] = measure(run, truth(site), True, _visited(store))
            _run_metrics(out["regression"], run, time.perf_counter() - started)
            out["regression"]["run_dir"] = str(run)
        finally:
            store.stop()
    out["ai_mode"] = (extra_env or {}).get("QPILOT_BENCHMARK_AI_MODE", "deterministic")
    out["gates"] = gates(out)
    return out


SITES = ("demo", "classic", "big", "modal", "admin", "travel", "crm")


def ai_env(mode: str, replay: str | None, approval: str | None) -> dict:
    """(H7) The environment of one AI mode. Live needs the owner's recorded approval; recorded needs recordings."""
    if mode == "deterministic":
        return {"LLM_PROVIDER": "none", "QPILOT_BENCHMARK_AI_MODE": mode}
    if mode == "recorded":
        if not replay or not Path(replay).is_dir():
            raise SystemExit("--ai recorded needs --replay <folder of an approved run's recordings>")
        return {"LLM_PROVIDER": "replay", "QPILOT_AI_REPLAY_DIR": str(Path(replay).resolve()),
                "QPILOT_BENCHMARK_AI_MODE": mode}
    record = ROOT / "runs" / "validation" / f"{approval}.json" if approval else None
    if not record or not record.is_file():
        raise SystemExit("--ai live needs --approval <id> with the owner's approval in runs/validation/<id>.json")
    return {"QPILOT_BENCHMARK_AI_MODE": mode, "LLM_PROVIDER": os.environ.get("LLM_PROVIDER", "none"),
            "QPILOT_AI_RECORD_APPROVAL": approval,  # (the approved live run records its answers for later replay)
            "QPILOT_AI_RECORD_DIR": str(ROOT / "runs" / "validation" / approval / "recordings")}


def remeasure(path: Path) -> dict:
    """Measure the kept runs of an earlier benchmark again (e.g. after the truth manifest got more precise), so the
    before / after numbers always use the same yardstick. The 'never requested' check is kept from the first time."""
    old = json.loads(path.read_text(encoding="utf-8"))
    site = old.get("site", "demo")
    out = {"site": site}
    for name in ("clean", "buggy"):
        m = measure(old[name]["run_dir"], truth(site), name == "buggy")
        m["truth"]["never_requested_but_done"] = old[name]["truth"].get("never_requested_but_done", [])
        out[name] = dict(m, run_dir=old[name]["run_dir"])
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Accuracy benchmark on a practice shop (clean + planted bugs)")
    ap.add_argument("--site", choices=(*SITES, "all"), default="demo",
                    help="which practice site, or all (default: demo)")
    ap.add_argument("--ai", choices=("deterministic", "recorded", "live"), default="deterministic")
    ap.add_argument("--replay", help="recorded mode: the folder of an approved run's recordings")
    ap.add_argument("--approval", help="live mode: the owner's approval id (runs/validation/<id>.json)")
    ap.add_argument("--gate", help="compare --result against this baselines file; exit 1 when a gate dropped")
    ap.add_argument("--result", help="with --gate: the benchmark result file to judge")
    ap.add_argument("--skip", default="", help="with --gate: comma-separated gates not judged (e.g. execution_seconds "
                                               "on other hardware than the baseline's)")
    ap.add_argument("--mode", choices=("first", "regression", "both"), default="first",
                    help="first = fresh runs on the clean and the buggy site; regression = the clean run's tests again "
                         "on the buggy site; both")
    ap.add_argument("--out", help="write the numbers to this JSON file")
    ap.add_argument("--keep", help="keep the run folders here (default: a temporary folder)")
    ap.add_argument("--remeasure", help="measure the kept runs of this earlier result file again (no new runs)")
    a = ap.parse_args()
    if a.gate:
        base = json.loads(Path(a.gate).read_text(encoding="utf-8"))["gates"]
        res = json.loads(Path(a.result).read_text(encoding="utf-8"))
        now = {s: r["gates"] for s, r in (res.get("sites") or {res["site"]: res}).items()}
        skip = tuple(k for k in a.skip.split(",") if k)
        problems = compare(base, now, skip=skip)
        print("\n".join(problems) if problems else f"gates held for {', '.join(sorted(now))}"
              + (f" (not judged: {', '.join(skip)})" if skip else ""))
        raise SystemExit(1 if problems else 0)
    if a.remeasure:
        m = remeasure(Path(a.remeasure))
        for name in ("clean", "buggy"):
            print(f"{name:5s}: {summary_line(m[name])}")
        Path(a.out or a.remeasure).write_text(json.dumps(m, indent=2), encoding="utf-8")
        return
    work = Path(a.keep) if a.keep else Path(tempfile.mkdtemp(prefix="agentic-qa-accuracy-"))
    work.mkdir(parents=True, exist_ok=True)
    env = ai_env(a.ai, a.replay, a.approval)
    if a.site == "all":
        m = {"ai_mode": a.ai, "sites": {}}
        for site in SITES:
            try:
                m["sites"][site] = benchmark(work / site, env, site=site, mode=a.mode)
            except Exception as error:  # (one site failing is recorded and does not hide the others)
                m["sites"][site] = {"site": site, "error": f"{type(error).__name__}: {str(error)[:500]}"}
            r = m["sites"][site]
            print(f"{site:8s} " + (r["error"] if "error" in r else summary_line(r["clean"]) + " | buggy: "
                                   + summary_line(r["buggy"])), flush=True)
            if a.out:
                Path(a.out).parent.mkdir(parents=True, exist_ok=True)
                Path(a.out).write_text(json.dumps(m, indent=2), encoding="utf-8")
    else:
        m = benchmark(work, env, site=a.site, mode=a.mode)
        for name in ("clean", "buggy", "regression"):
            if name in m:
                print(f"{name:10s}: {summary_line(m[name])}")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(m, indent=2), encoding="utf-8")
        print(f"written: {a.out}")


if __name__ == "__main__":
    main()
