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


def review_export(value, url):
    """Use the exact execution manifest, without an approval token or executable code."""
    from urllib.parse import urlsplit
    from .qa_contracts import parse_contract
    contract = parse_contract(value)
    parsed = urlsplit(url)
    if (parsed.query or parsed.fragment or parsed.username or parsed.password
            or not contract.approved_web_ids or contract.android_package
            or any(f.authentication or any(s.sensitive or s.secret_ref for s in f.steps)
                   for f in contract.flows)):
        return None
    raw = manifest(contract, url)
    return dict(approval_required=True, role="anonymous", manifest_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                cases=json.loads(raw), contract=contract.model_dump(exclude_none=True))


def coverage_scope(contract):
    """Group sampled tuples by property and participating controls, independent of values."""
    groups = {}
    mapping = {}
    for flow in contract.flows:
        if not flow.basis:
            continue
        signature = [(s.action, s.locator.model_dump(exclude_none=True)
                      if s.locator and (s.locator.item_path or s.locator.component_tag)
                      else s.locator.value if s.locator else None) for s in flow.steps]
        key = hashlib.sha256(json.dumps([flow.basis, signature]).encode()).hexdigest()[:16]
        group = groups.setdefault(key, dict(property_id=key, basis=flow.basis, members=[]))
        group["members"].append(flow.id)
        mapping[flow.id] = group
    return mapping


def freeze(contract, url, root, cases):
    data = manifest(contract, url)
    digest = hashlib.sha256(data.encode()).hexdigest()
    path = Path(root) / "approved_cases.json"
    if path.is_symlink():
        raise ValueError("Unsafe manifest path")
    with path.open("x", encoding="utf-8") as file:
        file.write(data)
    scopes = coverage_scope(contract)
    from .workflow_evidence import requirements
    for case, plan, flow in zip(cases, json.loads(data), contract.flows):
        checks = requirements(flow, url)
        if checks:
            case["workflow_checks"] = checks
        if case["contract_id"] in scopes:
            case["coverage_scope"] = scopes[case["contract_id"]]
        case["expected_checks"] = [
            [step["action"], step.get("value")] for step in
            plan["preconditions"] + plan["actions"] + [plan["outcome"]] if step["action"].startswith("assert_")]
        case.update(manifest_digest=digest, instruction_id=plan["instruction_id"],
                    required_assertions=plan["assertion_ids"], objective=plan["objective"],
                    expected_source=plan["expectation_source"], test_data="Inputs in approved steps" if contract.generated_web or contract.advanced_web else "No values entered",
                    preconditions=[step["value"] for step in plan["preconditions"]],
                    steps=[step["action"] for step in plan["preconditions"] + plan["actions"] + [plan["outcome"]]],
                    test_data_ref="Approved contract steps")


def validate(contract, state):
    from .workflow_evidence import requirements
    cases = state.get("test_cases") or []
    data = manifest(contract, state["url"])
    digest = hashlib.sha256(data.encode()).hexdigest()
    if (not state.get("contract_only") or not contract.approved_web_ids
            or [c["id"] for c in cases] != ["contract_" + f.id for f in contract.flows]
            or any(c.get("manifest_digest") != digest or c.get("contract_id") != plan["instruction_id"]
                   or c.get("required_assertions") != plan["assertion_ids"]
                   or c.get("tests") != ["test_" + plan["case_id"]]
                   or ("workflow_checks" in c and c["workflow_checks"] != requirements(flow, state["url"]))
                   for c, plan, flow in zip(cases, json.loads(data), contract.flows))
            or read_json(Path(state["run_dir"]) / "approved_cases.json", None) != json.loads(data)):
        raise ValueError("Execution scope differs from the approved case manifest")


def document_witness(row):
    """Older receipts without a main-document witness cannot close new coverage."""
    statuses = row.get("document_statuses")
    return (isinstance(statuses, list) and bool(statuses)
            and all(type(status) is int and 100 <= status < 400 for status in statuses)
            and any(200 <= status < 300 for status in statuses)
            and not row.get("document_response_error"))


