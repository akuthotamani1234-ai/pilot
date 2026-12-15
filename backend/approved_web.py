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
        split = next((i for i, step in enumerate(steps) if not step["action"].startswith("assert_")), 0)
        cases.append({
            "instruction_id": flow.id, "case_id": "contract_" + flow.id, "objective": flow.title,
            "mode": "advanced" if contract.advanced_web else "strict" if contract.strict_web else "approved",
            "frame": flow.frame, "isolated": flow.isolated, "setup_url": url, "preconditions": steps[:split], "actions": steps[split:-1],
            "outcome": steps[-1], "expectation_source": flow.basis or ("Explicit user instruction" if contract.generated_web else "Owner-approved web contract"),
            "assertion_ids": [f"{flow.id}:{i}" for i, step in enumerate(steps, 1)
                              if step["action"].startswith("assert_")],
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
                    expected_source=plan["expectation_source"], test_data="Inputs in approved steps" if contract.generated_web or contract.advanced_web else "No values entered",
                    preconditions=[step["value"] for step in plan["preconditions"]],
                    steps=[step["action"] for step in plan["preconditions"] + plan["actions"] + [plan["outcome"]]],
                    test_data_ref="Approved contract steps")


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
    assertions = [(i, s) for i, s in enumerate(flow.steps, 1) if s.action.startswith("assert_")]
    for (index, step), item in zip(assertions, evidence):
        actual = item.get("actual")
        if (item.get("assertion_id") != f"{flow.id}:{index}" or item.get("expression", item.get("expected")) != step.value
                or item.get("case_id") != "contract_" + flow.id or item.get("type") != step.action
                or not item.get("timestamp_ns") or actual is None):
            return "inconclusive"
        if item.get("comparison") == "mismatch":
            return "blocked" if item["state"] == "precondition" else "failed"
        if item.get("comparison") != "passed" or " ".join(actual.split()) != " ".join(item["expected"].split()):
            return "inconclusive"
    if not assertions or len(evidence) != len(assertions) or record["outcome"] != "passed":
        return "inconclusive"
    return "passed"


def finish(record, runtime, flow, secrets):
    record["outcome"] = classify(record, flow)
    if record["outcome"] == "inconclusive":
        record["error"] = "Required assertion evidence was incomplete or automation failed."
    elif record["outcome"] != "passed":
        record["error"] = "Observed text differs from the approved value."
    if record["outcome"] == "inconclusive":
        error = record.get("exception_type")
        if error == "AccessRestricted":
            record.update(outcome="blocked", failure_kind="access_restriction", error="Access restricted")
        elif error in ("TimeoutError", "ConnectionError") or "assertions_started_ns" not in record:
            record.update(failure_kind="environment", error="Document or target readiness unavailable")
        else:
            record["failure_kind"] = "automation"
    elif record["outcome"] == "failed":
        record["failure_kind"] = "assertion_mismatch"
    for item in runtime.evidence:
        if item["type"] == "assert_same":
            item["expected"] = "[redacted]"
            if item["actual"] is not None:
                item["actual"] = "[redacted]"
            continue
        if item["comparison"] != "passed":
            item["reason"] = record["error"]
        if item["actual"] is not None:
            # Only publish observed values already approved for this specific field.
            step = flow.steps[int(item["assertion_id"].split(":")[-1]) - 1]
            allowed = {s.value for s in flow.steps if s.action.startswith("assert_") and s.locator == step.locator}
            if runtime.contract.strict_web or step.action in ("assert_number", "assert_count"):
                allowed.add(item["actual"])
            item["actual"] = redact(item["actual"], secrets) if item["actual"] in allowed else "[redacted]"
        item["expected"] = redact(item["expected"], secrets)
        if runtime.contract.strict_web:
            item["observed"] = item["actual"]
            item["status"] = item["comparison"]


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
                not evidence or row.get("checks", 0) != len(evidence) or [item.get("assertion_id") for item in evidence] != case.get("required_assertions")
                or any(item.get("case_id") != case["id"] or item.get("comparison") != "passed"
                       or item.get("actual") is None for item in evidence))):
            row = pending_row(case, "inconclusive", "Missing or ambiguous assertion evidence")
        results.append(row)
    return results
