"""Bind workflow receipts to the reviewed steps without exporting captured text."""

import re
from urllib.parse import urlsplit

from .qa_values import fingerprint

DIGEST = re.compile(r"[a-f0-9]{64}")


def requirements(flow, url=None):
    from .qa_contracts import facet_order_control, navigation_assertion

    steps = getattr(flow, "steps", ())
    facet = facet_order_control(steps) if getattr(flow, "basis", None) == "Reviewed item membership" else None
    if not (
        facet
        or getattr(flow, "workflow", False)
        or getattr(flow, "basis", None) == "Reviewed catalog retrieval"
        or any(
            getattr(s, "reference", None) or getattr(s, "relation", None) or s.action == "assert_identity"
            for s in getattr(flow, "steps", ())
        )
    ):
        return {}
    filter_key = None
    if facet:
        match = re.fullmatch(
            r'input\[type=checkbox\]\[name="(category|brand)_id"\]\[value="([\w-]+)"\]', facet[0].locator.value
        )
        if match:
            filter_key = [match[1], fingerprint(match[2])]
    captures, checks, identities = {}, {}, {}
    inputs = []
    for index, step in enumerate(flow.steps, 1):
        identifier = f"{flow.id}:{index}"
        if step.action.startswith("capture_") or step.action == "snapshot_collection":
            captures[step.value] = {"source": identifier, "locator": step.locator.value, "variable": step.value}
        if step.action == "capture_identity":
            path = navigation_assertion(steps, index) if index < len(steps) else None
            identities[step.value] = identity_digest(url, path)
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
            if step.action == "assert_identity":
                checks[identifier]["identity"] = identities.get(step.value)
            if step.action == "assert_rows" and flow.basis == "Reviewed local collection":
                checks[identifier]["visible_query"] = [int(step.value.split(":")[1]),
                                                        fingerprint(steps[1].value), captures["entry"]]
            if step.action == "assert_record":
                checks[identifier]["record_path"] = step.locator.item_path
                if index > 1:
                    from .qa_contracts import catalog_destination
                    path, _, query = steps[5].value.partition("?")
                    checks[identifier]["catalog_destination"] = identity_digest(
                        url, path, query=query if catalog_destination(steps[5].value, step.value) else "")
            if facet and step.action in ("assert_membership", "assert_order"):
                checks[identifier]["facet"] = [step.action, step.value, filter_key]
    return checks


def identity_digest(url, path, *, query=""):
    """Use the reviewed origin and the exact guarded, query-free document path."""
    from .qa_contracts import public_route_path

    if not url or not path or not public_route_path(path):
        return None
    try:
        entry = urlsplit(url)
        if entry.scheme not in ("https", "http") or not entry.hostname or entry.username or entry.password:
            return None
        host = entry.hostname.encode("idna").decode("ascii")
        if ":" in host:
            host = f"[{host}]"
        port = entry.port
    except (ValueError, UnicodeError):
        return None
    if port is not None and port != (443 if entry.scheme == "https" else 80):
        host += f":{port}"
    return fingerprint(f"{entry.scheme}://{host}{path}" + ("?" + query if query else ""))


def matches_requirements(evidence, checks, retrieval=None):
    """Reject missing, substituted or inconsistent operand and input witnesses."""
    seen = {}
    sorted_rows = None
    filtered_rows = None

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
        if "visible_query" in spec:
            column, query, entry = spec["visible_query"]
            facts = receipt.get("rows_observation") or {}
            capture = receipt.get("row_origin")
            if (not isinstance(facts, dict) or facts.get("column") != column or facts.get("query_digest") != query
                    or not binding(capture, entry) or facts.get("before_rows_digest") != capture["digest"]):
                return False
        if "record_path" in spec and receipt.get("record_path") != spec["record_path"]:
            return False
        if "catalog_destination" in spec:
            response = retrieval or {}
            status = response.get("status")
            if (not spec["catalog_destination"] or response.get("destination_digest") != spec["catalog_destination"]
                    or response.get("method") != "GET" or type(status) is not int or not 200 <= status < 300):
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
        if "facet" in spec and receipt.get("comparison") == "passed":
            action, expected, key = spec["facet"]
            witness = receipt.get("facet_observation")
            if key is None or not isinstance(witness, dict) or receipt.get("expected") != expected:
                return False
            rows = witness.get("rows")
            if (
                not isinstance(rows, list)
                or not rows
                or any(not isinstance(item, str) or not DIGEST.fullmatch(item) for item in rows)
                or len(set(rows)) != len(rows)
            ):
                return False
            if action == "assert_membership":
                hits = witness.get("matches")
                if (
                    [witness.get("kind"), witness.get("value")] != key
                    or not isinstance(hits, list)
                    or len(rows) != len(hits)
                    or any(type(hit) is not bool for hit in hits)
                ):
                    return False
                if expected == "mixed":
                    if witness.get("checked") is not False or not (any(hits) and not all(hits)):
                        return False
                elif (
                    witness.get("checked") is not True
                    or not all(hits)
                    or (sorted_rows is not None and rows != sorted_rows)
                ):
                    return False
                if expected == "matching" and sorted_rows is None:
                    filtered_rows = rows
            else:
                from .qa_contracts import finite_decimal

                original = receipt.get("facet_before_order")
                if (
                    not isinstance(original, dict)
                    or not filtered_rows
                    or original.get("rows") != filtered_rows
                    or original["rows"] == rows
                ):
                    return False

                raw = witness.get("values")
                if not isinstance(raw, list) or len(raw) != len(rows):
                    return False
                try:
                    numbers = [finite_decimal(value) for value in raw]
                except ValueError:
                    return False
                if len(set(numbers)) < 2 or numbers != sorted(numbers, reverse=expected == "descending"):
                    return False
                sorted_rows = rows
        if "identity" in spec:
            expected = spec["identity"]
            if (
                not expected
                or not isinstance(retrieval, dict)
                or retrieval.get("destination_digest") != expected
                or retrieval.get("method") != "GET"
                or type(retrieval.get("status")) is not int
                or not 200 <= retrieval["status"] < 300
                or receipt.get("expected") != expected
                or receipt.get("actual") != expected
            ):
                return False
        if spec["text"] is not None:
            value = receipt.get("text_capture")
            if not binding(value, spec["text"]):
                return False
            if receipt.get("comparison") == "passed":
                if receipt.get("text_actual_digest") != value["digest"]:
                    return False
                if receipt.get("type") == "assert_identity" and any(
                    not isinstance(receipt.get(field), str) or fingerprint(receipt[field]) != value["digest"]
                    for field in ("expected", "actual")
                ):
                    return False
    return True
