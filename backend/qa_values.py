"""Case-local typed values and deterministic collection relations."""

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json


@dataclass(frozen=True)
class Captured:
    value: str | Decimal | tuple
    source: str
    locator: str


def fingerprint(text):
    return hashlib.sha256(json.dumps(text, ensure_ascii=False).encode()).hexdigest()


def collection_relation(kind, operands):
    """Evaluate row fingerprints only. Missing or ambiguous witnesses are inconclusive."""
    if kind == "complete":
        return complete_pages(operands)
    if kind in ("ordered", "monotonic"):
        return ordered_rows(operands, adjacent=kind == "monotonic")
    if not operands or any(not isinstance(rows, (tuple, list)) or not rows for rows in operands):
        return None
    if any(not isinstance(key, str) for rows in operands for key in rows):
        return None
    sets = [set(rows) for rows in operands]
    if any(len(rows) != len(unique) for rows, unique in zip(operands, sets)):
        return None
    first, *rest = sets
    if kind == "partition" and len(rest) >= 2:
        return set.union(*rest) == first and sum(map(len, rest)) == len(first)
    if len(rest) != 1:
        return None
    other = rest[0]
    if kind in ("permutation", "restored"):
        return other == first
    if kind == "subset":
        return other < first
    if kind == "contains":
        return other <= first
    if kind == "disjoint":
        return first.isdisjoint(other)
    return None


def snapshot_witness(sample, witness=None):
    """Record only row and identity digests, range, pager state and sort evidence."""
    rows = tuple(fingerprint([sample["columns"], row]) for row in sample["rows"])
    if witness == "paged":
        keys = sample.get("keys")
        source = sample.get("keysSource")
        if not keys:
            # A declared display position witnesses traversal, not persistent entity identity.
            columns = [
                i
                for i, label in enumerate(sample["columns"])
                if label.casefold() in {"id", "key", "identifier", "rank"}
            ]
            if len(columns) == 1:
                i = columns[0]
                keys = [row[i] for row in sample["rows"]]
                source = "display:" + sample["columns"][i].casefold()
        return dict(
            rows=rows,
            keys=tuple(map(fingerprint, keys)) if keys and all(keys) else (),
            source=source,
            range=sample.get("range"),
            pager=sample.get("pager"),
            schema=fingerprint(sample["columns"]),
        )
    if witness == "ordered":
        from .qa_contracts import finite_decimal

        ordering = sample.get("orderedBy")
        values = None
        if ordering:
            i, direction = ordering
            try:
                values = [
                    str(finite_decimal(row[i].replace(",", ""))) for row in sample["rows"] if _display_decimal(row[i])
                ]
            except ValueError:
                pass
            if values is not None and len(values) != len(rows):
                values = None
        return dict(rows=rows, schema=fingerprint(sample["columns"]), ordering=ordering, values=values)
    return rows


def _display_decimal(value):
    import re

    return isinstance(value, str) and re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", value)


def complete_pages(operands):
    """Proof of traversal over the reported view, with an expanded control observation."""
    if not isinstance(operands, (tuple, list)) or len(operands) < 3 or any(not isinstance(o, dict) for o in operands):
        return None
    expanded, *pages = operands
    if any(
        not isinstance(o.get("rows"), (list, tuple))
        or not isinstance(o.get("keys"), (list, tuple))
        or len(o["rows"]) != len(o["keys"])
        or not o["keys"]
        or not o.get("source")
        or not o.get("schema")
        or any(not isinstance(key, str) for key in (*o["keys"], *o["rows"]))
        or not isinstance(o.get("range"), (list, tuple))
        or len(o["range"]) != 3
        or not all(type(n) is int and 1 <= n <= 400 for n in o["range"])
        for o in operands
    ):
        return None
    if any(o["schema"] != expanded["schema"] or o["source"] != expanded["source"] for o in pages):
        return None
    total = expanded["range"][2]
    if any(o["range"][2] != total for o in pages):
        return None
    if list(expanded["range"]) != [1, total, total] or len(expanded["rows"]) != total:
        return False
    offset = 0
    observed = []
    for index, page in enumerate(pages, 1):
        pager = page.get("pager")
        if not isinstance(pager, dict):
            return None
        if pager != dict(page=index, next=index < len(pages), previous=index != 1):
            return False
        count = len(page["rows"])
        if list(page["range"]) != [offset + 1, offset + count, total]:
            return False
        offset += count
        observed.extend(zip(page["keys"], page["rows"]))
    expected = list(zip(expanded["keys"], expanded["rows"]))
    if offset != total or len({key for key, _ in expected}) != total or len(dict(observed)) != total:
        return False
    if set(dict(observed)) == set(dict(expected)) and dict(observed) != dict(expected):
        return None  # The same identities changed between captures.
    return observed == expected


def ordered_rows(operands, *, adjacent=False):
    if not isinstance(operands, (tuple, list)) or len(operands) != 2 or any(not isinstance(o, dict) for o in operands):
        return None
    before, after = operands
    if (
        not before.get("schema")
        or before["schema"] != after.get("schema")
        or not isinstance(after.get("ordering"), (list, tuple))
        or len(after["ordering"]) != 2
        or not isinstance(after.get("values"), (list, tuple))
        or not after["values"]
        or any(not isinstance(o.get("rows"), (tuple, list)) for o in operands)
    ):
        return None
    i, direction = after["ordering"]
    if type(i) is not int or direction not in ("ascending", "descending"):
        return None
    from .qa_contracts import finite_decimal

    try:
        values = [finite_decimal(v) for v in after["values"]]
        if adjacent:
            prior = before.get("values")
            if (
                before.get("ordering") != after["ordering"]
                or not isinstance(prior, (list, tuple))
                or len(prior) != len(before["rows"])
            ):
                return None
            values = [finite_decimal(v) for v in prior] + values
    except ValueError:
        return None
    if len(set(values)) < 2 or (not adjacent and len(values) != len(after["rows"])):
        return None
    if adjacent:
        return collection_relation("disjoint", [before["rows"], after["rows"]]) is True and values == sorted(
            values, reverse=direction == "descending"
        )
    return (
        collection_relation("permutation", [before["rows"], after["rows"]]) is True
        and list(before["rows"]) != list(after["rows"])
        and values == sorted(values, reverse=direction == "descending")
    )
