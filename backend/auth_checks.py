"""Authentication checks after the crawler signed in (W7). Each check uses its OWN fresh browser context and signs in
with the test account through the login form the crawler used - the run's shared session is never touched.

  logout          sign in, open a protected page, use the page's own Log out control, open the protected page again:
                  it must ask to sign in (the session really ended)
  session_expiry  sign in, then drop the session (cookies + storage cleared: a SIMULATED expiry - the server's own
                  timeout is not waited for), open the protected page: it must ask to sign in, not fail (5xx)
  persistence     a second tab of the same browser stays signed in; a new browser (no cookies) is not signed in
  remember_me     only when the login form has a 'remember me' box: signed in with it, some session cookie must live
                  longer than without it (the cookie NAMES are recorded, never their values)
  isolation       only with a second test account (TEST_ACCOUNTS): two browsers signed in as two users each still see
                  their own name / e-mail, never the other's
  password_reset  only with a controlled mailbox (RESET_MAILBOX_URL, a local test fixture): ask for a reset link for the
                  test account, open it (a new-password form), and a TAMPERED link must be refused. The new password
                  is never saved, so the test account keeps its password.

Not on production. Findings carry evidence; a check that can't be judged here says why (never a pass).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

LOGOUT_RX = re.compile(r"^\s*(log\s*-?\s*out|sign\s*-?\s*out|logoff|log off)\b", re.I)
REMEMBER_RX = re.compile(r"remember|keep me (signed|logged) in|stay (signed|logged) in", re.I)
LINK_RX = re.compile(r"https?://[^\s\"'<>]+")


class _Login:
    def __init__(self, recipe: dict, timeout_ms: int):
        self.r, self.timeout = recipe, timeout_ms

    def form_shown(self, page) -> bool:
        try:
            return page.locator(self.r["password"]).first.is_visible()
        except Exception:
            return False

    def sign_in(self, context, user: str, password: str, *, remember: str = "") -> object:
        page = context.new_page()
        page.goto(self.r.get("at") or self.r["page"], wait_until="load", timeout=self.timeout)
        page.locator(self.r["user"]).first.fill(user)
        page.locator(self.r["password"]).first.fill(password)
        if remember:
            page.locator(remember).first.check()
        if self.r.get("submit"):
            page.locator(self.r["submit"]).first.click(timeout=self.timeout)
        else:
            page.locator(self.r["password"]).first.press("Enter")
        try:
            page.wait_for_load_state("load", timeout=self.timeout)
        except Exception:
            pass
        page.wait_for_timeout(500)
        if self.form_shown(page):
            raise RuntimeError("the test account could not sign in with the recorded login form")
        return page

    def asks_to_sign_in(self, page, url: str) -> tuple[bool, int | None]:
        resp = page.goto(url, wait_until="load", timeout=self.timeout)
        page.wait_for_timeout(300)
        login_path = urlparse(self.r.get("at") or self.r["page"]).path.rstrip("/")
        at_login = bool(login_path) and urlparse(page.url).path.rstrip("/") == login_path
        return (self.form_shown(page) or at_login), (resp.status if resp else None)


def _text(page) -> str:
    try:
        return page.locator("body").inner_text()[:6000]
    except Exception:
        return ""


def _cookie_lives(context) -> dict[str, float]:
    """cookie name -> seconds it lives from now (-1 = only while the browser is open). Names only, never values."""
    now = time.time()
    return {c["name"]: (c["expires"] - now if c.get("expires", -1) > 0 else -1) for c in context.cookies()}


def run_checks(browser, *, recipe: dict, accounts: list[tuple[str, str]], protected_url: str, environment: str,
               mailbox_url: str = "", forgot_url: str = "", timeout_ms: int = 20000) -> dict:
    """All checks that apply; {"checks": [{name, status, ...}], "findings": [...]} - never raises."""
    from .data_lifecycle import production_environment
    out: dict = {"checks": [], "findings": [], "protected_url": protected_url}
    if production_environment(environment):
        return dict(out, skipped="authentication checks are never run on production")
    if not recipe or not accounts or not protected_url:
        return dict(out, skipped="no recorded login form, test account or protected page")
    login = _Login(recipe, timeout_ms)
    user, password = accounts[0]

    def check(name: str, fn) -> None:
        ctxs: list = []

        def new_context():
            c = browser.new_context()
            ctxs.append(c)
            return c
        try:
            row = fn(new_context) or {}
        except Exception as e:
            row = {"status": "inconclusive", "why": str(e).splitlines()[0][:200]}
        finally:
            for c in ctxs:
                try:
                    c.close()
                except Exception:
                    pass
        row = {"check": name, **row}
        out["checks"].append(row)
        if row["status"] == "failed":
            out["findings"].append({"check": name, "rule": row.get("rule", name), "detail": row["detail"],
                                    "evidence": row.get("evidence", {})})

    def logout(new_context):
        page = login.sign_in(new_context(), user, password)
        asks, _ = login.asks_to_sign_in(page, protected_url)
        if asks:
            return {"status": "inconclusive", "why": "the protected page asked to sign in right after signing in"}
        ctl = page.get_by_role("link", name=LOGOUT_RX).or_(page.get_by_role("button", name=LOGOUT_RX)).first
        if not ctl.count():
            return {"status": "inconclusive", "why": "no visible 'Log out' / 'Sign out' control on the protected page"}
        ctl.click(timeout=timeout_ms)
        page.wait_for_timeout(800)
        asks, status = login.asks_to_sign_in(page, protected_url)
        if asks:
            return {"status": "passed", "detail": "after logging out the protected page asks to sign in again"}
        return {"status": "failed", "rule": "session-alive-after-logout",
                "detail": "after 'Log out' the protected page still opened without signing in (the session did not "
                          "end)", "evidence": {"protected_url": protected_url, "status": status, "url": page.url}}

    def expiry(new_context):
        ctx = new_context()
        page = login.sign_in(ctx, user, password)
        ctx.clear_cookies()
        page.evaluate("() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} }")
        asks, status = login.asks_to_sign_in(page, protected_url)
        if status and status >= 500:
            return {"status": "failed", "rule": "server-error-after-expiry", "detail": f"with the session gone the "
                    f"protected page answered HTTP {status} instead of asking to sign in",
                    "evidence": {"status": status}, "simulated": True}
        if asks:
            return {"status": "passed", "simulated": True,
                    "detail": "with the session gone (cookies and storage cleared) the page asks to sign in"}
        return {"status": "failed", "rule": "protected-without-session", "simulated": True,
                "detail": "with the session gone (cookies and storage cleared) the protected page still opened",
                "evidence": {"url": page.url}}

    def persistence(new_context):
        ctx = new_context()
        login.sign_in(ctx, user, password)
        second = ctx.new_page()
        asks, _ = login.asks_to_sign_in(second, protected_url)
        if asks:
            return {"status": "failed", "rule": "session-not-kept", "detail": "a second tab of the same browser "
                    "was asked to sign in again", "evidence": {}}
        other = new_context().new_page()
        asks, _ = login.asks_to_sign_in(other, protected_url)
        if not asks:
            return {"status": "failed", "rule": "protected-without-login", "detail": "a new browser with no cookies "
                    "opened the protected page without signing in", "evidence": {"url": other.url}}
        return {"status": "passed", "detail": "the session holds in a second tab; a new browser must sign in"}

    def remember(new_context):
        probe = new_context().new_page()
        probe.goto(recipe.get("at") or recipe["page"], wait_until="load", timeout=timeout_ms)
        box = probe.get_by_label(REMEMBER_RX).first
        if not box.count() or (box.get_attribute("type") or "") != "checkbox":
            return {"status": "not_applicable", "why": "the login form has no 'remember me' box"}
        sel = "#" + box.get_attribute("id") if box.get_attribute("id") else ""
        if not sel:
            return {"status": "inconclusive", "why": "the 'remember me' box has no id to tick it reliably"}
        c1 = new_context()
        login.sign_in(c1, user, password)
        c2 = new_context()
        login.sign_in(c2, user, password, remember=sel)
        without, with_box = _cookie_lives(c1), _cookie_lives(c2)
        longer = sorted(n for n, life in with_box.items() if life > 86400 and life > without.get(n, -1) + 3600)
        ev = {"without": {n: round(v) for n, v in without.items()}, "with": {n: round(v) for n, v in with_box.items()}}
        if longer:
            return {"status": "passed", "detail": f"with 'remember me' the cookie(s) {', '.join(longer)} outlive the "
                                                  "browser", "evidence": ev}
        return {"status": "failed", "rule": "remember-me-ignored", "evidence": ev,
                "detail": "'Remember me' changed nothing: no session cookie lives longer with it ticked"}

    def isolation(new_context):
        if len(accounts) < 2:
            return {"status": "not_applicable", "why": "only one test account (add a second one in TEST_ACCOUNTS)"}
        (u1, p1), (u2, p2) = accounts[:2]
        a = login.sign_in(new_context(), u1, p1)
        b = login.sign_in(new_context(), u2, p2)
        a.goto(protected_url, wait_until="load", timeout=timeout_ms)
        b.goto(protected_url, wait_until="load", timeout=timeout_ms)
        ta, tb = _text(a), _text(b)
        if u1 not in ta and u2 not in tb:
            return {"status": "inconclusive", "why": "the protected page shows neither account's user name / e-mail"}
        leaks = [w for w, t, other in (("first", ta, u2), ("second", tb, u1)) if other in t]
        if leaks:
            return {"status": "failed", "rule": "account-data-leak", "evidence": {"browsers": leaks},
                    "detail": "a browser signed in as one test account showed the other account's user name / e-mail"}
        return {"status": "passed", "detail": "two browsers signed in as two accounts each see only their own account"}

    def reset(new_context):
        if not mailbox_url:
            return {"status": "not_applicable", "why": "no controlled mailbox (RESET_MAILBOX_URL) for the reset e-mail"}
        if not forgot_url:
            return {"status": "not_applicable", "why": "no 'forgot password' page was found"}
        import requests
        page = new_context().new_page()
        page.goto(forgot_url, wait_until="load", timeout=timeout_ms)
        box = page.locator("input[type=email], input[name*=mail i], input[id*=mail i]").first
        if not box.count():
            return {"status": "inconclusive", "why": "the reset page has no e-mail box"}
        box.fill(user)
        box.press("Enter")
        page.wait_for_timeout(800)
        link = ""
        for _ in range(10):  # (the fixture's mailbox: JSON list of {to, subject, body})
            msgs = requests.get(mailbox_url.replace("{to}", user), timeout=5).json()
            found = [m for msg in msgs for m in LINK_RX.findall(str(msg.get("body", "")))]
            if found:
                link = found[-1]
                break
            time.sleep(0.5)
        if not link:
            return {"status": "failed", "rule": "no-reset-mail", "evidence": {"to": "the test account"},
                    "detail": "no reset e-mail reached the controlled mailbox within 5 seconds"}
        page.goto(link, wait_until="load", timeout=timeout_ms)
        if not page.locator("input[type=password]").first.count():
            return {"status": "failed", "rule": "reset-link-broken", "evidence": {"page": urlparse(link).path},
                    "detail": "the reset link from the e-mail did not show a new-password form"}
        tampered = re.sub(r"(token=[^&]*?)(.)(&|$)", lambda m: m.group(1) + ("x" if m.group(2) != "x" else "y")
                          + m.group(3), link, count=1)
        if tampered == link:
            return {"status": "inconclusive", "why": "the reset link has no token= part to change"}
        page.goto(tampered, wait_until="load", timeout=timeout_ms)
        if page.locator("input[type=password]").first.count():
            return {"status": "failed", "rule": "reset-token-not-checked", "evidence": {"page": urlparse(link).path},
                    "detail": "a reset link with a changed token still showed the new-password form"}
        return {"status": "passed", "detail": "the e-mailed reset link works and a changed one is refused "
                                              "(the new password was not saved)"}

    for name, fn in (("logout", logout), ("session_expiry", expiry), ("persistence", persistence),
                     ("remember_me", remember), ("isolation", isolation), ("password_reset", reset)):
        check(name, fn)
    return out


def allowed(environment: str) -> tuple[bool, str]:
    from .data_lifecycle import production_environment
    if production_environment(environment):
        return False, "authentication checks are never run on production"
    return True, ""


def write(run_dir: str | Path, result: dict) -> None:
    from .finalization import write_text_unless_linked
    write_text_unless_linked(Path(run_dir), "auth_checks.json", json.dumps(result, indent=2))


def inputs_from(state: dict, settings) -> dict:
    """recipe / accounts / protected_url / forgot_url / mailbox_url for run_checks, from the crawl and the settings."""
    from .agents.executor import _login_recipe
    recipe = _login_recipe(state)
    accounts = [(settings.test_username, settings.test_password)] if settings.test_username else []
    for a in settings.test_accounts or []:
        pair = (a.get("username") or "", a.get("password") or "")
        if pair[0] and pair[1] and pair not in accounts:
            accounts.append(pair)
    login_page = (state.get("login") or {}).get("page") or ""
    pages = [p for p in state.get("app_map") or [] if p.get("auth") and not p.get("error")
             and (p.get("url") or "") != login_page and not LOGOUT_RX.search(urlparse(p.get("url", "")).path or "")]
    forgot = next((urljoin(p.get("url", ""), lk.get("href") or "") for p in state.get("app_map") or []
                   for lk in p.get("links") or [] if re.search(r"forgot|reset", (lk.get("text") or "") + " "
                                                               + (lk.get("href") or ""), re.I)), "")
    return {"recipe": recipe, "accounts": accounts, "protected_url": (pages[0].get("final_url") or pages[0]["url"])
            if pages else "", "forgot_url": forgot, "mailbox_url": settings.reset_mailbox_url}
