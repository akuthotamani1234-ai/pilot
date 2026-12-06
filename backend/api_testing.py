"""REST API tests: real requests to an authorized API, real checks of what it answers.

(api_inventory.py only RECORDS the calls a website's browser made; this module EXECUTES API tests.)

  spec        an OpenAPI 3 / Swagger 2 document (URL or text, JSON or YAML) -> the operations: method, path,
              parameters, request body and documented responses with their schemas ($ref resolved)
  tests       ApiTest: one request (method, path with {params}, query, headers, JSON body, the run's auth or not),
              the expected status codes, assertions on the JSON answer ("data.items[0].id" eq / contains / exists /
              gte / lte / len_gte / type / matches), values saved for the next request ({{name}}: request chains),
              a response-time limit, and the test case it verifies (traceability)
  from spec   smoke tests: each GET that needs no unknown input -> its documented success status and schema
  from Jira   the AI maps each approved test case to ApiTests from the operations (only real operations kept)
  safety      the target is checked like a website (http(s), no metadata / private addresses unless local is
              allowed); GET / HEAD / OPTIONS always; POST / PUT / PATCH only when the run allows writes; DELETE only
              when it allows DELETE explicitly; anything else is Blocked with the reason - never sent silently
  evidence    each request and answer with secrets redacted (Authorization, cookies, api keys, password / token
              fields, card-like numbers), the status, the time and every check with what it found
  W9          dependencies (depends_on: a test whose prerequisite did not pass is Blocked, never run on stale data);
              dynamic values ({{$uuid}}, {{$now}}, {{$rand}} - one set per test, the same for its repeats);
              idempotency (repeat a request - with an Idempotency-Key when the API documents one - and require the
              same status and the same answer at the given paths; a 5xx on a repeat always fails); webhooks
              (expect_webhook: a delivery must reach the local receiver within the time, with its checks, the
              documented payload schema and - when the run has a shared secret - a valid HMAC-SHA256 signature)
"""
from __future__ import annotations

import json
import os
import random
import re
import time
import uuid
from typing import Any, Literal
from urllib.parse import urljoin, urlparse

from pydantic import BaseModel, Field

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
WRITE_METHODS = {"POST", "PUT", "PATCH"}
MAX_SPEC_BYTES = 5_000_000
MAX_BODY_SHOWN = 4000
SECRET_KEYS = re.compile(r"pass(word)?|secret|token|api[_-]?key|authorization|cookie|session|card|cvv|cvc|iban|ssn",
                         re.I)
CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


class Check(BaseModel):
    path: str = Field(default="", max_length=200)  # "" = the whole JSON answer; "items[0].name", "data.total"
    header: str = Field(default="", max_length=80)  # R9: check this response HEADER instead of the JSON answer
    # (exists / not_exists / eq / ne / contains / matches on its text; header names are not case-sensitive)
    op: Literal["eq", "ne", "contains", "exists", "not_exists", "gte", "lte", "len_gte", "len_eq", "type",
                "matches", "all_eq"] = "exists"  # all_eq: every item of the array at path has value["field"] ==
    # value["equals"] (a filter / business rule: "findByStatus?status=sold lists only sold pets")
    value: Any = None
    proves: list[int] = Field(default_factory=list, max_length=20)  # the approved expected results (1-based) it checks