def approved_get_witness(row):
    response = row.get("retrieval_response") or {}
    status = response.get("status")
    return response.get("method") == "GET" and type(status) is int and 200 <= status < 300


def classify(record, flow, *, url=None):
    failure = record.get("document_response_error") or {}
    if failure.get("context") == "approved_navigation" and 500 <= failure["status"] < 600:
        return "failed"
    if record.get("document_response_error") or ("document_statuses" in record and not document_witness(record)):
        return "inconclusive"
    evidence = record.get("contract_evidence", [])
    from .workflow_evidence import matches_requirements, requirements
    checks = requirements(flow, url)
    if checks and not matches_requirements(evidence, checks, record.get("retrieval_response")):
        return "inconclusive"
    if (flow.basis == "Declared document destination"
            or any(step.action == "assert_identity" for step in getattr(flow, "steps", ()))) and (
                record.get("outcome") == "passed" and not approved_get_witness(record)):
        return "inconclusive"
    assertions = [(i, s) for i, s in enumerate(flow.steps, 1) if s.action.startswith("assert_")]
    for (index, step), item in zip(assertions, evidence):
        actual = item.get("actual")
        if (item.get("assertion_id") != f"{flow.id}:{index}" or item.get("expression", item.get("expected")) != step.value
                or item.get("case_id") != "contract_" + flow.id or item.get("type") != step.action
                or not item.get("timestamp_ns") or actual is None):
            return "inconclusive"
        if step.action == "assert_range_rejected":
            from .qa_web import range_rejection
            if range_rejection(item.get("range_observation") or {}, step.value) != actual:
                return "inconclusive"
        if step.action == "assert_rows":
            from .qa_web import row_verdict
            if row_verdict(step.value, item.get("rows_observation")) != actual:
                return "inconclusive"
        if step.action == "assert_relation":
            from .qa_values import collection_relation
            result = collection_relation(step.relation, item.get("collections"))
            if result is None or str(result).lower() != actual or item.get("relation") != step.relation:
                return "inconclusive"
        if item.get("comparison") == "mismatch":
            return {"precondition": "blocked", "postcondition": "failed"}.get(item.get("state"), "inconclusive")
        if item.get("comparison") != "passed" or " ".join(actual.split()) != " ".join(item["expected"].split()):
            return "inconclusive"
    if (not assertions or len(evidence) != len(assertions) or record["outcome"] != "passed"
            or record.get("browser_cleanup") or record.get("worker_shutdown_unverified")):
        return "inconclusive"
    return "passed"


def finish(record, runtime, flow, secrets):
    record["outcome"] = classify(record, flow, url=getattr(getattr(runtime, "adapter", None), "start_url", None))
    if record["outcome"] == "inconclusive":
        record["error"] = "Required assertion evidence was incomplete or automation failed."
    elif record["outcome"] != "passed":
        record["error"] = "Observed text differs from the approved value."
    if record["outcome"] == "inconclusive":
        error = record.get("exception_type")
        status = (record.get("document_response_error") or {}).get("status")
        if error == "AccessRestricted" or status in (401, 403, 429):
            record.update(outcome="blocked", failure_kind="access_restriction", error="Access restricted")
        elif status is not None:
            record.update(failure_kind="environment", error=f"Main document HTTP {status}; functional verification unavailable")
        elif error in ("TimeoutError", "ConnectionError") or "assertions_started_ns" not in record:
            record.update(failure_kind="environment", error="Document or target readiness unavailable")
        else:
            record["failure_kind"] = "automation"
    elif record["outcome"] == "blocked":
        record.update(failure_kind="precondition_mismatch",
                      error="Approved prerequisite differs. Recheck the setup before testing the outcome.")
    elif record["outcome"] == "failed":
        if record.get("document_response_error"):
            status = record["document_response_error"]["status"]
            record.update(failure_kind="observed_server_error",
                          error=f"Approved destination returned HTTP {status}. Server cause unconfirmed.")
        else:
            record.update(failure_kind="assertion_mismatch",
                          error="Approved outcome differs. Check the target and expectation before assigning cause.")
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
            if runtime.contract.strict_web or step.action in ("assert_number", "assert_count", "assert_identity"):
                allowed.add(item["actual"])
            if step.action == "assert_relation":
                allowed.update(("true", "false"))
            if step.action == "assert_order":
                allowed.update(("ascending", "descending", "unordered"))
            if step.action == "assert_range_rejected":
                allowed.update(("accepted", "rejected"))
            if step.action == "assert_membership":
                allowed.update(("mixed", "matching", "restored", "nonmatching", "different"))
            item["actual"] = redact(item["actual"], secrets) if item["actual"] in allowed else "[redacted]"
        item["expected"] = redact(item["expected"], secrets)
        if runtime.contract.strict_web:
            item["observed"] = item["actual"]
            item["status"] = item["comparison"]


