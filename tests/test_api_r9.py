"""R9: the API contract beyond status and schema - all local, nothing leaves this PC, no AI, no real credential.

  headers      the schema tests check the headers the document promises (X-Request-Id) and a JSON-only answer's
               Content-Type: an API that drops the header or answers text/plain fails, naming the header
  401 / 403    (opt-in auth matrix) every secured operation that documents 401 / 403: no credential, an invalid one,
               and a lower-role account (403) - an API that answers any of them 2xx fails; no token reaches the evidence
  spec diff    two versions of an OpenAPI document: removed operation, new required input, removed / retyped field,
               removed enum value are BREAKING; additions are listed apart. The Studio API run keeps the previous
               document per API and writes api_spec_diff.json
  UI <-> API   a page and the JSON its own API calls returned: a price or stock shown next to an item's name must be
               the API's (a real browser, discovery on a local page with a planted wrong price)
"""
import http.server
import json
import threading

import httpx
import pytest

from backend import api_testing
from backend.api_contract import openapi_diff, page_consistency
from backend.config import settings

SECURED = {"openapi": "3.0.0", "security": [{"bearer": []}], "paths": {
    "/items": {"get": {"responses": {
        "200": {"headers": {"X-Request-Id": {"schema": {"type": "string"}}},
                "content": {"application/json": {"schema": {"type": "array", "items": {"type": "object"}}}}},
        "401": {}}}},
    "/items/{id}": {"get": {"parameters": [{"name": "id", "in": "path", "required": True, "example": 1,
                                            "schema": {"type": "integer"}}],
                            "responses": {"200": {"content": {"application/json": {"schema": {"type": "object"}}}},
                                          "400": {}, "401": {}, "403": {}}}},
    "/items/{id}/archive": {"post": {"parameters": [{"name": "id", "in": "path", "required": True, "example": 1,
                                                     "schema": {"type": "integer"}}],
                                     "requestBody": {"content": {"application/json": {"schema": {
                                         "type": "object", "example": {"reason": "qa"}}}}},
                                     "responses": {"200": {}, "401": {}, "403": {}}}}}}
GOOD, LIMITED = "good-token-12345", "limited-token-67890"


def _api(bug=""):
    def answer(req):
        token = (req.headers.get("Authorization") or "").removeprefix("Bearer ")
        if token not in (GOOD, LIMITED) and bug != "open":
            return httpx.Response(401, json={"error": "sign in"})
        if req.url.path.startswith("/items/") and not req.url.path.split("/")[2].isdigit():
            return httpx.Response(400, json={"error": "id must be a number"})
        if req.url.path == "/items":
            headers = {} if bug == "no_header" else {"X-Request-Id": "r-1"}
            if bug == "text":
                return httpx.Response(200, text="[]", headers={**headers, "Content-Type": "text/plain"})
            return httpx.Response(200, json=[{"id": 1}], headers=headers)
        if token == LIMITED and bug != "role":
            return httpx.Response(403, json={"error": "not allowed"})
        return httpx.Response(200, json={"id": 1})
    return httpx.Client(transport=httpx.MockTransport(answer))


def _run(bug="", limited=True):
    ops = api_testing.operations(SECURED)
    tests = api_testing.explore_tests(ops, allow={"POST"}, authed=True, auth_matrix=True, limited=limited)
    results = api_testing.run("https://api.example", tests, auth={"type": "bearer", "token": GOOD}, allow={"POST"},
                              ops=ops, client=_api(bug), allow_local=True,
                              limited_auth={"type": "bearer", "token": LIMITED} if limited else None)
    return tests, {r["name"]: r for r in results}


def test_every_secured_operation_is_checked_without_and_with_a_wrong_or_lower_credential():
    tests, got = _run()
    names = sorted(t.name for t in tests if t.kind == "auth")
    assert names == ["GET /items refuses a request without credentials",
                     "GET /items refuses an invalid credential",
                     "GET /items/{id} refuses a request without credentials",
                     "GET /items/{id} refuses an invalid credential",
                     "GET /items/{id} refuses the limited account (403)",
                     "POST /items/{id}/archive refuses a request without credentials",
                     "POST /items/{id}/archive refuses an invalid credential"], names
    assert [n for n, r in got.items() if r["status"] != "Passed"] == [], got
    assert GOOD not in json.dumps(got) and LIMITED not in json.dumps(got)
    # (default: no matrix - the earlier behaviour is unchanged)
    plain = api_testing.explore_tests(api_testing.operations(SECURED), allow={"POST"}, authed=True)
    assert [t.name for t in plain if t.kind == "auth"] == ["GET /items refuses a request without credentials"]


