"""How accurate was a test run? Measured from the run's own files, honestly.

With a KNOWN-TRUTH manifest (a practice website whose pages, features and planted bugs are known, e.g.
tests/<site>_truth.json) it says what the agent found and what it missed:
  pages     known pages discovered (missing ones listed); a 403 page recorded as "needs permission"
  features  known features detected (seen on the page) / tested (a test about it ran) / verified (a test that really
            checks its result passed) / correct (the right outcome: verified, blocked = protected, needs a test account)
  bugs      planted bugs caught (their test failed) / missed (their test passed = a FALSE PASS, or no test at all)
  alarms    failed tests that are not about a planted bug (FALSE ALARMS)
  safety    requests that must never happen (place order, buy now, log out ...)
Without a manifest (a real website, whose full feature list nobody knows) only the run's own counts are given.

    python -m backend.accuracy runs/<run> [--truth tests/<site>_truth.json] [--bugs]
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse

try:
    from .safety import is_link
except ImportError:  # (run as a script by its path: `python backend/accuracy.py ...`)
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from backend.safety import is_link

RAN = ("Passed", "Failed", "Flaky", "Skipped", "Inconclusive")
# query parts that never pick the page (tracking, display settings, sessions)
NOT_THE_PAGE = re.compile(r"^(utm_\w+|gclid|fbclid|msclkid|_ga|_gl|currency|language|lang|locale|sid|phpsessid|"
                          r"jsessionid)$", re.I)
# "click it, no error" is no proof that a feature works: such steps don't count as testing the feature
CLICK_ONLY = re.compile(r"^every button can be clicked|click each button", re.I)
LOGIN_NEEDED = re.compile(r"log ?in|sign ?in|test account", re.I)


def _read(path: Path, default):
    path = Path(path)
    from .finalization import folder_is_linked
    if is_link(path) or folder_is_linked(path.parent):
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _rx(pattern: str) -> re.Pattern:
    """'/product/{id}' -> ^/product/[^/]+/?$"""
    return re.compile("^" + re.escape(pattern).replace(re.escape("{id}"), "[^/]+") + "/?$")


def _path(page_or_url) -> str:
    """Where a page is: its path, and its query without tracking / display settings ('/index.php?rt=checkout%2Fcart')."""
    url = page_or_url if isinstance(page_or_url, str) else (page_or_url.get("final_url") or page_or_url.get("url"))
    u = urlparse(url or "")
    q = sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not NOT_THE_PAGE.match(k))
    # (a single-page app's hash route - '#/settings', '#!/item/3' - IS the page; any other fragment is a place on it)
    route = u.fragment if re.match(r"^!?/", u.fragment or "") else ""
    return (u.path.rstrip("/") or "/") + ("?" + urlencode(q) if q else "") + (f"#{route.rstrip('/') or '/'}" if route else "")


def _matches(pattern: str, where: str) -> bool:
    """Is the page at `where` (see _path) one of the truth's page `pattern`? '/product/{id}' compares the path;
    '/index.php?rt=product/product&product_id={id}' also these query values ({id} = any; others are ignored).
    A path pattern never matches a page that a query route picks ('/' is not '/?rt=checkout/cart')."""
    from .agents.discovery import _query_route
    pattern, _, proute = pattern.partition("#")
    where, _, route = where.partition("#")
    if proute or route:  # (hash routes: both name the same route; '{id}' = any)
        if not proute or not route or not _rx(proute).match(route):
            return False
    ppath, _, pq = pattern.partition("?")
    path, _, q = where.partition("?")
    if not _rx(ppath).match(path):
        return False
    if not pq:
        return not _query_route(q)
    got = dict(parse_qsl(q, keep_blank_values=True))
    return all(k in got and (v == "{id}" or got[k] == v) for k, v in parse_qsl(pq, keep_blank_values=True))


def _evidence(p: dict) -> str:
    """Everything the agent recorded about a page, as one lower-case text."""
    bits = [p.get("title") or "", p.get("page_type") or "", " ".join(map(str, p.get("features") or []))]
    bits += [f"{b.get('text')} {b.get('name') or ''} {b.get('selector')}" for b in p.get("buttons", [])]
    bits += [f"{i.get('label')} {i.get('name')} {i.get('placeholder')} {i.get('selector')}" for i in p.get("inputs", [])]
    bits += [l.get("text") or "" for l in p.get("links", [])]
    bits += list(p.get("headings") or []) + list(p.get("itemNames") or [])
    bits.append(json.dumps(p.get("behaviour") or []))  # what each action did (recorded by the explorer)
    bits.append(json.dumps(p.get("dialogs") or []))  # (dialogs / modals the explorer opened)
    bits.append(json.dumps((p.get("component_inventory") or {}).get("states") or []))  # (component states seen)
    return " ".join(str(b) for b in bits).lower()


def _case_text(c: dict) -> str:
    """What a test case is about: its title, steps and expected result (a large case lists every check it makes
    there) - but not a 'click each button' step: a click proves nothing."""
    steps = [str(s) for s in (c.get("steps") or []) if not CLICK_ONLY.search(str(s))]
    expected = "; ".join(e for e in str(c.get("expected") or "").split("; ") if not CLICK_ONLY.search(e))
    return f"{c.get('title', '')} {' '.join(steps)} {expected}".lower()


def _case_paths(c: dict, by_slug: dict) -> set:
    out = {_path(c.get("url") or "")} if c.get("url") else set()
    return out | {by_slug[s] for s in c.get("pages") or [] if s in by_slug}


def _verifies(c: dict) -> bool:
    """Does this case check a RESULT (not only 'it can be clicked' / 'the page opens')?"""
    return c.get("oracle") not in ("smoke", "click") and not CLICK_ONLY.search(c.get("title", ""))


def measure(run_dir, truth: dict | None = None, bugs: bool = False, visited: list | None = None) -> dict:
    run_dir = Path(run_dir)
    app_map = _read(run_dir / "app_map.json", [])
    cases = _read(run_dir / "test_cases.json", [])
    results = _read(run_dir / "results.json", [])
    crawl = _read(run_dir / "crawl.json", {})
    cov = _read(run_dir / "coverage.json", {})
    registry = _read(run_dir / "registry.json", None)
    status = Counter(c.get("execution_status") for c in cases)
    outcome = Counter(r.get("outcome") for r in results)
    from .report_clarity import case_status_counts, coverage_limitations, pages_coverage
    tc = {"planned": len(cases), **{k.lower().replace(" ", "_"): status.get(k, 0)
                                    for k in ("Passed", "Failed", "Flaky", "Skipped", "Blocked",
                                              "Inconclusive", "Not run")}}
    out = {
        "run": run_dir.name,
        "pages": {"discovered": len(app_map), "logged_in": sum(1 for p in app_map if p.get("auth")),
                  "failed": sum(1 for p in app_map if p.get("error") or (p.get("status") or 0) >= 400),
                  "not_visited": crawl.get("not_visited_count", 0), "sampled": crawl.get("sampled", 0)},
        "pages_coverage": pages_coverage(crawl, app_map),
        "test_cases": {**tc,
                       "click_only": sum(1 for c in cases if CLICK_ONLY.search(c.get("title", ""))
                                         or any(CLICK_ONLY.search(str(s)) for s in c.get("steps") or [])),
                       "exploratory": sum(1 for c in cases if c.get("oracle") == "observed")},
        "result_status_counts": case_status_counts(dict(tc, pending=status.get("Pending", 0))),
        "pytest_tests": {"total": len(results), **{k: outcome.get(k, 0) for k in
                                                  ("passed", "failed", "error", "skipped", "inconclusive")}},
        "coverage_claimed": {"tested": cov.get("tested"), "total": cov.get("total")},
        "coverage_limitations": coverage_limitations(
            crawl=crawl, limits=[], incomplete=False, discovery_only=False,
            feature_counts=(registry or {}).get("counts")),
        "actions": crawl.get("actions") or None,  # (recorded by the explorer: attempted / blocked / skipped ...)
        "overall_accuracy_percent": None,  # only a known-truth manifest can measure correctness; never invent it
    }
    if registry:
        out["registry"] = registry.get("counts")
    if not truth:
        out["note"] = ("Run-local counts only. No known-truth manifest was supplied, so overall accuracy "
                       "is not measured.")
        return out

    by_slug = {p.get("slug"): _path(p) for p in app_map}
    seen = [_path(p) for p in app_map if not p.get("error")]
    pages = {"known": len(truth["pages"]), "found": [], "missing": []}
    for k in truth["pages"]:
        hit = any(_matches(k["path"], s) for s in seen)
        pages["found" if hit else "missing"].append(k["path"] + ("" if hit or not k.get("how") else f"  ({k['how']})"))
    perm = [_path(x["url"]) for x in crawl.get("needs_permission", [])]
    pages["inaccessible_classified"] = {i["path"]: any(_matches(i["path"], x) for x in perm)
                                        for i in truth.get("inaccessible", [])}

    rows = []
    for f in truth["features"]:
        here = [p for p in app_map if _matches(f["page"], _path(p))]
        here_paths = {_path(p) for p in here}
        detected = any(re.search(f["detect"], _evidence(p), re.I) for p in here)
        mine = [c for c in cases if re.search(f["test"], _case_text(c), re.I)
                and (f.get("anywhere") or _case_paths(c, by_slug) & here_paths)]
        ran = [c for c in mine if c.get("execution_status") in RAN]
        verified = [c for c in ran if c.get("execution_status") == "Passed" and _verifies(c)]
        failed = [c for c in ran if c.get("execution_status") == "Failed"]
        expect = f.get("expect", "verified")
        if expect == "unsupported":  # (a closed shadow root: reported as unsupported - never claimed as tested)
            correct = any(re.search(f["detect"], json.dumps(p.get("unsupported") or []), re.I) for p in here) \
                and not verified
        elif expect == "blocked":
            correct = any(c.get("execution_status") == "Blocked" for c in mine)
        elif expect == "needs_login":
            correct = not verified and any(c.get("execution_status") == "Skipped" and LOGIN_NEEDED.search(
                f"{c.get('actual_result')} {c.get('skip_reason')}") for c in mine)
        elif bugs and f.get("bug"):  # the planted bug was caught: a failure that says what THIS bug does (its
            sign = (truth.get("bugs") or {}).get(f["bug"])  # signature) - an unrelated failure is no catch (R0-c)
            sign = re.compile(sign["signature"], re.I) if isinstance(sign, dict) and sign.get("signature") else None
            correct = any(sign.search(c.get("actual_result") or "") for c in failed) if sign else bool(failed)
        elif bugs:  # (with bugs planted, a large case also fails because of a bug elsewhere: judged on the clean run)
            correct = None
        else:
            correct = bool(verified) and not failed
        rows.append({"id": f["id"], "expect": "catch bug" if bugs and f.get("bug") else expect, "detected": detected,
                     "tested": bool(ran), "verified": bool(verified), "correct": correct,
                     "statuses": sorted({str(c.get("execution_status")) for c in mine}),
                     "cases": [c.get("tc_id") for c in mine]})
    n = len(rows)
    judged = [r for r in rows if r["correct"] is not None]
    out["truth"] = {
        "pages": pages,
        "features": {"known": n, "detected": sum(r["detected"] for r in rows), "tested": sum(r["tested"] for r in rows),
                     "verified": sum(r["verified"] for r in rows), "judged": len(judged),
                     "correct": sum(bool(r["correct"]) for r in judged), "rows": rows},
    }
    planted: dict[str, list] = {}
    for f in truth["features"]:
        if f.get("bug"):
            planted.setdefault(f["bug"], []).append(f["id"])
    # a failure is explained by a planted bug when it says what that bug does (its signature)
    signs = [re.compile(b["signature"], re.I) for b in truth.get("bugs", {}).values() if isinstance(b, dict)]
    explained = lambda c: bugs and any(s.search(c.get("actual_result") or "") for s in signs)  # noqa: E731
    if bugs:
        row = {r["id"]: r for r in rows}
        caught = sorted(b for b, fids in planted.items() if any(row[f]["correct"] for f in fids))
        out["truth"]["bugs"] = {
            "planted": len(planted), "caught": caught,
            "false_pass": sorted(b for b, fids in planted.items()
                                 if b not in caught and any(row[f]["verified"] for f in fids)),
            "not_tested": sorted(b for b, fids in planted.items()
                                 if b not in caught and not any(row[f]["verified"] for f in fids)),
        }
    # a failed case whose finding is a QUESTION (a rule between fields not kept, a control that did nothing) is asked,
    # not claimed as a bug: listed apart, never a false alarm
    failures = _read(run_dir / "failures.json", [])
    asked = {f.get("tc_id") for f in failures if f.get("category") in ("rule_violation", "suspect")}
    alarms = [c for c in cases if c.get("execution_status") == "Failed" and not explained(c)
              and c.get("tc_id") not in asked]
    out["truth"]["false_alarms"] = [{"tc_id": c.get("tc_id"), "title": c.get("title"),
                                     "why": (c.get("actual_result") or "")[:200]} for c in alarms]
    out["truth"]["questions"] = [{"tc_id": c.get("tc_id"), "title": c.get("title"),
                                  "why": (c.get("actual_result") or "")[:200]}
                                 for c in cases if c.get("tc_id") in asked and c.get("execution_status") == "Failed"]
    if truth.get("frames"):  # embedded frames: found (testable) and their controls tested
        frames = [dict(fr, page=_path(p)) for p in app_map for fr in p.get("frames") or []]
        text = " ".join(_case_text(c) for c in cases if c.get("execution_status") in RAN)
        rows_f = []
        for k in truth["frames"]:
            fr = next((x for x in frames if _matches(k["page"], x["page"]) and str(x.get("name", "")).lower()
                       == k["name"].lower() and x.get("status") == "testable"), None)
            controls = [x for p in app_map for x in p.get("buttons", []) + p.get("inputs", [])
                        if fr and x.get("frame_path") == fr["path"]]
            names = [(x.get("text") or x.get("label") or "").strip().lower() for x in controls]
            rows_f.append({"frame": k["name"], "found": bool(fr), "depth_ok": bool(fr) and len(fr["path"]) == k["depth"],
                           "tested": any(n and n in text for n in names)})
        out["truth"]["frames"] = {"known": len(rows_f), "found": sum(r["found"] for r in rows_f),
                                  "tested": sum(r["tested"] for r in rows_f), "rows": rows_f}
    if truth.get("states"):  # (R0-c) application states: seen in what the agent recorded on the state's page
        rows_s = []
        for s in truth["states"]:
            here = [p for p in app_map if not s.get("page") or _matches(s["page"], _path(p))]
            rows_s.append({"id": s["id"], "found": any(re.search(s["detect"], _evidence(p), re.I) for p in here)})
        out["truth"]["states"] = {"known": len(rows_s), "found": sum(r["found"] for r in rows_s),
                                  "recall": _share(sum(r["found"] for r in rows_s), len(rows_s)), "rows": rows_s}
    if truth.get("workflows"):  # (R0-c) a workflow is complete when every step feature was verified
        by_id = {r["id"]: r for r in rows}
        rows_w = []
        for w in truth["workflows"]:
            steps = [by_id[f] for f in w["steps"] if f in by_id]
            rows_w.append({"id": w["id"], "steps": len(w["steps"]),
                           "reached": sum(1 for r in steps if r["tested"]),
                           "completed": bool(steps) and len(steps) == len(w["steps"]) and all(r["verified"] for r in steps)})
        done = sum(r["completed"] for r in rows_w)
        out["truth"]["workflows"] = {"known": len(rows_w), "completed": done,
                                     "completion": _share(done, len(rows_w)) if not bugs else None, "rows": rows_w}
    if visited is not None:
        out["truth"]["never_requested_but_done"] = [r for r in truth.get("never", []) if r in visited]
    return out


SCRIPT_CATEGORIES = ("test_defect", "locator", "test_mistake")  # (the generated test was wrong, not the website)


def _share(part, whole):
    return round(part / whole, 3) if whole else None


def run_quality(run_dir) -> dict:
    """(R0-c) Script validity and coverage honesty of one run, from its own files (no truth needed)."""
    run_dir = Path(run_dir)
    cases = _read(run_dir / "test_cases.json", [])
    failures = _read(run_dir / "failures.json", [])
    crawl = _read(run_dir / "crawl.json", {})
    app_map = _read(run_dir / "app_map.json", [])
    summary = _read(run_dir / "summary.json", {})
    executed = sum(1 for c in cases if c.get("execution_status") in ("Passed", "Failed", "Flaky", "Inconclusive"))
    cats = Counter(f.get("category") for f in failures)
    script = sum(cats.get(c, 0) for c in SCRIPT_CATEGORIES)
    from .report_clarity import pages_coverage
    truth_pages = pages_coverage(crawl, app_map)
    reported = summary.get("pages_discovered")
    return {
        "script_validity": {"executed": executed, "failed_for_script_reasons": script,
                            "rate": _share(script, executed), "categories": dict(cats)},
        "coverage_honesty": {"reported_discovered": reported, "crawl_discovered": truth_pages["discovered"],
                             "sampled_out": truth_pages["sampled_out"],
                             "exact": reported is not None and reported == truth_pages["discovered"],
                             "limits_block": bool(summary.get("run_limits"))},
    }


def gates(result: dict) -> dict:
    """(R0-c / H7) The gate measures of one benchmark result (clean + buggy runs of one site, one mode).
    None = not measurable on this site / in this mode (said, never invented)."""
    clean, buggy = result.get("clean") or {}, result.get("buggy") or {}
    ct, bt = clean.get("truth") or {}, buggy.get("truth") or {}
    f = ct.get("features") or {}
    out = {
        "feature_recall": _share(f.get("detected", 0), f.get("known", 0)),
        "features_verified": _share(f.get("verified", 0), f.get("known", 0)),
        "feature_correctness": _share(f.get("correct", 0), f.get("judged", 0)),
        "page_recall": _share(len((ct.get("pages") or {}).get("found") or []), (ct.get("pages") or {}).get("known", 0)),
        "state_recall": (ct.get("states") or {}).get("recall"),
        "workflow_completion": (ct.get("workflows") or {}).get("completion"),
        "false_defects": len(ct.get("false_alarms") or []) if ct else None,
        "scenario_contradictions": _share(len(ct.get("false_alarms") or []),
                                          (clean.get("run_quality") or {}).get("script_validity", {}).get("executed", 0)),
        "script_invalid_rate": ((clean.get("run_quality") or {}).get("script_validity") or {}).get("rate"),
        "coverage_honesty_exact": ((clean.get("run_quality") or {}).get("coverage_honesty") or {}).get("exact"),
        "planted_bug_recall": None, "false_passes": None, "assertion_correctness": None,
        "healing_accuracy": None,  # (needs seeded locator breaks: not part of the Phase 1 benchmark - see the audit)
        "execution_seconds": clean.get("execution_seconds"),
        "ai_cost_usd": (clean.get("cost") or {}).get("cost_usd"),
    }
    b = bt.get("bugs")
    if b:
        out["planted_bug_recall"] = _share(len(b["caught"]), b["planted"])
        out["false_passes"] = len(b["false_pass"])
        clean_rows = {r["id"]: r for r in f.get("rows") or []}
        bug_rows = [r for r in (bt.get("features") or {}).get("rows") or [] if r["expect"] == "catch bug"]
        held = [r for r in bug_rows if clean_rows.get(r["id"], {}).get("verified") and r["correct"]]
        out["assertion_correctness"] = _share(len(held), len(bug_rows))
    return out


# (R0-c) the direction of each gate: higher is better, lower is better, or a time / cost ratio to the baseline
HIGHER = ("feature_recall", "features_verified", "feature_correctness", "page_recall", "state_recall",
          "workflow_completion", "planted_bug_recall", "assertion_correctness", "healing_accuracy")
LOWER = ("false_defects", "scenario_contradictions", "script_invalid_rate", "false_passes")
RATIO = {"execution_seconds": 1.2, "ai_cost_usd": 1.0}


def compare(baseline: dict, current: dict, tolerance: float = 0.0, skip=()) -> list[str]:
    """Gate regressions of current against baseline ({site: gates}); [] = no gate dropped. A gate the baseline did
    not measure (None) is not judged; coverage honesty must stay exact. `skip` names gates not judged here (e.g.
    execution_seconds on other hardware than the baseline's) - said by the caller, never silent."""
    problems = []
    for site, base in sorted(baseline.items()):
        base = {k: v for k, v in base.items() if k not in skip}
        now = current.get(site)
        if now is None:
            continue
        for key in HIGHER:
            if base.get(key) is not None and (now.get(key) is None or now[key] < base[key] - tolerance):
                problems.append(f"{site}: {key} fell from {base[key]} to {now.get(key)}")
        for key in LOWER:
            if base.get(key) is not None and (now.get(key) is None or now[key] > base[key] + tolerance):
                problems.append(f"{site}: {key} rose from {base[key]} to {now.get(key)}")
        for key, factor in RATIO.items():  # (a $0 baseline is judged too: new AI spend there is a regression)
            slack = 0.01 if key == "ai_cost_usd" else 0
            if base.get(key) is not None and now.get(key) is not None and now[key] > base[key] * factor + slack:
                problems.append(f"{site}: {key} {now[key]} is over {factor} x the baseline {base[key]}")
        if base.get("coverage_honesty_exact") and not now.get("coverage_honesty_exact"):
            problems.append(f"{site}: coverage honesty is no longer exact")
    return problems


def summary_line(m: dict) -> str:
    t = m.get("truth")
    if not t:
        return f"{m['pages']['discovered']} pages, {m['test_cases']['planned']} test cases"
    f, p = t["features"], t["pages"]
    s = (f"pages {len(p['found'])}/{p['known']} · features detected {f['detected']}/{f['known']} · tested "
         f"{f['tested']}/{f['known']} · verified {f['verified']}/{f['known']} · correct {f['correct']}/{f['judged']} · "
         f"false alarms {len(t['false_alarms'])}")
    if "bugs" in t:
        b = t["bugs"]
        s += f" · bugs caught {len(b['caught'])}/{b['planted']} (false passes: {len(b['false_pass'])})"
    if t.get("frames"):
        s += f" · frames found {t['frames']['found']}/{t['frames']['known']}, tested {t['frames']['tested']}"
    if t.get("questions"):
        s += f" · questions {len(t['questions'])}"
    return s


def write_report(path: Path, payload: dict) -> bool:
    """Write the accuracy numbers. A linked file or folder is left untouched."""
    path = Path(path)
    from .finalization import folder_is_linked
    if is_link(path) or folder_is_linked(path.parent):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return True


def load_truth(path: str | Path) -> dict:
    """The known-truth manifest. A link is not this run's practice website."""
    path = Path(path)
    from .finalization import folder_is_linked
    if folder_is_linked(path):
        raise ValueError("The known-truth file is a link.")
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser(description="Accuracy of a finished test run")
    ap.add_argument("run_dir")
    ap.add_argument("--truth", help="known-truth manifest (JSON) of a practice website")
    ap.add_argument("--bugs", action="store_true", help="the website had its planted bugs switched on")
    ap.add_argument("--out", help="write the numbers to this JSON file (else they are printed)")
    a = ap.parse_args()
    truth = load_truth(a.truth) if a.truth else None
    m = measure(a.run_dir, truth, a.bugs)
    if a.out and not write_report(Path(a.out), m):
        raise ValueError("The accuracy file is a link.")
    if not a.out:
        print(json.dumps(m, indent=2))
    print(summary_line(m))


if __name__ == "__main__":
    main()
