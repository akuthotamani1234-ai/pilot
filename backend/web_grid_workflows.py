"""Compose functional workflows for product-card grids (shops that render a listing as
cards, not a <table>). Kept separate from web_workflows.compose_table so the table path
cannot regress: autonomous_plan calls this only when no table collection was found.

The one invariant emitted here is sound and needs no per-card CSS selector, only two
whole-grid snapshots and a navigation tap:

    Filtering the catalogue to a collection (a category / brand page) yields a SUBSET of
    the full listing.

It is emitted ONLY when the entry listing is not paginated. A paginated listing is a
partial view of the catalogue, so a collection could contain an item that is not on the
entry page and the subset would fail on a correct site. The check reuses the existing
collection_relation("subset", ...) oracle unchanged, so a broken filter (empty result, or
items the catalogue never had) is caught as a real failure, while a correct filter passes.

Deliberately NOT emitted (documented in GRID_COMPOSER_PLAN.md): search-finds-item and
listing-vs-detail price equality. Those need a stable per-card text locator
(capture_text / assert_same) that a generic card grid does not provide; they are the next
stage, to be built with their own live validation.
"""

from .web_state import digest


_COLLECTION_HREF = __import__("re").compile(r"/(categor|collection|brand|department|shop|product-categor|c/)", __import__("re").I)


def _eligible_categories(controls, limit=3):
    """Visible, same-origin collection links that are safe to navigate to. Re-checks the
    collection-href shape and the protected() label gate here too, so the composer never
    taps an account/cart/arbitrary link even if a control recognizer passes one through."""
    from .qa_contracts import protected

    out = []
    for c in (controls or {}).get("categories", []) or []:
        if not isinstance(c, dict):
            continue
        href, label = c.get("href"), c.get("label")
        if not isinstance(href, str) or not href.startswith("/") or '"' in href:
            continue
        if not _COLLECTION_HREF.search(href):
            continue
        if not isinstance(label, str) or not (2 <= len(label) <= 40) or protected(label):
            continue
        out.append((label, href))
        if len(out) >= limit:
            break
    return out


def compose_grid(sample, controls, model):
    """Emit subset workflows for a product-card grid. Returns approved Flow dicts, the same
    shape compose_table returns, with the collection locator value "grid" so the runtime
    reads it with _snapshot_grid. Returns [] when the grid or controls make the invariant
    unsafe (no valid grid, a paginated listing, or no eligible collection link)."""
    from .web_objectives import valid_grid_sample

    if not valid_grid_sample(sample):
        return []
    if not isinstance(controls, dict) or controls.get("hasPager"):
        return []
    categories = _eligible_categories(controls)
    if not categories:
        return []

    def step(action, locator, **kwargs):
        return dict(action=action, locator=dict(strategy="css", value=locator), **kwargs)

    proposals = []
    for label, href in categories:
        steps = [
            step("snapshot_collection", "grid:visible", value="entry"),
            step("tap", f'a[href="{href}"]'),
            step("snapshot_collection", "grid:visible", value="categorised"),
            step("assert_relation", "grid:visible", relation="subset", operands=["entry", "categorised"]),
        ]
        identifier = "gridflow_" + digest(steps)
        proposals.append(dict(
            id=identifier,
            title=f"Filtering the catalogue to {label} shows a subset of the listed products",
            approved=True, steps=steps, workflow=True, basis="Observed product grid",
        ))
        model.setdefault("workflow_candidates", []).append(dict(
            id=identifier,
            operations=["grid_category"],
            observed_entry=model.get("composition_entry"),
            states=["entry", "categorised"],
            required_assertions=[f"{identifier}:{i}" for i, s in enumerate(steps, 1)
                                 if s["action"].startswith("assert_")],
        ))
    return proposals
