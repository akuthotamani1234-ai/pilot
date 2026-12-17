"""Bind operations to existing reviewed table controls."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Operation:
    kind: str
    source: str
    destination: str
    step: dict
    column: int | None = None


def sort_selector(table_id, index):
    return f"table#{table_id}:visible th:nth-child({index + 1}) [role=button][aria-label]"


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
            column = int(steps[-1]["value"].partition(":")[2])
            by_kind.setdefault("query", Operation("query", "next_page", "filtered", action, column))
        if flow["basis"] == "Reviewed table size" and any(
            c.get("linked") and c.get("selector") == action["locator"]["value"] for c in sample["controls"]
        ):
            by_kind["resize"] = Operation("resize", "entry", "expanded", action)
    if "resize" in by_kind:
        from .qa_values import _display_decimal

        for index in sample.get("sortControls", []):
            if (
                sample.get("tableId")
                and all(_display_decimal(row[index]) for row in sample["rows"])
                and len({row[index] for row in sample["rows"]}) > 1
                and _changes_numeric_order(sample["rows"], index)
            ):
                by_kind["order_expanded"] = Operation(
                    "order",
                    "expanded",
                    "ordered",
                    dict(action="tap", locator=dict(strategy="css", value=sort_selector(sample["tableId"], index))),
                    index,
                )
                if "paginate" in by_kind and "query" in by_kind:
                    by_kind["order_entry"] = Operation(
                        "order", "entry", "ordered_entry", by_kind["order_expanded"].step, index
                    )
                    by_kind["ordered_next"] = Operation(
                        "paginate", "ordered_entry", "ordered_next", by_kind["paginate"].step
                    )
                    by_kind["ordered_query"] = Operation(
                        "query", "ordered_next", "filtered", by_kind["query"].step, by_kind["query"].column
                    )
                break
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
        if previous != "next_page" or sample.get("pager"):
            resize = by_kind["resize"]
            by_kind["compare_expanded"] = Operation("resize", previous, "expanded", resize.step)
    return by_kind


def _changes_numeric_order(rows, index):
    """Choose a column where a sort needs to change the visible order."""
    from .qa_contracts import finite_decimal

    try:
        values = [finite_decimal(row[index].replace(",", "")) for row in rows]
    except ValueError:
        return False
    return values != sorted(values)
