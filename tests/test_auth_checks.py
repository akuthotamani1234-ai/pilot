"""W7: the authentication checks pass on a correct login site and find each planted defect (logout that keeps the
session, ignored 'remember me', unchecked reset token, another account's data, a 500 instead of the login page);
never on production; checks without what they need say so instead of passing; discovery runs them only when asked."""
import json

import pytest

from backend import auth_checks, browsers
from backend.config import settings
from tests.auth_site import AuthSite

ACCOUNTS = [("alice@test.local", "Alice-pass-1"), ("bob@test.local", "Bob-pass-1")]


def _inputs(url: str) -> dict:
    return {"recipe": {"page": url + "/login", "at": url + "/login", "user": "#email", "password": "#password",
                       "submit": "#signin"},
            "accounts": ACCOUNTS, "protected_url": url + "/account", "forgot_url": url + "/forgot",
            "mailbox_url": url + "/mailbox/api/messages?to={to}"}


def _run(site, engine="chromium", **over):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = getattr(pw, engine).launch()
        try:
            return auth_checks.run_checks(b, environment="test", **{**_inputs(site.url), **over})
        finally:
            b.close()


def _status(out):
    return {c["check"]: c["status"] for c in out["checks"]}


@pytest.mark.parametrize("engine", ["chromium", "firefox", "webkit"])
def test_a_correct_login_site_passes_every_check(engine):
    if not browsers.installed().get(engine):
        pytest.skip(f"{engine} not installed - not verified")
    with AuthSite() as site:
        out = _run(site, engine)
        assert _status(out) == dict.fromkeys(("logout", "session_expiry", "persistence", "remember_me", "isolation", "password_reset"), "passed"), out
        assert out["findings"] == []
        assert next(c for c in out["checks"] if c["check"] == "session_expiry")["simulated"] is True
        # one reset e-mail, to the test account only; no new password was ever sent (the fixture has no POST /reset:
        # a submit would have been a 404 - and the old password still signs in below)
        assert len(site.tokens) == 1 and len(site.mail) == 1 and site.mail[0]["to"] == ACCOUNTS[0][0]
        again = _run(site, engine, mailbox_url="")
        assert _status(again)["logout"] == "passed"
    text = json.dumps(out)
    assert "Alice-pass-1" not in text and "Bob-pass-1" not in text  # (no password in the evidence)


def test_every_planted_defect_is_found_with_evidence():
    with AuthSite(defects=True) as site:
        out = _run(site)
    rules = {f["check"]: f["rule"] for f in out["findings"]}
    assert rules == {"logout": "session-alive-after-logout", "remember_me": "remember-me-ignored",
                     "isolation": "account-data-leak", "password_reset": "reset-token-not-checked"}, out
    assert _status(out)["session_expiry"] == "passed" and _status(out)["persistence"] == "passed"
    remember = next(c for c in out["checks"] if c["check"] == "remember_me")["evidence"]
    assert set(remember["with"]) == {"sid"} and remember["with"]["sid"] == -1  # (names + lifetimes, no values)
    for f in out["findings"]:
        assert f["detail"] and isinstance(f["evidence"], dict)


def test_a_server_error_instead_of_the_login_page_is_found():
    with AuthSite(expiry_error=True) as site:
        out = _run(site)
    expiry = next(c for c in out["checks"] if c["check"] == "session_expiry")
    assert expiry["status"] == "failed" and expiry["rule"] == "server-error-after-expiry"
    assert expiry["evidence"] == {"status": 500}


def test_missing_inputs_are_not_applicable_or_inconclusive_never_passed():
    with AuthSite() as site:
        out = _run(site, accounts=ACCOUNTS[:1], mailbox_url="", recipe={**_inputs(site.url)["recipe"],
                                                                          "password": "#password"})
        st = _status(out)
        assert st["isolation"] == "not_applicable" and st["password_reset"] == "not_applicable"
        bad = _run(site, accounts=[("alice@test.local", "wrong")])
    st = _status(bad)  # (a wrong password: no check that needs a sign-in can be judged - none passes, none fails)
    assert st["logout"] == st["persistence"] == st["session_expiry"] == st["remember_me"] == "inconclusive"
    assert st["isolation"] == "not_applicable" and bad["findings"] == []
    assert st["password_reset"] == "passed"  # (the reset needs only the e-mail address, not the password)


def test_never_on_production_and_nothing_without_a_login(tmp_path):
    out = auth_checks.run_checks(None, environment="production", **_inputs("https://shop.example"))
    assert out["skipped"] == "authentication checks are never run on production" and out["checks"] == []
    assert auth_checks.allowed("production")[0] is False
    out = auth_checks.run_checks(None, environment="test", **{**_inputs("https://shop.example"), "recipe": {}})
    assert out["skipped"].startswith("no recorded login form") and out["checks"] == []


def test_discovery_runs_them_after_signing_in_only_when_asked(tmp_path, monkeypatch):
    from backend.agents import discovery
    with AuthSite(defects=True) as site:
        for k, v in {"headless": True, "max_pages": 6, "swarm_sample": 0, "a11y_check": False,
                     "network_checks": False, "auth_checks": True, "environment": "test",
                     "test_username": ACCOUNTS[0][0], "test_password": ACCOUNTS[0][1],
                     "test_accounts": [], "reset_mailbox_url": site.url + "/mailbox/api/messages?to={to}"}.items():
            monkeypatch.setattr(settings, k, v)
        out = discovery.discovery_agent({"url": site.url + "/login", "run_dir": str(tmp_path), "site_key": "auth",
                                         "log": []})
        assert out["login"]["logged_in"], out["login"]
        saved = json.loads((tmp_path / "auth_checks.json").read_text())
        rules = {i["rule"] for i in out["crawl_issues"] if i["type"] == "auth"}
        assert {"session-alive-after-logout", "remember-me-ignored", "reset-token-not-checked"} <= rules, saved
        assert "Alice-pass-1" not in (tmp_path / "auth_checks.json").read_text()
        monkeypatch.setattr(settings, "auth_checks", False)
        off = tmp_path / "off"
        out = discovery.discovery_agent({"url": site.url + "/login", "run_dir": str(off), "site_key": "auth2",
                                         "log": []})
        assert not [i for i in out["crawl_issues"] if i["type"] == "auth"]
        assert not (off / "auth_checks.json").exists()
