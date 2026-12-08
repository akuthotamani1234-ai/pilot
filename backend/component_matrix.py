"""R2-b: the component capability matrix of one run - every kind of component discovery identified, how well the
engine supports it, and every component it did not test with the reason, so nothing is silently left out.

Support levels (what the engine can do with a kind of component, from its code - not from this website):
  supported            found, acted on and checked like a person would
  partially supported  found and checked in part (the matrix says which part; a virtualized list: N of M items seen)
  unsupported          found, cannot be acted on through the page (canvas pixels, a closed shadow root)
Disclosed per run (counts, with reasons): inaccessible (a frame from another site, a page behind a login that was not
reached), safety-blocked (protected actions never clicked), sampled out (found, left out by the listing sample).

Nothing here knows a website: the rows come from the DOM inventory (page_inventory.py) and the crawl record."""
from __future__ import annotations

from collections import Counter

SUPPORTED = "supported"
PARTIAL = "partially supported"
UNSUPPORTED = "unsupported"

# kind -> (support level, what the engine does / does not do with it)
SUPPORT = {
    **dict.fromkeys(("button", "link", "text_input", "search_input", "number_input", "password_input", "checkbox", "radio", "dropdown", "dropdown_trigger", "form", "field_group", "switch", "option", "listbox", "menu", "menu_item", "navigation", "tab", "tabs", "tab_panel", "dialog", "accordion", "accordion_trigger", "disclosure", "pagination", "breadcrumbs", "card", "table", "alert", "status"), (SUPPORTED, "acted on and checked")),
    **dict.fromkeys(("heading", "image", "header", "footer", "main", "sidebar", "region", "progress"), (SUPPORTED, "read (structure / text)")),
    "date_picker": (PARTIAL, "a value is typed into the field; the calendar widget itself is not driven"),
    "slider": (PARTIAL, "moved with the keyboard; exact positions are not asserted"),
    "file_upload": (PARTIAL, "a generated test file is chosen only where writes are allowed; files are not inspected"),
    "data_grid": (PARTIAL, "rendered rows are read; rows outside the rendered window are not"),
    "web_component": (PARTIAL, "open shadow roots are read; closed ones cannot be"),
    "tree": (PARTIAL, "expanded items are read; collapsed branches are opened only within the action budget"),
    "tree_item": (PARTIAL, "as its tree"),
    "chart": (PARTIAL, "presence and labels only; plotted values are not checked"),
    "video": (PARTIAL, "presence and controls only; playback is not checked"),
    "audio": (PARTIAL, "presence and controls only; playback is not checked"),
    "tooltip": (PARTIAL, "read when shown on hover"),
    "custom_control": (PARTIAL, "clicked like a button; its own semantics are unknown"),
    "aria_component": (PARTIAL, "read by its role; no role-specific checks"),
    "virtualized_list": (PARTIAL, "only the rendered window of items is seen"),
    "canvas": (UNSUPPORTED, "canvas pixels expose no controls to the page"),
}
UNKNOWN = (PARTIAL, "an unrecognised kind: read, no kind-specific checks")