def pending_row(case, outcome, error):
    name = "test_" + case["id"]
    return {**({"coverage_scope": case["coverage_scope"]} if case.get("coverage_scope") else {}),
            "id": case["id"], "contract_id": case["contract_id"], "file": "qa_contracts.json",
            "test": name, "nodeid": "qa_contracts.json::" + name, "outcome": outcome,
            "checks": 0, "error": error, "duration_s": 0}


def consistent_pass(row, case=None):
    if (row.get("document_response_error") or row.get("browser_cleanup") or row.get("worker_shutdown_unverified")
            or ("document_statuses" in row and not document_witness(row))):
        return False
    evidence = row.get("contract_evidence") or []
    if not isinstance(evidence, list) or any(not isinstance(item, dict) for item in evidence):
        return False
    if any(item.get("type") == "assert_identity" for item in evidence) and not approved_get_witness(row):
        return False
    if not evidence or len(evidence) != row.get("checks"):
        return False
    ids = [e.get("assertion_id") for e in evidence]
    if not all(ids) or len(ids) != len(set(ids)):
        return False
    if case and (ids != case.get("required_assertions") or case["id"] != row.get("id")):
        return False
    if any(item.get("type") in ("assert_identity", "assert_record") for item in evidence) and not case:
        return False
    if case:
        from .workflow_evidence import matches_requirements
        checks = case.get("workflow_checks")
        if checks and not matches_requirements(evidence, checks, row.get("retrieval_response")):
            return False
        if not checks and any(item.get("type") in ("assert_relation", "assert_identity", "assert_record") for item in evidence):
            return False
    if case and case.get("expected_checks") and case["expected_checks"] != [
            [item.get("type"), item.get("expression", item.get("expected"))] for item in evidence]:
        return False
    for item in evidence:
        actual, expected = item.get("actual"), item.get("expected")
        if (not isinstance(actual, str) or not isinstance(expected, str) or not item.get("timestamp_ns")
                or item.get("case_id") != row.get("id") or item.get("comparison") != "passed"
                or not item.get("type", "").startswith("assert_")):
            return False
        if item.get("type") == "assert_relation":
            from .qa_values import collection_relation
            if collection_relation(item.get("relation"), item.get("collections")) is not True:
                return False
        if item.get("type") == "assert_rows":
            from .qa_web import row_verdict
            if row_verdict(expected, item.get("rows_observation")) != actual:
                return False
        if item.get("type") == "assert_range_rejected":
            from .qa_web import range_rejection
            try:
                if range_rejection(item.get("range_observation") or {}, item.get("expression", "")) != actual:
                    return False
            except (ValueError, ArithmeticError, TypeError):
                return False
        if item.get("status") is not None and item.get("observed") != expected:
            return False
        if " ".join(actual.split()) != " ".join(expected.split()):
            return False
    return any(item.get("state") == "postcondition" for item in evidence)