@pytest.mark.parametrize("bug, failing, why", [
    ("open", "GET /items/{id} refuses an invalid credential", "status 200, expected [401]"),
    ("role", "GET /items/{id} refuses the limited account (403)", "status 200, expected [403]"),
    ("no_header", "GET /items answers as documented", "header X-Request-Id exists"),
    ("text", "GET /items answers as documented", "header content-type contains 'json'")])
def test_an_api_that_breaks_its_promises_fails_with_the_reason(bug, failing, why):
    _tests, got = _run(bug)
    r = got[failing]
    assert r["status"] == "Failed" and why in r["reason"], r
    if bug in ("open", "role"):
        assert r["category"].startswith("Authorization defect")  # (a request that must be refused answered 2xx)
    assert GOOD not in json.dumps(got) and LIMITED not in json.dumps(got)


def test_without_a_limited_account_no_403_role_check_is_planned_and_a_planned_one_is_blocked():
    tests, _got = _run(limited=False)
    assert not [t for t in tests if t.credential == "limited"]
    one = api_testing.ApiTest(name="role check", path="/items/1", credential="limited", expect_status=[403])
    res = api_testing.run("https://api.example", [one], auth={"type": "bearer", "token": GOOD}, client=_api(),
                          allow_local=True)
    assert res[0]["status"] == "Blocked" and "API_LIMITED_TOKEN" in res[0]["reason"]


V1 = {"openapi": "3.0.0", "paths": {
    "/pets": {"get": {"parameters": [{"name": "status", "in": "query", "schema": {"enum": ["available", "sold"]}}],
                      "responses": {"200": {"content": {"application/json": {"schema": {"type": "array", "items": {
                          "type": "object", "properties": {"id": {"type": "integer"}, "name": {"type": "string"},
                                                           "tag": {"type": "string"}}}}}}}}},
              "post": {"requestBody": {"content": {"application/json": {"schema": {"type": "object",
                                                                                   "required": ["name"]}}}},
                       "responses": {"201": {}}}},
    "/pets/{id}": {"delete": {"responses": {"204": {}}}}}}


def test_a_new_document_version_names_its_breaking_changes_and_its_additions():
    v2 = json.loads(json.dumps(V1))
    get = v2["paths"]["/pets"]["get"]
    get["parameters"][0]["schema"]["enum"] = ["available"]
    get["parameters"].append({"name": "owner", "in": "query", "required": True, "schema": {"type": "string"}})
    get["parameters"].append({"name": "page", "in": "query", "schema": {"type": "integer"}})
    props = get["responses"]["200"]["content"]["application/json"]["schema"]["items"]["properties"]
    props["id"] = {"type": "string"}
    del props["tag"]
    props["born"] = {"type": "string"}
    v2["paths"]["/pets"]["post"]["requestBody"]["content"]["application/json"]["schema"]["required"] = ["name", "kind"]
    del v2["paths"]["/pets/{id}"]
    v2["paths"]["/stores"] = {"get": {"responses": {"200": {}}}}
    d = openapi_diff(V1, v2)
    changes = {(b["operation"], b["change"]) for b in d["breaking"]}
    assert changes == {("DELETE /pets/{id}", "operation removed"),
                       ("GET /pets", "new REQUIRED query parameter 'owner'"),
                       ("GET /pets", "query parameter 'status' no longer accepts sold"),
                       ("GET /pets", "response 200 field '[].tag' removed"),
                       ("GET /pets", "response 200 field '[].id' changed type integer -> string"),
                       ("POST /pets", "request body field 'kind' is now required")}, changes
    added = {(a["operation"], a["change"]) for a in d["added"]}
    assert added == {("GET /stores", "operation added"), ("GET /pets", "optional query parameter 'page' added"),
                     ("GET /pets", "response 200 field '[].born' added")}, added
    assert openapi_diff(V1, V1) == {"compared": 3, "breaking": [], "added": []}


