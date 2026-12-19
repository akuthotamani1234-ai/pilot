"""Compose a read-only no-match-search check for product-card shops.

A search for a term that matches nothing must not quietly return the whole catalogue (a common
bug where an empty/no-match query is treated as "no filter"). This types a nonsense term into the
search box, submits, and asserts the results do not return the full catalogue. It is strictly
read-only and touches no cart, checkout, account or mutating control. A search that returns the
whole catalogue fails; a results page that did not render normally (no search box) is inconclusive,
never a false pass, so a crash is never mistaken for a correct empty result.
"""
from __future__ import annotations

from .web_state import digest

# A fixed term very unlikely to be a substring of any real product name.
NONSENSE_TERM = "zzqxjkventinope"


def compose_empty_search(field, submit, catalogue_size, model=None):
    """Return a single read-only no-match-search flow, or None when it cannot be composed safely."""
    if not field or not submit or '"' in field or '"' in submit:
        return None
    if not isinstance(catalogue_size, int) or catalogue_size < 2:
        return None  # Need a catalogue big enough that "returns everything" is distinguishable.

    steps = [
        {"action": "fill", "locator": {"strategy": "css", "value": field}, "value": NONSENSE_TERM, "purpose": "navigation"},
        {"action": "tap", "locator": {"strategy": "css", "value": submit}, "purpose": "test_form"},
        {"action": "assert_empty_search", "value": str(catalogue_size)},
    ]
    flow = {
        "id": "emptysearch_" + digest(steps),
        "title": f'Search for a nonsense term and verify it does not return all {catalogue_size} products',
        "basis": "Observed empty search",
        "approved": True,
        "steps": steps,
    }
    if isinstance(model, dict):
        model.setdefault("workflow_candidates", []).append(flow["id"])
    return flow
