"""CrmApp - a local contacts / CRM web app (no internet), signed in as an AGENT (not a manager), with no real product's names.

  /login                  e-mail + password -> POST /login (a session cookie); every other page needs it
  /contacts               the contacts table: Search (name or company), Status filter (Lead / Customer / Lost),
                          Sort by (Name / Company / Created), 8 rows per page with Previous / Next; "New contact"
  /contacts/new           Name (required), E-mail, Phone, Company, Status -> POST /contacts/new
  /contacts/<id>          the contact: its fields, "Edit", "Delete" (managers only: an agent gets 403), and Notes
                          (a list and an "Add note" form -> POST /contacts/<id>/notes)
  /contacts/<id>/edit     the same fields as New -> POST /contacts/<id>/edit
  /admin/users            managers only: 403 for the agent (a page the agent must report as not allowed)
  /logout                 ends the session (a test must never call it in the middle of a run)
The test account: EMAIL / PASSWORD below (role: agent).

CrmApp(bugs=True) has 6 PLANTED BUGS (tests/truth/crm_app.json):
  C1 search is case-sensitive ('acme' misses 'Acme')   C2 the 'Lost' filter also lists a Customer
  C3 an edited phone number is not saved              C4 a contact with an empty name is accepted
  C5 page 2 repeats a row of page 1                   C6 a note is saved on another contact

    python tests/crm_app.py 8772 [bugs]      then open http://127.0.0.1:8772
"""
import html
import http.server
import secrets
import sys
import threading
from urllib.parse import parse_qs, urlencode, urlparse