class ApiTest(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    method: Literal["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"] = "GET"
    path: str = Field(min_length=1, max_length=500)
    path_params: dict[str, Any] = Field(default_factory=dict)  # {"petId": 7} fills "/pet/{petId}"
    query: dict[str, Any] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    body: Any = None
    auth: bool = True  # (send the run's credential; False checks the API refuses without it)
    expect_status: list[int] = Field(default_factory=lambda: [200], min_length=1, max_length=10)
    status_proves: list[int] = Field(default_factory=list, max_length=20)  # expected results its status check proves
    checks: list[Check] = Field(default_factory=list, max_length=30)
    schema_check: bool = True  # (validate the answer against the documented schema of that status)
    save: dict[str, str] = Field(default_factory=dict)  # {"pet_id": "id"} -> {{pet_id}} in later tests
    max_ms: int = Field(default=10000, ge=100, le=120000)
    case: str = Field(default="", max_length=80)  # the requirement test case it verifies
    kind: str = Field(default="", max_length=30)  # schema / business_rule / negative / boundary / auth / validation
    depends_on: list[str] = Field(default_factory=list, max_length=10)  # names of earlier tests that must have passed
    repeat: int = Field(default=1, ge=1, le=3)  # send the same request this many times (idempotency)
    same_answer: list[str] = Field(default_factory=list, max_length=10)  # paths equal in every answer ("" = all)
    idempotency_key: str = Field(default="", max_length=60)  # header name: one fresh key, the same for every repeat
    expect_webhook: dict | None = None  # {"event": name, "within_ms": 5000, "checks": [Check...], "signed": bool}
    # R9: which credential is sent: the run's ("" - or none when auth is False), a deliberately INVALID one, or the
    # run's LIMITED account (a role that may not do this: the API must answer 403)
    credential: Literal["", "invalid", "limited", "expired", "role"] = ""
    # C10: with credential "role", the declared role whose token is sent (API_ROLE_TOKENS)
    role: str = Field(default="", max_length=40)


# ---------------------------------------------------------------- the specification

def load_spec(source: str, fetch=None) -> dict:
    """An OpenAPI / Swagger document from a URL (checked like a website target) or from its text."""
    text = source
    if re.match(r"https?://", source.strip(), re.I):
        from .safety import check_target
        check_target(source.strip())
        if fetch is None:
            import httpx
            r = httpx.get(source.strip(), timeout=30, follow_redirects=False)
            r.raise_for_status()
            text = r.text
        else:
            text = fetch(source.strip())
    if len(text.encode("utf-8", "replace")) > MAX_SPEC_BYTES:
        raise ValueError("the API specification is larger than 5 MB")
    try:
        spec = json.loads(text)
    except ValueError:
        import yaml
        spec = yaml.safe_load(text)
    if not isinstance(spec, dict) or not (spec.get("openapi") or spec.get("swagger")) or "paths" not in spec:
        raise ValueError("this is not an OpenAPI / Swagger document (no 'openapi' / 'swagger' and 'paths')")
    return spec


def _ref(spec: dict, node, depth: int = 0):
    """Resolve local $ref (#/components/schemas/X, #/definitions/X), bounded (recursive schemas)."""
    if depth > 12:
        return {}
    if isinstance(node, dict):
        if "$ref" in node and isinstance(node["$ref"], str) and node["$ref"].startswith("#/"):
            target = spec
            for part in node["$ref"][2:].split("/"):
                target = target.get(part, {}) if isinstance(target, dict) else {}
            return _ref(spec, target, depth + 1)
        return {k: _ref(spec, v, depth + 1) for k, v in node.items()}
    if isinstance(node, list):
        return [_ref(spec, v, depth + 1) for v in node]
    return node


def base_url(spec: dict, spec_url: str = "") -> str:
    servers = spec.get("servers") or []
    url = servers[0].get("url", "") if servers and isinstance(servers[0], dict) else ""
    if not url and spec.get("host"):  # (Swagger 2)
        url = f"{(spec.get('schemes') or ['https'])[0]}://{spec['host']}{spec.get('basePath', '')}"
    if spec_url:
        url = urljoin(spec_url, url or "/")
    return url.rstrip("/")


def operations(spec: dict) -> list[dict]:
    out = []
    for path, item in (spec.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        shared = item.get("parameters") or []
        for method, op in item.items():
            if method.upper() not in SAFE_METHODS | WRITE_METHODS | {"DELETE"} or not isinstance(op, dict):
                continue
            params = [_ref(spec, p) for p in shared + (op.get("parameters") or [])]
            body = _ref(spec, ((op.get("requestBody") or {}).get("content") or {}).get("application/json", {})
                        .get("schema")) if op.get("requestBody") else None
            responses, headers, media = {}, {}, {}
            for code, r in (op.get("responses") or {}).items():
                r = _ref(spec, r)
                schema = ((r.get("content") or {}).get("application/json") or {}).get("schema") or r.get("schema")
                responses[str(code)] = schema or {}
                # (R9: the headers and media types the document promises for this answer)
                headers[str(code)] = [str(h) for h in (r.get("headers") or {}) if isinstance(h, str)][:10]
                media[str(code)] = [str(m) for m in (r.get("content") or {})][:5] or list(op.get("produces") or [])
            out.append({"id": op.get("operationId") or f"{method.upper()} {path}", "method": method.upper(),
                        "path": path, "summary": str(op.get("summary") or op.get("description") or "")[:200],
                        "params": [{"name": p.get("name"), "in": p.get("in"), "required": bool(p.get("required")),
                                    "schema": p.get("schema") or {}, "example": p.get("example")}
                                   for p in params if isinstance(p, dict)],
                        "body": body, "responses": responses, "secured": bool(op.get("security", spec.get("security"))),
                        "response_headers": headers, "media": media})
    return out


def smoke_tests(ops: list[dict]) -> list[ApiTest]:
    """Each GET that needs no unknown input: its documented success status and schema."""
    out = []
    for op in ops:
        if op["method"] != "GET":
            continue
        query, headers, path, unknown = {}, {}, op["path"], False
        for p in op["params"]:
            if not p["required"]:
                continue
            value = p.get("example") or (p["schema"].get("enum") or [None])[0] or p["schema"].get("default")
            if value is None:
                unknown = True
                break
            if p["in"] == "path":
                path = path.replace("{" + p["name"] + "}", str(value))
            elif p["in"] == "query":
                query[p["name"]] = value
            elif p["in"] == "header" and p["name"]:  # (C10: a required request header is sent with its example)
                headers[str(p["name"])] = str(value)
        if unknown or "{" in path:  # (a path parameter with no known value - declared or not - is not guessed)
            continue
        ok = sorted(int(c) for c in op["responses"] if c.isdigit() and 200 <= int(c) < 300) or [200]
        out.append(ApiTest(name=f"{op['method']} {op['path']} answers as documented", method="GET", path=path,
                           query=query, headers=headers, expect_status=ok))
    return out


FIELD_HINT = re.compile(r"[A-Za-z_][\w-]{0,40}")


def _documented(op: dict, low: int, high: int) -> list[int]:
    return sorted(int(c) for c in op["responses"] if c.isdigit() and low <= int(c) < high)


def _item_schema(op: dict) -> dict:
    ok = next((op["responses"][c] for c in op["responses"] if c.isdigit() and 200 <= int(c) < 300), {}) or {}
    return ok.get("items") or {} if ok.get("type") == "array" else {}


def explore_tests(ops: list[dict], allow: set[str] | None = None, authed: bool = False, auth_matrix: bool = False,
                  limited: bool = False, expired: bool = False, role_access: dict | None = None,
                  cross_account: list | None = None) -> list[ApiTest]:
    """Autonomous API tests from the specification alone - each kind only where the document says what must
    happen (nothing is guessed):
      schema         each GET without unknown input -> its documented status and response schema (smoke_tests)
      business_rule  a list filtered by an enum query parameter that is also a field of its items -> every item
                     returned has that value (e.g. status=sold lists only sold items)
      negative       an invalid enum value / a malformed path id -> one of the operation's DOCUMENTED 4xx answers
      boundary       a value just outside a declared minimum / maximum -> a documented 4xx
      auth           a secured operation without the run's credential -> a documented 401 / 403 (only when the
                     run has a credential)
      validation     a write without its required body fields -> a documented 4xx (only for methods this run allows
                     to send; the API must refuse it, so nothing is created)
      headers (R9)   the schema tests also check the headers the document promises for that answer, and a JSON-only
                     answer's Content-Type
      auth_matrix    (R9, opt-in) EVERY secured operation that documents 401 / 403 and can be sent without guessing:
                     no credential and a deliberately invalid one -> 401 / 403; with `limited` (a second account of a
                     lower role) an operation that documents 403 -> 403. Writes only for methods this run allows.
                     C10: with `expired` (an expired token the user supplied, API_EXPIRED_TOKEN) -> 401.
      headers_in     (C10) a required request header the document declares (with its example), left out -> a
                     documented 4xx; the positive tests send it
      negotiation    (C10) an operation that documents 406: an Accept it cannot produce -> 406; a write that documents
                     415 (only methods this run allows): a body sent as text/plain -> 415
      roles          (C10) API_ROLE_ACCESS: per declared role, the operations it may use (-> documented 2xx) and the
                     ones it may not (-> 403), each with that role's own token (API_ROLE_TOKENS)
      cross_account  (C10) API_CROSS_ACCOUNT: a resource the run's account owns, asked for by ANOTHER declared account
                     -> refused (a documented 403 / 404, never 2xx); the owner still gets it
      error schemas  (C10) every negative / auth answer is checked against the error schema the document gives for
                     that status
    A 5xx is always a failure; an invalid input answered 2xx is a 'Validation defect'."""
    allow = {m.upper() for m in (allow or set())}
    out = []
    for t in smoke_tests(ops):
        op = match_operation("GET", t.path, ops)
        extra = header_checks(op, t.expect_status[0]) if op else []
        out.append(t.model_copy(update={"kind": "schema", "checks": list(t.checks) + extra}))
    for op in ops:
        bad = _documented(op, 400, 500)
        path_params = [p for p in op["params"] if p["in"] == "path"]
        if op["method"] == "GET":
            item = _item_schema(op)
            for p in op["params"]:
                enum = p["schema"].get("enum") or (p["schema"].get("items") or {}).get("enum") or []
                if p["in"] != "query" or not enum or path_params:
                    continue
                ok = _documented(op, 200, 300) or [200]
                if p["name"] in (item.get("properties") or {}):
                    for v in enum[:3]:
                        out.append(ApiTest(name=f"GET {op['path']}?{p['name']}={v} lists only items with "
                                                f"{p['name']} = {v}", path=op["path"], query={p["name"]: v},
                                           expect_status=ok, kind="business_rule",
                                           checks=[Check(path="", op="all_eq", value={"field": p["name"],
                                                                                      "equals": v})]))
                if bad:
                    out.append(ApiTest(name=f"GET {op['path']} refuses an invalid {p['name']}", path=op["path"],
                                       query={p["name"]: "qa-invalid-value"}, expect_status=bad, schema_check=False,
                                       kind="negative"))
        if op["method"] in ("GET", "DELETE") and path_params and bad and (op["method"] == "GET" or "DELETE" in allow):
            for p in path_params:
                t = p["schema"].get("type")
                others = {q["name"]: q.get("example") for q in path_params if q is not p}
                if t in ("integer", "number") and all(v is not None for v in others.values()) and op["method"] == "GET":
                    out.append(ApiTest(name=f"GET {op['path']} refuses a {p['name']} that is not a number",
                                       path=op["path"], path_params={p["name"]: "not-a-number", **others},
                                       expect_status=bad, schema_check=False, kind="negative"))
                    lo, hi = p["schema"].get("minimum"), p["schema"].get("maximum")
                    for edge, why in ((lo - 1 if isinstance(lo, (int, float)) else None, f"below its minimum {lo}"),
                                      (hi + 1 if isinstance(hi, (int, float)) else None, f"above its maximum {hi}")):
                        if edge is not None:
                            out.append(ApiTest(name=f"GET {op['path']} refuses {p['name']} {why}", path=op["path"],
                                               path_params={p["name"]: edge, **others}, expect_status=bad,
                                               schema_check=False, kind="boundary"))
        for p in op["params"]:
            lo, hi = p["schema"].get("minimum"), p["schema"].get("maximum")
            if op["method"] != "GET" or p["in"] != "query" or not bad or path_params:
                continue
            for edge, why in ((lo - 1 if isinstance(lo, (int, float)) else None, f"below its minimum {lo}"),
                              (hi + 1 if isinstance(hi, (int, float)) else None, f"above its maximum {hi}")):
                if edge is not None:
                    out.append(ApiTest(name=f"GET {op['path']} refuses {p['name']} {why}", path=op["path"],
                                       query={p["name"]: edge}, expect_status=bad, schema_check=False,
                                       kind="boundary"))
        denied = [c for c in _documented(op, 400, 500) if c in (401, 403)]
        if authed and op.get("secured") and denied and op["method"] == "GET" and not path_params:
            req = _sendable(op, allow) or {}  # (C10: with its required headers - only the credential differs)
            out.append(ApiTest(name=f"GET {op['path']} refuses a request without credentials", path=op["path"],
                               query=req.get("query") or {}, headers=req.get("headers") or {},
                               auth=False, expect_status=denied, schema_check=False, kind="auth"))
        if authed and auth_matrix and op.get("secured") and denied:
            out += _auth_matrix(op, denied, allow, limited, expired)
        out += _required_header_tests(op, allow, bad)
        out += _negotiation_tests(op, allow)
        body = op.get("body") or {}
        key = next((p["name"] for p in op["params"] if p["in"] == "header"
                    and re.fullmatch(r"(x-)?idempotency[-_]?key", p["name"] or "", re.I)), "")
        example = body.get("example") if isinstance(body, dict) else None
        ok_codes = _documented(op, 200, 300)
        if op["method"] in allow and op["method"] in ("POST", "PATCH") and key and isinstance(example, dict) \
                and ok_codes and not path_params:
            item_props = ((op["responses"].get(str(ok_codes[0])) or {}).get("properties") or {})
            out.append(ApiTest(name=f"{op['method']} {op['path']} sent twice with the same {key} makes ONE result",
                               method=op["method"], path=op["path"], body=example, expect_status=ok_codes,
                               repeat=2, idempotency_key=key, same_answer=["id"] if "id" in item_props else [""],
                               kind="idempotency"))
        if op["method"] == "PUT" and "PUT" in allow and isinstance(example, dict) and ok_codes \
                and all(p.get("example") is not None for p in path_params):
            out.append(ApiTest(name=f"PUT {op['path']} sent twice answers the same (PUT is idempotent)", method="PUT",
                               path=op["path"], path_params={p["name"]: p["example"] for p in path_params},
                               body=example, expect_status=ok_codes, repeat=2, same_answer=[""], kind="idempotency"))
        if op["method"] in allow and op["method"] in WRITE_METHODS and body.get("required") and bad \
                and not path_params:
            out.append(ApiTest(name=f"{op['method']} {op['path']} refuses a body without its required fields "
                                    f"({', '.join(body['required'][:4])})", method=op["method"], path=op["path"],
                               body={}, expect_status=bad, schema_check=False, kind="validation"))
    if authed:
        out += role_tests(ops, role_access or {}, allow)
        out += cross_account_tests(ops, cross_account or [], allow)
    return out


def parse_role_access(text: str) -> dict:
    """API_ROLE_ACCESS -> {role: {"allow": [..], "deny": [..]}}; ValueError on anything else (never half-read)."""
    if not str(text or "").strip():
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("API_ROLE_ACCESS must be a JSON object: {\"role\": {\"allow\": [...], \"deny\": [...]}}")
    out = {}
    for role, rules in list(data.items())[:10]:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", str(role)) or not isinstance(rules, dict) \
                or set(rules) - {"allow", "deny"}:
            raise ValueError(f"API_ROLE_ACCESS: role '{str(role)[:40]}' needs a name of letters / digits and only "
                             "'allow' / 'deny' lists")
        for key in ("allow", "deny"):
            if not isinstance(rules.get(key, []), list) or not all(isinstance(x, str) for x in rules.get(key, [])):
                raise ValueError(f"API_ROLE_ACCESS: '{role}.{key}' must be a list of operations ('GET /items')")
        out[str(role)] = {"allow": rules.get("allow", [])[:40], "deny": rules.get("deny", [])[:40]}
    return out


def parse_role_tokens(text: str) -> dict[str, dict]:
    """API_ROLE_TOKENS (a secret) -> {role: {"type": "bearer", "token": ..}}. The error never repeats a value."""
    if not str(text or "").strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError("API_ROLE_TOKENS is not valid JSON ({\"role\": \"token\"})") from None
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) and v for k, v in data.items()):
        raise ValueError("API_ROLE_TOKENS must be a JSON object of role names and tokens")
    return {k[:40]: {"type": "bearer", "token": v} for k, v in list(data.items())[:10]}