def build(app_map: list[dict] | None, crawl: dict | None = None) -> dict:
    """The matrix for one run: {"rows": [...], "disclosed": {...}, "totals": {...}}. Every kind found is a row."""
    pages = app_map or []
    crawl = crawl or {}
    found, page_count, examples = Counter(), Counter(), {}
    virtual = []
    closed_shadow = 0
    for page in pages:
        inv = page.get("component_inventory") if isinstance(page.get("component_inventory"), dict) else {}
        kinds_here = set()
        for row in inv.get("components") or []:
            kind = str(row.get("kind") or "unknown")
            if row.get("virtualized"):
                virtual.append({"page": page.get("url"), "name": row.get("name") or kind,
                                "seen": int(row.get("rendered_items") or 0),
                                "total": int(row.get("declared_items") or 0)})
                kind = "virtualized_list"
            found[kind] += 1
            kinds_here.add(kind)
            examples.setdefault(kind, page.get("url"))
            if kind == "web_component" and row.get("limitation"):
                closed_shadow += 1
        for kind in kinds_here:
            page_count[kind] += 1
    rows = []
    for kind, n in sorted(found.items(), key=lambda kv: (-kv[1], kv[0])):
        level, how = SUPPORT.get(kind, UNKNOWN)
        row = {"kind": kind, "found": n, "pages": page_count[kind], "support": level, "how": how,
               "example_page": examples.get(kind)}
        if kind == "virtualized_list":
            seen, total = sum(v["seen"] for v in virtual), sum(v["total"] for v in virtual)
            row["how"] = f"{PARTIAL}: {seen} of {total} items seen"
            row["lists"] = virtual[:20]
        if kind == "web_component" and closed_shadow:
            row["unsupported_part"] = f"{closed_shadow} opaque (closed shadow content cannot be confirmed)"
        rows.append(row)

    frames_out = sum(1 for p in pages for f in (p.get("frames") or []) if (f or {}).get("status") != "testable")
    actions = crawl.get("actions") or {}
    from .report_clarity import sampled_out
    sampled_n = sampled_out(crawl)["total"]
    lazy_pages = sum(1 for p in pages if p.get("lazy"))
    pager_pages = page_count.get("pagination", 0)
    disclosed = {
        "inaccessible": {"frames_not_inspected": frames_out,
                         "login_pages_not_reached": len(crawl.get("needs_login") or []),
                         "needs_permission": len(crawl.get("needs_permission") or [])},
        "safety_blocked": {"controls": int(actions.get("blocked") or 0),
                           "examples": [b.get("why") for b in (actions.get("blocked_list") or [])[:5]]},
        "sampled_out": {"addresses": sampled_n, "sample_per_listing": (crawl.get("swarm") or {}).get("sample")},
        "not_tried_limit": int(actions.get("not_tried_limit") or 0),
        "bounds": {"lazy_load_pages": lazy_pages, "pagination_pages": pager_pages,
                   "max_interactions_per_page": actions.get("limit_per_page"),
                   "pages_not_visited": int(crawl.get("not_visited_count") or 0)},
    }
    totals = Counter()
    for row in rows:
        totals[row["support"]] += row["found"]
    return {"rows": rows, "disclosed": disclosed,
            "totals": {"kinds": len(rows), "components": sum(found.values()),
                       SUPPORTED: totals[SUPPORTED], PARTIAL: totals[PARTIAL], UNSUPPORTED: totals[UNSUPPORTED]},
            "scope": "Kinds of components found on the pages this run read. A kind that was not found is not "
                     "listed; it is not claimed to be absent from the application."}


def html_section(matrix: dict, esc) -> str:
    """The report's 'Component support' box: one row per kind found, then what was not tested and why."""
    rows = "".join(
        f"<tr><td>{esc(r['kind'].replace('_', ' '))}</td><td>{r['found']}</td><td>{r['pages']}</td>"
        f"<td>{esc(r['support'])}</td><td>{esc(r['how'])}{(' - ' + esc(r['unsupported_part'])) if r.get('unsupported_part') else ''}</td></tr>"
        for r in matrix["rows"])
    d = matrix["disclosed"]
    notes = [
        f"Inaccessible: {d['inaccessible']['frames_not_inspected']} frame(s) not inspected, "
        f"{d['inaccessible']['login_pages_not_reached']} page(s) behind a login not reached, "
        f"{d['inaccessible']['needs_permission']} page(s) needing a permission",
        f"Safety-blocked: {d['safety_blocked']['controls']} control(s) never clicked",
        f"Sampled out: {d['sampled_out']['addresses']} address(es) found and left out by the listing sample",
        f"Not tried (action limit per page): {d['not_tried_limit']}",
        f"Bounds: {d['bounds']['lazy_load_pages']} page(s) loaded more while scrolling, "
        f"{d['bounds']['pagination_pages']} page(s) with pagination, {d['bounds']['pages_not_visited']} address(es) "
        "found and not visited",
    ]
    t = matrix["totals"]
    return ('<section class="box" id="component-support"><h2>Component support</h2>'
            f"<p>{t['components']} component(s) of {t['kinds']} kind(s): {t[SUPPORTED]} supported, {t[PARTIAL]} "
            f"partially supported, {t[UNSUPPORTED]} unsupported.</p>"
            '<div class="scroll"><table><tr><th>Kind</th><th>Found</th><th>Pages</th><th>Support</th><th>What the '
            f"engine does</th></tr>{rows}</table></div><ul>"
            + "".join(f"<li>{esc(n)}</li>" for n in notes)
            + f"</ul><p><small>{esc(matrix['scope'])}</small></p></section>")
