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

from .safety import is_link

ENV = "QA_REQUIREMENT_TESTS"
ONLY_ENV = "QA_REQUIREMENTS_ONLY"
ID = re.compile(r"^rq_[a-z0-9_]{1,80}$")


def load() -> list[dict]:
    """[{'id': 'rq_…', 'text': plain-English test, 'tc': test case id, 'requirement': 'QPL-2', 'criteria': [...]}]"""
    raw = os.environ.get(ENV, "")
    handoff = os.environ.get(ENV + "_FILE", "")
    if handoff:  # (the full list, with validated automation - server._launch_run)
        path = Path(handoff)
        if not path.is_file() or is_link(path) or is_link(path.parent) or path.parent.name != ".handoff":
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
                    "depends_on": [str(d)[:80] for d in (item.get("depends_on") or [])][:20],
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
        if t.get("depends_on"):  # (P4: its approved prerequisites, by requirement case id - dependencies.py)
            case["depends_on"] = list(t["depends_on"])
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


ANDROID_CASE_TEXT = 20000  # one approved case's steps: longer is refused for that case with the reason, never cut
ANDROID_MAX_CASES = 2000
TC_ID = re.compile(r"^TC-[A-Za-z0-9_-]{1,80}$")


def android_handoff(tests: list[dict]) -> list[dict]:
    """The approved cases of an Android run as structured records (start_mobile_run -> android_config.json ->
    Session.owner_cases), instead of joined text: every case, whole, with its ids, criteria and expected results.
    Raises ValueError for a malformed list; never truncates a case."""
    if not isinstance(tests, list) or len(tests) > ANDROID_MAX_CASES:
        raise ValueError(f"Expected a list of at most {ANDROID_MAX_CASES} approved test cases.")
    out, seen = [], set()
    for t in tests:
        if not isinstance(t, dict):
            raise ValueError("Invalid approved test case in the Android handoff.")
        tc = str(t.get("tc", ""))
        text = " ".join(str(t.get("text", "")).split())
        if not TC_ID.fullmatch(tc) or tc in seen or not text:
            raise ValueError("Missing or duplicate approved test case id or instruction in the Android handoff.")
        seen.add(tc)
        expectations = [" ".join(str(v).split()) for v in t.get("expectations") or [] if str(v).strip()]
        record = {"tc": tc, "id": str(t.get("id", ""))[:90], "title": " ".join(str(t.get("title") or tc).split())[:200],
                  "text": text, "expectations": expectations,
                  "requirement": str(t.get("requirement", ""))[:80],
                  "criteria": [str(c)[:120] for c in t.get("criteria") or []],
                  "case_version": t.get("case_version"), "source_version": t.get("source_version")}
        if len(text) + sum(map(len, expectations)) > ANDROID_CASE_TEXT:
            record["oversize"] = True  # (reported for this case: the planner's per-case limit - split the case)
        out.append(record)
    return out