def parse_cross_account(text: str) -> list[dict]:
    """API_CROSS_ACCOUNT -> [{"operation", "path_params", "other"}]; ValueError on anything else."""
    if not str(text or "").strip():
        return []
    data = json.loads(text)
    if not isinstance(data, list) or not all(isinstance(x, dict) and isinstance(x.get("operation"), str)
                                             and isinstance(x.get("path_params", {}), dict) for x in data):
        raise ValueError("API_CROSS_ACCOUNT must be a JSON list of {\"operation\": \"GET /orders/{id}\", "
                         "\"path_params\": {...}, \"other\": \"limited\" or a role}")
    return [{"operation": x["operation"], "path_params": x.get("path_params") or {},
             "other": str(x.get("other") or "limited")} for x in data[:20]]


ERROR_KINDS = ("negative", "boundary", "auth", "validation", "headers_in", "negotiation", "roles", "cross_account")
UNSENT_HEADERS = {"authorization", "accept", "content-type", "cookie", "content-length", "host"}


def _sendable(op: dict, allow: set[str]) -> dict | None:
    """The request of one documented operation filled ONLY from the document's examples (path values, required query
    values and headers, a body example for a write) - None when something would have to be guessed or the method is
    not allowed in this run."""
    method = op["method"]
    if method not in SAFE_METHODS and method not in allow:
        return None
    path_params, query, headers = {}, {}, {}
    for p in op["params"]:
        if p["in"] == "path" or p.get("required"):
            value = p.get("example")
            if value is None:
                value = (p["schema"].get("enum") or [None])[0]
            if value is None:
                value = p["schema"].get("default")
            if value is None:
                return None
            if p["in"] == "path":
                path_params[p["name"]] = value
            elif p["in"] == "query":
                query[p["name"]] = value
            elif p["in"] == "header" and str(p["name"]).lower() not in UNSENT_HEADERS:
                headers[str(p["name"])] = str(value)
    body = op.get("body") or {}
    example = body.get("example") if isinstance(body, dict) else None
    if method in WRITE_METHODS and not isinstance(example, dict):
        return None
    return {"method": method, "path": op["path"], "path_params": path_params, "query": query, "headers": headers,
            "body": example if method in WRITE_METHODS else None}


def _required_header_tests(op: dict, allow: set[str], bad: list[int]) -> list[ApiTest]:
    """C10: each required request header the document declares, left out -> one of the documented 4xx."""
    req = _sendable(op, allow)
    if not req or not bad or not req["headers"]:
        return []
    out = []
    for name in list(req["headers"])[:5]:
        headers = {k: v for k, v in req["headers"].items() if k != name}
        out.append(ApiTest(name=f"{op['method']} {op['path']} refuses a request without its required {name} header",
                           **dict(req, headers=headers), expect_status=bad, schema_check=False, kind="headers_in"))
    return out


