"""Lab performance metrics of one opened page, read from the browser's own performance APIs.

  navigation   Navigation Timing (level 2): time to first byte, DOMContentLoaded, load event (ms from navigation start)
  lcp          Largest Contentful Paint: the last 'largest-contentful-paint' entry seen so far (ms)
  cls          Cumulative Layout Shift: the sum of 'layout-shift' values without recent user input (unitless)
  resources    how many resources loaded, their transfer size, the slowest ones (a resource slower than the
               slow_resource_ms budget is a finding, named with its page)

Each metric is reported ONLY when the browser exposes it (PerformanceObserver.supportedEntryTypes). A metric the browser
does not expose, or that was not produced yet, is listed under "unavailable" - never replaced by another number (a load
time is never called an LCP). These are lab measurements of one visit by the tester, not real-user monitoring.
"""
from __future__ import annotations

import statistics

# buffered observers return the entries recorded since the navigation, so no script is needed before the page opens
COLLECT_JS = r"""() => new Promise((resolve) => {
  const out = {supported: [], unavailable: [], measurement: 'lab'};
  const types = (window.PerformanceObserver && PerformanceObserver.supportedEntryTypes) || [];
  out.supported = Array.from(types);
  const nav = (performance.getEntriesByType && performance.getEntriesByType('navigation')[0]) || null;
  if (nav) {
    const r = (v) => (v > 0 ? Math.round(v) : null);
    out.navigation = {ttfb_ms: r(nav.responseStart), dom_content_loaded_ms: r(nav.domContentLoadedEventEnd),
                      load_ms: r(nav.loadEventEnd), transfer_bytes: nav.transferSize || 0};
  } else { out.unavailable.push('navigation'); }
  const res = (performance.getEntriesByType && performance.getEntriesByType('resource')) || [];
  const slow = res.map((e) => ({url: String(e.name).slice(0, 200), ms: Math.round(e.duration)}))
                  .sort((a, b) => b.ms - a.ms).slice(0, 5);
  out.resources = {count: res.length, transfer_bytes: res.reduce((s, e) => s + (e.transferSize || 0), 0), slowest: slow};
  const pending = [];
  const watch = (type, fn) => {
    if (!types.includes(type)) { out.unavailable.push(type); return; }
    pending.push(new Promise((done) => {
      try {
        const po = new PerformanceObserver((list) => { fn(list.getEntries()); });
        po.observe({type, buffered: true});
        setTimeout(() => { try { fn(po.takeRecords()); po.disconnect(); } catch (e) {} done(); }, 50);
      } catch (e) { out.unavailable.push(type); done(); }
    }));
  };
  let lcp = null, cls = null;
  watch('largest-contentful-paint', (es) => { for (const e of es) lcp = Math.round(e.renderTime || e.loadTime || e.startTime); });
  watch('layout-shift', (es) => { for (const e of es) if (!e.hadRecentInput) cls = (cls || 0) + e.value; });
  Promise.all(pending).then(() => {
    if (types.includes('largest-contentful-paint')) {
      if (lcp === null) out.unavailable.push('largest-contentful-paint (no entry yet)'); else out.lcp_ms = lcp;
    }
    if (types.includes('layout-shift')) out.cls = Math.round((cls || 0) * 10000) / 10000;
    resolve(out);
  });
})"""


