"""C10: the API contract's request side, credentials and accounts - a local mock API, no network, no AI, no real token.

  request headers   a required request header the document declares is sent by the positive tests and, left out,
                    must be refused with a documented 4xx
  negotiation       an operation documenting 406 must refuse an Accept it cannot produce; a write documenting 415 a
                    text/plain body
  expired           an expired token the USER supplies (API_EXPIRED_TOKEN) -> 401; without one the check is blocked
                    and said, never made up
  roles             API_ROLE_ACCESS + API_ROLE_TOKENS: each role's token on what it may use (2xx) and may not (403)
  cross-account     API_CROSS_ACCOUNT: the owner reads its order, another account is refused (403 / 404)
  error schemas     a refusal's body must match the documented error schema
Every planted defect fails exactly the check that names it; no token appears in any result."""
import json

import httpx
import pytest

from backend import api_testing

ERROR = {"type": "object", "required": ["error", "code"],
         "properties": {"error": {"type": "string"}, "code": {"type": "integer"}}}
ERR = {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}}
TENANT = {"name": "X-Tenant", "in": "header", "required": True, "example": "t1", "schema": {"type": "string"}}
SPEC = {"openapi": "3.0.0", "security": [{"bearer": []}], "components": {"schemas": {"Error": ERROR}}, "paths": {
    "/orders": {
        "get": {"parameters": [TENANT], "responses": {
            "200": {"content": {"application/json": {"schema": {"type": "array", "items": {"type": "object"}}}}},
            "400": ERR, "401": ERR, "406": {}}},
        "post": {"parameters": [TENANT],
                 "requestBody": {"content": {"application/json": {"schema": {
                     "type": "object", "required": ["item"], "example": {"item": "lamp"}}}}},
                 "responses": {"201": {"content": {"application/json": {"schema": {"type": "object"}}}},
                               "400": ERR, "401": ERR, "415": ERR}}},
    "/orders/{id}": {"get": {"parameters": [{"name": "id", "in": "path", "required": True, "example": 1,
                                             "schema": {"type": "integer"}}],
                             "responses": {"200": {"content": {"application/json": {"schema": {"type": "object"}}}},
                                           "400": ERR, "401": ERR, "403": ERR, "404": ERR}}},
    "/admin/stats": {"get": {"responses": {"200": {"content": {"application/json": {"schema": {"type": "object"}}}},
                                           "401": ERR, "403": ERR}}}}}
OWNER, OTHER, VIEWER, ADMIN, EXPIRED = ("owner-token-1111", "other-token-2222", "viewer-token-3333",
                                        "admin-token-4444", "expired-token-5555")
ACCESS = {"viewer": {"allow": ["GET /orders"], "deny": ["GET /admin/stats"]}, "admin": {"allow": ["GET /admin/stats"]}}
CROSS = [{"operation": "GET /orders/{id}", "path_params": {"id": 1}, "other": "limited"}]


def _api(bug=""):
    owner_of = {1: OWNER, 2: OTHER}

    def fail(status, text):
        return httpx.Response(status, json={"message": text} if bug == "error_shape" else {"error": text, "code": status})

    def answer(req):
        token = (req.headers.get("Authorization") or "").removeprefix("Bearer ")
        if token == EXPIRED and bug != "expired_ok":
            return fail(401, "token expired")
        if token not in (OWNER, OTHER, VIEWER, ADMIN, EXPIRED):
            return fail(401, "sign in")
        path = req.url.path
        if "json" not in (req.headers.get("Accept") or "") and bug != "no_406":
            return httpx.Response(406)
        if path == "/admin/stats":
            if token not in (ADMIN, OWNER) and bug != "viewer_admin":  # (the run's own account is an admin)
                return fail(403, "admins only")
            return httpx.Response(200, json={"orders": 2})
        if path.startswith("/orders/"):
            if not path.split("/")[2].isdigit():
                return fail(400, "id must be a number")
            oid = int(path.split("/")[2])
            if owner_of.get(oid) != token and bug != "idor":
                return fail(403, "not your order")
            return httpx.Response(200, json={"id": oid})
        if req.headers.get("X-Tenant") is None and bug != "header_ignored":
            return fail(400, "X-Tenant is required")
        if req.method == "POST":
            if "json" not in (req.headers.get("Content-Type") or "") and bug != "no_415":
                return fail(415, "send JSON")
            return httpx.Response(201, json={"id": 3})
        return httpx.Response(200, json=[{"id": 1}])
    return httpx.Client(transport=httpx.MockTransport(answer))