def _negotiation_tests(op: dict, allow: set[str]) -> list[ApiTest]:
    """C10: content negotiation only where the document says what happens - 406 for an Accept the operation cannot
    produce, 415 for a body in a media type it does not take (writes only for methods this run allows)."""
    codes = _documented(op, 400, 500)
    req = _sendable(op, allow)
    if not req:
        return []
    out = []
    if 406 in codes:
        out.append(ApiTest(name=f"{op['method']} {op['path']} answers 406 to an Accept it cannot produce",
                           **dict(req, headers={**req["headers"], "Accept": "application/x-qa-unsupported"}),
                           expect_status=[406], schema_check=False, kind="negotiation"))
    if 415 in codes and op["method"] in WRITE_METHODS:
        out.append(ApiTest(name=f"{op['method']} {op['path']} answers 415 to a body sent as text/plain",
                           **dict(req, headers={**req["headers"], "Content-Type": "text/plain"}),
                           expect_status=[415], schema_check=False, kind="negotiation"))
    return out


def _operation(ops: list[dict], ref: str) -> dict | None:
    """'GET /items/{id}' (or an operationId) -> the documented operation."""
    ref = " ".join(str(ref or "").split())
    for op in ops:
        if ref == op["id"] or ref.upper() == f"{op['method']} {op['path']}".upper():
            return op
    return None


def role_tests(ops: list[dict], access: dict, allow: set[str]) -> list[ApiTest]:
    """C10: declared role access (API_ROLE_ACCESS = {"viewer": {"allow": ["GET /items"], "deny": ["POST /items"]}}):
    each role's token on the operations it may use -> a documented 2xx, on the ones it may not -> 403. Only operations
    the document has and that can be sent without guessing; nothing about a role is assumed."""
    out = []
    for role, rules in (access or {}).items():
        if not isinstance(rules, dict):
            continue
        for want, refs in (("allow", rules.get("allow") or []), ("deny", rules.get("deny") or [])):
            for ref in list(refs)[:40]:
                op = _operation(ops, ref)
                req = _sendable(op, allow) if op else None
                if not req:
                    continue
                ok = _documented(op, 200, 300) or [200]
                expect = ok if want == "allow" else [403]
                verb = "may use" if want == "allow" else "is refused (403)"
                out.append(ApiTest(name=f"role {role} {verb}: {op['method']} {op['path']}", **req, credential="role",
                                   role=str(role)[:40], expect_status=expect, schema_check=want == "allow",
                                   kind="roles"))
    return out


def cross_account_tests(ops: list[dict], declared: list, allow: set[str]) -> list[ApiTest]:
    """C10: API_CROSS_ACCOUNT = [{"operation": "GET /orders/{id}", "path_params": {"id": 17}, "other": "limited" or
    a role name}]: the resource belongs to the run's account (it gets it: a documented 2xx), and the other account
    must be refused - a documented 403 / 404 (both when neither is documented), never the owner's data."""
    out = []
    for item in (declared or [])[:20]:
        if not isinstance(item, dict):
            continue
        op = _operation(ops, item.get("operation") or "")
        if not op:
            continue
        op = dict(op, params=[dict(p, example=(item.get("path_params") or {}).get(p["name"], p.get("example")))
                              for p in op["params"]])
        req = _sendable(op, allow)
        if not req or op["method"] not in SAFE_METHODS:  # (only reads: another account never changes the owner's data)
            continue
        other = str(item.get("other") or "limited")[:40]
        refused = [c for c in _documented(op, 400, 500) if c in (403, 404)] or [403, 404]
        name = f"{op['method']} {req['path']} {json.dumps(req['path_params'])[:60]}"
        out.append(ApiTest(name=f"the owner gets {name}", **req, expect_status=_documented(op, 200, 300) or [200],
                           kind="cross_account"))
        out.append(ApiTest(name=f"another account ({other}) is refused {name}", **req,
                           credential="limited" if other == "limited" else "role", role="" if other == "limited"
                           else other, expect_status=refused, schema_check=False, kind="cross_account"))
    return out


def _auth_matrix(op: dict, denied: list[int], allow: set[str], limited: bool, expired: bool = False) -> list[ApiTest]:
    """R9: the 401 / 403 checks of one secured operation - only with values the document gives (never guessed)."""
    path_params = [p for p in op["params"] if p["in"] == "path"]
    if any(p.get("example") is None for p in path_params):
        return []  # (a path value the document does not give is not guessed)
    method = op["method"]
    if method not in SAFE_METHODS and method not in allow:
        return []
    body = op.get("body") or {}
    example = body.get("example") if isinstance(body, dict) else None
    if method in WRITE_METHODS and not isinstance(example, dict):
        return []
    base = {"method": method, "path": op["path"], "path_params": {p["name"]: p["example"] for p in path_params},
            "body": example if method in WRITE_METHODS else None, "schema_check": False, "kind": "auth"}
    req = _sendable(op, allow)
    if req:  # (C10: the required query values and request headers too - only the credential differs)
        base.update(query=req["query"], headers=req["headers"])
    out = []
    if method != "GET" or path_params:  # (a GET without path values already has its no-credential check)
        out.append(ApiTest(name=f"{method} {op['path']} refuses a request without credentials", auth=False,
                           expect_status=denied, **base))
    out.append(ApiTest(name=f"{method} {op['path']} refuses an invalid credential", credential="invalid",
                       expect_status=[c for c in denied if c == 401] or denied, **base))
    if expired and 401 in denied:  # (C10: an expired token the user supplied - never made up)
        out.append(ApiTest(name=f"{method} {op['path']} refuses an expired credential (401)", credential="expired",
                           expect_status=[401], **base))
    if limited and 403 in denied and method in SAFE_METHODS:
        out.append(ApiTest(name=f"{method} {op['path']} refuses the limited account (403)", credential="limited",
                           expect_status=[403], **base))
    return out


def match_operation(method: str, path: str, ops: list[dict]) -> dict | None:
    """The documented operation a concrete request is ('/pet/7' -> 'GET /pet/{petId}'); a literal segment beats a
    parameter ('/pet/findByStatus' is not '/pet/{petId}')."""
    path = re.sub(r"\{\{\w+\}\}", "x", path.split("?")[0])
    best, score = None, -1
    for op in ops:
        if op["method"] != method:
            continue
        rx = "^" + re.sub(r"\\\{[^/]+?\\\}", "[^/]+", re.escape(op["path"])) + "/?$"
        if re.match(rx, path):
            literal = len([p for p in op["path"].split("/") if p and not p.startswith("{")])
            if literal > score:
                best, score = op, literal
    return best


# ---------------------------------------------------------------- checks

def _get(data, path: str):
    """'items[0].name' / 'data.total' / '' (the whole answer). Raises KeyError when missing."""
    cur = data
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path or ""):
        if part.startswith("["):
            idx = int(part[1:-1])
            if not isinstance(cur, list) or idx >= len(cur):
                raise KeyError(path)
            cur = cur[idx]
        else:
            if not isinstance(cur, dict) or part not in cur:
                raise KeyError(path)
            cur = cur[part]
    return cur


TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def schema_problems(value, schema: dict, where: str = "$", depth: int = 0) -> list[str]:
    """A small JSON-schema check of the parts APIs document: type, required, properties, items, enum, nullable."""
    if not isinstance(schema, dict) or not schema or depth > 12:
        return []
    if value is None and (schema.get("nullable") or schema.get("type") == "null"):
        return []
    out = []
    t = schema.get("type")
    want = TYPES.get(t) if isinstance(t, str) else None
    if want and not (isinstance(value, want) and not (t in ("integer", "number") and isinstance(value, bool))):
        return [f"{where}: expected {t}, got {type(value).__name__}"]
    if schema.get("enum") and value not in schema["enum"]:
        out.append(f"{where}: {value!r} is not one of {schema['enum'][:8]}")
    if isinstance(value, dict):
        for name in schema.get("required") or []:
            if name not in value:
                out.append(f"{where}.{name}: required, missing")
        for name, sub in (schema.get("properties") or {}).items():
            if name in value:
                out += schema_problems(value[name], sub, f"{where}.{name}", depth + 1)
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(value[:50]):
            out += schema_problems(item, schema["items"], f"{where}[{i}]", depth + 1)
    return out[:20]


def header_checks(op: dict | None, status: int) -> list[Check]:
    """R9: what the document promises about the headers of this answer - each documented header is present, and an
    answer documented ONLY as JSON says so in its Content-Type."""
    if not op:
        return []
    code = str(status)
    out = [Check(header=h, op="exists") for h in (op.get("response_headers") or {}).get(code, [])
           if h.lower() not in ("set-cookie",)]
    media = (op.get("media") or {}).get(code) or []
    if media and all("json" in m.lower() for m in media):
        out.append(Check(header="content-type", op="contains", value="json"))
    return out


def run_header_check(headers, check: Check) -> tuple[bool, str]:
    found = headers.get(check.header)
    v = "" if check.value is None else str(check.value)
    ok = {"exists": found is not None, "not_exists": found is None, "eq": found == v, "ne": found != v,
          "contains": found is not None and v.casefold() in found.casefold(),
          "matches": found is not None and bool(re.search(v, found))}.get(check.op, False)
    return ok, f"header {check.header}: {'(absent)' if found is None else found[:120]}"


def run_check(data, check: Check) -> tuple[bool, str]:
    try:
        found = _get(data, check.path)
    except KeyError:
        return (check.op == "not_exists"), f"{check.path or '(answer)'} is missing"
    v = check.value
    ok = {"exists": True, "not_exists": False, "eq": found == v, "ne": found != v,
          "contains": (str(v).casefold() in json.dumps(found).casefold()) if not isinstance(found, list)
          else any(v == x or str(v).casefold() in json.dumps(x).casefold() for x in found),
          "gte": isinstance(found, (int, float)) and isinstance(v, (int, float)) and found >= v,
          "lte": isinstance(found, (int, float)) and isinstance(v, (int, float)) and found <= v,
          "len_gte": hasattr(found, "__len__") and isinstance(v, int) and len(found) >= v,
          "len_eq": hasattr(found, "__len__") and isinstance(v, int) and len(found) == v,
          "type": isinstance(found, TYPES.get(str(v), ())) and not (str(v) in ("integer", "number")
                                                                   and isinstance(found, bool)),
          "matches": bool(re.search(str(v), str(found))),
          "all_eq": isinstance(found, list) and isinstance(v, dict) and all(
              isinstance(x, dict) and x.get(v.get("field")) == v.get("equals") for x in found)}[check.op]
    if check.op == "all_eq" and isinstance(found, list) and isinstance(v, dict) and not ok:
        wrong = [x.get(v.get("field")) if isinstance(x, dict) else x for x in found
                 if not (isinstance(x, dict) and x.get(v.get("field")) == v.get("equals"))]
        return ok, f"{len(wrong)} of {len(found)} item(s) have {v.get('field')} = {json.dumps(wrong[:5])[:120]}"
    return ok, f"{check.path or '(answer)'} = {json.dumps(found)[:160]}"


# ---------------------------------------------------------------- evidence (never a secret)

def redact(value, secrets: list[str] = ()):
    if isinstance(value, dict):
        return {k: ("[redacted]" if SECRET_KEYS.search(str(k)) else redact(v, secrets)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, secrets) for v in value[:50]]
    if isinstance(value, str):
        for s in secrets:
            if s:
                value = value.replace(s, "[redacted]")
        return CARD.sub("[card number]", value)
    return value


def _fill(text: str, saved: dict) -> str:
    return re.sub(r"\{\{(\$?\w+)\}\}", lambda m: str(saved.get(m.group(1), m.group(0))), text)


def _dynamic() -> dict:
    """Fresh values for one test ({{$uuid}}, {{$now}}, {{$rand}}): unique data, the same for all its repeats."""
    return {"$uuid": uuid.uuid4().hex, "$now": int(time.time() * 1000), "$rand": random.randint(100000, 999999)}


def _fill_any(value, saved: dict):
    if isinstance(value, str):
        return _fill(value, saved)
    if isinstance(value, dict):
        return {k: _fill_any(v, saved) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill_any(v, saved) for v in value]
    return value


# ---------------------------------------------------------------- execution

def _webhook_checks(want: dict, webhook, since: float, res: dict, secrets: list, secret: str, sig_header: str,
                    payloads: dict) -> list[str]:
    """The delivery a request should cause: it arrived in time, matches its checks and documented payload schema,
    and (when the run has a shared secret and the test asks for it) carries a valid signature. Failures, as text."""
    from .webhooks import signature_ok
    within = int(want.get("within_ms") or 5000)
    got = webhook.wait(since, within)
    if got is None:
        res["checks"].append({"check": f"a webhook arrives within {within} ms", "ok": False, "found": "none",
                              "kind": "webhook"})
        return [f"no webhook arrived within {within} ms"]
    failed = []
    res["webhook"] = {"path": got["path"], "headers": redact(dict(got["headers"]), secrets),
                      "body": redact(got["json"], secrets)}
    res["checks"].append({"check": f"a webhook arrives within {within} ms", "ok": True,
                          "found": f"{round((got['at'] - since) * 1000)} ms", "kind": "webhook"})
    for raw in want.get("checks") or []:
        c = raw if isinstance(raw, Check) else Check(**raw)
        ok, found = run_check(got["json"], c) if got["json"] is not None else (False, "the payload is not JSON")
        res["checks"].append({"check": f"webhook {c.path or '(payload)'} {c.op} {json.dumps(c.value)[:60]}",
                              "ok": ok, "found": redact(found, secrets), "kind": "webhook"})
        if not ok:
            failed.append(f"webhook {c.path or '(payload)'} {c.op} {c.value!r}: {found}")
    schema = payloads.get(str(want.get("event") or ""))
    if schema and got["json"] is not None:
        problems = schema_problems(got["json"], schema)
        res["checks"].append({"check": "webhook payload matches its documented schema", "ok": not problems,
                              "found": "; ".join(problems[:5]) or "as documented", "kind": "webhook"})
        failed += [f"webhook {p}" for p in problems[:3]]
    if want.get("signed"):
        if not secret:
            res["checks"].append({"check": "webhook signature", "ok": False, "kind": "webhook",
                                  "found": "not verifiable: this run has no shared webhook secret"})
            failed.append("the webhook signature could not be verified (no shared secret for this run)")
        else:
            value = next((v for k, v in got["headers"].items() if k.lower() == sig_header.lower()), "")
            ok = signature_ok(got["raw"], value, secret)
            res["checks"].append({"check": f"webhook signature ({sig_header}, HMAC-SHA256)", "ok": ok, "kind": "webhook",
                                  "found": "valid" if ok else ("missing" if not value else "does not match the body")})
            if not ok:
                failed.append("the webhook signature is " + ("missing" if not value else "not valid for its body"))
    return failed


