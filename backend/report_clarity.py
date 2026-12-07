"""Honest report labels: keep PASS / FAIL / BLOCKED / SKIPPED / NOT TESTED / INCONCLUSIVE separate,
and surface coverage limits without inventing site-wide accuracy percentages.
"""
from __future__ import annotations

CLARITY_STATUSES = ("PASS", "FAIL", "BLOCKED", "SKIPPED", "NOT TESTED", "INCONCLUSIVE")

# Designed test-case execution_status -> clarity bucket (Flaky counts under FAIL: it failed at least once).
CASE_TO_CLARITY = {
    "Passed": "PASS",
    "Failed": "FAIL",
    "Flaky": "FAIL",
    "Blocked": "BLOCKED",
    "Skipped": "SKIPPED",
    "Not run": "NOT TESTED",
    "Pending": "NOT TESTED",
    "Inconclusive": "INCONCLUSIVE",
}

# Feature registry status -> clarity bucket.
FEATURE_TO_CLARITY = {
    "verified": "PASS",
    "failed": "FAIL",
    "blocked": "BLOCKED",
    "skipped": "SKIPPED",
    "inconclusive": "INCONCLUSIVE",
    "smoke": "PASS",  # passed, but only a weak check - still not FAIL / NOT TESTED
    "suspect": "INCONCLUSIVE",
    "rule_violation": "INCONCLUSIVE",
    "needs_login": "NOT TESTED",
    "clicked_only": "NOT TESTED",
    "test_generated": "NOT TESTED",
    "unresolved": "NOT TESTED",
}


def _empty_counts() -> dict[str, int]:
    return dict.fromkeys(CLARITY_STATUSES, 0)


def case_status_counts(test_cases: dict | None = None, cases: list[dict] | None = None) -> dict:
    """Clarity counts for designed test cases. Prefer the metrics test_cases dict when available."""
    out = _empty_counts()
    flaky = 0
    if test_cases is not None:
        out["PASS"] = int(test_cases.get("passed") or 0)
        flaky = int(test_cases.get("flaky") or 0)
        out["FAIL"] = int(test_cases.get("failed") or 0) + flaky
        out["BLOCKED"] = int(test_cases.get("blocked") or 0)
        out["SKIPPED"] = int(test_cases.get("skipped") or 0)
        out["NOT TESTED"] = int(test_cases.get("not_run") or 0) + int(test_cases.get("pending") or 0)
        out["INCONCLUSIVE"] = int(test_cases.get("inconclusive") or 0)
        planned = int(test_cases.get("planned") or sum(out.values()))
    else:
        for c in cases or []:
            label = CASE_TO_CLARITY.get(c.get("execution_status") or "Not run", "NOT TESTED")
            out[label] = out.get(label, 0) + 1
            if c.get("execution_status") == "Flaky":
                flaky += 1
        planned = len(cases or [])
    return {
        **out,
        "planned": planned,
        "flaky_included_in_FAIL": flaky,
        "labels": list(CLARITY_STATUSES),
        "note": "PASS/FAIL/BLOCKED/SKIPPED/NOT TESTED/INCONCLUSIVE are counted separately; Flaky is included in FAIL.",
    }


def _feature_counts_dict(feature_counts: dict | None) -> dict:
    """Accept registry counts ({pages, features}), a features-counts dict, or a features map."""
    feature_counts = feature_counts or {}
    if isinstance(feature_counts.get("features"), dict) and (
            "discovered" in feature_counts["features"] or "verified" in feature_counts["features"]):
        return feature_counts["features"]
    return feature_counts


def feature_status_counts(features: dict | None) -> dict:
    """Clarity counts for registered features (registry counts or a features map)."""
    out = _empty_counts()
    features = _feature_counts_dict(features)
    if features and ("discovered" in features
                     or any(k in features for k in ("verified", "failed", "blocked", "unresolved"))):
        mapping = (
            ("verified", "PASS"), ("smoke", "PASS"), ("failed", "FAIL"), ("blocked", "BLOCKED"),
            ("skipped", "SKIPPED"), ("inconclusive", "INCONCLUSIVE"), ("suspect", "INCONCLUSIVE"),
            ("rule_violation", "INCONCLUSIVE"), ("needs_login", "NOT TESTED"), ("clicked_only", "NOT TESTED"),
            ("test_generated", "NOT TESTED"), ("unresolved", "NOT TESTED"),
        )
        for key, label in mapping:
            out[label] += int(features.get(key) or 0)
        discovered = int(features.get("discovered") or sum(out.values()))
    else:
        for feat in features.values() if isinstance(features, dict) else []:
            if not isinstance(feat, dict):
                continue
            label = FEATURE_TO_CLARITY.get(feat.get("status") or "unresolved", "NOT TESTED")
            out[label] = out.get(label, 0) + 1
        discovered = sum(out.values())
    return {
        **out,
        "discovered": discovered,
        "labels": list(CLARITY_STATUSES),
        "note": "Feature PASS includes smoke-only results. The verified count measures functional verification.",
    }


