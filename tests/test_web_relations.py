"""Tests for the generic functional relation oracles (backend/web_relations.py).

Every relation must PASS on a correct observation and FAIL on a deliberately
broken one. These oracles are what turn "clicked, nothing crashed" (smoke) into a
real functional verdict, so the broken-fixture cases below are the point: a
relation that cannot fail proves nothing.
"""

from backend import web_relations as R


# --- subset: a refinement (filter/search) returns a subset of the base, and
#     every surviving row satisfies the refinement -----------------------------

def test_subset_passes_when_refined_is_within_base():
    res = R.subset(["a", "b", "c", "d"], ["b", "d"])
    assert res.ok, res.reason


def test_subset_fails_when_a_refined_row_is_not_in_base():
    res = R.subset(["a", "b", "c"], ["b", "z"])  # z was never in the base
    assert not res.ok
    assert "z" in res.actual or "z" in res.reason


def test_subset_fails_when_a_row_violates_the_predicate():
    # Filtered to "in stock", but one surviving row is out of stock.
    res = R.subset(["a", "b"], ["a", "b"], row_ok=[True, False])
    assert not res.ok


# --- permutation + monotonic: sorting keeps the same set and orders it --------

def test_permutation_passes_for_a_reordering():
    assert R.permutation(["a", "b", "c"], ["c", "a", "b"]).ok


def test_permutation_fails_when_an_item_is_dropped():
    assert not R.permutation(["a", "b", "c"], ["a", "b"]).ok


def test_permutation_fails_when_an_item_is_added():
    assert not R.permutation(["a", "b"], ["a", "b", "c"]).ok


def test_monotonic_ascending_passes():
    assert R.monotonic([1, 2, 2, 5, 9], "asc").ok


def test_monotonic_ascending_fails_on_unsorted():
    res = R.monotonic([1, 3, 2, 5], "asc")
    assert not res.ok
    assert "2" in res.actual or "index" in res.reason.lower()


def test_monotonic_descending_passes_and_fails():
    assert R.monotonic([9, 9, 4, 1], "desc").ok
    assert not R.monotonic([9, 4, 5, 1], "desc").ok


def test_monotonic_handles_text_case_insensitively():
    assert R.monotonic(["Apple", "banana", "Cherry"], "asc").ok


# --- partition: pages are disjoint, their union is the whole set, and its size
#     equals the reported total ------------------------------------------------

def test_partition_passes_for_clean_pages():
    res = R.partition([["a", "b"], ["c", "d"], ["e"]], reported_total=5)
    assert res.ok, res.reason


def test_partition_fails_on_overlapping_pages():
    res = R.partition([["a", "b"], ["b", "c"]])  # b appears twice
    assert not res.ok
    assert "b" in res.actual or "overlap" in res.reason.lower()


def test_partition_fails_when_total_disagrees():
    res = R.partition([["a", "b"], ["c"]], reported_total=10)
    assert not res.ok
    assert "10" in res.expected


def test_partition_passes_without_a_reported_total():
    assert R.partition([["a"], ["b"], ["c"]]).ok


# --- size_bound: a page-size setting caps the number of rows -------------------

def test_size_bound_passes_at_or_under_limit():
    assert R.size_bound(["a", "b", "c"], 5).ok
    assert R.size_bound(["a", "b", "c"], 3).ok


def test_size_bound_fails_when_exceeded():
    res = R.size_bound(["a", "b", "c", "d"], 3)
    assert not res.ok
    assert "3" in res.expected


# --- contains / not_contains: a known name is found; nonsense returns empty ----

def test_contains_passes_when_present():
    assert R.contains(["Blue Top", "Men Tshirt"], "Blue Top").ok


def test_contains_fails_when_absent():
    assert not R.contains(["Men Tshirt"], "Blue Top").ok


def test_not_contains_passes_on_empty_or_absent():
    assert R.not_contains([], "zzqq").ok
    assert R.not_contains(["Men Tshirt"], "zzqq").ok


def test_not_contains_fails_when_unexpectedly_present():
    assert not R.not_contains(["zzqq special"], "zzqq").ok


# --- equal_across: the listing value equals the detail value ------------------

def test_equal_across_passes_ignoring_surrounding_space():
    assert R.equal_across("Rs. 500", " Rs. 500 ").ok


def test_equal_across_fails_on_mismatch():
    res = R.equal_across("Rs. 500", "Rs. 750")
    assert not res.ok
    assert "500" in res.expected and "750" in res.actual


# --- restored: undoing a filter returns the base set --------------------------

def test_restored_passes_when_set_returns():
    assert R.restored(["a", "b", "c"], ["c", "b", "a"]).ok


def test_restored_fails_when_set_differs():
    assert not R.restored(["a", "b", "c"], ["a", "b"]).ok


# --- rule: the existing arithmetic identity (e.g. line total = price x qty) ----

def test_rule_passes_within_tolerance():
    res = R.rule_holds("total - price * qty", {"total": 1000, "price": 500, "qty": 2})
    assert res.ok, res.reason


def test_rule_fails_when_identity_is_broken():
    res = R.rule_holds("total - price * qty", {"total": 999, "price": 500, "qty": 2})
    assert not res.ok


def test_rule_respects_tolerance():
    assert R.rule_holds("total - price * qty", {"total": 1000.005, "price": 500, "qty": 2}, tolerance="0.01").ok


# --- result shape: every relation yields usable evidence ----------------------

def test_result_carries_relation_and_evidence_fields():
    res = R.subset(["a"], ["a"])
    assert res.relation == "subset"
    assert isinstance(res.expected, str) and isinstance(res.actual, str)
    assert isinstance(res.ok, bool)