def run(base: str, tests: list[ApiTest], *, auth: dict | None = None, allow: set[str] | None = None,
        ops: list[dict] | None = None, client=None, allow_local: bool = False, webhook=None,
        webhook_secret: str = "", webhook_signature: str = "X-Signature", payloads: dict | None = None,
        limited_auth: dict | None = None, expired_auth: dict | None = None,
        role_auths: dict[str, dict] | None = None) -> list[dict]:
    """Execute the tests in order (later ones may use values saved by earlier ones). auth: {"type": "bearer" |
    "basic" | "header", "token" / "username"+"password" / "name"+"value"}. allow: the methods beyond GET / HEAD /
    OPTIONS this run may send (e.g. {"POST", "PUT"}; DELETE only when named)."""
    import httpx

    from .safety import UrlError, check_target
    allow = {m.upper() for m in (allow or set())}
    host = urlparse(base).hostname or ""
    try:
        if not allow_local:
            check_target(base)
    except UrlError as error:
        return [{"name": t.name, "case": t.case, "status": "Blocked", "reason": f"Blocked: {error}"} for t in tests]
    role_auths = role_auths or {}
    secrets = [str(v) for a in (auth, limited_auth, expired_auth, *role_auths.values()) for k, v in (a or {}).items()
               if k != "type" and v and len(str(v)) > 3]
    if webhook_secret:
        secrets.append(webhook_secret)
    outcome: dict[str, str] = {}  # test name -> its status (for depends_on)
    own = client is None
    client = client or httpx.Client(timeout=30, follow_redirects=False)
    saved: dict = {"webhook_url": webhook.url} if webhook is not None else {}
    results = []
    try:
        for t in tests:
            saved_all = saved
            saved = {**saved_all, **_dynamic()}
            res = {"name": t.name, "case": t.case, "method": t.method, "path": t.path, "checks": [],
                   **({"kind": t.kind} if t.kind else {})}
            unmet = [d for d in t.depends_on if outcome.get(d) != "Passed"]
            if unmet:
                res.update(status="Blocked", reason=f"Blocked: it depends on {', '.join(unmet)[:200]}, which did not "
                                                    "pass (or did not run) - not sent with missing or stale data")
                results.append(res)
                outcome[t.name] = "Blocked"
                saved = saved_all
                continue
            if t.expect_webhook is not None and webhook is None:
                res.update(status="Blocked", reason="Blocked: it expects a webhook, and this run has no receiver the API "
                                                    "can reach (a local API only)")
                results.append(res)
                outcome[t.name] = "Blocked"
                saved = saved_all
                continue
            if t.method not in SAFE_METHODS and t.method not in allow:
                res.update(status="Blocked", reason=(
                    f"Blocked: {t.method} changes data - it is sent only when this run allows {t.method} (a staging / "
                    "test API, operation-specific permission)"))
                results.append(res)
                continue
            path = _fill(t.path, saved)
            for name, value in t.path_params.items():  # (a {param} of the documented path, possibly {{saved}})
                path = path.replace("{" + name + "}", str(_fill_any(value, saved)))
            if "{" in path or "{{" in json.dumps(_fill_any(t.query, saved)) + json.dumps(_fill_any(t.body, saved)):
                res.update(status="Blocked", reason=f"Blocked: a value it needs is not known ({path}) - an earlier "
                                                    "request that saves it did not run or failed")
                results.append(res)
                continue
            url = base + (path if path.startswith("/") else "/" + path)
            if (urlparse(url).hostname or "") != host:
                res.update(status="Blocked", reason="Blocked: the request leaves the API under test")
                results.append(res)
                continue
            headers = {"Accept": "application/json", **t.headers}
            sent = auth
            if t.credential == "limited":
                if not limited_auth:
                    res.update(status="Blocked", reason="Blocked: it needs the run's limited account (API_LIMITED_TOKEN), "
                                                        "and none was given")
                    results.append(res)
                    continue
                sent = limited_auth
            elif t.credential == "expired":
                if not expired_auth:
                    res.update(status="Blocked", reason="Blocked: it needs an expired token you supply "
                                                        "(API_EXPIRED_TOKEN) - one is never made up")
                    results.append(res)
                    continue
                sent = expired_auth
            elif t.credential == "role":
                if t.role not in role_auths:
                    res.update(status="Blocked", reason=f"Blocked: no token was given for the role '{t.role}' "
                                                        "(API_ROLE_TOKENS)")
                    results.append(res)
                    continue
                sent = role_auths[t.role]
            elif t.credential == "invalid" and auth:  # (the run's kind of credential, with a value no API issued)
                sent = {**auth, "token": "qa-invalid-credential-0000", "value": "qa-invalid-credential-0000",
                        "password": "qa-invalid-password-0000"}
            if t.auth and sent:
                if sent.get("type") == "bearer" and sent.get("token"):
                    headers["Authorization"] = f"Bearer {sent['token']}"
                elif sent.get("type") == "header" and sent.get("name"):
                    headers[sent["name"]] = str(sent.get("value") or "")
            basic = (sent["username"], sent["password"]) if t.auth and sent and sent.get("type") == "basic" else None
            if t.idempotency_key:
                headers[t.idempotency_key] = "qa-" + saved["$uuid"]
            body = _fill_any(t.body, saved)
            hook_since = time.time()
            started = time.perf_counter()
            try:
                r = client.request(t.method, url, params=_fill_any(t.query, saved) or None, headers=headers,
                                   json=body if body is not None else None, auth=basic)
                again = [client.request(t.method, url, params=_fill_any(t.query, saved) or None, headers=headers,
                                        json=body if body is not None else None, auth=basic)
                         for _ in range(t.repeat - 1)]
            except httpx.HTTPError as error:
                res.update(status="Failed", category="API unreachable", reason=f"{type(error).__name__}: "
                                                                                f"{str(error)[:200]}")
                results.append(res)
                outcome[t.name] = "Failed"
                saved = saved_all
                continue
            ms = round((time.perf_counter() - started) * 1000) // t.repeat
            try:
                data = r.json()
            except ValueError:
                data = None
            res.update(request={"method": t.method, "url": redact(url, secrets), "query": redact(t.query, secrets),
                                "headers": redact(dict(headers.items()), secrets),
                                "body": redact(body, secrets)},
                       response={"status": r.status_code, "ms": ms,
                                 "content_type": r.headers.get("content-type", "")[:80],
                                 "body": redact(data, secrets) if data is not None else r.text[:MAX_BODY_SHOWN]})
            failed = []
            if r.status_code not in t.expect_status:
                failed.append(f"status {r.status_code}, expected {t.expect_status}")
            res["checks"].append({"check": f"status in {t.expect_status}", "ok": r.status_code in t.expect_status,
                                  "found": r.status_code, "proves": list(t.status_proves), "kind": "status",
                                  "op": "status", "value": list(t.expect_status)})
            if ms > t.max_ms:
                failed.append(f"took {ms} ms (limit {t.max_ms} ms)")
            res["checks"].append({"check": f"time <= {t.max_ms} ms", "ok": ms <= t.max_ms, "found": ms})
            op = match_operation(t.method, path, ops or [])
            if t.schema_check and op and data is not None:
                schema = op["responses"].get(str(r.status_code))
                problems = schema_problems(data, schema) if schema else []
                res["checks"].append({"check": "answer matches the documented schema", "ok": not problems,
                                      "found": "; ".join(problems[:5]) or "as documented"})
                failed += problems[:3]
            elif t.kind in ERROR_KINDS and op and r.status_code >= 400 and op["responses"].get(str(r.status_code)):
                # (C10: an error answer is part of the contract - the error schema documented for that status)
                schema = op["responses"][str(r.status_code)]
                problems = schema_problems(data, schema) if data is not None else \
                    [f"the {r.status_code} answer is not JSON (the document gives its error schema)"]
                res["checks"].append({"check": f"the {r.status_code} error answer matches the documented error schema",
                                      "ok": not problems, "found": "; ".join(problems[:5]) or "as documented",
                                      "kind": "error_schema"})
                failed += [f"error answer: {x}" for x in problems[:3]]
            for c in t.checks:
                if c.header:
                    ok, found = run_header_check(r.headers, c)
                    res["checks"].append({"check": f"header {c.header} {c.op} {json.dumps(c.value)[:80]}", "ok": ok,
                                          "found": redact(found, secrets), "proves": list(c.proves), "kind": "header",
                                          "op": c.op, "header": c.header, "value": c.value})
                    if not ok:
                        failed.append(f"header {c.header} {c.op} {c.value!r}: {redact(found, secrets)}")
                    continue
                ok, found = run_check(data, c) if data is not None else (False, "the answer is not JSON")
                res["checks"].append({"check": f"{c.path or '(answer)'} {c.op} {json.dumps(c.value)[:80]}",
                                      "ok": ok, "found": redact(found, secrets), "proves": list(c.proves),
                                      "kind": "value", "op": c.op, "path": c.path, "value": c.value})
                if not ok:
                    failed.append(f"{c.path or '(answer)'} {c.op} {c.value!r}: {found}")
            for n, r2 in enumerate(again, 2):  # (idempotency: every repeat answers like the first)
                try:
                    d2 = r2.json()
                except ValueError:
                    d2 = None
                same = r2.status_code == r.status_code and r2.status_code < 500
                res["checks"].append({"check": f"repeat {n}: the same status", "ok": same, "found": r2.status_code,
                                      "kind": "idempotency"})
                if not same:
                    failed.append(f"repeat {n} answered {r2.status_code}, the first {r.status_code} (not idempotent)")
                for path_ in t.same_answer:
                    try:
                        a, b = _get(data, path_), _get(d2, path_)
                        ok2, found2 = a == b, json.dumps(b)[:120]
                    except KeyError:
                        ok2, found2 = False, f"{path_ or '(answer)'} is missing"
                    res["checks"].append({"check": f"repeat {n}: {path_ or '(answer)'} unchanged", "ok": ok2,
                                          "found": redact(found2, secrets), "kind": "idempotency"})
                    if not ok2:
                        failed.append(f"repeat {n}: {path_ or '(answer)'} changed to {redact(found2, secrets)} (a "
                                      "repeated request made something new - not idempotent)")
            if t.expect_webhook is not None:
                failed += _webhook_checks(t.expect_webhook, webhook, hook_since, res, secrets, webhook_secret,
                                          webhook_signature, payloads or {})
            saved = saved_all
            for name, p in t.save.items():
                try:
                    saved[name] = _get(data, p)
                except KeyError:
                    pass
            # a check whose path is not in the answer at all is the TEST's mistake (the answer has another shape) -
            # unless the documented schema check already found the API wrong; such a test needs review
            only_paths = failed and all("is missing" in f for f in failed if not f.startswith(("status ", "took ")))\
                and not any(f.startswith(("status ", "took ", "$")) for f in failed)
            accepted_bad = t.kind in ERROR_KINDS and r.status_code not in t.expect_status and 200 <= r.status_code < 300
            outcome[t.name] = "Failed" if failed else "Passed"
            res.update(status="Failed" if failed else "Passed", reason="; ".join(failed)[:600],
                       category=("Test mistake" if only_paths else
                                 "Authorization defect (access that must be refused was granted)"
                                 if accepted_bad and t.kind in ("auth", "roles", "cross_account") else
                                 "Validation defect (invalid input accepted)" if accepted_bad else
                                 "API assertion failure") if failed else "")
            results.append(res)
    finally:
        if own:
            client.close()
    return results