def test_the_studio_api_run_keeps_the_previous_document_and_writes_the_diff(tmp_path):
    from backend.requirements_api import _spec_versions
    said = []
    (tmp_path / "run1").mkdir()
    assert _spec_versions(V1, "https://api.example", tmp_path / "run1", said.append) is None
    assert not (tmp_path / "run1" / "api_spec_diff.json").exists()  # (the first run: nothing to compare with)
    v2 = json.loads(json.dumps(V1))
    del v2["paths"]["/pets/{id}"]
    (tmp_path / "run2").mkdir()
    diff = _spec_versions(v2, "https://api.example", tmp_path / "run2", said.append)
    assert diff["breaking"] == [{"operation": "DELETE /pets/{id}", "change": "operation removed"}]
    assert json.loads((tmp_path / "run2" / "api_spec_diff.json").read_text()) == diff
    assert any("BREAKING: DELETE /pets/{id}: operation removed" in s for s in said)


def test_the_page_and_its_own_api_must_show_the_same_values():
    bodies = [{"items": [{"id": 1, "name": "Red Lamp", "price": 12.5, "stock": 3, "token": 99},
                         {"id": 2, "name": "Blue Mug", "price": "8.00"},
                         {"id": 3, "name": "Hidden Item", "price": 1}]}]
    same = page_consistency(bodies, "Shop\nRed Lamp\n$12.50\nOnly 3 left\nBlue Mug\n$8.00")
    assert same == {"compared": 3, "mismatches": []}
    wrong = page_consistency(bodies, "Shop\nRed Lamp\n$13.50\nOnly 2 left\nBlue Mug\n$8.00")
    assert wrong["compared"] == 3 and wrong["mismatches"] == [
        {"item": "Red Lamp", "field": "price", "api": "12.5", "page": "13.50"},
        {"item": "Red Lamp", "field": "stock", "api": "3", "page": "2"}]
    assert page_consistency(bodies, "Red Lamp - see details")["compared"] == 0  # (no amount shown: not compared)


PAGE = """<!doctype html><html><head><title>Lamps</title></head><body><main><h1>Lamps</h1><ul id="list"></ul>
<script>fetch('/api/products').then(r => r.json()).then(d => {
  document.getElementById('list').innerHTML = d.products.map(p =>
    `<li><b>${p.name}</b> <span>$${(p.name === 'Desk Lamp' && BAD ? p.price + 1 : p.price).toFixed(2)}</span></li>`
  ).join(''); });</script></main></body></html>"""


def _discover(tmp_path, monkeypatch, bad):
    from backend.agents.discovery import discovery_agent

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/products":
                data, kind = json.dumps({"products": [{"id": 1, "name": "Desk Lamp", "price": 24.0},
                                                      {"id": 2, "name": "Floor Lamp", "price": 80.5}]}), \
                    "application/json"
            else:
                data, kind = PAGE.replace("BAD", "true" if bad else "false"), "text/html"
            body = data.encode()
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for k, v in {"headless": True, "max_pages": 1, "crawl_scope": "page", "max_interactions_per_page": 0,
                 "visual_check": False}.items():
        monkeypatch.setattr(settings, k, v)
    run = tmp_path / ("bad" if bad else "good")
    run.mkdir()
    try:
        out = discovery_agent({"url": f"http://127.0.0.1:{srv.server_address[1]}/", "run_dir": str(run),
                               "site_key": "lamps", "log": []})
    finally:
        srv.shutdown()
    return out


@pytest.mark.slow
@pytest.mark.parametrize("bad", [False, True])
def test_discovery_finds_a_page_that_disagrees_with_its_own_api(tmp_path, monkeypatch, bad):
    out = _discover(tmp_path, monkeypatch, bad)
    page = out["app_map"][0]
    assert page["ui_api"]["compared"] == 2, page.get("ui_api")
    found = [i for i in out["crawl_issues"] if i["type"] == "ui_api_mismatch"]
    if not bad:
        assert found == [] and page["ui_api"]["mismatches"] == []
    else:
        assert [i["detail"] for i in found] == ["'Desk Lamp': the API says price = 24.0, the page shows 25.00 next to it"]