def _run(bug="", expired=True, roles=True):
    ops = api_testing.operations(SPEC)
    tests = api_testing.explore_tests(ops, allow={"POST"}, authed=True, auth_matrix=True, limited=True,
                                      expired=True, role_access=ACCESS, cross_account=CROSS)
    results = api_testing.run(
        "https://api.example", tests, auth={"type": "bearer", "token": OWNER}, allow={"POST"}, ops=ops,
        client=_api(bug), allow_local=True, limited_auth={"type": "bearer", "token": OTHER},
        expired_auth={"type": "bearer", "token": EXPIRED} if expired else None,
        role_auths={"viewer": {"type": "bearer", "token": VIEWER}, "admin": {"type": "bearer", "token": ADMIN}}
        if roles else None)
    return tests, {r["name"]: r for r in results}


def _no_token(got):
    text = json.dumps(got)
    assert not any(tok in text for tok in (OWNER, OTHER, VIEWER, ADMIN, EXPIRED))


def test_every_c10_check_is_planned_from_the_document_and_passes_on_a_correct_api():
    tests, got = _run()
    by_kind = {}
    for t in tests:
        by_kind.setdefault(t.kind, []).append(t.name)
    assert by_kind["headers_in"] == ["GET /orders refuses a request without its required X-Tenant header",
                                     "POST /orders refuses a request without its required X-Tenant header"]
    assert by_kind["negotiation"] == ["GET /orders answers 406 to an Accept it cannot produce",
                                      "POST /orders answers 415 to a body sent as text/plain"]
    assert sorted(by_kind["roles"]) == ["role admin may use: GET /admin/stats", "role viewer is refused (403): GET "
                                        "/admin/stats", "role viewer may use: GET /orders"]
    assert by_kind["cross_account"] == ['the owner gets GET /orders/{id} {"id": 1}',
                                        'another account (limited) is refused GET /orders/{id} {"id": 1}']
    expired = sorted(t.name for t in tests if t.credential == "expired")
    assert expired == ["GET /admin/stats refuses an expired credential (401)",
                       "GET /orders refuses an expired credential (401)",
                       "GET /orders/{id} refuses an expired credential (401)",
                       "POST /orders refuses an expired credential (401)"]
    smoke = next(t for t in tests if t.name == "GET /orders answers as documented")
    assert smoke.headers == {"X-Tenant": "t1"}  # (the positive test sends the required header)
    assert [n for n, r in got.items() if r["status"] != "Passed"] == [], {n: r.get("reason") for n, r in got.items()
                                                                          if r["status"] != "Passed"}
    refusal = got["GET /orders refuses a request without its required X-Tenant header"]
    assert any(c.get("kind") == "error_schema" and c["ok"] for c in refusal["checks"])
    _no_token(got)


@pytest.mark.parametrize("bug, failing, why, category", [
    ("header_ignored", "GET /orders refuses a request without its required X-Tenant header", "status 200",
     "Validation defect"),
    ("no_406", "GET /orders answers 406 to an Accept it cannot produce", "status 200, expected [406]",
     "Validation defect"),
    ("no_415", "POST /orders answers 415 to a body sent as text/plain", "status 201, expected [415]",
     "Validation defect"),
    ("expired_ok", "GET /admin/stats refuses an expired credential (401)", "status 403, expected [401]",
     "API assertion failure"),
    ("expired_ok", "GET /orders refuses an expired credential (401)", "status 200, expected [401]",
     "Authorization defect"),
    ("viewer_admin", "role viewer is refused (403): GET /admin/stats", "status 200, expected [403]",
     "Authorization defect"),
    ("idor", 'another account (limited) is refused GET /orders/{id} {"id": 1}', "status 200, expected [403, 404]",
     "Authorization defect"),
    ("error_shape", "GET /orders refuses an invalid credential", "error answer: ", "API assertion failure")])
