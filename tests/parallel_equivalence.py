"""R4 verification: the same generated suite gives the same verdicts in parallel as serially.

One normal run (discovery + generation + execution) against a local benchmark site, then its generated suite is
executed again: once serially (one browser), then N times in parallel (pytest-xdist, --dist loadgroup, the resource
groups of R4). Every test's verdict (passed / failed / skipped / inconclusive / error) is compared with the serial one.
Before the serial run and before every parallel round the site is restarted on the same address with its starting
data and the test account signs in again: what the earlier rounds added (cart quantities, wishlist entries ...) would
otherwise be measured as a parallel difference.

    python -m tests.parallel_equivalence --site demo --rounds 10 --workers 4 --out FILE [--keep DIR]
    (--reuse RUN_DIR: measure a suite generated earlier, on a site started at the address it was generated for)

Deterministic only (no AI provider). Nothing here changes the engine; the report lists every test whose parallel
verdict differs from its serial verdict, with the round."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

os.environ.setdefault("QPILOT_IGNORE_DOTENV", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.accuracy_benchmark import SITE_ENV, _site, run_agent

ROOT = Path(__file__).resolve().parent.parent


def _state(run: Path) -> dict:
    def load(name, default):
        try:
            return json.loads((run / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return default
    crawl = load("crawl.json", {})
    return {"url": crawl.get("start_url") or "", "run_dir": str(run), "crawl": crawl,
            "test_cases": load("test_cases.json", []), "app_map": load("app_map.json", []),
            "login": load("login.json", {})}


def verdicts(results_file: Path) -> dict[str, str]:
    out = {}
    for f in [results_file, *results_file.parent.glob(results_file.stem + ".gw*.jsonl")]:
        if not f.is_file():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            # (xdist --dist loadgroup names a grouped test 'file::test@group': the same test as 'file::test')
            out[row["nodeid"].split("@", 1)[0]] = row.get("outcome") or row.get("pytest_outcome") or "?"
    return out


def execute(run: Path, round_dir: Path, workers: int, site_env: dict) -> tuple[dict[str, str], float]:
    """The run's generated suite once more, results in round_dir. workers=1: serial."""
    for k, v in site_env.items():
        os.environ[k] = v
    from backend.agents import executor
    test_dir = run / "generated_tests"
    round_dir.mkdir(parents=True, exist_ok=True)
    results = round_dir / "results.jsonl"
    env = executor._env(run, test_dir, results, round_dir / "shots", _state(run))
    env.update({"HEADLESS": "true", "SLOW_MO_MS": "0", "QA_TRACES": "false"})
    cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "--continue-on-collection-errors",
           "--rootdir", str(test_dir), "-c", str(test_dir / "pytest.ini")]
    cmd += ["-n", str(workers), "--dist", "loadgroup"] if workers > 1 else ["-p", "no:xdist"]
    cmd.append(str(test_dir))
    t0 = time.perf_counter()
    r = subprocess.run(cmd, cwd=test_dir, env=env, capture_output=True, text=True, timeout=3600, check=False)
    (round_dir / "pytest_output.txt").write_text(r.stdout[-20000:] + r.stderr[-5000:], encoding="utf-8")
    return verdicts(results), round(time.perf_counter() - t0, 1)


def conditions(run: Path, site: str, workers: int) -> str:
    """A fingerprint of what a round's verdicts depend on: the generated suite, this harness, the engine's test
    templates, the site fixture and the worker count. Saved rounds are reused only while it is unchanged."""
    import hashlib
    h = hashlib.sha256(f"{site}|{workers}".encode())
    files = sorted((run / "generated_tests").glob("*.py")) + sorted((run / "generated_tests").glob("*.ini"))
    files += [Path(__file__), ROOT / "backend" / "templates" / "conftest.py", Path(_site_module(site))]
    for f in files:
        h.update(f.name.encode())
        h.update(f.read_bytes() if f.is_file() else b"-")
    return h.hexdigest()


def _site_module(site: str) -> str:
    shop = _site(site)[0]
    shop = getattr(shop, "func", shop)  # (functools.partial for the big store)
    return sys.modules[shop.__module__].__file__


def complete(round_dir: Path, expected: int) -> dict[str, str] | None:
    """A saved round's verdicts when it finished with every test (a round cut short by a restart is run again)."""
    v = verdicts(round_dir / "results.jsonl")
    done = round_dir / "round.json"
    return v if v and len(v) == expected and done.is_file() else None