def consistent_mismatch(row, case):
    """A failed approved comparison must bind to an actual, readable postcondition."""
    evidence = row.get("contract_evidence") or []
    ids = case.get("required_assertions") or []
    if not isinstance(evidence, list) or any(not isinstance(item, dict) for item in evidence):
        return False
    if (row.get("file") != "qa_contracts.json" or row.get("failure_kind") != "assertion_mismatch" or not evidence or
            row.get("id") != case.get("id") or row.get("contract_id") != case.get("contract_id") or
            not document_witness(row) or row.get("browser_cleanup") or row.get("worker_shutdown_unverified") or
            len(evidence) > len(ids) or case.get("workflow_checks")):
        return False
    checks = case.get("expected_checks") or []
    if len(checks) != len(ids):
        return False
    for index, (item, assertion_id) in enumerate(zip(evidence, ids)):
        actual, expected = item.get("actual"), item.get("expected")
        if (item.get("assertion_id") != assertion_id or item.get("case_id") != case["id"] or
                not item.get("timestamp_ns") or not isinstance(actual, str) or not isinstance(expected, str) or
                actual == "[redacted]" or expected == "[redacted]" or
                [item.get("type"), item.get("expression", expected)] != checks[index]):
            return False
        equal = " ".join(actual.split()) == " ".join(expected.split())
        if index == len(evidence) - 1:
            if item.get("type") not in ("assert_text", "assert_value", "assert_checked", "assert_url"):
                return False
            return not equal and item.get("comparison") == "mismatch" and item.get("state") == "postcondition"
        if not equal or item.get("comparison") != "passed":
            return False
    return False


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
        if case.get("coverage_scope"):
            row = dict(row, coverage_scope=case["coverage_scope"])
        if len(matches) > 1 or (row.get("outcome") == "passed" and not consistent_pass(row, case)):
            row = pending_row(case, "inconclusive", "Missing or ambiguous assertion evidence")
        results.append(row)
    return results


def verified_options(root, url):
    """Credit exact tuples only from a complete, scope-matched manifest with independent readbacks."""
    from .qa_contracts import parse_contract
    root = Path(root)
    contract = parse_contract(read_json(root / "qa_contracts.json", {}))
    cases = read_json(root / "test_cases.json", [])
    validate(contract, dict(run_dir=root, contract_only=True, test_cases=cases, url=url))
    rows = reconcile(cases, read_json(root / "results.json", []))
    factors, covered = [], []
    for flow, row in zip(contract.flows, rows):
        if flow.basis != "Approved option retention":
            continue
        if row["outcome"] != "passed" or classify(row, flow, url=url) != "passed" or not document_witness(row):
            raise ValueError("Resolve failed, uncertain or pre-document-gate cases before extending the sample")
        selected = [(s.locator.value, s.value) for s in flow.steps if s.action == "select"]
        asserted = [(s.locator.value, s.value) for s in flow.steps if s.action == "assert_value"]
        controls = [key.removeprefix("#") for key, _ in selected]
        if (not selected or len(set(controls)) != len(selected) or selected != asserted
                or (factors and factors != controls)
                or [s.action for s in flow.steps] != [a for a in ("assert_enabled", "select", "assert_value")
                                                       for _ in controls]):
            raise ValueError("Expected an approved selection and readback for each control")
        factors = controls
        covered.append([value for _, value in selected])
    if not covered:
        raise ValueError("No verified option combinations on this URL")
    return dict(factors=factors, rows=covered, run=root.name)


def merge_verified_options(roots, url):
    if not 1 <= len(roots) <= 8:
        raise ValueError("Choose one to eight completed runs")
    reports = [verified_options(root, url) for root in roots]
    factors = reports[0]["factors"]
    if any(report["factors"] != factors for report in reports):
        raise ValueError("Cannot combine evidence for different controls")
    rows = list(dict.fromkeys(tuple(row) for report in reports for row in report["rows"]))
    return dict(factors=factors, rows=rows, run=",".join(report["run"] for report in reports))


def closure_result(model, root, url):
    from .web_objectives import measure_pairs
    root = Path(root)
    names = model["closure"]["baseline"]["run"].split(",")
    if any(Path(name).name != name or name.startswith(".") or not name for name in names):
        raise ValueError("Invalid baseline")
    baseline = merge_verified_options([root.parent / name for name in names], url)
    actual = verified_options(root, url)
    target = model["combinations"]
    if actual["factors"] != baseline["factors"] or actual["rows"] != target["rows"]:
        raise ValueError("Unexpected follow-up scope")
    return dict(before=measure_pairs(target, baseline["rows"]),
                after=measure_pairs(target, baseline["rows"] + actual["rows"]),
                runs=[*names, actual["run"]])