def sampled_out(crawl: dict | None) -> dict:
    """(R0-b) Found addresses that sampling left out: {'total', 'listing', 'pattern'}. A crawl.json written before
    R0-b has no 'sampled_out': it is rebuilt from its skipped list (listing items) and its pattern count."""
    crawl = crawl or {}
    out = crawl.get("sampled_out")
    if isinstance(out, dict):
        return {k: int(out.get(k) or 0) for k in ("total", "listing", "pattern")}
    from .swarm import sampling_kind
    listing = sum(1 for row in crawl.get("skipped") or [] if sampling_kind((row or {}).get("reason")) == "listing")
    pattern = int(crawl.get("sampled") or 0)
    return {"total": listing + pattern, "listing": listing, "pattern": pattern}


def pages_coverage(crawl: dict | None, app_map: list | None = None) -> dict:
    """Pages discovered / visited / not visited / left by sampling - never one mixed 'site coverage %'.
    (R0-b) discovered counts the pages sampling left out: 3 of 9 listed items opened reads 3 / 9, not 3 / 3."""
    crawl = crawl or {}
    visited = len(app_map) if app_map is not None else int(crawl.get("visited") or 0)
    not_visited = int(crawl.get("not_visited_count") or 0)
    left = sampled_out(crawl)
    discovered = visited + not_visited + left["total"]
    return {
        "discovered": discovered,
        "visited": visited,
        "not_visited": not_visited,
        "sampled_out": left["total"],
        "sampled_out_listing": left["listing"],
        "sampled_out_pattern": left["pattern"],
        "limit_reached": bool(crawl.get("limit_reached")),
        "time_limit_reached": bool(crawl.get("time_limit_reached")),
        "sampled": int(crawl.get("sampled") or 0),
        "note": "Visited pages are not proof that every feature or workflow on those pages was tested.",
    }


def coverage_limitations(*, crawl: dict | None = None, limits: list[dict] | None = None,
                         incomplete: bool = False, discovery_only: bool = False,
                         feature_counts: dict | None = None) -> dict:
    """When crawl/time limits leave work undone, say so plainly. Never invent a complete-site claim."""
    crawl = crawl or {}
    limits = limits or []
    exploration = crawl.get("exploration") or {}
    actions = crawl.get("actions") or {}
    pages = pages_coverage(crawl)
    feats = feature_status_counts(feature_counts)
    not_tested_features = (feats.get("NOT TESTED", 0) + feats.get("BLOCKED", 0) + feats.get("SKIPPED", 0)
                           + feats.get("INCONCLUSIVE", 0))
    not_tried_limit = int(actions.get("not_tried_limit") or 0)
    actions_limited = bool(not_tried_limit or exploration.get("actions_limited"))
    partial = bool(
        discovery_only or incomplete or limits or pages["not_visited"] > 0 or pages["sampled_out"] > 0
        or pages.get("limit_reached") or pages.get("time_limit_reached")
        or actions_limited
        or exploration.get("status") == "partial"
        or not exploration.get("within_selected_scope", pages["not_visited"] == 0)
    )
    denom_note = ("Denominators stay separate: visited URLs ≠ route patterns ≠ controls ≠ interaction checks ≠ "
                  "registry features ≠ business workflows; PASS/FAIL/BLOCKED/SKIPPED/NOT TESTED/INCONCLUSIVE "
                  "and case vs single-test counts are never mixed into one accuracy %.")
    if discovery_only:
        statement = ("Discovery only: pages and components were observed, but functionality was not tested. "
                     "A separate test run is required for PASS/FAIL evidence.")
    elif incomplete:
        statement = ("This run did not finish. What was not reached is not tested and is not counted as passed. "
                     "Insufficient Evidence — do not treat missing results as zero bugs.")
    elif partial:
        bits = []
        if pages["not_visited"] > 0:
            bits.append(f"{pages['not_visited']} discovered URL(s) were not visited")
        if pages["sampled_out"] > 0:
            bits.append(f"{pages['sampled_out']} discovered page(s) were left out by sampling")
        if pages.get("limit_reached"):
            bits.append("page/crawl limit reached")
        if pages.get("time_limit_reached"):
            bits.append("crawl time limit reached")
        if not_tried_limit:
            bits.append(f"{not_tried_limit} control interaction(s) not tried (per-page limit)")
        if limits:
            bits.append(f"{len(limits)} run limit(s) shortened execution")
        statement = ("Coverage is incomplete / exploration is partial: "
                     + ("; ".join(bits) if bits else "limits or pending work remain")
                     + ". This report does not claim exhaustive reachability of the site or app.")
    else:
        statement = (exploration.get("statement")
                     or "Discovered routes were processed within the selected scope and exploration budgets "
                        "(not a claim that every control, feature or business workflow was tested).")
    limitation = (exploration.get("limitation")
                  or ("Route / URL discovery is not proof that every control, interaction check, "
                      "registry feature or business workflow was tested. " + denom_note))
    if denom_note not in limitation:
        limitation = limitation.rstrip(".") + ". " + denom_note
    return {
        "partial": partial,
        "claims_complete_product_coverage": False,
        "discovery_only": bool(discovery_only),
        "incomplete": bool(incomplete),
        "pages": pages,
        "features_not_pass": not_tested_features,
        "actions_not_tried_limit": not_tried_limit,
        "limits_hit": [{"id": x.get("id"), "limit": x.get("limit")} for x in limits],
        "exploration_status": exploration.get("status") or ("partial" if partial else "routes_processed"),
        "statement": statement,
        "limitation": limitation,
        "denominators": denom_note,
    }


