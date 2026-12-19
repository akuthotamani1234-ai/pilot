"""Compose a read-only listing-vs-detail price check for product-card shops.

The product grid recognizer gives a product's name and price as shown in the listing. This
composer opens that product's own detail page and asserts the detail page shows the same name and
the same price. It is strictly read-only (one navigation tap onto an internal product page, then
two assertions) and never touches cart, checkout, account or any mutating control, so it needs no
disposable-basket authorization. A listing/detail price mismatch is a real integrity defect, and
the check fails on it; when either page cannot be read cleanly the assertion is inconclusive, never
a false pass.
"""
from __future__ import annotations

import re

from .web_state import digest

_PRODUCT_HREF = re.compile(r"product[_-]?details?|/(?:product|item|detail|sku|dp)/", re.I)


def _clean_name(name):
    return " ".join((name or "").split())


def compose_detail(name, price, href, model=None):
    """Return a single read-only listing-vs-detail flow, or None when it cannot be composed safely."""
    from .qa_contracts import protected, displayed_number

    name = _clean_name(name)
    href = (href or "").strip()
    if not name or len(name) > 120 or not price:
        return None
    # The navigation target must be an internal, path-only product-detail link, never protected.
    if not href.startswith("/") or '"' in href or " " in href or not _PRODUCT_HREF.search(href):
        return None
    if protected(name) or protected(href):
        return None
    try:
        if displayed_number(price) is None:
            return None
    except Exception:
        return None

    steps = [
        {"action": "tap", "locator": {"strategy": "css", "value": f'a[href="{href}"]'}},
        {"action": "assert_detail_name", "value": name},
        {"action": "assert_detail_price", "value": price},
    ]
    flow = {
        "id": "detailcheck_" + digest(steps),
        "title": f"Open {name} and verify its detail page name and price match the listing",
        "basis": "Observed product detail",
        "approved": True,
        "steps": steps,
    }
    if isinstance(model, dict):
        model.setdefault("workflow_candidates", []).append(flow["id"])
    return flow
