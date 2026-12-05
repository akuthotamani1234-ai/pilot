"""D2: a run's Jira defects are proposals. No external Jira write happens before a named person approves, and the
run's own Jira credentials never bypass the write-back conditions."""
import json

import pytest

from backend.atlassian import store, writeback
from backend.config import settings
from backend.integrations import create_jira_issues
from backend.privacy import PrivacyPolicy

DEFECT = {"category": "product_defect", "confidence": "high", "severity": "critical", "test": "test_refund",
          "tc_id": "TC-9", "page_url": "https://shop.test/orders/1", "error": "AssertionError: refund 5.00 != 50.00",
          "screenshot": "failure_screenshots/refund.png", "evidence": ["failure_screenshots/refund.png"],
          "bug": {"title": "Refund amount is wrong", "steps": ["Cancel the order"], "expected": "50.00",
                  "actual": "5.00"}}


@pytest.fixture
def jira_env(monkeypatch, tmp_path):
    calls = []

    def no_network(*a, **k):  # every HTTP call of the run's integration path is recorded and refused
        calls.append((a, k))
        raise AssertionError("an external request was attempted")

    monkeypatch.setattr("backend.integrations.requests.post", no_network)
    monkeypatch.setattr("backend.integrations.requests.Session", no_network)
    monkeypatch.setattr("backend.privacy.load_policy", lambda: PrivacyPolicy(mode="cloud", cloud_consent=True))
    monkeypatch.setattr(settings, "baseline_dir", tmp_path / "baseline")
    for k, v in {"jira_url": "https://jira.example.test", "jira_email": "qa@shop.test",
                 "jira_api_token": "full-access-token", "jira_project": "QA", "slack_webhook_url": ""}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.delenv("QPILOT_JIRA_WRITEBACK", raising=False)
    run = tmp_path / "run"
    (run / "failure_screenshots").mkdir(parents=True)
    (run / "failure_screenshots" / "refund.png").write_bytes(b"\x89PNG fake")
    return {"calls": calls, "state": {"url": "https://shop.test/", "run_dir": str(run), "run_id": "r1",
                                      "site_key": "shop", "verdict": "Not Ready", "failures": [DEFECT], "log": []}}


def _writes():
    db = store.connect()
    try:
        return writeback.list_writes(db, "local")
    finally:
        db.close()


def test_a_run_with_full_jira_credentials_only_proposes(jira_env):
    from backend.integrations import integrations_agent
    out = integrations_agent(jira_env["state"])
    assert jira_env["calls"] == []  # (no request of any kind)
    (w,) = _writes()
    assert w["status"] == "proposed" and not w.get("remote_id")
    assert "proposal" in out["log"][-1] and "nothing sent" in out["log"][-1]
    with open(jira_env["state"]["run_dir"] + "/integrations.json", encoding="utf-8") as fh:
        saved = json.load(fh)
    assert saved["jira"]["sent"] == [] and saved["jira"]["proposed"] == [w["id"]]
    assert "full-access-token" not in json.dumps(saved) and "full-access-token" not in json.dumps(w)


def test_the_same_defect_is_never_proposed_twice(jira_env):
    first = create_jira_issues(jira_env["state"], [DEFECT])
    second = create_jira_issues(dict(jira_env["state"], run_id="r2"), [DEFECT])
    assert len(first["proposed"]) == 1 and second["proposed"] == [] and second["already_reported"] == first["proposed"]
    assert len(_writes()) == 1


def test_evidence_and_traceability_stay_with_the_proposal(jira_env):
    create_jira_issues(jira_env["state"], [dict(DEFECT, requirement_id="QPL-7")])
    (w,) = _writes()
    a = w["about"]
    assert a["run_id"] == "r1" and a["test_case"] == "TC-9" and a["page_url"].endswith("/orders/1")
    assert a["screenshot"] == "failure_screenshots/refund.png" and len(a["screenshot_sha256"]) == 64
    assert "refund 5.00 != 50.00" in a["failed_check"]
    assert w["payload"]["links_to"] == "QPL-7"  # (requirement traceability: the Bug is linked to its story)
    assert w["preview"]["update"]["issuelinks"][0]["add"]["outwardIssue"]["key"] == "QPL-7"


def test_unapproved_and_unauthorised_sends_write_nothing(jira_env, monkeypatch):
    create_jira_issues(jira_env["state"], [DEFECT])
    (w,) = _writes()
    db = store.connect()
    sent = []

    class _Client:  # would be the Jira write client: records any request
        def __init__(self, *a, **k):
            pass

        def post_write(self, path, body):
            sent.append(path)
            return {"key": "QA-1"}

        def post_read(self, path, body):
            sent.append(path)
            return {"issues": []}

    try:
        with pytest.raises(PermissionError, match="only an approved write"):
            writeback.send(db, "local", w["id"], "someone", connection=None, secret=lambda _: "x",
                           client_factory=_Client)
        with pytest.raises(PermissionError, match="named"):
            writeback.approve(db, "local", w["id"], "   ")
        writeback.approve(db, "local", w["id"], "Ana Reviewer")
        # approved, but the server owner never allowed write-back and no write token: still nothing is sent
        with pytest.raises(PermissionError, match="not sent"):
            writeback.send(db, "local", w["id"], "Ana Reviewer", connection=None, secret=lambda _: "",
                           client_factory=_Client)
        monkeypatch.setenv("QPILOT_JIRA_WRITEBACK", "1")
        with pytest.raises(PermissionError, match="not sent"):  # the run's JIRA_API_TOKEN is not a write token
            writeback.send(db, "local", w["id"], "Ana Reviewer", connection=None, secret=lambda _: "",
                           client_factory=_Client)
    finally:
        db.close()
    assert sent == [] and jira_env["calls"] == []
    (w,) = _writes()
    assert w["status"] == "approved" and w["approved_by"] == "Ana Reviewer" and not w.get("remote_id")


def test_without_a_project_nothing_is_proposed(jira_env, monkeypatch):
    monkeypatch.setattr(settings, "jira_project", "")
    out = create_jira_issues(jira_env["state"], [DEFECT])
    assert out["proposed"] == [] and out["errors"] and _writes() == []