# ---------------------------------------------------------------- approved assertions on Android, iOS and REST
# The web audit (audit_assertions) asks an independent AI verifier, then checks its mapping with the typed rules
# below. The other engines are verified from what really EXECUTED, by TYPE - never because an assertion shares a word
# with the expected result, and never because the planner SAID it proves it (its 'proves' is only a hint, and a
# declared assertion that does not match is listed as rejected, with the reason):
#   each approved expected result -> typed claims: quoted text, amounts / counts, status codes, 'not shown / hidden',
#     'shown / listed', 'denied / refused'
#   each executed assertion -> kind (text, visible, not_visible, status, value), target, value, comparison, passed
#   a claim is proven only by a PASSING assertion of the right kind and comparison WITH the claimed value: a number
#     must be the asserted value (not a word near it - 'total' without 29.99 proves nothing), a status code must be
#     the only status the check accepts, 'not shown' needs a not-visible check, a quoted text must be the text checked
#   an expected result with no typed claim (pure prose) needs an independent check: the selected AI may map it to the
#     executed assertions (optional, within privacy and budget; its pick is checked again) - otherwise it stays
#     unverified. Anything not proven -> 'partial' -> bridge.collect turns a pass into Requires review.
_STOP = set("""a an the and or of to in on at by for with from into onto is are be been being it its this that these
those then than when after before as if so not no yes can could should must will would may might shall user users page
pages screen screens shown show shows visible displayed display displays appear appears appears see sees seen app
application test tests case cases expected result results should correct correctly successfully success message
assert text accessibility predicate css label name""".split())  # (+ the words of the step syntax itself)
_NUM = re.compile(r"(?<![\w.])[-+]?[$€£]?\s?(\d[\d,]*(?:\.\d+)?)(?![\w])")
_QUOTED = re.compile(r"[\"“'‘]([^\"”'’]{2,160})[\"”'’]")
_STATUS = re.compile(r"\b(?:http|status|code|returns?|responds?(?: with)?|answers?(?: with)?|gives?)\D{0,16}?([1-5]\d\d)\b",
                     re.I)
VALUE_OPS = {"eq", "contains", "all_eq", "len_eq", "text", "assert_text", "to_have_text", "to_contain_text", "matches"}


