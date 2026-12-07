"""R0-a / R0-b: product sampling is visible and route coverage counts what sampling left out.

A listing of 9 items with a sample of 3 reads 3 / 9 (+6 left by sampling), never 3 / 3; every discovered page is in
exactly one bucket; one 'Limits of this run' block lists every limit, its loaded value, whether it was reached and
what it left out. No browser and no website: the crawl record is built by the same helpers discovery uses.
"""
from __future__ import annotations

import json
from pathlib import Path

from backend import report_clarity
from backend.agents import reporter
from backend.swarm import choose_listing, sampled_out, sampling_kind

ITEMS = [f"https://shop.test/item/{n}" for n in range(1, 10)]


def _crawl():
    chosen, left = choose_listing(ITEMS, 3)
    skipped = dict(left)
    skipped["https://shop.test/a/4"] = "more than 3 pages with the same address pattern (/a/*) - a sample was tested"
    skipped["https://shop.test/logout"] = "logging out is never tested"
    app_map = [{"url": u, "slug": f"p{i}"} for i, u in enumerate(chosen)]
    crawl = {"visited": 3, "not_visited_count": 0, "skipped": [{"url": u, "reason": r} for u, r in skipped.items()],
             "sampled": 1, "sampled_out": sampled_out(skipped, set(chosen), set()),
             "needs_permission": [], "visited_failed": 0}
    return chosen, app_map, crawl


def test_sampling_reasons_are_recognised_and_other_skips_are_not():
    _chosen, left = choose_listing(ITEMS, 3)
    assert {sampling_kind(r) for _u, r in left} == {"listing"}
    assert sampling_kind("the same page design as 3 tested pages of /p/ - a sample was tested") == "pattern"
    assert sampling_kind("logging out is never tested") == ""
    assert sampling_kind("checkout, payment and placing an order are never tested") == ""


def test_nine_items_sampled_three_reads_three_of_nine_plus_six_left_by_sampling(tmp_path: Path):
    chosen, app_map, crawl = _crawl()
    assert crawl["sampled_out"]["listing"] == 6 and crawl["sampled_out"]["pattern"] == 1
    pages = report_clarity.pages_coverage(crawl, app_map)
    assert (pages["visited"], pages["discovered"], pages["sampled_out"]) == (3, 10, 7)
    state = {"crawl": crawl, "app_map": app_map, "test_cases": [], "results": []}
    cov = reporter.coverage_summary(state, tmp_path)
    assert cov["routes"]["visited"] == 3 and cov["routes"]["found"] == 10 and cov["routes"]["sampled_out"] == 7
    part = cov["pages"]["partition"]
    assert part["adds_up"] and part["sampled_out"] == 7 and part["inspected_not_tested"] == 3
    # the limitation statement names the sampling: a sampled run is never 'complete'
    lim = report_clarity.coverage_limitations(crawl=crawl)
    assert lim["partial"] and "left out by sampling" in lim["statement"]


def test_a_crawl_written_before_r0b_is_rebuilt_from_its_skipped_list():
    _c, _a, crawl = _crawl()
    crawl.pop("sampled_out")
    assert report_clarity.sampled_out(crawl) == {"total": 7, "listing": 6, "pattern": 1}


def test_an_unsampled_run_keeps_its_old_denominator():
    crawl = {"visited": 4, "not_visited_count": 2, "skipped": [], "sampled": 0}
    assert report_clarity.pages_coverage(crawl)["discovered"] == 6


def test_limits_of_this_run_lists_every_limit_with_its_loaded_value():
    _c, _a, crawl = _crawl()
    crawl["actions"] = {"not_tried_limit": 5}
    effective = {"max_pages": 0, "product_sample": 3, "pattern_samples": 0, "max_actions_per_page": 15,
                 "max_test_cases": 300}
    rows = {r["key"]: r for r in report_clarity.run_limits(crawl, effective, [{"id": "ai_budget"}], cases_left_out=4)}
    assert [k for k, *_ in report_clarity.LIMIT_ROWS] == list(rows)
    assert rows["product_sample"]["value"] == 3 and rows["product_sample"]["reached"]
    assert rows["product_sample"]["left"].startswith("6 ")
    assert rows["pattern_samples"]["left"].startswith("1 ")
    assert rows["max_actions_per_page"]["reached"] and rows["max_test_cases"]["left"].startswith("4 ")
    assert rows["llm_budget_usd"]["reached"] and not rows["max_depth"]["reached"]
    assert rows["run_time_limit_min"]["value"] == "-"  # (not recorded: shown as unknown, never invented)
    json.dumps(rows)
