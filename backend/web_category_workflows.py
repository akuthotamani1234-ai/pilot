"""Compose a read-only category/brand count check for product-card shops.

Many shops show a product count beside each category or brand, e.g. "(6) POLO". This opens that
category and asserts the number of products shown matches the declared count. It is strictly
read-only (one navigation tap onto an internal collection page, then a whole-page product count)
and touches no cart, checkout, account or mutating control. A badge whose count does not match the
listing fails; a paginated category page (where one page cannot show the whole count) or an
unreadable page is inconclusive, never a false pass.
"""
from __future__ import annotations

import re

from .web_state import digest

_COLLECTION_HREF = re.compile(r"/(?:categor|collection|brand|department|shop|product-categor|c/)", re.I)
_MAX_COUNT = 40  # Guard against paginated pages a single load cannot fully show.


def compose_category_count(href, count, model=None):
    """Return a single read-only category-count flow, or None when it cannot be composed safely."""
    from .qa_contracts import protected

    href = (href or "").strip()
    if not isinstance(count, int) or not (1 <= count <= _MAX_COUNT):
        return None
    if not href.startswith("/") or '"' in href or " " in href or not _COLLECTION_HREF.search(href):
        return None
    if protected(href):
        return None

    steps = [
        {"action": "tap", "locator": {"strategy": "css", "value": f'a[href="{href}"]'}},
        {"action": "assert_category_count", "value": str(count)},
    ]
    flow = {
        "id": "categorycount_" + digest(steps),
        "title": f"Open {href} and verify it lists exactly {count} products as its badge declares",
        "basis": "Observed category count",
        "approved": True,
        "steps": steps,
    }
    if isinstance(model, dict):
        model.setdefault("workflow_candidates", []).append(flow["id"])
    return flow
