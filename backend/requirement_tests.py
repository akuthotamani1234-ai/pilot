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
        case["criterion_ids"] = t.get("criteria", [])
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


def cited_negative_steps(case):
    """Resolve a placeholder only when its own cited criterion specifies the negative condition."""
    if not unspecified_negative(" ".join(case.get("steps") or [])):
        return []
    for entry in case.get("evidence") or []:
        if entry.get("criterion") not in (case.get("criterion_ids") or []):
            continue
        text = entry.get("text") or ""
        if requires_session_exit([text]) and re.search(r"\b(?:log|sign)[ -]?out\b", text, re.I):
            return [text, SESSION_EXIT]
        if (re.search(r"\bgiven\b[^.,;]*(?:empty|blank|missing|invalid|incorrect)\b", text, re.I)
                and re.search(r"\bwhen\b.+\bthen\b.*(?:error|validation|reject|denied)", text, re.I)):
            return [text]
    return []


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
        landing = {e["url"] for e in checks.values() if logout < e.get("action_count", 0) <= i
                   and "to_have_url" in e["expression"] and e["url"]}
        for key, c in checks.items():
            if (c.get("action_count") == i+1 and c["url"] in landing and urlsplit(c["url"]).path != step[5:]
                    and ("to_have_url" in c["expression"] or "to_be_visible" in c["expression"])):
                eligible.add(key)
    return eligible


def whole_field_problem(function, expectations):
    """A numeric substring is insufficient when approval requires the entire field to parse."""
    import ast
    if not any(re.search(r"fully parseable|entire (?:original )?(?:field|amount)|whole (?:field|amount)", e, re.I)
               for e in expectations if isinstance(e, str)):
        return ""
    for call in ast.walk(function):
        if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute):
            continue
        if call.func.attr not in ("search", "match", "findall") or not call.args:
            continue
        pattern = call.args[0]
        if isinstance(pattern, ast.Constant) and isinstance(pattern.value, str):
            regex = pattern.value
            if (r"\d" in regex or "[0-9" in regex) and not (
                    regex.startswith(("^", r"\A")) and regex.endswith(("$", r"\Z", r"\z"))):
                return ("Full-field numeric validation requires checking the complete displayed field including its "
                        "sign. Use re.fullmatch or parse the entire normalized value. A numeric substring accepts "
                        "invalid suffixes and can discard a leading minus sign.")
    return ""