# ---------------------------------------------------------------- Jira test cases -> API tests (AI)

class _Plan(BaseModel):
    case: str
    tests: list[ApiTest] = Field(default_factory=list, max_length=8)
    not_possible: str = ""


def planning_failure(error: BaseException, what: str) -> dict:
    """A case the AI could not plan: why, classified (llm.ai_failure). A PROVIDER failure (credits, quota, rate
    limit, timeout, network, key, model) is Blocked by the provider and retryable as classified; an unusable AI
    ANSWER is 'Design failed' (retry / review). Neither is reported as a permanent automation limitation."""
    from .llm import ai_failure
    kind = ai_failure(error)
    detail = str(error)[:200]
    if kind["provider"]:
        reason = f"Blocked: the AI provider could not plan the {what} ({kind['category']}): {detail}"
    else:
        reason = f"Design failed: the AI's answer for the {what} was not usable ({kind['category']}): {detail}"
    return {"reason": reason[:500], **kind}


def outcome_fields(why) -> dict:
    """The run-record fields of a case that was not planned (why: a reason text, or planning_failure's dict)."""
    if not isinstance(why, dict):
        return {"execution_status": "Not run", "skip_reason": str(why)[:500]}
    out = {"execution_status": "Not run", "skip_reason": why["reason"], "provider_category": why["category"],
           "retryable": why["retryable"], "corrective_action": why["action"]}
    if why["provider"]:
        out.update(execution_status="Blocked", blocked_by_provider=why["reason"])
    return out


