"""W9 API: idempotency (Idempotency-Key, PUT), request dependencies, dynamic values and webhooks - each against a
fake API that behaves correctly and one with the defect planted. The webhook receiver is real (127.0.0.1); the fake
API delivers to it like a local API would. The shared secret never reaches the evidence."""
import hashlib
import hmac
import itertools
import json

import httpx
import pytest

from backend import api_testing as at
from backend.webhooks import WebhookReceiver, signature_ok, spec_webhooks

SECRET = "whsec-test-123456"
SPEC = {"openapi": "3.1.0", "servers": [{"url": "https://pay.example/api"}], "paths": {
    "/payments": {"post": {
        "parameters": [{"name": "Idempotency-Key", "in": "header", "schema": {"type": "string"}}],
        "requestBody": {"content": {"application/json": {"schema": {
            "type": "object", "required": ["amount"], "properties": {"amount": {"type": "integer"},
                                                                    "callback_url": {"type": "string"}},
            "example": {"amount": 1200}}}}},
        "responses": {"201": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Payment"}}}},
                      "400": {}}}},
    "/payments/{id}": {"put": {
        "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}, "example": 1}],
        "requestBody": {"content": {"application/json": {"schema": {"type": "object", "example": {"note": "qa"}}}}},
        "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Payment"}}}}}},
        "get": {"parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"content": {"application/json": {"schema": {
                    "$ref": "#/components/schemas/Payment"}}}}, "404": {}}}}},
    "webhooks": {"payment.succeeded": {"post": {"requestBody": {"content": {"application/json": {"schema": {
        "type": "object", "required": ["event", "payment_id"], "properties": {
            "event": {"type": "string"}, "payment_id": {"type": "integer"}}}}}}}}},
    "components": {"schemas": {"Payment": {"type": "object", "required": ["id", "amount"], "properties": {
        "id": {"type": "integer"}, "amount": {"type": "integer"}, "note": {"type": "string"}}}}}}


def fake_api(bugs=()):
    """A payments API. bugs: 'no_idem' (a repeated key makes a new payment), 'put_grows' (each PUT changes the
    answer), 'no_hook' (no webhook), 'bad_sig' (a wrong signature), 'bad_payload' (payment_id missing)."""
    store, keys, ids, seen = {}, {}, itertools.count(1), []

    def deliver(url, payment):
        payload = {"event": "payment.succeeded"} if "bad_payload" in bugs else \
            {"event": "payment.succeeded", "payment_id": payment["id"]}
        raw = json.dumps(payload).encode()
        sig = hmac.new((SECRET + ("x" if "bad_sig" in bugs else "")).encode(), raw, hashlib.sha256).hexdigest()
        with httpx.Client(trust_env=False) as c:
            c.post(url, content=raw, headers={"Content-Type": "application/json", "X-Signature": f"sha256={sig}"})

    def handler(request: httpx.Request):
        seen.append(request)
        path = request.url.path.removeprefix("/api")
        if request.method == "POST" and path == "/payments":
            body = json.loads(request.content or b"{}")
            if not isinstance(body.get("amount"), int):
                return httpx.Response(400, json={"error": "amount"})
            key = request.headers.get("Idempotency-Key")
            if key and key in keys and "no_idem" not in bugs:
                return httpx.Response(201, json=store[keys[key]])
            p = {"id": next(ids), "amount": body["amount"]}
            store[p["id"]] = p
            if key:
                keys[key] = p["id"]
            if body.get("callback_url") and "no_hook" not in bugs:
                deliver(body["callback_url"], p)
            return httpx.Response(201, json=p)
        if path.startswith("/payments/"):
            pid = int(path.rsplit("/", 1)[1])
            if pid not in store:
                return httpx.Response(404, json={})
            if request.method == "PUT":
                store[pid] = {**store[pid], "note": json.loads(request.content).get("note", "")
                              + ("!" * pid if False else "") + ("+" if "put_grows" in bugs else "")}
                if "put_grows" in bugs:
                    store[pid]["amount"] += 1
                return httpx.Response(200, json=store[pid])
            return httpx.Response(200, json=store[pid])
        return httpx.Response(404, json={})
    return httpx.Client(transport=httpx.MockTransport(handler)), seen, store


BASE = "https://pay.example/api"
OPS = at.operations(SPEC)


def _status(results):
    return {r["name"]: r["status"] for r in results}


def test_idempotency_tests_come_from_the_spec_only_when_the_run_allows_the_write():
    tests = [t for t in at.explore_tests(OPS, allow={"POST", "PUT"}) if t.kind == "idempotency"]
    assert {(t.method, t.repeat) for t in tests} == {("POST", 2), ("PUT", 2)}
    post = next(t for t in tests if t.method == "POST")
    assert post.idempotency_key == "Idempotency-Key" and post.same_answer == ["id"] and post.body == {"amount": 1200}
    assert not [t for t in at.explore_tests(OPS) if t.kind == "idempotency"]  # (GET only: nothing is sent twice)


