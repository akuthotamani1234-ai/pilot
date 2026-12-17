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
    _bind_local_result_operations(sample, by_kind)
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


def _bind_local_result_operations(sample, operations):
    """Create bounded operations from the independently observed collection schema."""
    import re
    from collections import Counter
    from .qa_contracts import protected

    local = sample.get("local") or {}
    if not isinstance(local, dict):
        return

    def operation(kind, source, destination, selector, value=None, column=None):
        action = "reset_collection" if kind == "local_reset" else "fill" if value is not None else "tap"
        step = dict(action=action, locator=dict(strategy="css", value=selector))
        if value is not None:
            step["value"] = value
        operations[kind] = Operation(kind, source, destination, step, column)

    def button(control, *, reset=False):
        if not isinstance(control, dict) or not re.fullmatch(
            r'button\[(?:id|data-testid)="[\w .-]{1,100}"\]', control.get("selector") or ""
        ):
            return None
        identity = control.get("identity", "")
        # A local filter reset is the only exception. Account and data actions stay prohibited.
        if reset:
            if re.search(r"account|password|session|device|settings|database|data", identity, re.I):
                return None
            identity = re.sub(r"\breset\b", "", identity.replace("_", " ").replace("-", " "), flags=re.I)
        return None if protected(identity) else control["selector"]

    if selector := button(local.get("expand")):
        operation("local_expand", "entry", "expanded", selector)
    binding = local.get("filter")
    if not isinstance(binding, dict) or binding.get("initial") != "":
        return
    field, column = binding.get("field"), binding.get("column")
    apply = button(binding.get("apply"))
    reset = button(binding.get("reset"), reset=True)
    if (not apply or not reset or apply == reset or not isinstance(field, str)
            or not re.fullmatch(r'input\[(?:id|data-testid|placeholder)="[\w .-]{1,100}"\]', field)
            or type(column) is not int or not 0 <= column < len(sample["columns"])
            or protected(binding.get("label", ""))):
        return
    rows = sample["rows"]
    counts = Counter(row[column].casefold() for row in rows)
    choices = [row[column] for row in rows if re.fullmatch(r"[A-Za-z][A-Za-z0-9 .-]{2,60}", row[column])
               and counts[row[column].casefold()] < len(rows)
               and any(row[column].casefold() not in other[column].casefold() for other in rows)
               and not protected(row[column])]
    if not choices:
        return
    term = min(choices, key=lambda name: (counts[name.casefold()], name.casefold()))
    operation("local_query", "entry", "filled", field, term, column)
    operation("local_filter", "filled", "filtered", apply, column=column)
    operation("local_reset", "filtered", "restored", reset)


def _changes_numeric_order(rows, index):
    """Choose a column where a sort needs to change the visible order."""
    from .qa_contracts import finite_decimal

    try:
        values = [finite_decimal(row[index].replace(",", "")) for row in rows]
    except ValueError:
        return False
    return values != sorted(values)