def tests_for_cases(cases: list[dict], ops: list[dict], ask=None, *, app: str = "", run_dir=None,
                    role: str = "guest") -> tuple[list[ApiTest], dict]:
    """The AI maps each test case to API tests built ONLY from the documented operations. Returns (tests, {case id:
    why it could not be mapped})."""
    from .llm import LLMError, ask_structured
    ask = ask or ask_structured
    def shape(schema, depth=0):  # (a compact view of a schema: required fields and their types)
        if not isinstance(schema, dict) or depth > 2:
            return None
        if schema.get("type") == "array":
            return [shape(schema.get("items"), depth + 1)]
        props = schema.get("properties") or {}
        if not props:
            return schema.get("type") or None
        return {("*" if k in (schema.get("required") or []) else "") + k: shape(v, depth + 1) or v.get("type")
                for k, v in list(props.items())[:15]}
    catalog = [{"method": o["method"], "path": o["path"], "summary": o["summary"],
                "params": [{k: p[k] for k in ("name", "in", "required")} for p in o["params"]],
                **({"body (* = required)": shape(o["body"])} if o.get("body") else {}),
                "success": [c for c in o["responses"] if c.startswith("2")],
                "answer": shape(next((v for c, v in o["responses"].items() if c.startswith("2")), None))}
               for o in ops]
    # every documented operation is planned on when a case needs it: each batch of cases carries the operations it is
    # about (with their resource's other operations), then fair cover of the API - backend/evidence.py - within the
    # old catalog's size (the first 150 operations), never just the first 150
    from . import evidence as ev
    items = ev.operation_items(catalog)
    from .llm.capabilities import evidence_budget
    out, why = [], {}
    for i in range(0, len(cases), 10):
        batch = cases[i:i + 10]
        query = " ".join(f"{c.get('title') or ''} {' '.join(map(str, c.get('steps') or []))} "
                         f"{' '.join(c.get('expectations') or [])}" for c in batch)
        room = (int(os.environ["QPILOT_EVIDENCE_BUDGET"]) if os.environ.get("QPILOT_EVIDENCE_BUDGET")
                else evidence_budget(len(query.encode())))  # (the selected model's room after its cases)
        history, ctx = ev.History("api:" + app, role=role), ev.context("rest.cases", query)
        chosen, left = ev.select(items, query, room, history=history, ctx=ctx)
        ledger, key = ev.Ledger(run_dir), ev.Ledger.analysis_key(chosen, ctx)
        ledger.account("rest.cases", items, chosen, left)
        batch_catalog = ev.payloads(chosen)
        prompt = (
            "Turn each approved test case into REST API tests for this API, using the documented OPERATIONS below.\n"
            "Most test cases are one or two requests to a documented operation plus checks of its answer: a status "
            "code (e.g. an id that does not exist -> the operation's 404; a wrong value -> 400), fields of the JSON "
            "answer, or a value read back after creating it. A request body gives every required (*) field of the "
            "operation's body. A check path starts at the answer: '[0].status' when the answer is a list, "
            "'status' or 'items[0].status' when it is an object. Write the path exactly as documented ('/things/{id}') "
            "and give its values in path_params ({\"id\": 12345}); use {{name}} for a value an earlier test saved "
            "with `save` ({\"name\": \"id\"} saves the answer's id). A test that needs data first creates it "
            "(POST) and saves its id. checks: {\"path\": \"items[0].status\" (\"\" = the whole answer), \"op\": "
            "eq | ne | contains | exists | not_exists | gte | lte | len_gte | len_eq | type | matches, \"value\": "
            "...}. For 'every item has X' use contains on the list only when the API documents it; otherwise check "
            "the first items. Only when NO documented operation is about the test case, give no tests and say why in "
            "not_possible. Never invent an operation. No comments in the JSON.\n"
            "Each test case lists its APPROVED expected results (`expected`, numbered from 1). Every one of them needs "
            "a check that verifies it: set `proves` on that check (and `status_proves` on a test whose status code "
            "verifies it) to the numbers of the expected results it verifies. Never drop or weaken one.\n"
            "Shape of one element: {\"case\": \"TC-X-1\", \"tests\": [{\"name\": \"...\", \"method\": "
            "\"GET\", \"path\": \"/things/{id}\", \"path_params\": {\"id\": 12345}, \"query\": {}, "
            "\"body\": null, \"expect_status\": [404], \"status_proves\": [1], \"checks\": [{\"path\": \"id\", "
            "\"op\": \"exists\", \"proves\": [2]}], \"save\": {}}], "
            "\"not_possible\": \"\"}\nReturn a JSON ARRAY with one such element per test case (an array even for "
            "one test case).\n\nOPERATIONS:\n" + json.dumps(batch_catalog)
            + "\n\nTEST CASES:\n" + json.dumps([{"id": c["id"], "title": c.get("title"), "steps": c.get("steps"),
                                                  "expected": {str(i): e for i, e in enumerate(
                                                      c.get("expectations") or [], 1)} or c.get("expected")}
                                                 for c in batch]))
        try:
            plans = ask(prompt, list[_Plan] | _Plan, agent="api_tests", page="api")
            plans = plans if isinstance(plans, list) else [plans]  # (one test case: one object is fine too)
        except (LLMError, ValueError) as error:
            ledger.record("rest.cases", key, chosen, "failed", reason=str(error))  # (operations stay pending)
            history.update(chosen, "pending", ctx, "analysis failed")
            for c in batch:  # (the AI did not answer usably: never 'the API cannot do it')
                why[c["id"]] = planning_failure(error, "API tests")
            continue
        ledger.record("rest.cases", key, chosen, "analysed")
        history.update(chosen, "analysed", ctx)
        seen = set()
        for p in plans:
            if p.case not in {c["id"] for c in batch}:
                continue
            seen.add(p.case)
            real = []
            for t in p.tests:
                if match_operation(t.method, t.path, ops):  # (an invented operation is dropped)
                    real.append(t.model_copy(update={"case": p.case}))
            if real:
                out += real
            else:
                why[p.case] = "Not automated: " + (p.not_possible or "no documented operation can test it")[:300]
        for c in batch:
            if c["id"] not in seen and c["id"] not in why:
                why[c["id"]] = "Not automated: the AI gave no API test for it"
    return out, why


# ---------------------------------------------------------------- a run (Jira executions, the Studio)

def to_run_cases(results: list[dict], why: dict, case_ids: list[str],
                 expectations: dict[str, list[str]] | None = None, ask=None) -> list[dict]:
    """One record per requirement test case, in the run's test_cases.json format (bridge.collect reads it): Passed only
    when every API test of that case ran and passed; Failed when one failed; Blocked / Not automated with the reason.
    expectations: {case id: its approved expected results} - each is audited against the checks that really ran
    (requirement_tests.audit_typed: by kind, comparison and value - never by the planner's declaration alone); a pass
    that does not prove all of them is not Passed (bridge.collect). ask: the selected AI for prose-only expectations."""
    from .requirement_tests import audit_typed
    out = []
    for cid in case_ids:
        mine = [r for r in results if r.get("case") == cid]
        if not mine:
            out.append({"requirement_test": cid, "tc_id": cid,
                        **outcome_fields(why.get(cid, "Not automated: no API test was planned for it"))})
            continue
        # a step after a BLOCKED step depends on what that step would have done (the pet a blocked POST never
        # created is not found): its failure is not the API's - the case is Blocked. A failure BEFORE it stays Failed.
        first_blocked = next((i for i, r in enumerate(mine) if r["status"] == "Blocked"), len(mine))
        statuses = {r["status"] for r in mine[:first_blocked]} | ({"Blocked"} if first_blocked < len(mine) else set())
        real = [r for r in mine[:first_blocked] if r["status"] == "Failed" and r.get("category") != "Test mistake"]
        status = "Failed" if "Failed" in statuses else "Blocked" if "Blocked" in statuses else "Passed"
        reasons = [f"{r['name']}: {r.get('reason')}" for r in mine if r.get("reason")]
        out.append({"requirement_test": cid, "tc_id": cid, "execution_status": status,
                    "skip_reason": ("Blocked: " + "; ".join(reasons))[:500] if status == "Blocked" else "",
                    "actual_result": "; ".join(reasons)[:2000] or f"{len(mine)} API test(s) passed",
                    "failure_category": (real[0].get("category") if real else
                                         next((r.get("category") for r in mine if r.get("category")), "")),
                    "steps": [f"{r.get('method')} {r.get('path')}" for r in mine],
                    "check_count": sum(len(r.get("checks") or []) for r in mine),
                    "evidence": [f"api_results.json#{r['name']}" for r in mine]})
        wanted = (expectations or {}).get(cid) or []
        if wanted:
            checks = [{"text": f"{r.get('method')} {r.get('path')}: {k.get('check')}", "proves": k.get("proves") or [],
                       "passed": bool(k.get("ok")), "kind": k.get("kind") or ("status" if str(k.get("check", "")).startswith(
                           "status in") else "value"), "op": k.get("op") or "", "target": k.get("path") or "",
                       "value": k.get("value")} for r in mine for k in r.get("checks") or []
                      if k.get("kind") in ("status", "value") or str(k.get("check", "")).startswith("status in")]
            out[-1].update(approved_expectations=list(wanted),
                           requirement_coverage=audit_typed(wanted, checks, "rest", ask=ask))
    return out


def autonomous_records(results: list[dict]) -> list[dict]:
    """The autonomous API tests (no Jira case) as run records of their own (API-AUTO-n), so an autonomous / hybrid
    execution counts what really ran: Passed / Failed (with the category) / Blocked with the reason."""
    out = []
    for n, r in enumerate([r for r in results if not r.get("case")], 1):
        status = r.get("status") or "Not run"
        out.append({"tc_id": f"API-AUTO-{n}", "title": r.get("name"), "origin": "autonomous", "kind": r.get("kind", ""),
                    "execution_status": status if status in ("Passed", "Failed") else "Not run",
                    "skip_reason": str(r.get("reason") or "")[:500] if status not in ("Passed", "Failed") else "",
                    "actual_result": str(r.get("reason") or "all checks passed")[:2000],
                    "failure_category": r.get("category") or "", "steps": [f"{r.get('method')} {r.get('path')}"],
                    "check_count": len(r.get("checks") or []), "evidence": [f"api_results.json#{r.get('name')}"]})
    return out
