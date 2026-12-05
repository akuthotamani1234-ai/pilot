"""A small synthetic banking site (W13): sign in, accounts with balances, a transfer between them, a statement.
Synthetic data only - no real bank, no real money, nothing leaves this machine.

  /            public home with today's rates (no account needed)
  /login       e-mail + password -> /accounts                      planted bug "login": correct details refused
  /accounts    Checking and Savings with their balances (signed in)
  /transfer    from, to, amount (0.01 - 10000.00), memo -> /transfer/done?id=T-n
                                                                    planted bug "limit": exactly 10000.00 refused
  /statement   every transfer of this account
  /logout

Each BankSite has its own accounts and transfers (two tests never share one site's state by accident).
"""
from __future__ import annotations

import html
import secrets
import threading
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

EMAIL, PASSWORD = "saver@example.test", "Synthetic-Bank-1"
LIMIT = Decimal("10000.00")


def _money(v: Decimal) -> str:
    return f"{v:,.2f}"


def _page(title: str, body: str, signed_in: bool) -> bytes:
    nav = ('<a href="/accounts">Accounts</a> <a href="/transfer">Transfer</a> <a href="/statement">Statement</a> '
           '<a href="/logout">Sign out</a>') if signed_in else '<a href="/">Home</a> <a href="/login">Sign in</a>'
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{html.escape(title)} - Synthetic Bank'
            f'</title></head><body><header><nav aria-label="Main">{nav}</nav></header><main><h1>{html.escape(title)}'
            f'</h1>{body}</main></body></html>').encode()


