"""Bind operations to existing reviewed table controls."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Operation:
    kind: str
    source: str
    destination: str
    step: dict


def local_bindings(sample, atomic_flows):
    by_kind = {}
    if not sample:
        return by_kind
    linked_search = {c["selector"] for c in sample["controls"] if c["kind"] == "local_search"}
    for flow in atomic_flows:
        steps = flow["steps"]
        if any(s["action"] == "assert_url" for s in steps):
            continue
        action = next((s for s in steps if s["action"] in {"tap", "select", "fill"}), None)
        if not action:
            continue
        if flow["basis"] == "Reviewed table pagination" and sample.get("localPage"):
            by_kind["paginate"] = Operation("paginate", "entry", "next_page", action)
        if flow["basis"] == "Reviewed table search" and action["locator"]["value"] in linked_search:
            by_kind["query"] = Operation("query", "next_page", "filtered", action)
        if flow["basis"] == "Reviewed table size" and any(
            c.get("linked") and c.get("selector") == action["locator"]["value"] for c in sample["controls"]
        ):
            by_kind["resize"] = Operation("resize", "entry", "expanded", action)
    if "paginate" in by_kind and "resize" in by_kind:
        previous = "next_page"
        for label in ("3", "4"):
            if sample.get("pageLabels", []).count(label) != 1:
                break
            new_state = "page_" + label
            locator = by_kind["paginate"].step["locator"]
            next_step = dict(
                by_kind["paginate"].step,
                locator=dict(locator, value=locator["value"].replace(':text-is("2")', f':text-is("{label}")')),
            )
            by_kind[new_state] = Operation("paginate", previous, new_state, next_step)
            previous = new_state
        if previous != "next_page":
            resize = by_kind["resize"]
            by_kind["compare_expanded"] = Operation("resize", previous, "expanded", resize.step)
    return by_kind
