"""Isolated Studio API with one imported and analysed Jira requirement."""

from types import SimpleNamespace

import pytest

from backend import approvals, audit_store, requirements_api as rapi
from backend.atlassian import credentials, store
from tests.atlassian_mock import EMAIL, T0, TOKEN, MockJira, adf, story


@pytest.fixture
def api(monkeypatch, tmp_path, request):
    from fastapi.testclient import TestClient

    import backend.tenancy_store as tenancy
    from backend import server

    mock = MockJira()
    request.addfinalizer(mock.close)
    mock.projects = [{"id": "7", "key": "QPL", "name": "Qpilot1"}]
    mock.issues["QPL-2"] = story("QPL-2", "User Login Functionality", T0, "", "")
    mock.issues["QPL-2"]["fields"]["description"] = adf(
        "AC1: A valid username and password open the products page",
        "AC2: A wrong password shows 'Username and password do not match'",
    )
    monkeypatch.setattr(approvals, "DEFAULT_DB", tmp_path / "approvals.sqlite")
    monkeypatch.setattr(store, "DEFAULT_DB", tmp_path / "req.sqlite")
    monkeypatch.setattr(audit_store, "DEFAULT_DB", tmp_path / "audit.sqlite")
    monkeypatch.setattr(tenancy, "DEFAULT_DB", tmp_path / "tenancy.sqlite")
    monkeypatch.setattr(credentials, "DEFAULT_FILE", tmp_path / "creds.json")
    monkeypatch.setattr(rapi, "CLIENT_BASE_URL", mock.url)
    monkeypatch.setattr(rapi, "JOBS", rapi.Jobs())
    for key in ("QPILOT_DASHBOARD_AUTH", "JIRA_READ_API_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    client = TestClient(server.app, base_url="http://127.0.0.1:8000")
    request.addfinalizer(client.close)
    H = {"X-Agentic-QA": "1"}
    client.post(
        "/api/requirements/connections",
        headers=H,
        json={"id": "jira-main", "product": "jira", "site_url": "https://acme-test.atlassian.net", "email": EMAIL},
    )
    client.put("/api/requirements/connections/jira-main/token", headers=H, json={"token": TOKEN})
    job = client.post(
        "/api/requirements/connections/jira-main/imports", headers=H, json={"mode": "items", "keys": "QPL-2"}
    ).json()
    rapi.JOBS.wait(job["id"])
    a = client.post("/api/requirements/items/jira-main/QPL-2/analyze", headers=H, json={}).json()["analysis"]
    return SimpleNamespace(client=client, H=H, analysis=a, server=server, mock=mock, tmp=tmp_path)