def flow_signature(flow):
    """Identify an exact scenario independently of scheduler IDs and worker isolation.

    Component identities, navigation, expectations and other execution semantics
    remain in the signature; changed records do not inherit old coverage.
    """
    return flow.model_dump_json(exclude={"id", "isolated"})


def prior_navigation_paths(verified_scope):
    """Historical paths are scheduling hints only. Never transfer a verdict to another flow."""
    paths = set()
    for signature in verified_scope or ():
        try:
            steps = json.loads(signature)["steps"]
        except (ValueError, KeyError, TypeError):
            continue
        for step in steps:
            if step.get("action") == "assert_url" and step.get("value"):
                paths.add(step["value"])
    return paths


def catalog_gap(proposals, verified_scope):
    """Compare the current, fixed proposal set against validated evidence, never IDs alone."""
    from .qa_contracts import Flow

    current = {}
    missing = []
    # Count typed expectation sources separately from cases. A hundred
    # records with one consistency rule do not establish a hundred features.
    by_basis = {}
    for raw in proposals:
        flow = Flow.model_validate(raw)
        if flow.id in current:
            raise ValueError("Duplicate proposed case")
        key = flow_signature(flow)
        current[flow.id] = key
        bucket = by_basis.setdefault(flow.basis or "unspecified", dict(proposed=0, matched_receipts=0, pending=0))
        bucket["proposed"] += 1
        bucket["matched_receipts" if key in verified_scope else "pending"] += 1
        if key not in verified_scope:
            missing.append(flow.id)
    return dict(unit="contracts", by_expectation_basis=by_basis, total=len(current), verified=len(current)-len(missing),
                remaining=len(missing), missing=sorted(missing),
                historical_receipts=len(verified_scope),
                distinct_scenarios_seen=len(verified_scope.union(current.values())),
                outside_current_scope=len(verified_scope.difference(current.values())),
                evidence_scope="Prior approved receipts; current application version not established")


def reviewed_catalog_scope(roots, url):
    """Credit evidence-complete flows; leave missing or conflicting receipts open.

    A partially executed batch is useful evidence for the independently verified
    cases. It must not prevent the remaining cases from being reviewed again,
    and it must not erase a conflicting outcome from another supplied run.
    """
    from .qa_contracts import parse_contract, property_start
    if not 1 <= len(roots) <= 8:
        raise ValueError("Choose one to eight completed runs")
    verified, unresolved = set(), set()
    pure_root_option_batch = True
    for root in roots:
        root = Path(root)
        contract = parse_contract(read_json(root / "qa_contracts.json", {}))
        if not contract.advanced_web or not contract.approved_web_ids:
            raise ValueError("Only approved advanced discovery runs may supply coverage")
        cases = read_json(root / "test_cases.json", [])
        validate(contract, dict(run_dir=root, contract_only=True, test_cases=cases, url=url))
        rows = reconcile(cases, read_json(root / "results.json", []))
        if len(rows) != len(contract.flows):
            raise ValueError("Incomplete prior run")
        pure_root_option_batch &= all(
            flow.basis == "Approved option retention" and property_start(flow.steps) == 0
            and row["outcome"] == "passed" and classify(row, flow, url=url) == "passed" and document_witness(row)
            for flow, row in zip(contract.flows, rows))
        for flow, row in zip(contract.flows, rows):
            signature = flow_signature(flow)
            if row["outcome"] == "passed" and classify(row, flow, url=url) == "passed":
                if document_witness(row):
                    verified.add(signature)
                # Pre-gate passes are historical, not verified or contradictory outcomes.
            elif (row["outcome"] == "not_run" and not row.get("checks")
                  and not row.get("contract_evidence")):
                # No attempt, no verdict: a later independently verified
                # receipt can close this gap. Never ignore observed failures.
                continue
            else:
                unresolved.add(signature)
    # Preserve the existing finite-option closure algorithm. All supplied
    # manifests are validated even when this specialized path is selected.
    if pure_root_option_batch:
        return None
    return verified - unresolved
