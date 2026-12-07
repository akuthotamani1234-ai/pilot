"""P3 isolated accounts for parallel workers (TEST_POOL_ACCOUNTS; backend/templates/conftest.py "Isolated accounts",
backend/account_pool.py). Real Chromium, the real generated-suite conftest, three xdist workers.

The local site keeps ONE cart per ACCOUNT on the server (as real shops do), so two workers using one account at the same
time would see each other's items:

  isolated     3 pool accounts, 6 cart tests: every test sees only its own items, the groups really ran at the same
               time on different accounts, every lease was released, no password or user name in any run file
  control      the same 6 tests made to run in parallel on the one test account: the cart check catches the mixing
               (proves the check would see contamination)
  serialize    fewer accounts than groups: an account's tests queue behind each other, never share it
  recovery     a lease of a crashed worker (its process is gone) is taken over and recorded
"""
from __future__ import annotations

import http.server
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from backend import account_pool

ROOT = Path(__file__).resolve().parent.parent
ACCOUNTS = {"main@pool.test": "Main#Pass1", "p1@pool.test": "Pool#Pass1", "p2@pool.test": "Pool#Pass2",
            "p3@pool.test": "Pool#Pass3"}


class AccountCartSite:
    def __init__(self):
        self.carts: dict[str, list[str]] = {u: [] for u in ACCOUNTS}
        self.sessions: dict[str, str] = {}
        self.seen_overlap = 0  # most accounts with a non-empty cart at the same moment
        self.lock = threading.Lock()

    def start(self):
        site = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _who(self):
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "sid" and v in site.sessions:
                        return site.sessions[v]
                return ""

            def _send(self, code, body="", location="", cookie=""):
                self.send_response(code)
                if location:
                    self.send_header("Location", location)
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                data = body.encode()
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                url, who = urlparse(self.path), self._who()
                if url.path == "/login":
                    return self._send(200, '<html><head><title>Sign in</title></head><body><main><h1>Sign in</h1>'
                                      '<form method="post" action="/login"><label for="u">E-mail</label>'
                                      '<input id="u" name="u" type="email"><label for="p">Password</label>'
                                      '<input id="p" name="p" type="password"><button id="go">Sign in</button></form>'
                                      '</main></body></html>')
                if not who:
                    return self._send(303, location="/login")
                if url.path == "/cart/reset":
                    with site.lock:
                        site.carts[who] = []
                    return self._send(303, location="/cart")
                if url.path == "/cart":
                    items = "".join(f'<li class="item">{x}</li>' for x in site.carts[who])
                    return self._send(200, f'<html><head><title>Cart</title></head><body><main><h1>Cart</h1>'
                                      f'<p id="who">{who.split("@")[0]}</p><ul>{items}</ul>'
                                      '<form method="post" action="/cart/add"><label for="item">Item</label>'
                                      '<input id="item" name="item"><button id="add">Add to cart</button></form>'
                                      '</main></body></html>')
                return self._send(404, "<html><body>not found</body></html>")

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
                url = urlparse(self.path)
                if url.path == "/login":
                    if ACCOUNTS.get(form.get("u", "")) != form.get("p"):
                        return self._send(200, "<html><body><p>Wrong details</p></body></html>")
                    sid = secrets.token_hex(8)
                    site.sessions[sid] = form["u"]
                    return self._send(303, location="/cart", cookie=f"sid={sid}; Path=/")
                who = self._who()
                if url.path == "/cart/add" and who:
                    with site.lock:
                        site.carts[who].append(form.get("item", ""))
                        site.seen_overlap = max(site.seen_overlap, sum(1 for c in site.carts.values() if c))
                    return self._send(303, location="/cart")
                return self._send(404, "")

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}/"
        return self

    def stop(self):
        self._srv.shutdown()
        self._srv.server_close()


CART_TEST = '''import time

import pytest
from playwright.sync_api import expect


GROUP
def test_cart_N(page):
    page.goto(BASE + "cart/reset")
    expect(page.locator("h1")).to_have_text("Cart")
    for part in ("a", "b"):
        page.fill("#item", "tN-" + part)
        page.click("#add")
        expect(page.locator("li.item").last).to_have_text("tN-" + part)
    time.sleep(1.5)  # (other workers add their items meanwhile)
    page.goto(BASE + "cart")
    items = page.locator("li.item").all_inner_texts()
    assert items == ["tN-a", "tN-b"], "the cart of " + page.locator("#who").inner_text() + " holds " + repr(items)
'''