def recompute(work: Path, out: Path) -> None:
    """The comparison again from the saved result files of each round."""
    report = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    serial = verdicts(work / "serial" / "results.jsonl")
    diffs, rounds = [], sorted(work.glob("parallel_*"), key=lambda p: int(p.name.split("_")[1]))
    for d in rounds:
        par = verdicts(d / "results.jsonl")
        if not par:
            continue
        diffs += [{"round": int(d.name.split("_")[1]), "test": n, "serial": serial.get(n), "parallel": par.get(n)}
                  for n in sorted(set(serial) | set(par)) if serial.get(n) != par.get(n)]
    report.update(tests=len(serial), serial=dict(Counter(serial.values())), differences=diffs,
                  rounds_done=sum(1 for d in rounds if verdicts(d / "results.jsonl")))
    report["equivalent"] = not diffs and report["tests"] > 0
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"{report['rounds_done']} round(s), {len(serial)} tests, {len(diffs)} difference(s); "
          f"equivalent={report['equivalent']}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default="demo")
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", required=True)
    ap.add_argument("--keep")
    ap.add_argument("--reuse", help="the run folder of a suite generated earlier by this harness (no new run)")
    ap.add_argument("--recompute", action="store_true",
                    help="compare the rounds already saved in --keep again (no browser) and rewrite --out")
    a = ap.parse_args()
    work = Path(a.keep) if a.keep else Path(tempfile.mkdtemp(prefix="qpilot-par-"))
    if a.recompute:
        recompute(work, Path(a.out))
        return
    shop, account, _ = _site(a.site)
    site_env = SITE_ENV.get(a.site, {})
    if account:  # (the generated suite signs in again with the test account when its saved login ends, as in a run)
        os.environ["TEST_USERNAME"], os.environ["TEST_PASSWORD"] = account
    reuse = Path(a.reuse) if a.reuse else None
    port = urlparse(_state(reuse)["url"]).port if reuse else 0
    store = shop(port=port or 0, bugs=False).start()
    report = {"site": a.site, "workers": a.workers, "rounds": a.rounds, "fresh_site_each_round": True,
              "logins": {}}
    from backend.agents.discovery import restore_login
    from backend.config import settings
    if account:
        settings.test_username, settings.test_password = account

    def fresh(run: Path) -> str:
        """The site with its starting data again (same address), and a new sign-in: every round starts alike."""
        nonlocal store
        port = store.port
        store.stop()
        store = shop(port=port, bugs=False).start()
        # the run deletes its saved login when it ends, and a new site forgets old sessions: sign in, as --resume
        # does. The previous round's saved login (this harness's own scratch copy) is cleared first - restore_login
        # keeps a saved login it finds, and the old one is not valid on the new site.
        (run / ".private" / "auth.json").unlink(missing_ok=True)
        return restore_login(_state(run)) or "no login needed"

    try:
        run = reuse or run_agent(store, work / "gen", dict(site_env), account)[0]
        report["run_dir"] = str(run)
        print(f"generated: {run}", flush=True)
        # resume: saved rounds count only when they were measured under the same conditions
        cond, cfile = conditions(run, a.site, a.workers), work / "conditions.json"
        saved = json.loads(cfile.read_text(encoding="utf-8")) if cfile.is_file() else {}
        same = saved.get("fingerprint") == cond
        cfile.parent.mkdir(parents=True, exist_ok=True)
        cfile.write_text(json.dumps({"fingerprint": cond, "run_dir": str(run)}), encoding="utf-8")
        report["conditions"] = cond[:16]
        prev = json.loads(Path(a.out).read_text(encoding="utf-8")) if same and Path(a.out).is_file() else {}
        serial = complete(work / "serial", prev.get("tests", -1)) if same else None
        if serial:
            report["login"], report["serial_seconds"] = prev.get("login"), prev.get("serial_seconds")
            report["logins"] = prev.get("logins") or {}
            print("serial: reused (same conditions)", flush=True)
        else:
            report["login"] = fresh(run)
            print(f"login: {report['login']}", flush=True)
            serial, report["serial_seconds"] = execute(run, work / "serial", 1, site_env)
            (work / "serial" / "round.json").write_text(json.dumps({"login": report["login"]}), encoding="utf-8")
        report["tests"] = len(serial)
        report["serial"] = dict(Counter(serial.values()))
        print(f"serial: {len(serial)} tests, {report['serial_seconds']}s, {report['serial']}", flush=True)
        diffs, times = [], []
        old_times = prev.get("parallel_seconds") or []
        for i in range(1, a.rounds + 1):
            rdir = work / f"parallel_{i}"
            par = complete(rdir, len(serial)) if serial and same else None
            if par and i <= len(old_times):
                secs = old_times[i - 1]
                print(f"round {i}: reused (same conditions)", flush=True)
            else:
                report["logins"][str(i)] = fresh(run)
                par, secs = execute(run, rdir, a.workers, site_env)
                (rdir / "round.json").write_text(json.dumps({"login": report["logins"][str(i)], "seconds": secs}),
                                                 encoding="utf-8")
            times.append(secs)
            for node in sorted(set(serial) | set(par)):
                if serial.get(node) != par.get(node):
                    diffs.append({"round": i, "test": node, "serial": serial.get(node), "parallel": par.get(node)})
            print(f"round {i}: {len(par)} tests, {secs}s, differences so far {len(diffs)}", flush=True)
            # (saved after every round: a stopped machine keeps the rounds already measured)
            Path(a.out).write_text(json.dumps({**report, "parallel_seconds": times, "differences": diffs,
                                               "rounds_done": i}, indent=1), encoding="utf-8")
        report["parallel_seconds"] = times
        report["differences"] = diffs
        report["rounds_done"] = a.rounds
        report["equivalent"] = not diffs and report["tests"] > 0
        groups = run / "generated_tests" / "resource_groups.json"
        if groups.is_file():
            report["resource_groups"] = json.loads(groups.read_text(encoding="utf-8")).get("summary")
    finally:
        store.stop()
    Path(a.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "differences"}, indent=1))
    print(f"{len(report.get('differences', []))} difference(s); equivalent={report.get('equivalent')}")


if __name__ == "__main__":
    main()
