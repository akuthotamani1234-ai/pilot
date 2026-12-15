"""Freeze the approved web cases and reconcile their serial execution."""

import hashlib
import json
from pathlib import Path

from .finalization import read_json
from .safety import redact


def manifest(contract, url):
    cases = []
    for flow in contract.flows:
        steps = flow.model_dump(exclude_none=True)["steps"]
        cases.append({
            "instruction_id": flow.id, "case_id": "contract_" + flow.id, "objective": flow.title,
            "setup_url": url, "preconditions": steps[:-2], "actions": steps[-2:-1],
            "outcome": steps[-1], "expectation_source": "Owner-approved web contract",
            "assertion_ids": [f"{flow.id}:{i}" for i, step in enumerate(steps, 1)
                              if step["action"] == "assert_text"],
        })
    return json.dumps(cases, sort_keys=True, indent=2)


def freeze(contract, url, root, cases):
    data = manifest(contract, url)
    digest = hashlib.sha256(data.encode()).hexdigest()
    path = Path(root) / "approved_cases.json"
    if path.is_symlink():
        raise ValueError("Unsafe manifest path")
    with path.open("x", encoding="utf-8") as file:
        file.write(data)
    for case, plan in zip(cases, json.loads(data)):
        case.update(manifest_digest=digest, instruction_id=plan["instruction_id"],
                    required_assertions=plan["assertion_ids"], objective=plan["objective"],
                    expected_source=plan["expectation_source"], test_data="No values entered",
                    preconditions=[step["value"] for step in plan["preconditions"]],
                    steps=["Check the approved preconditions", "Click the approved control",
                           "Verify the expected text transition"])


def validate(contract, state):
    cases = state.get("test_cases") or []
    data = manifest(contract, state["url"])
    digest = hashlib.sha256(data.encode()).hexdigest()
    if (not state.get("contract_only") or not contract.approved_web_ids
            or [c["id"] for c in cases] != ["contract_" + f.id for f in contract.flows]
            or any(c.get("manifest_digest") != digest or c.get("contract_id") != plan["instruction_id"]
                   or c.get("required_assertions") != plan["assertion_ids"]
                   or c.get("tests") != ["test_" + plan["case_id"]]
                   for c, plan in zip(cases, json.loads(data)))
            or read_json(Path(state["run_dir"]) / "approved_cases.json", None) != json.loads(data)):
        raise ValueError("Execution scope differs from the approved case manifest")


def classify(record, flow):
    evidence = record.get("contract_evidence", [])
    assertions = [(i, s) for i, s in enumerate(flow.steps, 1) if s.action == "assert_text"]
    for (index, step), item in zip(assertions, evidence):
        actual = item.get("actual")
        if (item.get("assertion_id") != f"{flow.id}:{index}" or item.get("expected") != step.value
                or item.get("case_id") != "contract_" + flow.id or item.get("type") != "assert_text"
                or not item.get("timestamp_ns") or actual is None):
            return "inconclusive"
        if item.get("comparison") == "mismatch":
            return "failed" if index == len(flow.steps) else "blocked"
        if item.get("comparison") != "passed" or " ".join(actual.split()) != " ".join(step.value.split()):
            return "inconclusive"
    if len(evidence) != len(assertions) or record["outcome"] != "passed":
        return "inconclusive"
    return "passed"


def finish(record, runtime, flow, secrets):
    record["outcome"] = classify(record, flow)
    if record["outcome"] == "inconclusive":
        record["error"] = "Required assertion evidence was incomplete or automation failed."
    elif record["outcome"] != "passed":
        record["error"] = "Observed text differs from the approved value."
    for item in runtime.evidence:
        if item["comparison"] != "passed":
            item["reason"] = record["error"]
        if item["actual"] is not None:
            # Only publish observed values already approved for this specific field.
            step = flow.steps[int(item["assertion_id"].split(":")[-1]) - 1]
            allowed = {s.value for s in flow.steps if s.action == "assert_text" and s.locator == step.locator}
            item["actual"] = redact(item["actual"], secrets) if item["actual"] in allowed else "[redacted]"
        item["expected"] = redact(item["expected"], secrets)


def pending_row(case, outcome, error):
    name = "test_" + case["id"]
    return {"id": case["id"], "contract_id": case["contract_id"], "file": "qa_contracts.json",
            "test": name, "nodeid": "qa_contracts.json::" + name, "outcome": outcome,
            "checks": 0, "error": error, "duration_s": 0}


def reconcile(cases, rows):
    if not cases or not cases[0].get("manifest_digest"):
        return rows
    results = []
    for case in cases:
        matches = [r for r in rows if r.get("id") == case["id"]]
        if not matches:
            results.append(pending_row(case, "not_run", "Case was not reached."))
            continue
        row = matches[0]
        evidence = row.get("contract_evidence", [])
        if len(matches) > 1 or (row.get("outcome") == "passed" and (
                [item.get("assertion_id") for item in evidence] != case["required_assertions"]
                or any(item.get("case_id") != case["id"] or item.get("comparison") != "passed"
                       or item.get("actual") is None for item in evidence))):
            row = pending_row(case, "inconclusive", "Missing or ambiguous assertion evidence")
        results.append(row)
    return results