@pytest.mark.parametrize("bugs, failing", [((), set()), (("no_idem",), {"POST"}), (("put_grows",), {"PUT"})])
def test_a_repeated_request_must_make_one_result(bugs, failing):
    client, seen, store = fake_api(bugs)
    store[1] = {"id": 1, "amount": 500}
    tests = [t for t in at.explore_tests(OPS, allow={"POST", "PUT"}) if t.kind == "idempotency"]
    res = at.run(BASE, tests, ops=OPS, allow={"POST", "PUT"}, client=client, allow_local=True)
    got = {r["method"] for r in res if r["status"] == "Failed"}
    assert got == failing, [(r["name"], r.get("reason")) for r in res]
    for r in res:
        if r["status"] == "Failed":
            assert "not idempotent" in r["reason"]
    posts = [q for q in seen if q.method == "POST"]
    assert len(posts) == 2 and posts[0].headers["Idempotency-Key"] == posts[1].headers["Idempotency-Key"]
    assert posts[0].headers["Idempotency-Key"].startswith("qa-")


def test_dependencies_block_instead_of_running_on_stale_data_and_dynamic_values_are_fresh_per_test():
    client, seen, _ = fake_api()
    tests = [at.ApiTest(name="create", method="POST", path="/payments", body={"amount": "not-a-number"},
                        expect_status=[201], save={"pid": "id"}, schema_check=False),
             at.ApiTest(name="read it", path="/payments/{id}", path_params={"id": "{{pid}}"}, depends_on=["create"]),
             at.ApiTest(name="create ok", method="POST", path="/payments", body={"amount": 5, "note": "{{$uuid}}"},
                        expect_status=[201], save={"pid2": "id"}),
             at.ApiTest(name="read ok", path="/payments/{id}", path_params={"id": "{{pid2}}"},
                        depends_on=["create ok"], checks=[at.Check(path="amount", op="eq", value=5)]),
             at.ApiTest(name="again", method="POST", path="/payments", body={"amount": 6, "note": "{{$uuid}}"},
                        expect_status=[201])]
    res = at.run(BASE, tests, ops=OPS, allow={"POST"}, client=client, allow_local=True)
    st = _status(res)
    assert st == {"create": "Failed", "read it": "Blocked", "create ok": "Passed", "read ok": "Passed",
                  "again": "Passed"}, [(r["name"], r.get("reason")) for r in res]
    assert "depends on create" in next(r for r in res if r["name"] == "read it")["reason"]
    notes = [json.loads(q.content)["note"] for q in seen if q.method == "POST" and b"note" in q.content]
    assert len(notes) == 2 and notes[0] != notes[1] and len(notes[0]) == 32  # (a fresh {{$uuid}} per test)


def _hook_test(signed=True):
    return at.ApiTest(name="pay and get told", method="POST", path="/payments",
                      body={"amount": 900, "callback_url": "{{webhook_url}}"}, expect_status=[201],
                      expect_webhook={"event": "payment.succeeded", "within_ms": 2000, "signed": signed,
                                      "checks": [{"path": "event", "op": "eq", "value": "payment.succeeded"}]})


@pytest.mark.parametrize("bugs, why", [((), ""), (("no_hook",), "no webhook arrived"),
                                       (("bad_sig",), "signature is not valid"),
                                       (("bad_payload",), "payment_id: required, missing")])
def test_webhooks_arrive_signed_and_as_documented(bugs, why):
    client, _, _ = fake_api(bugs)
    with WebhookReceiver() as hook:
        res = at.run(BASE, [_hook_test()], ops=OPS, allow={"POST"}, client=client, allow_local=True, webhook=hook,
                     webhook_secret=SECRET, payloads=spec_webhooks(SPEC))
    (r,) = res
    if not why:
        assert r["status"] == "Passed", r.get("reason")
        assert r["webhook"]["body"]["payment_id"] == 1
    else:
        assert r["status"] == "Failed" and why in r["reason"], r.get("reason")
    assert SECRET not in json.dumps(res)


def test_a_webhook_test_without_a_receiver_or_secret_is_never_a_pass():
    client, _, _ = fake_api()
    (r,) = at.run(BASE, [_hook_test()], ops=OPS, allow={"POST"}, client=client, allow_local=True)
    assert r["status"] == "Blocked" and "receiver" in r["reason"]
    with WebhookReceiver() as hook:
        (r,) = at.run(BASE, [_hook_test()], ops=OPS, allow={"POST"}, client=client, allow_local=True, webhook=hook)
    assert r["status"] == "Failed" and "no shared secret" in r["reason"]


def test_signature_and_spec_payloads():
    raw = b'{"a":1}'
    good = hmac.new(b"k", raw, hashlib.sha256).hexdigest()
    assert signature_ok(raw, f"sha256={good}", "k") and signature_ok(raw, good.upper(), "k")
    assert not signature_ok(raw, good, "other") and not signature_ok(raw, "", "k") and not signature_ok(raw, good, "")
    assert spec_webhooks(SPEC)["payment.succeeded"]["required"] == ["event", "payment_id"]
