"""Test design techniques (W10): which technique each designed test case applies, and the two models behind them.

The cases themselves come from the existing designers (data values, forms, journeys, shop journeys); this module does
not design a second set of the same tests. It names the technique each case already applies and writes the models
that show what is covered and what is not:

  Boundary value analysis   the data cases at a box's own limits: min / min-1 / max / max+1 of a number box, and
                            minlength / minlength-1 / maxlength / maxlength+1 of a text box (only limits the page
                            declares - nothing is invented)
  Equivalence partitioning  one value from each class of a box: a valid class (a normal value) and each invalid class
                            (an e-mail without @, letters in a number box ...), and the attack classes (SQL, script)
  Decision table            per data form: the conditions are its boxes (valid / wrong); rule R0 (all valid) must be
                            accepted, rule Ri (box i wrong, the others valid) must be refused, and "every box empty"
                            must be refused. Each rule names the case that tests it - or why none does (a limit)
  State transition          the journeys: page-to-page transitions they walk through, and - when the shop journeys
                            are designed - the order life cycle (cart -> checkout -> order -> cancelled / delivered ->
                            returned) with its INVALID transitions (check out an empty cart, place the same order twice,
                            cancel a cancelled order, put more than the stock in the cart)

Written to <run>/test_design_techniques.json. These are DESIGNED cases and models - not results: a rule or transition
"covered" means a test case was designed for it; whether it passed is in the run's results.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from .safety import is_link

BVA = "Boundary value analysis"
EP = "Equivalence partitioning"
DT = "Decision table"
ST = "State transition"
TECHNIQUES = (BVA, EP, DT, ST)

BOUNDARY_VARIANTS = {"at_min", "below_min", "at_max", "above_max", "too_short", "min_exact", "max_exact",
                     "max_plus_1"}
SHOP_KINDS = {"order", "empty_cart", "abandon", "wishlist", "discount", "guest", "stock", "custom", "after_sales",
              "stock_order", "cod", "compare", "variant_price", "guest_cart", "promo"}

# The generic order life cycle (no website's own words: the journeys find each control by what it does).
# (from, to, how, valid, journey kinds that walk it)
ORDER_TRANSITIONS = [
    ("Browsing", "Cart has items", "add a product to the cart", True, {"order", "abandon", "discount", "guest",
                                                                       "stock", "custom", "after_sales",
                                                                       "stock_order", "cod", "variant_price",
                                                                       "guest_cart", "promo"}),
    ("Cart has items", "Browsing", "remove the last line / leave the cart", True, {"abandon"}),
    ("Cart has items", "Checkout", "go to the checkout", True, {"order", "guest", "after_sales", "stock_order", "cod"}),
    ("Checkout", "Cart has items", "cancel the payment", True, {"order"}),
    ("Checkout", "Order placed", "place the order", True, {"order", "guest", "after_sales", "stock_order", "cod"}),
    ("Order placed", "Cancelled", "cancel the order", True, {"order", "stock_order", "cod"}),
    ("Delivered", "Return requested", "request a return", True, {"order"}),
    ("Delivered", "Partially returned", "return part of the order", True, {"after_sales"}),
    ("Delivered", "Exchange requested", "exchange an item", True, {"after_sales"}),
    ("Browsing", "Checkout", "check out an EMPTY cart (must be refused)", False, {"empty_cart"}),
    ("Checkout", "Order placed", "place the SAME order twice (only one order may exist)", False, {"order"}),
    ("Cancelled", "Cancelled", "cancel a CANCELLED order again (no second refund)", False, {"order"}),
    ("Cart has items", "Cart has items", "put MORE than the stock in the cart (must be capped)", False, {"stock"}),
]


EMPTY_FORM = re.compile(r"form\d+_required_validation$")


def _step_ids(c: dict) -> list[str]:
    """The case's own id and, for a focused check made of page steps, the ids of those steps."""
    return [c.get("id") or ""] + [str((p.get("step") or {}).get("id") or "") for p in c.get("parts") or []
                                  if isinstance(p, dict)]


def _variant(c: dict) -> str:
    if c.get("variant"):
        return str(c["variant"])
    m = re.match(r"data_.+?_((?:at|below|above|min|max|too)_\w+|max_plus_1)$", c.get("id") or "")
    return m.group(1) if m else ""


def techniques_of(c: dict) -> list[str]:
    """The techniques one designed case applies ([] = a feature / smoke / exploratory check)."""
    cid, kind = c.get("id") or "", c.get("kind") or ""
    if c.get("type") == "data" or cid.startswith("data_"):
        return [BVA] if _variant(c) in BOUNDARY_VARIANTS else [EP]
    if kind == "form" and cid.startswith("form_valid_"):
        return [DT, EP]
    if kind == "form" and cid.startswith("form_wrong_"):
        spec = c.get("spec") or {}
        return [DT, EP] + ([BVA] if spec.get("edge") or any(re.search(r"minimum|maximum", str(v.get("why", "")), re.I)
                                                            for v in spec.get("wrong") or []) else [])
    if any(EMPTY_FORM.match(i) for i in _step_ids(c)):
        return [DT]
    if kind == "pair":
        return [DT]
    if c.get("journey") or kind in ("journey", "crud"):
        return [ST]
    return []


def annotate(cases: list[dict]) -> list[dict]:
    """Add 'technique' (a list) to each case; nothing else about the case changes."""
    for c in cases:
        c["technique"] = techniques_of(c)
    return cases