def _terms(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", str(text)).lower())  # (cartBadge: cart badge)
    return {w for w in words if (len(w) >= 3 or w.isdigit()) and w not in _STOP}


def _number(raw: str) -> float | None:
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return None


def claims(expectation: str) -> dict:
    """The typed claims an approved expected result makes (what an assertion must establish)."""
    text = str(expectation)
    quoted = [q.strip() for q in _QUOTED.findall(text) if q.strip()]
    status = [int(x) for x in _STATUS.findall(text)]
    unquoted = _QUOTED.sub(" ", text)
    numbers = [n for raw in _NUM.findall(unquoted) if (n := _number(raw)) is not None and int(n) not in status]
    negative = bool(re.search(r"\b(?:not (?:be )?(?:shown|visible|displayed|present|listed)|hidden|disappears?|"
                              r"(?:is|are|gets?) removed|no longer)\b", text, re.I))
    return {"quoted": quoted, "numbers": numbers, "status": status, "negative": negative,
            "denied": bool(re.search(r"\b(?:denied|refused|forbidden|unauthori[sz]ed|not allowed|rejected)\b", text, re.I)),
            "visible": bool(re.search(r"\b(?:shown|visible|displayed|appears?|present|listed|lists?)\b", text, re.I)),
            "at_least": bool(re.search(r"\b(?:at least|or more|minimum)\b", text, re.I)),
            "at_most": bool(re.search(r"\b(?:at most|or fewer|or less|maximum)\b", text, re.I)),
            "subject": set(_terms(_NUM.sub(" ", unquoted)))}


def _assertion(a: dict) -> dict:
    """An executed assertion in one shape (engines without 'kind' - older records - are read from their text)."""
    text = str(a.get("text") or "")
    kind = a.get("kind") or ("not_visible" if "assert_not_visible" in text else "visible" if "assert_visible" in text
                             else "text" if "assert_text" in text else "status" if "status in" in text else "value")
    value = a.get("value")
    if value is None and kind == "status":  # (records written before the typed fields: 'status in [404]')
        value = [int(x) for x in re.findall(r"\b([1-5]\d\d)\b", text)]
    if value is None and kind == "text":
        m = re.search(r"=\s*'(.*)'$|'([^']*)'$", text)
        value = (m.group(1) or m.group(2)) if m else ""
    return {**a, "kind": kind, "target": str(a.get("target") or ""), "value": value,
            "op": str(a.get("op") or ("contains" if kind == "text" else kind))}


def _values(a: dict) -> list[str]:
    v = a["value"]
    if isinstance(v, dict):
        return [str(x) for x in v.values()]
    if isinstance(v, (list, tuple)):
        return [str(x) for x in v]
    return [str(v)] if v not in (None, "") else []


def match(c: dict, a: dict) -> str:
    """'' when the executed assertion `a` establishes the claims `c`, else why it does not."""
    if a.get("passed") is not True:
        return "it did not pass or was not reached"
    if c["status"]:
        codes = [int(x) for x in _values(a) if str(x).isdigit()] if a["kind"] == "status" else []
        if a["kind"] != "status":
            return f"it does not check the status code {c['status'][0]}"
        if codes != [c["status"][0]]:
            return f"it accepts status {codes}, not exactly {c['status'][0]}"
        return ""
    if c["denied"] and not (c["numbers"] or c["quoted"]):
        if a["kind"] == "status" and {int(x) for x in _values(a) if str(x).isdigit()} <= {401, 403} and _values(a):
            return ""
        if a["kind"] == "text" and re.search(r"denied|refused|forbidden|unauthori[sz]ed|not allowed|rejected",
                                             " ".join(_values(a)), re.I):
            return ""
        return "it does not check that access is refused"
    if c["numbers"]:
        op = a["op"]
        ordered = (op == "gte" and c["at_least"]) or (op == "lte" and c["at_most"])
        if a["kind"] not in ("text", "value") or (op not in VALUE_OPS and not ordered):
            return f"its comparison ({op}) does not establish a value"
        got = [n for v in _values(a) for raw in _NUM.findall(v) if (n := _number(raw)) is not None]
        missing = [n for n in c["numbers"] if not any(abs(n - g) < 1e-9 for g in got)]
        if missing:
            return f"it does not check the value {missing[0]:g} (it checks {', '.join(_values(a)) or 'no value'})"
    if c["quoted"]:
        hay = " ".join(_values(a) + ([a["target"]] if a["kind"] in ("visible", "text") else [])).casefold()
        missing = [q for q in c["quoted"] if q.casefold() not in hay]
        if missing:
            return f"it does not check the text '{missing[0]}'"
    if c["negative"]:
        if a["kind"] != "not_visible":
            return "it does not check that something is NOT shown"
    elif not (c["numbers"] or c["quoted"]):
        if a["kind"] == "not_visible":
            return "it checks that something is NOT shown"
        if c["visible"] and a["kind"] not in ("visible", "text"):
            return "it does not check what is shown"
        if not c["visible"]:
            return "the expected result has no checkable claim (needs an independent check)"
    if (c["negative"] or c["visible"]) and not (c["numbers"] or c["quoted"]):
        if not c["subject"] & _terms(a["target"] + " " + " ".join(_values(a))):
            return "it is about something else"
    return ""


def verifiable(c: dict) -> bool:
    return bool(c["quoted"] or c["numbers"] or c["status"] or c["negative"] or c["visible"] or c["denied"])


def audit_typed(expectations: list[str], assertions: list[dict], engine: str, ask=None) -> dict | None:
    """requirement_coverage from the EXECUTED assertions, by typed claims (see above). ask: the selected AI, for an
    expected result without a typed claim (None = no AI call). None when the case has no approved expected result."""
    expectations = [str(e) for e in expectations or [] if str(e).strip()]
    if not expectations:
        return None
    executed = [_assertion(a) for a in assertions]
    conditions = []
    for i, expectation in enumerate(expectations, 1):
        c = claims(expectation)
        why = {n: match(c, a) for n, a in enumerate(executed)}
        proof = [executed[n] for n, w in why.items() if not w]
        row = {"expectation": expectation, "condition": expectation,
               "claims": {k: v for k, v in c.items() if k != "subject" and v}}
        if not verifiable(c) and ask is not None:
            proof = _independent(expectation, executed, ask)
            row["verified_by"] = "independent AI check of the executed assertions" if proof else ""
        row["assertions"] = [{"expression": a["text"][:300], "kind": a["kind"], "value": a["value"]} for a in proof]
        declared = [n for n, a in enumerate(executed) if i in (a.get("proves") or [])]
        row["rejected"] = [f"{executed[n]['text'][:160]}: {why[n]}" for n in declared if why[n] and executed[n] not in proof][:5]
        if not proof:
            row["missing"] = ("no typed claim to check and no independent check was available" if not verifiable(c)
                              else "no executed, passing assertion establishes it")
        conditions.append(row)
    status = "complete" if all(r["assertions"] for r in conditions) else "partial"
    return {"status": status, "conditions": conditions, "pytest": [], "engine": engine,
            "mapping_source": "typed verification of the executed assertions (not the planner's declaration)",
            **({} if status == "complete" else {"reason": "Not every approved expected result is established by an "
                                                          "executed, passing assertion of the right kind and value."})}


def _independent(expectation: str, executed: list[dict], ask) -> list[dict]:
    """The selected AI maps a prose expected result to the EXECUTED, PASSING assertions (ids only); its pick must
    still be about the expected result. Any failure -> nothing proven (never a pass by default)."""
    from pydantic import BaseModel, Field

    from .llm import LLMError, optional_ai

    passing = {str(n): a for n, a in enumerate(executed, 1) if a.get("passed") is True}
    if not passing:
        return []

    class Mapping(BaseModel):
        proving: list[str] = Field(default_factory=list, max_length=20)

    prompt = ("Independently decide which EXECUTED, PASSED assertions (by id) directly prove this approved expected "
              "result. A check of something else, a weaker check, or a check on the wrong screen proves nothing. "
              "Return JSON {\"proving\": [ids]} - [] when none proves it.\nEXPECTED: " + expectation + "\nASSERTIONS: "
              + json.dumps({k: {"kind": a["kind"], "target": a["target"], "value": a["value"], "text": a["text"]}
                            for k, a in passing.items()}))
    try:
        with optional_ai():
            got = ask(prompt, Mapping)
    except (LLMError, ValueError):
        return []
    subject = claims(expectation)["subject"]
    return [passing[i] for i in getattr(got, "proving", []) if i in passing
            and subject & _terms(passing[i]["target"] + " " + " ".join(_values(passing[i])))]


def audit_declared(expectations: list[str], assertions: list[dict], engine: str) -> dict | None:
    """(kept name) the typed verification, without an AI call."""
    return audit_typed(expectations, assertions, engine)


def typed_check(expectation: str, expressions: list[str]) -> list[str]:
    """For the web verifier's mapping: why each mapped assertion EXPRESSION fails the expected result's exact value /
    quoted text ('' = it carries them). Only numbers and quoted texts are checked here - the rest stays the
    independent verifier's judgment."""
    c = claims(expectation)
    out = []
    for e in expressions:
        got = [n for raw in _NUM.findall(e) if (n := _number(raw)) is not None]
        miss_n = [n for n in c["numbers"] if not any(abs(n - g) < 1e-9 for g in got)]
        miss_q = [q for q in c["quoted"] if q.casefold() not in e.casefold()]
        out.append(f"it does not check the value {miss_n[0]:g}" if miss_n else
                   f"it does not check the text '{miss_q[0]}'" if miss_q else "")
    return out


DEFERRED_FILE = "deferred_cases.json"
PAY_WORDS = ("checkout", "check-out", "pay now", "place order", "confirm payment", "/payment", "/checkout")


def _optional_rank(case: dict) -> int:
    """Among OPTIONAL cases only: finish non-pay work first; exploratory AI / checkout-ish titles go first when cut."""
    blob = f"{case.get('title', '')} {case.get('id', '')} {case.get('expected', '')}".lower()
    if any(w in blob for w in PAY_WORDS):
        return 2
    if case.get("ai") and case.get("type") == "exploratory":
        return 1
    return 0


def _norm(case: dict) -> tuple:
    return (" ".join(str(case.get("title", "")).lower().split()),
            tuple(" ".join(str(s).lower().split()) for s in case.get("steps") or []))


def budget_suite(designed: list[dict], room: int) -> tuple[list[dict], list[dict], list[dict]]:
    """A hybrid suite within its test-case budget, approved work first. Returns (kept, optional_left_out, deferred).

    Capacity is reserved in this order, and nothing earlier is ever displaced by anything later:
      1. approved requirement cases (case['requirement_test']), in their handoff order, every designed case of one
         approved test kept together (its distinct approved expectations are never merged away)
      2. your own plain-English tests
      3. optional cases (built-in / AI exploratory), ranked by _optional_rank; an optional case that repeats an
         approved case (same title and steps) is dropped as a duplicate - the approved one stays
    An approved case that does not fit is DEFERRED (returned, to be recorded with its reason) - never silently cut.
    """
    approved = [c for c in designed if c.get("requirement_test")]
    own = [c for c in designed if not c.get("requirement_test") and c.get("my_test")]
    seen = {_norm(c) for c in approved}
    optional = [c for c in designed if not c.get("requirement_test") and not c.get("my_test")]
    unique = []
    for c in optional:
        if _norm(c) in seen and c.get("title"):
            continue
        unique.append(c)
    optional = sorted(unique, key=_optional_rank)  # (stable: discovery order kept within a rank)
    groups: dict[str, list[dict]] = {}
    for c in approved:
        groups.setdefault(str(c["requirement_test"]), []).append(c)
    kept, deferred = [], []
    for members in groups.values():
        (kept if len(kept) + len(members) <= room and not deferred else deferred).extend(members)
    free = max(0, room - len(kept))
    kept += own[:free]
    left_out = own[free:]
    free = max(0, room - len(kept))
    kept += optional[:free]
    left_out += optional[free:]
    return kept, left_out, deferred


def write_deferred(run_dir, deferred: list[dict], budget: int) -> None:
    """The run's ledger of approved cases it could not take on (bridge.collect records each as Deferred)."""
    if not run_dir:
        return
    path = Path(run_dir) / DEFERRED_FILE
    rows = []
    for tc in dict.fromkeys(str(c.get("requirement_test")) for c in deferred):
        rows.append({"requirement_test": tc, "reason": (
            f"Deferred: the approved cases selected for this run exceed its test-case budget (MAX_TEST_CASES="
            f"{budget}); this case was kept in the execution ledger and was not designed or executed. Run it in "
            f"another execution or a smaller batch.")})
    if rows:
        path.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    elif path.is_file() and not is_link(path):
        path.unlink()


def read_deferred(run_dir) -> dict[str, str]:
    """{requirement test case id: reason} from a run's ledger ({} when none)."""
    path = Path(run_dir) / DEFERRED_FILE
    if not path.is_file() or is_link(path):
        return {}
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(r["requirement_test"]): str(r.get("reason", ""))[:500] for r in rows
            if isinstance(r, dict) and r.get("requirement_test")} if isinstance(rows, list) else {}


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
        if not path.is_file() or is_link(path) or is_link(path.parent):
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
            # The verifier's mapping is checked by TYPE too: an assertion mapped to an expected result with an exact
            # value or quoted text must carry it (in its code or in the comparison it recorded at run time) - a
            # check that only mentions 'total' never proves 'the total is $29.99'.
            for row in coverage["conditions"]:
                why = typed_check(row["expectation"], [e["expression"] + " " + str(e.get("comparison") or "")
                                                       for e in row["assertions"]])
                bad = [f"{e['expression'][:160]}: {w}" for e, w in zip(row["assertions"], why) if w]
                if bad:
                    row["assertions"] = [e for e, w in zip(row["assertions"], why) if not w]
                    row.setdefault("rejected", []).extend(bad)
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