def _main_login(site, path: Path) -> None:
    """The default test account's saved login (what discovery makes): a cookie from a real sign-in."""
    import urllib.request

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    try:
        opener.open(urllib.request.Request(site.url + "login", data=b"u=main%40pool.test&p=Main%23Pass1"))  # noqa: S310 (the local http fixture)
    except urllib.error.HTTPError as r:
        sid = r.headers["Set-Cookie"].split(";")[0].split("=", 1)[1]
    path.write_text(json.dumps({"cookies": [{"name": "sid", "value": sid, "domain": "127.0.0.1", "path": "/",
                                             "expires": -1, "httpOnly": False, "secure": False, "sameSite": "Lax"}],
                                "origins": []}))


def _run(tmp_path: Path, site, pool: str, grouped: bool = True, workers: int = 3) -> dict:
    tests = tmp_path / "generated_tests"
    tests.mkdir()
    shutil.copy(ROOT / "backend" / "templates" / "conftest.py", tests / "conftest.py")
    shutil.copy(ROOT / "backend" / "templates" / "pytest.ini", tests / "pytest.ini")
    for n in range(1, 7):
        group = '@pytest.mark.xdist_group("cart")' if grouped else ""
        (tests / f"test_cart_{n}.py").write_text(CART_TEST.replace("GROUP", group).replace("BASE", repr(site.url))
                                                 .replace("tN", f"t{n}").replace("_N", f"_{n}"))
    private = tmp_path / ".private"
    private.mkdir()
    _main_login(site, private / "auth.json")
    results = tmp_path / "results.jsonl"
    env = {**{k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_XDIST", "PYTEST_CURRENT"))},
           "QA_RESULTS_FILE": str(results), "QA_RUN_DIR": str(tmp_path), "QA_BASE_URL": site.url,
           "QA_TARGET_LOCAL": "1", "QA_ALLOWED_HOSTS": "127.0.0.1", "QA_LIVE_FRAMES": "false", "QA_TRACES": "false",
           "QA_SCREENSHOT_DIR": str(tmp_path / "shots"), "PYTHONPATH": "", "QA_AUTH_STATE": str(private / "auth.json"),
           "QA_LOGIN_FORM": json.dumps({"page": site.url + "login", "user": "#u", "password": "#p", "submit": "#go"}),
           "TEST_USERNAME": "main@pool.test", "TEST_PASSWORD": "Main#Pass1", "TEST_POOL_ACCOUNTS": pool}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-n", str(workers),
                        "--dist", "loadgroup", "."], cwd=tests, env=env, capture_output=True, text=True, timeout=600,
                       check=False)
    rows = [json.loads(ln) for f in sorted(tmp_path.glob("results*.jsonl")) for ln in f.read_text().splitlines() if ln]
    assert rows, r.stdout[-3000:] + r.stderr[-2000:]
    return {row["test"]: row for row in rows}


POOL3 = "p1@pool.test:Pool#Pass1,p2@pool.test:Pool#Pass2,p3@pool.test:Pool#Pass3"


@pytest.mark.slow
def test_three_accounts_run_six_cart_tests_in_parallel_without_contamination(tmp_path):
    site = AccountCartSite().start()
    try:
        got = _run(tmp_path, site, POOL3)
    finally:
        site.stop()
    assert {t: r["outcome"] for t, r in got.items()} == {f"test_cart_{n}": "passed" for n in range(1, 7)}
    assert site.seen_overlap >= 2  # (the groups really ran at the same time, each on its own account)
    assert site.carts["main@pool.test"] == []  # (the default account was never used for these cart tests)
    s = account_pool.summary(tmp_path)
    assert s["accounts_used"] == [1, 2, 3] and s["leases"] == 6 and s["still_held"] == []
    assert s["most_in_use_at_once"] >= 2 and s["recovered"] == 0
    for f in tmp_path.rglob("*"):  # no password or account name in any file the run wrote (the saved logins are
        if f.is_file() and f.suffix in (".jsonl", ".json", ".sqlite") and "auth" not in f.name:  # cookies only)
            data = f.read_bytes()
            assert b"Pool#Pass" not in data and b"p1@pool.test" not in data, f


