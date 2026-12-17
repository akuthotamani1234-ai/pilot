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