def decision_tables(cases: list[dict]) -> list[dict]:
    """One decision table per data form, from the form cases already designed (forms.form_cases)."""
    by_form: dict[str, dict] = {}
    for c in cases:
        m = re.match(r"form_(valid|wrong)_(\d+)", c.get("id") or "")
        if c.get("kind") != "form" or not m:
            continue
        spec = c.get("spec") or {}
        t = by_form.setdefault(m.group(2), {"form": spec.get("form"), "page": c.get("page"), "url": spec.get("url"),
                                            "boxes": spec.get("boxes") or [], "valid": None, "wrong": {}})
        if m.group(1) == "valid":
            t["valid"] = c
        else:
            t["wrong"][spec.get("box")] = c
    empty_by_page = {c.get("page"): c for c in cases if any(EMPTY_FORM.match(i) for i in _step_ids(c))}
    out = []
    for _n, t in sorted(by_form.items(), key=lambda kv: int(kv[0])):
        boxes = [b for b in t["boxes"] if b.get("selector")]
        conditions = [b.get("name") or b["selector"] for b in boxes]
        rules = [{"rule": "R0", "when": dict.fromkeys(conditions, "valid"), "then": "accepted",
                  "case": (t["valid"] or {}).get("tc_id") or (t["valid"] or {}).get("id"),
                  **({} if t["valid"] else {"not_covered": "no 'valid values' case: the edit form of an existing "
                                                           "record is not sent on purpose"})}]
        for i, b in enumerate(boxes, start=1):
            c = t["wrong"].get(b["selector"])
            name = b.get("name") or b["selector"]
            rule = {"rule": f"R{i}", "when": {k: ("wrong" if k == name else "valid") for k in conditions},
                    "then": "refused", "case": (c or {}).get("tc_id") or (c or {}).get("id")}
            if c is None:
                rule["not_covered"] = ("no wrong value is known for this kind of box" if b.get("kind") else
                                       "the box's purpose is not known (no wrong value can be chosen)")
                if b.get("kind") and len(t["wrong"]) >= 6:
                    rule["not_covered"] = "MAX_WRONG_BOXES: only the first 6 boxes of a form get a wrong-values case"
            else:
                rule["values"] = [v.get("value") for v in (c.get("spec") or {}).get("wrong") or []]
                edge = [v.get("value") for v in (c.get("spec") or {}).get("edge") or []]
                if edge:  # (the same case: the values ON the box's limits must be accepted)
                    rule["boundary_values_accepted"] = edge
            rules.append(rule)
        empty = empty_by_page.get(t["page"])
        if empty and any(b.get("required") for b in boxes):
            rules.append({"rule": f"R{len(boxes) + 1}", "when": dict.fromkeys(conditions, "empty"), "then": "refused",
                          "case": empty.get("tc_id") or empty.get("id")})
        covered = sum(1 for r in rules if r.get("case"))
        out.append({"form": t["form"], "page": t["page"], "url": t["url"], "conditions": conditions, "rules": rules,
                    "rules_covered": covered, "rules_total": len(rules)})
    return out


def state_model(cases: list[dict]) -> dict:
    """Page-to-page transitions walked by the journeys, and the order life cycle when shop journeys are designed."""
    nav: dict[tuple[str, str], list[str]] = {}
    for c in cases:
        if not c.get("journey"):
            continue
        pages = list(c.get("pages") or [])
        for a, b in zip(pages, pages[1:]):
            nav.setdefault((a, b), []).append(c.get("tc_id") or c["id"])
    kinds: dict[str, list[str]] = {}
    for c in cases:
        if c.get("journey") in SHOP_KINDS:
            kinds.setdefault(c["journey"], []).append(c.get("tc_id") or c["id"])
    lifecycle = []
    if kinds:
        for a, b, how, valid, walked_by in ORDER_TRANSITIONS:
            ids = sorted({i for k in walked_by for i in kinds.get(k, [])})
            lifecycle.append({"from": a, "to": b, "action": how, "valid": valid, "cases": ids,
                              **({} if ids else {"not_covered": "no journey of this kind was designed for this site "
                                                                "(not found, or not allowed in this run)"})})
    return {"navigation": [{"from": a, "to": b, "cases": ids} for (a, b), ids in nav.items()],
            "order_lifecycle": lifecycle,
            "invalid_transitions_covered": sum(1 for t in lifecycle if not t["valid"] and t["cases"]),
            "invalid_transitions_total": sum(1 for t in lifecycle if not t["valid"])}


def summary(cases: list[dict]) -> dict:
    count = Counter(t for c in cases for t in (c.get("technique") or techniques_of(c)))
    return {t: count.get(t, 0) for t in TECHNIQUES} | {
        "no_named_technique": sum(1 for c in cases if not (c.get("technique") or techniques_of(c)))}


def build(cases: list[dict]) -> dict:
    return {"note": "Designed test cases and models - not results. 'covered' = a test case was designed for it.",
            "summary": summary(cases), "decision_tables": decision_tables(cases), "state_model": state_model(cases)}


def write(run_dir, cases: list[dict]) -> dict:
    from .finalization import write_text_unless_linked
    data = build(cases)
    folder = Path(run_dir)
    if not is_link(folder):
        write_text_unless_linked(folder, "test_design_techniques.json", json.dumps(data, indent=2, default=str))
    return data