@pytest.mark.slow
def test_the_cart_check_catches_two_workers_on_one_account(tmp_path):
    site = AccountCartSite().start()
    try:  # (no group and no pool: the six tests run in parallel on the ONE test account - the old risk)
        got = _run(tmp_path, site, "", grouped=False)
    finally:
        site.stop()
    failed = [r for r in got.values() if r["outcome"] == "failed"]
    # (another test's item showed up in this account's cart: in the final check, or already right after an add)
    assert failed and all(("holds" in r["error"] or "li.item" in r["error"]) and
                          any(f"'t{n}-" in r["error"] or f'"t{n}-' in r["error"]
                              for n in range(1, 7) if f"test_cart_{n}" != r["test"]) for r in failed), \
        [r["error"][:300] for r in failed]


@pytest.mark.slow
def test_fewer_accounts_than_groups_serializes_an_account(tmp_path):
    site = AccountCartSite().start()
    try:
        got = _run(tmp_path, site, "p1@pool.test:Pool#Pass1", workers=3)
    finally:
        site.stop()
    assert {r["outcome"] for r in got.values()} == {"passed"}
    s = account_pool.summary(tmp_path)
    assert s["accounts_used"] == [1] and s["most_in_use_at_once"] == 1 and s["leases"] == 6


def test_a_crashed_workers_lease_is_taken_over_and_written_down(tmp_path):
    db = sqlite3.connect(tmp_path / account_pool.LEASES)
    db.execute("CREATE TABLE leases (account INTEGER PRIMARY KEY, holder TEXT, pid INTEGER, expires REAL)")
    db.execute("CREATE TABLE history (t REAL, account INTEGER, holder TEXT, action TEXT, test TEXT)")
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    db.execute("INSERT INTO leases VALUES (0, 'gw7:1', ?, ?)", (dead.pid, time.time() + 999))
    db.execute("INSERT INTO history VALUES (?, 0, 'gw7:1', 'leased', 'x')", (time.time(),))
    db.commit()
    db.close()
    env = {**os.environ, "QA_RESULTS_FILE": str(tmp_path / "results.jsonl"), "QA_AUTH_STATE": str(tmp_path / "a.json"),
           "QA_LOGIN_FORM": json.dumps({"page": "http://127.0.0.1/login", "user": "#u", "password": "#p"}),
           "TEST_POOL_ACCOUNTS": POOL3, "PYTHONPATH": str(ROOT / "backend" / "templates")}
    out = subprocess.run([sys.executable, "-c", "import conftest as c; print(c._pool_lease(0, 'test_x'))"],
                         cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120, check=False)
    assert out.stdout.strip().endswith("True"), out.stderr[-1500:]
    s = account_pool.summary(tmp_path)
    assert s["recovered"] == 1 and s["still_held"][0]["account"] == 1


def test_pool_size_and_secrets():
    assert account_pool.pool_size({"TEST_POOL_ACCOUNTS": POOL3 + ",p1@pool.test:other,bad"}) == 3
    from backend import safety
    old = os.environ.get("TEST_POOL_ACCOUNTS")
    os.environ["TEST_POOL_ACCOUNTS"] = POOL3
    try:
        assert {"Pool#Pass1", "Pool#Pass2", "Pool#Pass3"} <= set(safety.secret_values())
    finally:
        if old is None:
            os.environ.pop("TEST_POOL_ACCOUNTS")
        else:
            os.environ["TEST_POOL_ACCOUNTS"] = old
    assert "TEST_POOL_ACCOUNTS" in safety.clean_env({"TEST_POOL_ACCOUNTS": POOL3}, keep_test_account=True)


def test_a_workers_liveness_is_probed_without_signalling_it():
    """On Windows os.kill(pid, 0) terminates the process instead of probing it: the lease check must never call it
    there (and a finished worker reads as gone, so its lease is taken over)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("qa_pool_probe", ROOT / "backend" / "templates" / "conftest.py")
    source = spec.loader.get_source("qa_pool_probe")
    body = source[source.index("def _pid_alive"):source.index("def _pool_me")]
    assert body.index('if os.name == "nt"') < body.index("os.kill(pid, 0)")
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        ns = {}
        exec(compile("import os\n" + body, "probe", "exec"), ns)
        assert ns["_pid_alive"](os.getpid()) is True
        assert ns["_pid_alive"](live.pid) is True
        assert live.poll() is None  # (probing left it running)
        assert ns["_pid_alive"](dead.pid) is False
    finally:
        live.kill()
        live.wait()