def _cross_screen_equalities(function, reads):
    """Recognize direct equality of independently captured values, even when asserted on one screen."""
    import ast
    by_line = {}
    for read in reads:
        if read.get("url") and read.get("method") != "count":
            by_line.setdefault(read.get("line"), set()).add(read["url"])
    values, comparisons = {}, {}

    def inputs(expr):
        sites = set()
        for node in ast.walk(expr):
            if isinstance(node, ast.Name):
                sites.update(values.get(node.id, ()))
            if isinstance(node, ast.Call):
                sites.update(by_line.get(node.lineno, ()))
        return sites

    for stmt in sorted((s for s in ast.walk(function) if isinstance(s, ast.stmt)), key=lambda s: s.lineno):
        if isinstance(stmt, ast.Assign):
            sites = inputs(stmt.value)
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    values[target.id] = sites
        elif isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            call = stmt.value
            if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and call.func.attr in ("append", "extend"):
                dest = values.setdefault(call.func.value.id, set())
                for arg in call.args:
                    dest.update(inputs(arg))
        elif isinstance(stmt, ast.Assert) and isinstance(stmt.test, ast.Compare):
            cmp = stmt.test
            if len(cmp.ops) != 1 or not isinstance(cmp.ops[0], ast.Eq):
                continue
            # Cardinality and arithmetic alone never show matching row values.
            if any(isinstance(n, ast.BinOp) or (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                   and n.func.id in ("len", "sum", "min", "max")) for n in ast.walk(cmp)):
                continue
            a, b = inputs(cmp.left), inputs(cmp.comparators[0])
            if len(a) == len(b) == 1 and a.isdisjoint(b):
                comparisons[stmt.lineno] = sorted(a | b)
    return comparisons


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
            if SESSION_EXIT not in obligations:
                obligations.append(SESSION_EXIT)
        if not checks or not obligations:
            coverage["reason"] = "The approved expectations or executed assertion locations are unavailable."
            continue
        # A validated mapping may be replayed only when this invocation actually recorded the same
        # comparisons on the same screens. Reassess the current code if any evidence is missing.
        previous = case.get("previous_coverage") or {}
        if (not vague_negative and not cross_surface and previous.get("status") == "complete" and previous.get("function_hash") == coverage["function_hash"]
                and isinstance(previous.get("conditions"), list)
                and all(isinstance(r, dict) for r in previous["conditions"])
                and {r.get("expectation") for r in previous["conditions"]} == set(obligations)):
            def key(e):
                return e.get("expression"), e.get("comparison"), e.get("url"), e.get("action_count")
            runtime = {key(e): e for e in checks.values()}
            exit_checks = {key(checks[i]) for i in _verified_session_exit(checks, hit.get("live_steps", []))} if verify_exit else set()
            if all(isinstance(c.get("assertions"), list) and c["assertions"] and
                   all(isinstance(e, dict) and key(e) in runtime and
                       (c.get("expectation") != SESSION_EXIT or key(e) in exit_checks) for e in c["assertions"])
                   for c in previous["conditions"]):
                coverage.update(status="complete", mapping_source="validated replay", conditions=[
                    {**c, "assertions": [runtime[key(e)] for e in c["assertions"]]} for c in previous["conditions"]])
                continue
        facts = {"approved_steps": case.get("instruction", ""), "expectations": obligations,
                 "python": ast.get_source_segment(source, fn), "executed_checks": checks,
                 "actions": hit.get("live_steps", []), "observed_reads": hit.get("dom_reads", [])}
        prompt = ("Independently audit this Jira test against its APPROVED intent. For EACH numbered expectation "
                  "(1-based) list every distinct required outcome or input, including each missing field separately. "
                  "Use only identified executed checks as evidence. Read the source and action order: a correct check "
                  "on the wrong screen, static example, unconditional success, or unrelated text proves nothing. "
                  "Evaluate the approved steps too. A negative case requires its intended negative action and a matching check. "
                  "Arithmetic requires comparing the actual displayed result and its inputs. Required-field cases "
                  "need separate negative checks for every named field. For each condition return its expectation "
                  "number, condition, and the ids of the executed checks that directly prove it, or [] if missing. "
                  "Seeing a container does not assert its message text. A present image element does not prove that it loaded. "
                  "For two-screen comparisons distinguish DOM reads from literal data. Never infer a missing assertion "
                  "from a test name or design. Return ONLY a JSON array of objects "
                  "with keys expectation (integer), condition (string), checks (array of string ids).\n"
                  + json.dumps(facts))
        try:
            with optional_ai():
                for attempt in range(2):
                    answer = ask_llm(prompt, agent="requirement_coverage", test=case["requirement_test"],
                                     temperature=0, timeout_s=75)
                    try:
                        audit = extract_json(answer)
                        break
                    except LLMError:
                        if attempt:
                            raise ValueError("unreadable JSON") from None
                        prompt += "\nThe previous response was unreadable. Return only the requested compact JSON array."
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
                equalities = _cross_screen_equalities(fn, hit.get("dom_reads", []))
                quantity_reads = {r["url"] for r in hit.get("dom_reads", []) if r.get("url") and
                                  re.search(r"quantit|qty", r.get("selector", "") + " " +
                                            (statements[r["line"]-1] if 0 < r.get("line", 0) <= len(statements) else ""), re.I)}
                for row in coverage["conditions"]:
                    quantity_comparison = re.search(r"quantit(?:y|ies)", row["expectation"], re.I) and re.search(
                        r"cart|summary|both screens", row["expectation"], re.I)
                    if quantity_comparison and len(quantity_reads) < 2:
                        row["assertions"] = []

                    if row["expectation"] != CROSS_SURFACE:
                        continue
                    # A URL, visible container, or a non-null regex match does not
                    # compare the data displayed on either screen.
                    content = [e for e in row["assertions"] if re.search(
                        r"to_(?:have|contain)_(?:text|value)|^assert .+?(?:==| in )", e["expression"])]
                    if len({e["url"] for e in content if e["url"]}) >= 2:
                        row["assertions"] = content
                    else:
                        row["assertions"] = [dict(e, input_urls=equalities[e["line"]]) for e in row["assertions"]
                                             if e["line"] in equalities and e["url"] in equalities[e["line"]]]
            if verify_exit:
                permitted = [checks[k] for k in _verified_session_exit(checks, hit.get("live_steps", []))]
                for row in coverage["conditions"]:
                    if row["expectation"] == SESSION_EXIT:
                        row["assertions"] = [e for e in row["assertions"] if e in permitted]
            if vague_negative:
                coverage["conditions"].append({"expectation": "Exercise the approved negative scenario.",
                    "condition": "The approved steps do not specify which forbidden input or action to exercise.",
                    "assertions": []})
            if defect := whole_field_problem(fn, obligations):
                coverage["conditions"].append({"expectation": "Validate the entire approved field.",
                                               "condition": defect, "assertions": []})
            coverage["status"] = "complete" if all(c["assertions"] for c in coverage["conditions"]) else "partial"
        except LLMError as err:
            coverage["verification_error"] = "provider"
            category = err.diagnostics.get("classification")
            actions = {"quota": "Check the provider quota and billing.", "credentials": "Check the configured API key.",
                       "timeout": "The provider timed out. Retry verification later.",
                       "temporary": "The provider is temporarily unavailable. Retry verification later.",
                       "queue_timeout": "The provider queue timed out. Retry verification later.",
                       "connection": "Check the provider network connection."}
            coverage["reason"] = "Coverage provider request failed. " + actions.get(category, "Check provider availability and settings.")
        except (ValueError, TypeError, KeyError):
            coverage["verification_error"] = "mapping"
            coverage["reason"] = "The verifier returned an unreadable or incomplete condition mapping. Retry coverage verification."

def coverage_dimensions(case):
    """Keep the case intent distinct from the source criteria it cites."""
    coverage = case.get("requirement_coverage")
    if not coverage:
        return
    rows = coverage.get("conditions") or []
    coverage["test_intent"] = coverage["status"]
    criteria = {}
    ids = case.get("criterion_ids") or []
    for criterion in ids:
        label = criterion.rsplit("#", 1)[-1] + ":"
        linked = [row for row in rows if row["expectation"].startswith(label)]
        if len(ids) == 1 and linked:
            # The other obligations qualify this same criterion. A placeholder
            # negative action affects the approved scenario but is not a source AC.
            linked.extend(row for row in rows if row not in linked and
                          row["expectation"] != "Exercise the approved negative scenario.")
        criteria[criterion] = ("unverified" if coverage["status"] == "unverified" or not linked else
                               "complete" if all(r["assertions"] for r in linked) else "partial")
    coverage["acceptance_criteria"] = criteria
