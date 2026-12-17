"""Bind workflow receipts to the reviewed steps without exporting captured text."""

import re

from .qa_values import fingerprint

DIGEST = re.compile(r"[a-f0-9]{64}")


def requirements(flow):
    if not (
        getattr(flow, "workflow", False)
        or any(
            getattr(s, "reference", None) or getattr(s, "relation", None) or s.action == "assert_identity"
            for s in getattr(flow, "steps", ())
        )
    ):
        return {}
    captures, checks = {}, {}
    inputs = []
    for index, step in enumerate(flow.steps, 1):
        identifier = f"{flow.id}:{index}"
        if step.action.startswith("capture_") or step.action == "snapshot_collection":
            captures[step.value] = {"source": identifier, "locator": step.locator.value, "variable": step.value}
        if step.reference:
            inputs.append({"step": identifier, **captures[step.reference]})
        if step.action.startswith("assert_"):
            checks[identifier] = {
                "inputs": list(inputs),
                "operands": [captures[name] for name in step.operands],
                "relation": step.relation,
                "sort_column": step.sort_column,
                "text": captures.get(step.value) if step.action in ("assert_same", "assert_identity") else None,
            }
    return checks


def matches_requirements(evidence, checks):
    """Reject missing, substituted or inconsistent operand and input witnesses."""
    seen = {}

    def binding(receipt, required):
        if not isinstance(receipt, dict):
            return False
        digest = receipt.get("digest")
        if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
            return False
        if {k: v for k, v in receipt.items() if k != "digest"} != required:
            return False
        key = required["source"]
        return seen.setdefault(key, digest) == digest

    for receipt in evidence:
        spec = checks.get(receipt.get("assertion_id"))
        if spec is None:
            return False
        inputs = receipt.get("runtime_inputs", [])
        operands = receipt.get("provenance", [])
        collections = receipt.get("collections", [])
        if any(not isinstance(v, (tuple, list)) for v in (inputs, operands, collections)):
            return False
        if len(inputs) != len(spec["inputs"]) or not all(
            binding(v, requirement) for v, requirement in zip(inputs, spec["inputs"])
        ):
            return False
        if len(operands) != len(spec["operands"]) or len(collections) != len(operands):
            return False
        if not all(
            binding(v, requirement) and v["digest"] == fingerprint(value)
            for v, requirement, value in zip(operands, spec["operands"], collections)
        ):
            return False
        if receipt.get("relation") != spec["relation"] or spec["relation"] and receipt.get("expected") != "true":
            return False
        column = spec["sort_column"]
        if spec["relation"] in ("ordered", "monotonic") and column is None:
            return False
        if column is not None and any(
            not isinstance(value, dict)
            or not isinstance(value.get("ordering"), (list, tuple))
            or len(value["ordering"]) != 2
            or type(value["ordering"][0]) is not int
            or value["ordering"][0] != column
            for value in (collections if spec["relation"] == "monotonic" else collections[-1:])
        ):
            return False
        if spec["text"] is not None:
            value = receipt.get("text_capture")
            if not binding(value, spec["text"]):
                return False
            if receipt.get("comparison") == "passed" and receipt.get("text_actual_digest") != value["digest"]:
                return False
    return True
