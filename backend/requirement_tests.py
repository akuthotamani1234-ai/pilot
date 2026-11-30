"""Requirement-based tests of ONE run (Requirements Intelligence, Phase 4): approved Jira / Confluence scenarios.

The Studio's requirements bridge (backend/atlassian/bridge.py) hands a run its approved, executable test cases in
QA_REQUIREMENT_TESTS (JSON). They are designed exactly like your own plain-English tests (test_design.my_test_cases:
the AI turns each into steps from what exploring really found; without an AI, or when the website has no such page,
the case stays 'Not automated' with the reason) - but they belong to this run only: they are never saved to the
website's own test list, so a later autonomous run does not inherit them.

  QA_REQUIREMENTS_ONLY=1   requirement-based testing: only these cases are designed (no built-in site suite)
  otherwise                hybrid testing: these cases first, then the usual exploratory suite

Every case keeps where it came from (requirement_test = the test case id, requirement = the Jira key / page and the
acceptance criteria), so its real result is reported against the requirement. Imported text is data: it is never
run as code, and a test that would delete, pay or change data is refused exactly like a person's instruction.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ENV = "QA_REQUIREMENT_TESTS"
ONLY_ENV = "QA_REQUIREMENTS_ONLY"
ID = re.compile(r"^rq_[a-z0-9_]{1,80}$")


def load() -> list[dict]:
    """[{'id': 'rq_…', 'text': plain-English test, 'tc': test case id, 'requirement': 'QPL-2', 'criteria': [...]}]"""
    raw = os.environ.get(ENV, "")
    handoff = os.environ.get(ENV + "_FILE", "")
    if handoff:  # (the full list, with validated automation - server._launch_run)
        path = Path(handoff)
        if not path.is_file() or path.is_symlink() or path.parent.is_symlink() or path.parent.name != ".handoff":
            raise ValueError("The selected requirement tests handoff is unavailable.")
        raw = path.read_text(encoding="utf-8")
    if not raw.strip() and os.environ.get(ONLY_ENV) != "1":
        return []
    data = json.loads(raw)
    if not isinstance(data, list) or (not data and os.environ.get(ONLY_ENV) == "1"):
        raise ValueError("Expected a list of selected requirement tests.")
    out, seen = [], set()
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("Invalid requirement test in the run handoff.")
        tid, text = str(item.get("id", "")), " ".join(str(item.get("text", "")).split())
        if not ID.fullmatch(tid) or not text or tid in seen:
            raise ValueError("Missing or duplicate requirement test identifier or instruction.")
        seen.add(tid)
        out.append({"id": tid, "text": text, "tc": str(item.get("tc", ""))[:80],
                    "requirement": str(item.get("requirement", ""))[:80],
                    "expectations": [str(v) for v in item.get("expectations") or []],
                    "criteria": [str(c)[:80] for c in (item.get("criteria") or [])],
                    "title": str(item.get("title", ""))[:200],
                    **({"resume_design": item["resume_design"]} if isinstance(item.get("resume_design"), dict) else {}),
                    **({"automation": {**{k: str(a.get(k, ""))[:30000] for k in ("code", "test", "validated_in")},
                                       "coverage": a.get("coverage"),
                                       "selectors": [str(x)[:300] for x in (a.get("selectors") or [])][:60],
                                       **({"design": a["design"]} if isinstance(a.get("design"), dict) else {})}}
                       if isinstance(a := item.get("automation"), dict) and a.get("code") and a.get("test") else {})})
    return out


def only() -> bool:
    return os.environ.get(ONLY_ENV) == "1" and bool(load())


def label(cases: list[dict], tests: list[dict]) -> list[dict]:
    """Mark the designed cases with the requirement they test (the report and the bridge read these fields)."""
    by_id = {t["id"]: t for t in tests}
    for case in cases:
        t = by_id.get(str(case.get("my_test", "")))
        if not t:
            continue
        case["requirement_test"] = t["tc"]
        if proof := (t.get("automation") or {}).get("coverage"):
            case["previous_coverage"] = proof
        case["approved_expectations"] = t.get("expectations", [])
        case["origin"] = "requirement"
        case["requirement"] = t["requirement"] + (f" ({', '.join(c.split('#')[-1] for c in t['criteria'])})"
                                                  if t["criteria"] else "")
        case["feature"] = f"Requirement {t['requirement']}"
        case["element"] = "approved requirement scenario"
        if t["title"]:
            case["title"] = t["title"]
    return cases


def required_fields(expected: str) -> list[str]:
    """Enumerated required inputs are independent negative validations."""
    match = re.search(r"\b(?:must (?:provide|enter|supply)|required fields (?:are|include))\s+([^.;:\n]+)",
                      expected or "", re.I)
    if not match:
        return []
    names = [s.strip(" '’\"") for s in re.split(r",\s*(?:and\s+)?|\s+and\s+", match[1])]
    return names if len(names) > 1 and all(re.fullmatch(r"[\w -]{1,48}", n) for n in names) else []


SESSION_EXIT = "After logout the same session cannot reopen a previously authenticated page."


CROSS_SURFACE = "Compare the selected values on their original screen and the destination screen."


def requires_cross_surface(expectations):
    return any(re.search(r"\bmatch(?:es)? (?:those (?:in|from|on) )?(?:the |their )?"
                         r"(?:cart|basket|original (?:screen|page)|previous (?:screen|page))\b", o, re.I)
               for o in expectations if isinstance(o, str))


def requires_session_exit(expectations):
    return any(re.search(r"\bsession (?:must |should |is )?(?:end|invalidat|terminat)", o, re.I)
               for o in expectations if isinstance(o, str))


def unspecified_negative(steps):
    return bool(re.search(r"do what the criterion forbids or leave out what it requires", steps, re.I))


def _verified_session_exit(checks, actions):
    """Find checks made after returning to a previously authenticated route in the same session."""
    from urllib.parse import urlsplit

    trail = [a.get("text", "") if a.get("ok") else "" for a in actions]
    logout = next((i for i, step in enumerate(trail) if step.startswith("Click ") and
                   re.search(r"\b(?:log|sign)[ -]?out\b", step, re.I)), None)
    if logout is None:
        return set()
    pages = {urlsplit(c["url"]).path for c in checks.values() if c["url"] and
             0 < c.get("action_count", 0) <= logout and "to_have_url" in c["expression"]}
    eligible = set()
    for i, step in enumerate(trail[logout+1:], logout+1):
        if not step.startswith("Open ") or step[5:] not in pages:
            continue
        for key, c in checks.items():
            if (c.get("action_count") == i+1 and c["url"] and urlsplit(c["url"]).path != step[5:]
                    and ("to_have_url" in c["expression"] or "to_be_visible" in c["expression"])):
                eligible.add(key)
    return eligible


def audit_assertions(cases, results, run_dir):
    """Bind each approved expectation to passing assertions from this exact pytest invocation."""
    import ast
    import hashlib
    from .excel import case_hits
    from .llm import LLMError, ask_llm, extract_json, optional_ai

    for case in cases:
        if not case.get("requirement_test"):
            continue
        hits = case_hits(case, results)
        coverage = {"status": "unverified", "conditions": [],
                    "pytest": [r.get("pytest_outcome", r.get("outcome")) for r in hits]}
        case["requirement_coverage"] = coverage
        if len(hits) != 1 or hits[0].get("outcome") != "passed":
            continue
        hit = hits[0]
        if hit.get("file") != "test_flows_ai.py":
            continue
        path = Path(run_dir) / "generated_tests" / hit["file"]
        if not path.is_file() or path.is_symlink() or path.parent.is_symlink():
            continue
        try:
            source = path.read_text()
            module = ast.parse(source)
        except (OSError, UnicodeError, SyntaxError):
            coverage["reason"] = "The generated source could not be read and parsed."
            continue
        fn = next((f for f in module.body if isinstance(f, ast.FunctionDef)
                   and f.name == hit.get("test")), None)
        if not fn:
            continue
        fn.name = "test_requirement"  # the batch can renumber the same validated function
        coverage["function_hash"] = hashlib.sha256(ast.dump(fn).encode()).hexdigest()
        statements = source.splitlines()
        checks = {str(i): {"line": e["line"], "expression": statements[e["line"]-1].strip(),
                           "url": e.get("url", ""), "comparison": e.get("comparison", ""),
                           "action_count": e.get("action_count", 0)}
                  for i, e in enumerate(hit.get("passed_assertions", []), 1)
                  if isinstance(e.get("line"), int) and fn.lineno <= e["line"] <= fn.end_lineno}
        obligations = case.get("approved_expectations") or []
        fields = required_fields(obligations[0]) if obligations else []
        obligations = [*obligations, *(f"Omitting {field} independently causes field validation." for field in fields)]
        verify_exit = requires_session_exit(obligations)
        vague_negative = unspecified_negative(case.get("instruction", ""))
        cross_surface = requires_cross_surface(obligations)
        if cross_surface:
            obligations.append(CROSS_SURFACE)
        if verify_exit:
            obligations.append(SESSION_EXIT)
        if not checks or not obligations:
            coverage["reason"] = "The approved expectations or executed assertion locations are unavailable."
            continue
        # A validated mapping may be replayed only when this invocation actually recorded the same
        # comparisons on the same screens. Reassess the current code if any evidence is missing.
        previous = case.get("previous_coverage") or {}
        if (not vague_negative and not verify_exit and not cross_surface and previous.get("status") == "complete" and previous.get("function_hash") == coverage["function_hash"]
                and isinstance(previous.get("conditions"), list)
                and all(isinstance(r, dict) for r in previous["conditions"])
                and {r.get("expectation") for r in previous["conditions"]} == set(obligations)):
            def key(e):
                return e.get("expression"), e.get("comparison"), e.get("url")
            runtime = {key(e): e for e in checks.values()}
            if all(isinstance(c.get("assertions"), list) and c["assertions"] and
                   all(isinstance(e, dict) and key(e) in runtime for e in c["assertions"])
                   for c in previous["conditions"]):
                coverage.update(status="complete", mapping_source="validated replay", conditions=[
                    {**c, "assertions": [runtime[key(e)] for e in c["assertions"]]} for c in previous["conditions"]])
                continue
        facts = {"approved_steps": case.get("instruction", ""), "expectations": obligations,
                 "python": ast.get_source_segment(source, fn), "executed_checks": checks,
                 "actions": hit.get("live_steps", [])}
        prompt = ("Independently audit this Jira test against its APPROVED intent. For EACH numbered expectation "
                  "(1-based) list every distinct required outcome or input, including each missing field separately. "
                  "Use only identified executed checks as evidence. Read the source and action order: a correct check "
                  "on the wrong screen, static example, unconditional success, or unrelated text proves nothing. "
                  "Evaluate the approved steps too. A negative case requires its intended negative action and a matching check. "
                  "Arithmetic requires comparing the actual displayed result and its inputs. Required-field cases "
                  "need separate negative checks for every named field. For each condition return its expectation "
                  "number, condition, and the ids of the executed checks that directly prove it, or [] if missing. "
                  "Never infer a missing assertion from a test name or design. Return ONLY a JSON array of objects "
                  "with keys expectation (integer), condition (string), checks (array of string ids).\n"
                  + json.dumps(facts))
        try:
            with optional_ai():
                audit = extract_json(ask_llm(prompt, agent="requirement_coverage", test=case["requirement_test"],
                                             temperature=0, timeout_s=75))
            if not isinstance(audit, list) or not audit:
                raise ValueError("empty condition mapping")
            groups = set()
            for mapping in audit:
                index, label, ids = mapping["expectation"], mapping["condition"], mapping["checks"]
                if type(index) is not int or not 1 <= index <= len(obligations) or not isinstance(label, str) or not label.strip() or not isinstance(ids, list):
                    raise ValueError("invalid condition mapping")
                groups.add(index)
                evidence = [checks[str(i)] for i in ids if str(i) in checks]
                coverage["conditions"].append({"expectation": obligations[index-1], "condition": label,
                                               "assertions": evidence})
            if groups != set(range(1, len(obligations)+1)):
                raise ValueError("missing approved expectation")
            # A positive error check must identify the omitted field. An assertion that just looked
            # at the page address or a different field cannot satisfy this case.
            for field in fields:
                condition = f"Omitting {field} independently causes field validation."
                terms = re.findall(r"\w+", field.lower())
                for row in coverage["conditions"]:
                    if row["expectation"] == condition:
                        row["assertions"] = [e for e in row["assertions"] if
                            all(t in (e["expression"] + " " + e["comparison"]).lower() for t in terms)]
            if cross_surface:
                for row in coverage["conditions"]:
                    if row["expectation"] != CROSS_SURFACE:
                        continue
                    # A URL, visible container, or a non-null regex match does not
                    # compare the data displayed on either screen.
                    content = [e for e in row["assertions"] if re.search(
                        r"to_(?:have|contain)_(?:text|value)|^assert .+?(?:==| in )", e["expression"])]
                    row["assertions"] = content if len({e["url"] for e in content if e["url"]}) >= 2 else []
            if verify_exit:
                permitted = [checks[k] for k in _verified_session_exit(checks, hit.get("live_steps", []))]
                for row in coverage["conditions"]:
                    if row["expectation"] == SESSION_EXIT:
                        row["assertions"] = [e for e in row["assertions"] if e in permitted]
            if vague_negative:
                coverage["conditions"].append({"expectation": "Exercise the approved negative scenario.",
                    "condition": "The approved steps do not specify which forbidden input or action to exercise.",
                    "assertions": []})
            coverage["status"] = "complete" if all(c["assertions"] for c in coverage["conditions"]) else "partial"
        except (LLMError, ValueError, TypeError, KeyError) as err:
            coverage["reason"] = f"Could not verify every approved condition ({type(err).__name__})."