EMAIL, PASSWORD = "agent@crm.test", "Crm#Agent2026"
PER_PAGE = 8
STATUSES = ("Lead", "Customer", "Lost")
SEED = [  # (name, email, phone, company, status)
    ("Ada Brooks", "ada@acme.test", "555-0101", "Acme", "Customer"),
    ("Ben Carter", "ben@bolt.test", "555-0102", "Bolt Labs", "Lead"),
    ("Cara Diaz", "cara@acme.test", "555-0103", "Acme", "Lead"),
    ("Dev Evans", "dev@cobalt.test", "555-0104", "Cobalt", "Lost"),
    ("Eli Fox", "eli@delta.test", "555-0105", "Delta Foods", "Customer"),
    ("Fay Green", "fay@bolt.test", "555-0106", "Bolt Labs", "Customer"),
    ("Gus Hale", "gus@ember.test", "555-0107", "Ember", "Lost"),
    ("Hana Ito", "hana@acme.test", "555-0108", "Acme", "Customer"),
    ("Ivo Jones", "ivo@fjord.test", "555-0109", "Fjord", "Lead"),
    ("Jia Kim", "jia@delta.test", "555-0110", "Delta Foods", "Lead"),
    ("Kai Lund", "kai@ember.test", "555-0111", "Ember", "Customer"),
    ("Lea Moss", "lea@cobalt.test", "555-0112", "Cobalt", "Lead"),
]

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title} - CrmApp</title>
<style>body{{font-family:sans-serif;margin:0}} nav a{{margin-right:12px}} main{{padding:16px}} .err{{color:#b00}}
table{{border-collapse:collapse}} td,th{{border:1px solid #ccc;padding:4px 8px}} label{{display:block;margin:6px 0}}</style>
</head><body><header><nav class="main-nav">{nav}</nav></header><main><h1>{title}</h1>{body}</main></body></html>"""


class CrmApp:
    def __init__(self, port: int = 0, bugs: bool = False):
        self.bugs = bugs
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.visited: list[str] = []
        self.posts: list[dict] = []
        self.sessions: dict[str, str] = {}
        self.contacts = {i + 1: {"id": i + 1, "name": n, "email": e, "phone": ph, "company": c, "status": s,
                                 "created": f"2026-01-{i + 1:02d}", "notes": []}
                         for i, (n, e, ph, c, s) in enumerate(SEED)}

    def start(self) -> "CrmApp":
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    # --- the pages -------------------------------------------------------------------------------------------------
    def listing(self, q: dict) -> str:
        term, status = (q.get("q") or [""])[0].strip(), (q.get("status") or [""])[0]
        sort = (q.get("sort") or ["name"])[0]
        sort = sort if sort in ("name", "company", "created") else "name"
        raw = (q.get("page") or ["1"])[0]
        page = max(1, int(raw)) if raw.isdigit() else 1
        rows = list(self.contacts.values())
        if term:
            def hit(c):
                if self.bugs:  # (C1: case-sensitive)
                    return term in c["name"] or term in c["company"]
                return term.lower() in c["name"].lower() or term.lower() in c["company"].lower()
            rows = [c for c in rows if hit(c)]
        if status in STATUSES:
            rows = [c for c in rows if c["status"] == status
                    or (self.bugs and status == "Lost" and c["id"] == 1)]  # (C2)
        rows.sort(key=lambda c: c[sort].lower())
        start = (page - 1) * PER_PAGE - (1 if self.bugs and page > 1 else 0)  # (C5: page 2 repeats a row)
        chunk = rows[start: start + PER_PAGE]
        base = {"q": term, "status": status, "sort": sort}
        link = lambda p: "/contacts?" + urlencode({**base, "page": p})  # noqa: E731
        statuses = "".join(f'<option value="{v}"{" selected" if v == status else ""}>{v or "Any"}</option>'
                           for v in ("",) + STATUSES)
        sorts = "".join(f'<option value="{v}"{" selected" if v == sort else ""}>{v.title()}</option>'
                        for v in ("name", "company", "created"))
        body = (f'<p><a href="/contacts/new">New contact</a></p>'
                f'<form method="get" action="/contacts"><label for="q">Search</label>'
                f'<input id="q" name="q" type="search" value="{html.escape(term)}" placeholder="Name or company">'
                f'<label for="status">Status</label><select id="status" name="status">{statuses}</select>'
                f'<label for="sort">Sort by</label><select id="sort" name="sort">{sorts}</select>'
                f' <button type="submit">Apply</button></form>'
                f'<p id="count">{len(rows)} contacts</p>'
                '<table id="contacts"><thead><tr><th>Name</th><th>Company</th><th>Status</th><th>Created</th></tr></thead><tbody>'
                + "".join(f'<tr><td><a href="/contacts/{c["id"]}">{html.escape(c["name"])}</a></td>'
                          f'<td>{html.escape(c["company"])}</td><td>{c["status"]}</td><td>{c["created"]}</td></tr>'
                          for c in chunk)
                + "</tbody></table><p>"
                + (f'<a href="{html.escape(link(page - 1))}" rel="prev">Previous</a> ' if page > 1 else "")
                + (f'<a href="{html.escape(link(page + 1))}" rel="next">Next</a>' if start + PER_PAGE < len(rows) else "")
                + f"</p><p>Page {page}</p>")
        return body

    def form(self, c: dict, action: str, error: str = "") -> str:
        field = lambda key, label, kind="text": (  # noqa: E731
            f'<label for="{key}">{label}</label><input id="{key}" name="{key}" type="{kind}" '
            f'value="{html.escape(c.get(key, ""))}"{" required" if key == "name" and not self.bugs else ""}>')
        status = "".join(f'<option{" selected" if s == c.get("status") else ""}>{s}</option>' for s in STATUSES)
        return (f'<p class="err" role="alert">{html.escape(error)}</p>' if error else "") + (
            f'<form method="post" action="{action}">{field("name", "Name")}{field("email", "E-mail", "email")}'
            f'{field("phone", "Phone", "tel")}{field("company", "Company")}'
            f'<label for="cstatus">Status</label><select id="cstatus" name="status">{status}</select>'
            f'<button type="submit">Save contact</button></form>')

    def detail(self, c: dict) -> str:
        notes = "".join(f"<li>{html.escape(n)}</li>" for n in c["notes"]) or "<li>No notes yet</li>"
        return (f'<dl><dt>E-mail</dt><dd id="email">{html.escape(c["email"])}</dd><dt>Phone</dt>'
                f'<dd id="phone">{html.escape(c["phone"])}</dd><dt>Company</dt><dd>{html.escape(c["company"])}</dd>'
                f'<dt>Status</dt><dd>{c["status"]}</dd></dl>'
                f'<p><a href="/contacts/{c["id"]}/edit">Edit</a></p>'
                f'<form method="post" action="/contacts/{c["id"]}/delete"><button type="submit">Delete</button></form>'
                f'<h2>Notes</h2><ul id="notes">{notes}</ul>'
                f'<form method="post" action="/contacts/{c["id"]}/notes"><label for="note">Add note</label>'
                f'<textarea id="note" name="note"></textarea><button type="submit">Add note</button></form>')

    def _handler(self):
        app = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _user(self) -> str:
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k == "sid":
                        return app.sessions.get(v, "")
                return ""

            def _page(self, title, body, status=200, cookies=()):
                user = self._user()
                nav = ('<a href="/contacts">Contacts</a><a href="/contacts/new">New contact</a>'
                       f'<span id="who">Signed in as {html.escape(user)} (agent)</span> <a href="/logout">Log out</a>'
                       if user else '<a href="/login">Log in</a>')
                data = PAGE.format(title=html.escape(title), nav=nav, body=body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                for c in cookies:
                    self.send_header("Set-Cookie", c)
                self.end_headers()
                self.wfile.write(data)

            def _redirect(self, to, cookies=()):
                self.send_response(303)
                self.send_header("Location", to)
                for c in cookies:
                    self.send_header("Set-Cookie", c)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _contact(self, path):
                parts = path.split("/")
                return app.contacts.get(int(parts[2])) if len(parts) > 2 and parts[2].isdigit() else None

            def do_GET(self):
                u = urlparse(self.path)
                path, q = u.path.rstrip("/") or "/", parse_qs(u.query)
                app.visited.append(path)
                if path in ("/", "/login"):
                    if self._user():
                        return self._redirect("/contacts")
                    return self._page("Log in", '<form method="post" action="/login">'
                                      '<label for="email">E-mail</label><input id="email" name="email" type="email">'
                                      '<label for="password">Password</label><input id="password" name="password" type="password">'
                                      '<button type="submit">Log in</button></form>')
                if path == "/logout":
                    return self._redirect("/login", ["sid=; Path=/; Max-Age=0"])
                if not self._user():
                    return self._redirect("/login")
                if path == "/contacts":
                    return self._page("Contacts", app.listing(q))
                if path == "/contacts/new":
                    return self._page("New contact", app.form({"status": "Lead"}, "/contacts/new"))
                if path == "/admin/users":
                    return self._page("Not allowed", "<p>Only managers can manage users.</p>", 403)
                c = self._contact(path)
                if c and path.endswith("/edit"):
                    return self._page(f"Edit {c['name']}", app.form(c, f"/contacts/{c['id']}/edit"))
                if c and path == f"/contacts/{c['id']}":
                    return self._page(c["name"] or "(no name)", app.detail(c))
                return self._page("Not found", "<p>No such page.</p>", 404)

            def do_POST(self):
                u = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True).items()}
                path = u.path.rstrip("/")
                app.posts.append({"path": path, "fields": sorted(form)})
                if path == "/login":
                    if form.get("email") == EMAIL and form.get("password") == PASSWORD:
                        sid = secrets.token_hex(12)
                        app.sessions[sid] = EMAIL
                        return self._redirect("/contacts", [f"sid={sid}; Path=/; HttpOnly; SameSite=Lax"])
                    return self._page("Log in", '<p class="err" role="alert">Wrong e-mail or password.</p>'
                                      '<p><a href="/login">Try again</a></p>', 401)
                if not self._user():
                    return self._redirect("/login")
                fields = {k: form.get(k, "").strip() for k in ("name", "email", "phone", "company")}
                fields["status"] = form.get("status") if form.get("status") in STATUSES else "Lead"
                if path == "/contacts/new":
                    if not fields["name"] and not app.bugs:  # (C4: an empty name is accepted)
                        return self._page("New contact", app.form(fields, "/contacts/new", "Name is required."), 400)
                    cid = max(app.contacts) + 1
                    app.contacts[cid] = {**fields, "id": cid, "created": "2026-02-01", "notes": []}
                    return self._redirect(f"/contacts/{cid}")
                c = self._contact(path)
                if not c:
                    return self._page("Not found", "<p>No such contact.</p>", 404)
                if path.endswith("/edit"):
                    if not fields["name"] and not app.bugs:
                        return self._page(f"Edit {c['name']}", app.form(fields, path, "Name is required."), 400)
                    if app.bugs:  # (C3: the phone is not saved)
                        fields["phone"] = c["phone"]
                    c.update(fields)
                    return self._redirect(f"/contacts/{c['id']}")
                if path.endswith("/delete"):
                    return self._page("Not allowed", "<p>Only managers can delete contacts.</p>", 403)
                if path.endswith("/notes"):
                    note = form.get("note", "").strip()
                    if note:
                        target = app.contacts.get(c["id"] % len(app.contacts) + 1) if app.bugs else c  # (C6)
                        target["notes"].append(note)
                    return self._redirect(f"/contacts/{c['id']}")
                return self._page("Not found", "<p>No such page.</p>", 404)

        return Handler


if __name__ == "__main__":
    crm = CrmApp(int(sys.argv[1]) if len(sys.argv) > 1 else 8772, bugs="bugs" in sys.argv[2:]).start()
    print(f"CrmApp running at {crm.url}{' (with its 6 planted bugs)' if crm.bugs else ''} - account "
          f"{EMAIL} / {PASSWORD} (agent) - Ctrl+C to stop")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        crm.stop()