def collect(page) -> dict | None:
    """The metrics of the page as it is now; None when the page could not be read (closed, navigating)."""
    try:
        data = page.evaluate(COLLECT_JS)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def summarize(pages: list[dict], slow_ms: float = 3000) -> dict | None:
    """One lab summary of the discovered pages (their 'perf' and 'load_time_ms'). Medians of what was MEASURED; a metric
    no page measured is listed as unavailable with the reason, never filled from another metric."""
    nav = {"ttfb_ms": [], "dom_content_loaded_ms": [], "load_ms": []}
    lcp, cls, tool_ms = [], [], []
    unavailable: set[str] = set()
    slow: list[dict] = []
    resources_seen = False
    failed = 0
    failed_examples: list[dict] = []
    for p in pages or []:
        for f in p.get("failed_requests") or []:  # (the crawler's own record of requests that failed on the page)
            failed += 1
            if len(failed_examples) < 10:
                failed_examples.append({"page": p.get("url"), "url": str(f.get("url", ""))[:200],
                                        "error": str(f.get("error", ""))[:120]})
        try:
            if p.get("load_time_ms") is not None and float(p["load_time_ms"]) >= 0:
                tool_ms.append(float(p["load_time_ms"]))
        except (TypeError, ValueError):
            pass
        perf = p.get("perf")
        if not isinstance(perf, dict):
            continue
        for k, v in (perf.get("navigation") or {}).items():
            if k in nav and isinstance(v, (int, float)) and v > 0:
                nav[k].append(float(v))
        if isinstance(perf.get("lcp_ms"), (int, float)):
            lcp.append(float(perf["lcp_ms"]))
        if isinstance(perf.get("cls"), (int, float)):
            cls.append(float(perf["cls"]))
        unavailable.update(str(u) for u in perf.get("unavailable") or [])
        if isinstance(perf.get("resources"), dict):
            resources_seen = True
        for r in (perf.get("resources") or {}).get("slowest") or []:
            if isinstance(r.get("ms"), (int, float)) and r["ms"] > slow_ms:
                slow.append({"url": r.get("url"), "ms": r["ms"], "page": p.get("url")})
    if not (tool_ms or lcp or cls or any(nav.values())):
        return None
    out: dict = {"measurement": "lab", "samples": len(tool_ms) or max(len(v) for v in nav.values())}
    for k, vals in nav.items():
        if vals:
            out[k] = statistics.median(vals)
    if tool_ms:
        out["page_open_ms"] = statistics.median(tool_ms)  # (the tester's own clock around opening the page)
        out["page_open_max_ms"] = max(tool_ms)
    if lcp:
        out["largest_contentful_paint_ms"] = statistics.median(lcp)
    if cls:
        out["cumulative_layout_shift"] = max(cls)  # (the worst page)
    missing = []
    if not lcp:
        missing.append("largest_contentful_paint_ms")
    if not cls:
        missing.append("cumulative_layout_shift")
    for k, vals in nav.items():
        if not vals:
            missing.append(k)
    out["unavailable"] = dict.fromkeys(missing, "not measured (the browser did not expose it on any page)")
    if unavailable:
        out["browser_unsupported"] = sorted(unavailable)
    if resources_seen:  # (only a browser that listed its resources says none was slow)
        out["slow_resource_threshold_ms"] = slow_ms
        out["slow_resources"] = sorted(slow, key=lambda r: -r["ms"])[:10]
    out["failed_requests"] = failed
    if failed_examples:
        out["failed_request_examples"] = failed_examples
    return out


def summarize_interactions(results: list[dict]) -> dict | None:
    """Interaction latency of the run (lab, INP-style) from the tests' own clicks and key presses (conftest records
    each test's worst interaction from the browser's Event Timing entries). None when no test recorded anything.

    interaction_latency_ms     the worst interaction of all tests (the run made few interactions per page, so the
                               worst one is reported, not a percentile)
    tests_measured             tests with a measurement (complete, or a lower bound: tests_incomplete)
    tests_unsupported          their browser exposes no Event Timing
    tests_not_collected        they clicked, but the browser's report of it could not be collected
    tests_without_interaction  they made no click or key press
    slowest                    the 10 slowest tests' worst interactions (test, event, page path, ms)
    Not real-user INP: synthetic input from the tester's own browser, one run. 'Every interaction under 16 ms' is
    said only when every measured test was complete - a missing report never reads as fast."""
    counts = {"measured": 0, "unsupported": 0, "not_collected": 0, "no_interaction": 0, "incomplete": 0}
    rows, fast = [], 0
    for r in results or []:
        inter = r.get("interaction")
        if not isinstance(inter, dict):
            continue
        if not inter.get("measured"):
            reason = inter.get("reason") or "unsupported"  # (older results: only the unsupported case existed)
            counts[reason if reason in ("unsupported", "not_collected", "no_interaction") else "not_collected"] += 1
            continue
        counts["measured"] += 1
        if inter.get("complete") is False:
            counts["incomplete"] += 1
        if isinstance(inter.get("worst_ms"), (int, float)):
            rows.append({"test": r.get("test"), "event": inter.get("worst_event"), "page": inter.get("worst_page"),
                         "ms": float(inter["worst_ms"]), "interactions": inter.get("interactions")})
        elif inter.get("fast") and inter.get("complete") is not False:
            fast += 1
    if not any(counts.values()):
        return None
    out: dict = {"measurement": "lab", "tests_measured": counts["measured"], "tests_unsupported": counts["unsupported"],
                 "tests_not_collected": counts["not_collected"], "tests_without_interaction": counts["no_interaction"],
                 "tests_incomplete": counts["incomplete"]}
    if rows:
        rows.sort(key=lambda x: -x["ms"])
        out["interaction_latency_ms"] = rows[0]["ms"]
        out["slowest"] = rows[:10]
        if counts["incomplete"] or counts["not_collected"]:
            out["note"] = ("a lower bound: some interactions were on pages left before the browser reported them, "
                           "or could not be collected")
    elif fast and not counts["incomplete"] and not counts["not_collected"]:
        out["note"] = "every measured interaction took under 16 ms (the browser's smallest reported duration)"
    elif counts["measured"] or counts["not_collected"]:
        out["note"] = "not measured: the browser's report of the tests' interactions could not be collected"
    else:
        out["note"] = "not measured (no test made an interaction in a browser that exposes Event Timing)"
    return out
