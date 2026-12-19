"""Generic functional relation oracles for composed web/mobile workflows.

Each relation's expected value is computed from state captured BEFORE the action
(or from an independent source such as the detail page), so a pass is independent
evidence that a feature actually worked - never a click or a visible element
alone. That is the gap these close: today Qpilot mostly proves a control
responds; a relation proves the business outcome.

All functions here are PURE - given observed data they return a RelationResult
with a verdict and the expected/actual evidence. No browser and no I/O. The
workflow composer (a later layer) extracts the row keys, values and totals from a
Collection and calls these; the runtime records the RelationResult as assertion
evidence. Keeping the oracles pure is what makes every one of them unit-testable
against a deliberately broken fixture.

Relation catalogue (see WORKFLOW_COMPOSITION_REVIEW.md):
  subset, permutation, monotonic, partition, size_bound, contains,
  not_contains, equal_across, restored, rule_holds
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from .qa_contracts import evaluate, finite_decimal

# A short, readable cap so evidence strings never dump a whole catalogue.
_MAX_SHOWN = 12


@dataclass(frozen=True)
class RelationResult:
    """The outcome of one relation check, ready to store as assertion evidence."""

    ok: bool
    relation: str
    expected: str
    actual: str
    reason: str = ""


def _show(items) -> str:
    """Compact, stable rendering of a collection of keys for evidence."""
    items = list(items)
    shown = ", ".join(str(i) for i in items[:_MAX_SHOWN])
    if len(items) > _MAX_SHOWN:
        shown += f", … (+{len(items) - _MAX_SHOWN} more)"
    return f"[{shown}]"


def _norm(value) -> str:
    """Normalise a cell/text value for comparison: collapse whitespace."""
    return " ".join(str(value).split())


def _sort_key(value):
    """Order numbers numerically and text case-insensitively, never mixing types."""
    try:
        return (0, finite_decimal(value))
    except (InvalidOperation, ValueError, TypeError):
        return (1, _norm(value).casefold())


# --- set relations -----------------------------------------------------------

def subset(base_keys, refined_keys, *, row_ok=None) -> RelationResult:
    """refined ⊆ base, and (when row_ok is given) every surviving row satisfies
    the refinement. row_ok is a per-refined-row list of booleans."""
    base = Counter(_norm(k) for k in base_keys)
    extra = [k for k in refined_keys if base[_norm(k)] <= 0]
    if extra:
        return RelationResult(
            False, "subset",
            expected=f"every result within the base set {_show(base_keys)}",
            actual=f"results not in the base: {_show(extra)}",
            reason="A refined/filtered result contained rows that were never in the base set.",
        )
    if row_ok is not None:
        bad = [k for k, ok in zip(refined_keys, row_ok) if not ok]
        if bad:
            return RelationResult(
                False, "subset",
                expected="every surviving row matches the refinement",
                actual=f"rows that do not match the refinement: {_show(bad)}",
                reason="A surviving row does not satisfy the filter/search that produced it.",
            )
    return RelationResult(
        True, "subset",
        expected=f"every result within the base set ({len(base)} rows)",
        actual=f"{len(list(refined_keys))} results, all within the base",
    )


def permutation(base_keys, other_keys) -> RelationResult:
    """other is the same multiset as base (sorting/reordering keeps the set)."""
    a, b = Counter(_norm(k) for k in base_keys), Counter(_norm(k) for k in other_keys)
    if a == b:
        return RelationResult(
            True, "permutation",
            expected=f"the same {sum(a.values())} items, reordered",
            actual="same set of items",
        )
    missing = list((a - b).elements())
    added = list((b - a).elements())
    return RelationResult(
        False, "permutation",
        expected=f"the same set of items as before ({sum(a.values())})",
        actual=f"dropped: {_show(missing)}; added: {_show(added)}",
        reason="Reordering changed which items are present, so it was not a pure sort.",
    )


def restored(base_keys, after_keys) -> RelationResult:
    """Undoing a filter returns the original set (same multiset)."""
    res = permutation(base_keys, after_keys)
    if res.ok:
        return RelationResult(True, "restored", res.expected, "the base set returned")
    return RelationResult(False, "restored", "the base set returns after undoing the filter",
                          res.actual, "Clearing the filter did not restore the original set.")


# --- ordering ----------------------------------------------------------------

def monotonic(values, direction) -> RelationResult:
    """Values are ordered: 'asc' non-decreasing, 'desc' non-increasing. Numbers
    compare numerically, text case-insensitively; the two never mix."""
    if direction not in ("asc", "desc"):
        raise ValueError("direction must be 'asc' or 'desc'")
    keys = [_sort_key(v) for v in values]
    for i in range(1, len(keys)):
        out_of_order = keys[i] < keys[i - 1] if direction == "asc" else keys[i] > keys[i - 1]
        if out_of_order:
            return RelationResult(
                False, "monotonic",
                expected=f"values in {direction}ending order",
                actual=f"out of order at index {i}: {_norm(values[i - 1])!r} then {_norm(values[i])!r}",
                reason="Sorting did not order the column.",
            )
    return RelationResult(
        True, "monotonic",
        expected=f"values in {direction}ending order",
        actual=f"{len(list(values))} values correctly ordered",
    )


# --- pagination --------------------------------------------------------------

def partition(pages, reported_total=None) -> RelationResult:
    """Pages are disjoint, and (when a reported total is given) their union has
    exactly that many rows. `pages` is a list of per-page key lists."""
    seen = Counter()
    for page in pages:
        for key in page:
            seen[_norm(key)] += 1
    overlaps = [k for k, n in seen.items() if n > 1]
    if overlaps:
        return RelationResult(
            False, "partition",
            expected="each item appears on exactly one page",
            actual=f"items appearing on more than one page: {_show(overlaps)}",
            reason="Pages overlap, so paging is not partitioning the set.",
        )
    union_size = len(seen)
    if reported_total is not None and union_size != int(reported_total):
        return RelationResult(
            False, "partition",
            expected=f"{int(reported_total)} items in total (as the page reports)",
            actual=f"{union_size} items across {len(list(pages))} pages",
            reason="The number of items actually listed across pages does not match the reported total.",
        )
    total_note = f"; matches the reported total of {int(reported_total)}" if reported_total is not None else ""
    return RelationResult(
        True, "partition",
        expected=(f"{int(reported_total)} items" if reported_total is not None
                  else "disjoint pages"),
        actual=f"{union_size} items across {len(list(pages))} disjoint pages{total_note}",
    )


def size_bound(keys, limit) -> RelationResult:
    """A page-size setting caps the number of rows shown."""
    count = len(list(keys))
    if count <= int(limit):
        return RelationResult(True, "size_bound", expected=f"at most {int(limit)} rows",
                              actual=f"{count} rows")
    return RelationResult(
        False, "size_bound",
        expected=f"at most {int(limit)} rows",
        actual=f"{count} rows shown",
        reason="More rows were shown than the page-size setting allows.",
    )


# --- membership --------------------------------------------------------------

def contains(keys, target) -> RelationResult:
    """A search/lookup for a known name actually returns it."""
    want = _norm(target)
    if any(_norm(k) == want for k in keys):
        return RelationResult(True, "contains", expected=f"{want!r} is present",
                              actual=f"{want!r} found among {len(list(keys))} results")
    return RelationResult(
        False, "contains",
        expected=f"{want!r} is present in the results",
        actual=f"not found among {len(list(keys))} results: {_show(keys)}",
        reason="A search for a known item did not return it.",
    )


def not_contains(keys, target) -> RelationResult:
    """A nonsense query returns nothing matching it."""
    want = _norm(target)
    # A nonsense query should match nothing: flag any result containing it (case-insensitive).
    hits = [k for k in keys if want and want.casefold() in _norm(k).casefold()]
    if not hits:
        return RelationResult(True, "not_contains", expected=f"nothing matching {want!r}",
                              actual=f"{len(list(keys))} results, none matching")
    return RelationResult(
        False, "not_contains",
        expected=f"no results matching {want!r}",
        actual=f"unexpected matches: {_show(hits)}",
        reason="A query that should match nothing returned results.",
    )


# --- cross-source identity ---------------------------------------------------

def equal_across(listing_value, detail_value) -> RelationResult:
    """The value on the listing equals the value on the record's detail page."""
    a, b = _norm(listing_value), _norm(detail_value)
    if a == b:
        return RelationResult(True, "equal_across", expected=f"{a!r}", actual=f"{b!r}")
    return RelationResult(
        False, "equal_across",
        expected=f"{a!r} (as shown on the listing)",
        actual=f"{b!r} (on the detail page)",
        reason="The same field shows different values on the listing and the detail page.",
    )


# --- arithmetic identity -----------------------------------------------------

def rule_holds(expression, variables, tolerance="0.01") -> RelationResult:
    """The arithmetic identity holds, e.g. 'total - price * qty' is ~0. Reuses
    the existing safe evaluator so only numbers and + - * / are allowed."""
    values = {k: finite_decimal(v) for k, v in variables.items()}
    result = evaluate(expression, values)
    tol = finite_decimal(tolerance)
    ok = abs(result) <= tol
    detail = ", ".join(f"{k}={variables[k]}" for k in variables)
    if ok:
        return RelationResult(True, "rule", expected=f"{expression} ≈ 0 (±{tol})",
                              actual=f"{expression} = {result} with {detail}")
    return RelationResult(
        False, "rule",
        expected=f"{expression} ≈ 0 (±{tol})",
        actual=f"{expression} = {result} with {detail}",
        reason="A declared arithmetic rule (e.g. line total = price × quantity) did not hold.",
    )