def build(*, crawl: dict | None = None, app_map: list | None = None, limits: list[dict] | None = None,
          incomplete: bool = False, discovery_only: bool = False, test_cases: dict | None = None,
          cases: list[dict] | None = None, feature_counts: dict | None = None) -> dict:
    """One additive clarity block for summary.json / discovery summary / HTML."""
    return {
        "result_status_counts": case_status_counts(test_cases, cases),
        "feature_status_counts": feature_status_counts(feature_counts),
        "pages_coverage": pages_coverage(crawl, app_map),
        "coverage_limitations": coverage_limitations(
            crawl=crawl, limits=limits, incomplete=incomplete, discovery_only=discovery_only,
            feature_counts=feature_counts),
    }


# (R0-b) One "Limits of this run" block: every limit the run had, its value, whether it was reached and what it left.
LIMIT_ROWS = (
    # key in the effective configuration, label, setting name
    ("max_pages", "Pages", "MAX_PAGES (0 = until exhausted within HARD_PAGE_CAP)"),
    ("max_depth", "Link depth", "MAX_DEPTH (0 = no limit)"),
    ("max_actions_per_page", "Actions per page", "MAX_INTERACTIONS_PER_PAGE"),
    ("crawl_time_limit_min", "Discovery time (min)", "CRAWL_TIME_LIMIT_MIN"),
    ("product_sample", "Items opened per listing", "SWARM_SAMPLE (0 = every item)"),
    ("pattern_samples", "Pages per address pattern", "PATTERN_SAMPLES (0 = every page)"),
    ("max_test_cases", "Test cases", "MAX_TEST_CASES"),
    ("run_time_limit_min", "Run time (min)", "RUN_TIME_LIMIT_MIN"),
    ("llm_budget_usd", "AI budget (USD)", "LLM_BUDGET_USD"),
)


def run_limits(crawl: dict | None, effective: dict | None, hit: list[dict] | None = None,
               cases_left_out: int = 0) -> list[dict]:
    """[{'key', 'limit', 'setting', 'value', 'reached', 'left'}] for every limit of the run, reached or not.
    effective = the values the worker loaded (effective_config.json); a value it did not record is '-'."""
    crawl, effective = crawl or {}, effective or {}
    hit_ids = {x.get("id") for x in hit or []}
    pages = pages_coverage(crawl)
    actions = crawl.get("actions") or {}
    left = {
        "max_pages": (bool(crawl.get("limit_reached")) and "page_limit" in hit_ids, pages["not_visited"],
                      "page(s) found but not visited"),
        "max_depth": (False, 0, ""),
        "max_actions_per_page": (int(actions.get("not_tried_limit") or 0) > 0, int(actions.get("not_tried_limit") or 0),
                                 "control action(s) not tried"),
        "crawl_time_limit_min": (bool(crawl.get("time_limit_reached")), pages["not_visited"] if crawl.get(
            "time_limit_reached") else 0, "page(s) not visited when time ran out"),
        "product_sample": (pages["sampled_out_listing"] > 0, pages["sampled_out_listing"],
                           "listed item(s) left by sampling"),
        "pattern_samples": (pages["sampled_out_pattern"] > 0, pages["sampled_out_pattern"],
                            "page(s) of an already-sampled address pattern or design"),
        "max_test_cases": (cases_left_out > 0 or "test_case_limit" in hit_ids, cases_left_out,
                           "designed test case(s) left out"),
        "run_time_limit_min": (bool(hit_ids & {"run_time", "run_time_limit", "time_limit"}), 0, ""),
        "llm_budget_usd": ("ai_budget" in hit_ids, 0, ""),
    }
    rows = []
    for key, label, setting in LIMIT_ROWS:
        reached, count, what = left[key]
        value = effective.get(key, "-")
        rows.append({"key": key, "limit": label, "setting": setting, "value": value, "reached": bool(reached),
                     "left": f"{count} {what}" if count else ""})
    return rows