def test_a_planted_defect_fails_the_check_that_names_it(bug, failing, why, category):
    _tests, got = _run(bug)
    r = got[failing]
    assert r["status"] == "Failed" and why in r["reason"] and r["category"].startswith(category), r
    _no_token(got)


def test_the_error_schema_failure_names_the_missing_fields():
    _tests, got = _run("error_shape")
    r = got["GET /orders/{id} refuses an invalid credential"]
    check = next(c for c in r["checks"] if c.get("kind") == "error_schema")
    assert not check["ok"] and "error" in check["found"] and "code" in check["found"]


def test_without_the_users_tokens_the_checks_are_blocked_and_said():
    _tests, got = _run(expired=False, roles=False)
    blocked = {n: r["reason"] for n, r in got.items() if r["status"] == "Blocked"}
    assert blocked["GET /orders refuses an expired credential (401)"].startswith(
        "Blocked: it needs an expired token you supply (API_EXPIRED_TOKEN)")
    assert blocked["role viewer may use: GET /orders"] == ("Blocked: no token was given for the role 'viewer' "
                                                           "(API_ROLE_TOKENS)")
    assert not any(r["status"] == "Passed" for n, r in got.items() if n.startswith("role "))


def test_nothing_new_is_planned_unless_asked_or_without_a_credential():
    ops = api_testing.operations(SPEC)
    plain = api_testing.explore_tests(ops, allow=set(), authed=True)
    assert not [t for t in plain if t.kind in ("roles", "cross_account") or t.credential == "expired"]
    guest = api_testing.explore_tests(ops, allow=set(), authed=False, role_access=ACCESS, cross_account=CROSS)
    assert not [t for t in guest if t.kind in ("roles", "cross_account")]
    # (no POST allowed: no write is planned - not even its negotiation or header check)
    assert not [t for t in plain if t.method == "POST"]
    # (cross-account only reads: a declared write is not planned)
    writes = api_testing.cross_account_tests(ops, [{"operation": "POST /orders", "other": "limited"}], {"POST"})
    assert writes == []
    # (an operation the document does not have, or a role rule naming one, plans nothing - never guessed)
    assert api_testing.role_tests(ops, {"viewer": {"allow": ["GET /nowhere"]}}, set()) == []


def test_the_settings_are_read_strictly_and_a_token_is_never_repeated_in_an_error():
    assert api_testing.parse_role_access(json.dumps(ACCESS)) == {
        "viewer": {"allow": ["GET /orders"], "deny": ["GET /admin/stats"]},
        "admin": {"allow": ["GET /admin/stats"], "deny": []}}
    for bad in ('[1]', '{"viewer": {"allow": "GET /orders"}}', '{"bad name!": {}}', '{"v": {"maybe": []}}'):
        with pytest.raises(ValueError):
            api_testing.parse_role_access(bad)
    assert api_testing.parse_role_tokens('{"viewer": "abc-secret"}') == {"viewer": {"type": "bearer",
                                                                                     "token": "abc-secret"}}
    for bad in ('{"viewer": "abc-secret"', '{"viewer": ""}', '["abc-secret"]'):
        with pytest.raises(ValueError) as e:
            api_testing.parse_role_tokens(bad)
        assert "abc-secret" not in str(e.value)
    assert api_testing.parse_cross_account(json.dumps(CROSS)) == CROSS
    with pytest.raises(ValueError):
        api_testing.parse_cross_account('{"operation": "GET /orders/{id}"}')
    assert api_testing.parse_role_access("") == {} and api_testing.parse_cross_account(" ") == []