class BankSite:
    def __init__(self, bugs=()):
        self.bugs = set(bugs)
        self.balances = {"Checking": Decimal("1250.00"), "Savings": Decimal("5000.00")}
        self.transfers: list[dict] = []
        self.sessions: set[str] = set()
        self.lock = threading.Lock()
        self.url = ""
        self._srv = None

    # -- the HTTP server
    def start(self) -> BankSite:
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _signed_in(self) -> bool:
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "bank_session" and v in site.sessions:
                        return True
                return False

            def _send(self, code: int, body: bytes = b"", location: str = "", cookie: str = "") -> None:
                self.send_response(code)
                if location:
                    self.send_header("Location", location)
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _form(self) -> dict:
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(min(n, 10_000)).decode("utf-8", "replace")
                return {k: v[0] for k, v in parse_qs(raw).items()}

            def do_GET(self):
                url = urlparse(self.path)
                me = self._signed_in()
                if url.path == "/":
                    return self._send(200, _page("Welcome", '<p>Savings rate: <b>2.10 %</b> a year.</p>'
                                                 '<p><a href="/login">Sign in to your accounts</a></p>', me))
                if url.path == "/login":
                    return self._send(200, _page("Sign in", (
                        '<form method="post" action="/login"><p><label for="email">E-mail</label> '
                        '<input id="email" name="email" type="email" required autocomplete="username"></p>'
                        '<p><label for="password">Password</label> <input id="password" name="password" '
                        'type="password" required autocomplete="current-password"></p>'
                        '<p><button type="submit">Sign in</button></p></form>'), me))
                if url.path == "/logout":
                    return self._send(303, location="/", cookie="bank_session=; Max-Age=0; Path=/")
                if not me:
                    return self._send(303, location="/login")
                if url.path == "/accounts":
                    rows = "".join(f"<tr><td>{a}</td><td class=\"balance\">{_money(b)}</td></tr>"
                                   for a, b in site.balances.items())
                    return self._send(200, _page("Accounts", '<table><caption>Your accounts</caption><thead><tr>'
                                                 '<th scope="col">Account</th><th scope="col">Balance</th></tr>'
                                                 f'</thead><tbody>{rows}</tbody></table>', True))
                if url.path == "/transfer":
                    opts = "".join(f'<option value="{a}">{a}</option>' for a in site.balances)
                    to_opts = "".join(f'<option value="{a}"{" selected" if a == "Savings" else ""}>{a}</option>'
                                      for a in site.balances)
                    check = ("<script>const f=document.getElementById('from'),t=document.getElementById('to');"
                             "const same=()=>t.setCustomValidity(f.value===t.value?'Choose two different accounts':'');"
                             "f.addEventListener('change',same);t.addEventListener('change',same);same();"
                             + ("const a=document.getElementById('amount');a.addEventListener('input',()=>"
                                "a.setCustomValidity(Number(a.value)>=10000?'Amount too large':''));"
                                if "limit" in site.bugs else "") + "</script>")
                    return self._send(200, _page("Transfer money", (
                        '<form method="post" action="/transfer"><p><label for="from">From</label> '
                        f'<select id="from" name="from">{opts}</select></p><p><label for="to">To</label> '
                        f'<select id="to" name="to">{to_opts}'
                        '</select></p><p><label for="amount">Amount</label> <input id="amount" name="amount" '
                        'type="number" required min="0.01" max="10000" step="0.01"></p>'
                        '<p><label for="memo">Memo</label> <input id="memo" name="memo" type="text" maxlength="40">'
                        f'</p><p><button type="submit">Send transfer</button></p></form>{check}'), True))
                if url.path == "/transfer/done":
                    tid = (parse_qs(url.query).get("id") or [""])[0]
                    t = next((t for t in site.transfers if t["id"] == tid), None)
                    if not t:
                        return self._send(404, _page("Not found", "<p>No such transfer.</p>", True))
                    return self._send(200, _page("Transfer done", (
                        f'<p role="status">Transfer <b class="tid">{t["id"]}</b> done: {_money(t["amount"])} from '
                        f'{t["from"]} to {t["to"]}.</p><p>New balance {t["from"]}: <b class="after">'
                        f'{_money(site.balances[t["from"]])}</b></p>'), True))
                if url.path == "/statement":
                    rows = "".join(f'<tr><td>{t["id"]}</td><td>{t["from"]} &rarr; {t["to"]}</td>'
                                   f'<td>{_money(t["amount"])}</td><td>{html.escape(t["memo"])}</td></tr>'
                                   for t in site.transfers) or '<tr><td colspan="4">No transfers yet.</td></tr>'
                    return self._send(200, _page("Statement", '<table><caption>Transfers</caption><thead><tr>'
                                                 '<th scope="col">Reference</th><th scope="col">Accounts</th>'
                                                 '<th scope="col">Amount</th><th scope="col">Memo</th></tr></thead>'
                                                 f'<tbody>{rows}</tbody></table>', True))
                return self._send(404, _page("Not found", "<p>No such page.</p>", me))

            def do_POST(self):
                url, form = urlparse(self.path), self._form()
                if url.path == "/login":
                    ok = form.get("email") == EMAIL and form.get("password") == PASSWORD and "login" not in site.bugs
                    if not ok:
                        return self._send(200, _page("Sign in", '<p role="alert">Invalid e-mail or password.</p>'
                                                     '<p><a href="/login">Try again</a></p>', False))
                    token = secrets.token_hex(16)
                    site.sessions.add(token)
                    return self._send(303, location="/accounts", cookie=f"bank_session={token}; Path=/; HttpOnly")
                if not self._signed_in():
                    return self._send(303, location="/login")
                if url.path == "/transfer":
                    try:
                        amount = Decimal(form.get("amount") or "x").quantize(Decimal("0.01"))
                    except InvalidOperation:
                        amount = Decimal("-1")
                    src, dst = form.get("from"), form.get("to")
                    with site.lock:
                        if (src not in site.balances or dst not in site.balances or src == dst
                                or not Decimal("0.01") <= amount <= LIMIT or amount > site.balances[src]):
                            return self._send(200, _page("Transfer money", '<p role="alert">The transfer was not '
                                                         'possible: check the accounts and the amount.</p>', True))
                        site.balances[src] -= amount
                        site.balances[dst] += amount
                        t = {"id": f"T-{len(site.transfers) + 1}", "from": src, "to": dst, "amount": amount,
                             "memo": (form.get("memo") or "")[:40]}
                        site.transfers.append(t)
                    return self._send(303, location=f"/transfer/done?id={t['id']}")
                return self._send(404, _page("Not found", "<p>No such page.</p>", True))

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}/"
        return self

    def stop(self) -> None:
        if self._srv:
            self._srv.shutdown()
            self._srv.server_close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *a):
        self.stop()
