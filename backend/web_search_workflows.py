"""Compose a read-only search-finds-item check for product-card shops.

Given the product grid's search box and a product name read from the grid, this types that name
into the search box, submits, and asserts the searched product actually appears among the result
products. It is strictly read-only (type a query, submit, read the result product names) and
touches no cart, checkout, account or mutating control. It is size-independent, so a search that
returns a single item still works. A broken search that returns nothing or drops the item fails;
a results page with no readable product names at all is inconclusive, never a false pass. It does
not assert relevance (that every result matches) or completeness, a deliberately conservative
choice that avoids false failures on tokenised or fuzzy search back ends.
"""
from __future__ import annotations

from .web_state import digest

_MAX_TERM = 60


def compose_search(field, submit, term, model=None):
    """Return a single read-only search-finds-item flow, or None when it cannot be composed safely."""
    from .qa_contracts import protected

    term = " ".join((term or "").split())
    if not field or not submit or not term or len(term) > _MAX_TERM or protected(term):
        return None
    if '"' in field or '"' in submit:
        return None

    steps = [
        {"action": "fill", "locator": {"strategy": "css", "value": field}, "value": term, "purpose": "navigation"},
        {"action": "tap", "locator": {"strategy": "css", "value": submit}, "purpose": "test_form"},
        {"action": "assert_query_filter", "value": term},
    ]
    flow = {
        "id": "searchcheck_" + digest(steps),
        "title": f'Search for "{term}" and verify the results are real products including that item',
        "basis": "Observed product search",
        "approved": True,
        "steps": steps,
    }
    if isinstance(model, dict):
        model.setdefault("workflow_candidates", []).append(flow["id"])
    return flow
