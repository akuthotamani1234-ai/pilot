"""Business verdicts for web cases. Pytest results remain execution telemetry."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Verdict:
    status: str
    kind: str
    reason: str = ""

    @property
    def verified(self):
        return self.kind == "business_verified"


def business_objective(case):
    from .assert_strength import verification_credit

    return (verification_credit(case) == "business" or case.get("kind") == "contract"
            or bool(case.get("required_assertions") or case.get("requirement_test"))
            or case.get("journey") not in (None, "", "form")
            or any((part.get("step") or {}).get("id") == "add_to_cart" for part in case.get("parts") or [])
            or (case.get("kind") == "flow" and case.get("type") != "exploratory"))


def case_verdict(case, rows, *, preflight=None):
    from .assert_strength import verification_credit
    from .approved_web import consistent_pass
    from .web_objectives import CONTROL_PROPERTY_BASES

    preflight = preflight or case.get("preflight_issue")
    if preflight:
        return Verdict("Failed", "script_defect", preflight)
    if case.get("blocked"):
        return Verdict("Blocked", "blocked", case.get("skip_reason") or case.get("automation_note")
                       or "Protected action requires explicit approval.")
    if not rows:
        return Verdict("Not run", "not_run")
    approved = bool(case.get("manifest_digest") and case.get("required_assertions"))
    if approved and len(rows) != 1:
        return Verdict("Inconclusive", "inconclusive", "Ambiguous approved execution evidence.")
    if approved and rows[0].get("outcome") == "passed":
        row = rows[0]
        if (row.get("file") != "qa_contracts.json" or row.get("contract_id") != case.get("contract_id")
                or not case.get("expected_checks") or not consistent_pass(row, case)):
            return Verdict("Inconclusive", "inconclusive", "Missing or invalid mandatory approved assertion evidence.")
        control_only = case.get("expected_source") in CONTROL_PROPERTY_BASES
        if control_only or not any(
            item.get("state") == "postcondition" and item.get("type") not in ("assert_visible", "assert_enabled")
            for item in row["contract_evidence"]
        ):
            return Verdict("Passed", "control_verified", "Approved control property verified.")
        return Verdict("Passed", "business_verified", "All mandatory approved assertions have runtime evidence.")
    failed = next((r for r in rows if r.get("outcome") in ("failed", "error")), None)
    if failed is not None:
        return failure_verdict(failed, case)
    if all(r.get("outcome") == "passed" for r in rows):
        if business_objective(case) or any(r.get("note") or not r.get("checks") for r in rows):
            reason = next((r["note"] for r in rows if r.get("note")), "")
            return Verdict("Inconclusive", "inconclusive", "Mandatory business evidence is incomplete."
                           + (" " + reason if reason else " Use an approved typed outcome for verification."))
        if verification_credit(case) == "smoke":
            return Verdict("Passed", "smoke_passed", "Smoke check passed.")
        return Verdict("Passed", "interaction_passed", "Interaction completed. Business outcome remains unverified.")
    outcomes = {r.get("outcome") for r in rows}
    error = next((r["error"] for r in rows if r.get("error")), "")
    if outcomes <= {"skipped", "blocked"} and ("blocked" in outcomes or error.startswith("Blocked")):
        return Verdict("Blocked", "blocked", error)
    if outcomes <= {"skipped", "not_run", "stopped"}:
        if error.startswith("Not run") or "not_run" in outcomes:
            return Verdict("Not run", "not_run", error)
        if "stopped" in outcomes:
            return Verdict("Stopped", "stopped", error)
        return Verdict("Skipped", "not_run", error)
    if any(r.get("failure_kind") == "environment" for r in rows):
        return Verdict("Inconclusive", "infrastructure_error", error)
    if any(r.get("failure_kind") == "automation" for r in rows):
        return Verdict("Inconclusive", "script_defect", error)
    return Verdict("Inconclusive", "inconclusive", error or "Evidence is incomplete or checks did not all run.")


def failure_verdict(row, case, *, diagnosis=None):
    from .agents.failure_analysis import _rule_classify, _short_error
    from .approved_web import consistent_mismatch

    category = diagnosis or _rule_classify(row)[0]
    reason = _short_error(row.get("error"))
    if category in ("test_defect", "locator", "test_mistake", "test_data"):
        return Verdict("Failed", "script_defect", reason)
    if category in ("auth_problem", "access_restriction"):
        return Verdict("Blocked", "blocked", reason)
    if row.get("failure_kind") in ("environment", "observed_server_error") or category == "infrastructure":
        return Verdict("Inconclusive", "infrastructure_error", reason)
    if case.get("manifest_digest") and consistent_mismatch(row, case):
        return Verdict("Failed", "application_defect", reason)
    return Verdict("Failed" if case.get("manifest_digest") else "Inconclusive", "inconclusive",
                   reason or "The cause or expected outcome remains unverified.")
