"""A local login site for the authentication checks (W7), with a controlled mailbox for password reset.

Accounts: alice@test.local / Alice-pass-1 and bob@test.local / Bob-pass-1 (synthetic). Server-side sessions ('sid'
cookie). `AuthSite(defects=True)` plants one defect per check:

  logout          /logout redirects to the login page but does NOT end the session (the protected page still opens)
  remember me     the box is ignored: the session cookie never outlives the browser
  reset token     /reset accepts any token (a tampered link still shows the new-password form)
  isolation       /account shows the LAST user who signed in on the server, not this session's user
`AuthSite(expiry_error=True)`: a protected page opened without a session answers HTTP 500 (not the login page).
"""
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

USERS = {"alice@test.local": ("Alice-pass-1", "Alice Example"), "bob@test.local": ("Bob-pass-1", "Bob Sample")}

LOGIN = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Sign in</title></head><body><main>
<h1>Sign in</h1><form method="post" action="/login">
<label for="email">E-mail</label><input id="email" name="email" type="email">
<label for="password">Password</label><input id="password" name="password" type="password">
<label><input id="remember" name="remember" type="checkbox" value="1"> Remember me</label>
<button id="signin" type="submit">Sign in</button></form>
<p><a href="/forgot">Forgot your password?</a></p>__MSG__</main></body></html>"""

ACCOUNT = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>My account</title></head><body>
<header><nav><a href="/account">My account</a> <a href="/orders">My orders</a> <a id="logout" href="/logout">Log out</a></nav></header>
<main><h1>My account</h1><p>Signed in as <b id="who">__NAME__</b> (__EMAIL__)</p>
<p>Your saved addresses, payment preferences and order history are shown here.</p></main></body></html>"""

ORDERS = ACCOUNT.replace("<h1>My account</h1>", "<h1>My orders</h1><p>No orders yet.</p>")

FORGOT = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Reset password</title></head><body><main>
<h1>Reset your password</h1><form method="post" action="/forgot"><label for="femail">E-mail</label>
<input id="femail" name="email" type="email"><button type="submit">Send reset link</button></form>__MSG__</main></body></html>"""

RESET = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>New password</title></head><body><main>
<h1>Choose a new password</h1><form method="post" action="/reset"><input type="hidden" name="token" value="__T__">
<label for="np">New password</label><input id="np" name="password" type="password">
<button type="submit">Save</button></form></main></body></html>"""

BAD_LINK = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Link not valid</title></head><body><main>
<h1>This reset link is not valid</h1><p>Ask for a new one.</p></main></body></html>"""


class AuthSite:
    def __init__(self, defects: bool = False, expiry_error: bool = False):
        self.defects, self.expiry_error = defects, expiry_error
        self.sessions: dict[str, str] = {}  # sid -> email
        self.tokens: dict[str, str] = {}    # reset token -> email
        self.mail: list[dict] = []          # the controlled mailbox: {"to", "subject", "body"}
        self.last_login = ""
        self.ended: set[str] = set()

    def __enter__(self):
        site = self

        class H(BaseHTTPRequestHandler):
            def _send(self, code, body="", kind="text/html; charset=utf-8", headers=()):
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def _user(self):
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "sid" and v in site.sessions:
                        return site.sessions[v], v
                return None, None

            def _form(self):
                n = int(self.headers.get("Content-Length") or 0)
                return {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}

            def do_GET(self):
                u = urlparse(self.path)
                email, sid = self._user()
                if u.path in ("/", "/login"):
                    return self._send(200, LOGIN.replace("__MSG__", ""))
                if u.path in ("/account", "/orders"):
                    if not email and site.expiry_error:
                        return self._send(500, "<h1>Internal error</h1>")
                    if not email:
                        return self._send(302, headers=[("Location", "/login")])
                    shown = site.last_login if site.defects and site.last_login else email
                    page = ACCOUNT if u.path == "/account" else ORDERS
                    return self._send(200, page.replace("__NAME__", USERS[shown][1]).replace("__EMAIL__", shown))
                if u.path == "/logout":
                    if sid and not site.defects:
                        site.sessions.pop(sid, None)
                    return self._send(302, headers=[("Location", "/login"),
                                                     ("Set-Cookie", "sid=; Path=/; Max-Age=0" if not site.defects
                                                      else "x=1; Path=/")])
                if u.path == "/forgot":
                    return self._send(200, FORGOT.replace("__MSG__", ""))
                if u.path == "/reset":
                    t = (parse_qs(u.query).get("token") or [""])[0]
                    if t in site.tokens or (site.defects and t):
                        return self._send(200, RESET.replace("__T__", t))
                    return self._send(400, BAD_LINK)
                if u.path == "/mailbox/api/messages":  # the controlled mailbox (a local test fixture)
                    import json
                    to = (parse_qs(u.query).get("to") or [""])[0]
                    return self._send(200, json.dumps([m for m in site.mail if m["to"] == to]),
                                      kind="application/json")
                return self._send(404, "<h1>Not found</h1>")

            def do_POST(self):
                u = urlparse(self.path)
                f = self._form()
                if u.path == "/login":
                    email = f.get("email", "")
                    if email in USERS and USERS[email][0] == f.get("password"):
                        sid = secrets.token_hex(16)
                        site.sessions[sid] = email
                        site.last_login = email
                        keep = "; Max-Age=2592000" if f.get("remember") and not site.defects else ""
                        return self._send(302, headers=[("Location", "/account"),
                                                         ("Set-Cookie", f"sid={sid}; Path=/; HttpOnly{keep}")])
                    return self._send(200, LOGIN.replace("__MSG__", "<p role='alert'>Wrong e-mail or password</p>"))
                if u.path == "/forgot":
                    email = f.get("email", "")
                    if email in USERS:
                        t = secrets.token_urlsafe(16)
                        site.tokens[t] = email
                        site.mail.append({"to": email, "subject": "Reset your password",
                                          "body": f"Open http://{self.headers['Host']}/reset?token={t} to choose a new one."})
                    return self._send(200, FORGOT.replace("__MSG__", "<p role='status'>If the address is known, a link "
                                                                     "was sent.</p>"))
                return self._send(404, "<h1>Not found</h1>")

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
