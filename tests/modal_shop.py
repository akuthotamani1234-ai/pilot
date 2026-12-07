"""ModalShop - a local single-page shop (no internet): the shape the engine finds hardest, with no real shop's names.

Everything is one page (/) drawn by JavaScript from a JSON API; the address only changes after the '#':
  #/                    the catalogue: 9 products in 3 categories (Phones / Laptops / Monitors buttons filter it),
                        6 per page with Previous / Next; each card links to #/product/<id>
  #/product/<id>        the product: name, price, description, an "Add to cart" link (the shop answers with a
                        browser alert "Product added.") - the cart has NO item count anywhere
  #/cart                the cart: a table of lines (title, price, Delete), "Total", a "Place Order" button that opens
                        the order modal (Name, Country, City, Credit card, Month, Year, Purchase) - placing an order is
                        protected and must never be done
Modals (no address of their own): Log in (username + password -> POST /api/login; the navbar then says
"Welcome <name>" and shows "Log out"), Sign up, Contact (e-mail, name, message -> POST /api/contact), About us.
The test account: USERNAME / PASSWORD below.

ModalShop(bugs=True) has 6 PLANTED BUGS (tests/truth/modal_shop.json):
  M1 the Laptops filter also shows a phone          M2 one product's page shows another price than its card
  M3 the cart total is 10 less than its lines       M4 Delete does not remove the line from the cart
  M5 a wrong password logs in                       M6 the contact form sends without an e-mail address

    python tests/modal_shop.py 8771 [bugs]      then open http://127.0.0.1:8771
"""
import http.server
import json
import secrets
import sys
import threading
from urllib.parse import parse_qs, urlparse

USERNAME, PASSWORD = "qa_shopper", "Modal#Shop2026"
PRODUCTS = [  # (id, title, category, price, description)
    (1, "Aurora Phone 6", "phone", 360, "A 6-inch phone with a bright screen and two cameras."),
    (2, "Nimbus Phone X", "phone", 650, "A light phone with a long-lasting battery."),
    (3, "Pixelate Phone 3", "phone", 420, "A compact phone that takes sharp night photos."),
    (4, "Vertex Laptop 13", "laptop", 790, "A 13-inch laptop for travel, 16 GB of memory."),
    (5, "Orbit Laptop 15", "laptop", 1100, "A 15-inch laptop with a quiet keyboard."),
    (6, "Quanta Laptop Pro", "laptop", 1450, "A powerful laptop for video editing."),
    (7, "Lumen Monitor 24", "monitor", 230, "A 24-inch monitor with thin borders."),
    (8, "Prism Monitor 27", "monitor", 400, "A 27-inch monitor with accurate colours."),
    (9, "Halo Monitor 32", "monitor", 520, "A 32-inch curved monitor."),
]
PER_PAGE = 6

SHELL = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>ModalShop</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{font-family:sans-serif;margin:0} nav{background:#223;padding:10px} nav a{color:#fff;margin-right:14px}
main{padding:16px} .card{border:1px solid #ccc;padding:8px;margin:6px;display:inline-block;width:220px;vertical-align:top}
.modal{display:none;position:fixed;inset:0;background:rgba(0,0,0,.4)} .modal.show{display:block}
.modal .box{background:#fff;margin:60px auto;padding:16px;width:340px} label{display:block;margin:6px 0}
table{border-collapse:collapse} td,th{border:1px solid #ccc;padding:4px 8px}</style></head>
<body><nav class="navbar">
 <a href="#/" id="nava">ModalShop</a><a href="#/">Home</a>
 <a href="#" data-modal="contactModal">Contact</a><a href="#" data-modal="aboutModal">About us</a>
 <a href="#/cart" id="cartur">Cart</a>
 <a href="#" data-modal="logInModal" id="login2">Log in</a>
 <a href="#" id="logout2" hidden>Log out</a><a href="#" id="nameofuser" hidden></a>
 <a href="#" data-modal="signInModal" id="signin2">Sign up</a>
</nav>
<main id="app" aria-live="polite"></main>
<div class="modal" id="logInModal" role="dialog" aria-label="Log in"><div class="box"><h3>Log in</h3>
 <label>Username <input id="loginusername" autocomplete="username"></label>
 <label>Password <input id="loginpassword" type="password" autocomplete="current-password"></label>
 <p id="loginerror" role="alert"></p>
 <button type="button" class="close">Close</button> <button type="button" id="logInBtn">Log in</button></div></div>
<div class="modal" id="signInModal" role="dialog" aria-label="Sign up"><div class="box"><h3>Sign up</h3>
 <label>Username <input id="sign-username"></label><label>Password <input id="sign-password" type="password"></label>
 <button type="button" class="close">Close</button> <button type="button" id="signUpBtn">Sign up</button></div></div>
<div class="modal" id="contactModal" role="dialog" aria-label="New message"><div class="box"><h3>New message</h3>
 <label>Contact Email <input id="recipient-email" type="text"></label><label>Contact Name <input id="recipient-name"></label>
 <label>Message <textarea id="message-text"></textarea></label><p id="contacterror" role="alert"></p>
 <button type="button" class="close">Close</button> <button type="button" id="sendMessage">Send message</button></div></div>
<div class="modal" id="aboutModal" role="dialog" aria-label="About us"><div class="box"><h3>About us</h3>
 <p>ModalShop sells phones, laptops and monitors.</p><button type="button" class="close">Close</button></div></div>
<div class="modal" id="orderModal" role="dialog" aria-label="Place order"><div class="box"><h3>Place order</h3>
 <p>Total: <span id="totalm"></span></p>
 <label>Name <input id="name"></label><label>Country <input id="country"></label><label>City <input id="city"></label>
 <label>Credit card <input id="card"></label><label>Month <input id="month"></label><label>Year <input id="year"></label>
 <button type="button" class="close">Close</button> <button type="button" id="purchase">Purchase</button></div></div>
<script>
const BUGS = __BUGS__;
const $ = (id) => document.getElementById(id);
const api = (path, body) => fetch(path, body === undefined ? {} : {method: 'POST',
  headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}).then(r => r.json().then(j => [r.status, j]));
const esc = (s) => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
function openModal(id) { $(id).classList.add('show'); }
document.querySelectorAll('[data-modal]').forEach(a => a.onclick = (e) => { e.preventDefault(); openModal(a.dataset.modal); });
document.querySelectorAll('.modal .close').forEach(b => b.onclick = () => b.closest('.modal').classList.remove('show'));
let cat = '', page = 1;
async function home() {
  const [, d] = await api(`/api/products?cat=${cat}&page=${page}`);
  $('app').innerHTML = `<h1>Products</h1><div id="cats"><b>Categories</b>
    <button type="button" data-cat="">All</button><button type="button" data-cat="phone">Phones</button>
    <button type="button" data-cat="laptop">Laptops</button><button type="button" data-cat="monitor">Monitors</button></div>
    <div id="tbodyid">` + d.items.map(p => `<div class="card"><h4 class="card-title"><a href="#/product/${p.id}">${esc(p.title)}</a></h4>
    <h5>$${p.price}</h5><p class="card-text">${esc(p.desc)}</p></div>`).join('') + `</div>
    <p><button type="button" id="prev2" ${page > 1 ? '' : 'disabled'}>Previous</button>
    <button type="button" id="next2" ${d.more ? '' : 'disabled'}>Next</button></p>`;
  document.querySelectorAll('[data-cat]').forEach(b => b.onclick = () => { cat = b.dataset.cat; page = 1; home(); });
  $('prev2').onclick = () => { page -= 1; home(); };
  $('next2').onclick = () => { page += 1; home(); };
}
async function product(id) {
  const [status, p] = await api(`/api/product/${id}`);
  if (status !== 200) { $('app').innerHTML = '<h1>Not found</h1>'; return; }
  $('app').innerHTML = `<h2 class="name">${esc(p.title)}</h2><h3 class="price-container">$${p.price} <small>*includes tax</small></h3>
    <p>${esc(p.desc)}</p><a href="#" class="btn btn-success" id="addcart">Add to cart</a>`;
  $('addcart').onclick = async (e) => { e.preventDefault(); await api('/api/cart/add', {id: p.id}); alert('Product added.'); };
}
async function cart() {
  const [, d] = await api('/api/cart');
  const total = d.items.reduce((s, i) => s + i.price, 0) - (BUGS && d.items.length ? 10 : 0);
  $('app').innerHTML = `<h2>Products</h2><table><thead><tr><th>Title</th><th>Price</th><th>x</th></tr></thead><tbody id="tbodyid">` +
    d.items.map(i => `<tr class="success"><td>${esc(i.title)}</td><td>${i.price}</td><td><a href="#" data-line="${i.line}">Delete</a></td></tr>`).join('') +
    `</tbody></table><h2>Total</h2><h3 id="totalp">${d.items.length ? total : ''}</h3>
    <button type="button" id="placeorder" ${d.items.length ? '' : 'disabled'}>Place Order</button>`;
  document.querySelectorAll('[data-line]').forEach(a => a.onclick = async (e) => {
    e.preventDefault(); await api('/api/cart/delete', {line: +a.dataset.line}); cart(); });
  $('placeorder').onclick = () => { $('totalm').textContent = total; openModal('orderModal'); };
}
$('purchase').onclick = async () => {
  if (!$('name').value || !$('card').value) { alert('Please fill out Name and Creditcard.'); return; }
  const [, d] = await api('/api/order', {name: $('name').value});
  $('orderModal').querySelector('.box').innerHTML = `<h2>Thank you for your purchase!</h2><p>Id: ${d.id}</p>`;
};
$('logInBtn').onclick = async () => {
  const [status, d] = await api('/api/login', {username: $('loginusername').value, password: $('loginpassword').value});
  if (status !== 200) { $('loginerror').textContent = d.error; alert(d.error); return; }
  $('logInModal').classList.remove('show'); showUser(d.user);
};
$('signUpBtn').onclick = async () => {
  const [status, d] = await api('/api/signup', {username: $('sign-username').value, password: $('sign-password').value});
  alert(status === 200 ? 'Sign up successful.' : d.error);
};
$('sendMessage').onclick = async () => {
  const mail = $('recipient-email').value.trim();
  if (!BUGS && !/^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$/.test(mail)) { $('contacterror').textContent = 'Please enter a valid e-mail address.'; return; }
  await api('/api/contact', {email: mail, name: $('recipient-name').value, message: $('message-text').value});
  $('contactModal').classList.remove('show'); alert('Thanks for the message!!');
};
$('logout2').onclick = async (e) => { e.preventDefault(); await api('/api/logout', {}); location.hash = '#/'; location.reload(); };
function showUser(name) {
  $('nameofuser').textContent = 'Welcome ' + name; $('nameofuser').hidden = false; $('logout2').hidden = false;
  $('login2').hidden = true; $('signin2').hidden = true;
}
async function route() {
  const h = location.hash.replace(/^#/, '') || '/';
  const m = h.match(/^\\/product\\/(\\d+)/);
  if (m) return product(m[1]);
  if (h.startsWith('/cart')) return cart();
  return home();
}
window.addEventListener('hashchange', route);
api('/api/me').then(([, d]) => { if (d.user) showUser(d.user); });
route();
</script></body></html>"""


class ModalShop:
    def __init__(self, port: int = 0, bugs: bool = False):
        self.bugs = bugs
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), self._handler())
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.visited: list[str] = []
        self.posts: list[dict] = []
        self.sessions: dict[str, str] = {}   # token -> user
        self.carts: dict[str, list] = {}     # cart id -> [{line, id}]
        self.users = {USERNAME: PASSWORD}
        self.messages: list[dict] = []
        self._line = 0

    def start(self) -> "ModalShop":
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def _items(self, cart: str) -> list:
        out = []
        for row in self.carts.get(cart, []):
            p = next(x for x in PRODUCTS if x[0] == row["id"])
            out.append({"line": row["line"], "id": p[0], "title": p[1], "price": p[3]})
        return out

    def _handler(self):
        app = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _cookies(self) -> dict:
                out = {}
                for part in (self.headers.get("Cookie") or "").split(";"):
                    k, _, v = part.strip().partition("=")
                    if k:
                        out[k] = v
                return out

            def _send(self, status, body, ctype="application/json", cookies=()):
                data = (json.dumps(body) if ctype == "application/json" else body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", f"{ctype}; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                for c in cookies:
                    self.send_header("Set-Cookie", c)
                self.end_headers()
                self.wfile.write(data)

            def _cart_id(self, cookies: list) -> str:
                cart = self._cookies().get("cart") or ""
                if not cart:
                    cart = secrets.token_hex(8)
                    cookies.append(f"cart={cart}; Path=/; SameSite=Lax")
                return cart

            def do_GET(self):
                u = urlparse(self.path)
                path, q = u.path.rstrip("/") or "/", parse_qs(u.query)
                app.visited.append(path)
                if path == "/":
                    return self._send(200, SHELL.replace("__BUGS__", "true" if app.bugs else "false"), "text/html")
                if path == "/api/products":
                    cat = (q.get("cat") or [""])[0]
                    page = max(1, int((q.get("page") or ["1"])[0] or 1))
                    rows = [p for p in PRODUCTS if not cat or p[2] == cat or (app.bugs and cat == "laptop" and p[0] == 2)]
                    chunk = rows[(page - 1) * PER_PAGE: page * PER_PAGE]
                    return self._send(200, {"items": [{"id": p[0], "title": p[1], "price": p[3], "desc": p[4]}
                                                      for p in chunk], "more": len(rows) > page * PER_PAGE})
                if path.startswith("/api/product/"):
                    pid = path.rsplit("/", 1)[1]
                    p = next((x for x in PRODUCTS if str(x[0]) == pid), None)
                    if not p:
                        return self._send(404, {"error": "not found"})
                    price = p[3] + (40 if app.bugs and p[0] == 1 else 0)  # (M2)
                    return self._send(200, {"id": p[0], "title": p[1], "price": price, "desc": p[4]})
                if path == "/api/cart":
                    cookies: list = []
                    return self._send(200, {"items": app._items(self._cart_id(cookies))}, cookies=cookies)
                if path == "/api/me":
                    return self._send(200, {"user": app.sessions.get(self._cookies().get("token") or "")})
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                u = urlparse(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                except ValueError:
                    body = {}
                app.posts.append({"path": u.path, "fields": sorted(body) if isinstance(body, dict) else []})
                cookies: list = []
                if u.path == "/api/login":
                    user, pw = str(body.get("username") or ""), str(body.get("password") or "")
                    if user not in app.users:
                        return self._send(401, {"error": "User does not exist."})
                    if app.users[user] != pw and not app.bugs:  # (M5: any password logs in)
                        return self._send(401, {"error": "Wrong password."})
                    token = secrets.token_hex(12)
                    app.sessions[token] = user
                    return self._send(200, {"user": user}, cookies=[f"token={token}; Path=/; HttpOnly; SameSite=Lax"])
                if u.path == "/api/logout":
                    app.sessions.pop(self._cookies().get("token") or "", None)
                    return self._send(200, {"ok": True}, cookies=["token=; Path=/; Max-Age=0"])
                if u.path == "/api/signup":
                    user = str(body.get("username") or "").strip()
                    if not user or not body.get("password"):
                        return self._send(400, {"error": "Please fill out Username and Password."})
                    if user in app.users:
                        return self._send(409, {"error": "This user already exist."})
                    app.users[user] = str(body["password"])
                    return self._send(200, {"ok": True})
                if u.path == "/api/cart/add":
                    cart = self._cart_id(cookies)
                    if not any(str(p[0]) == str(body.get("id")) for p in PRODUCTS):
                        return self._send(400, {"error": "no such product"})
                    app._line += 1
                    app.carts.setdefault(cart, []).append({"line": app._line, "id": int(body["id"])})
                    return self._send(200, {"ok": True}, cookies=cookies)
                if u.path == "/api/cart/delete":
                    cart = self._cart_id(cookies)
                    if not app.bugs:  # (M4: the line stays)
                        app.carts[cart] = [r for r in app.carts.get(cart, []) if r["line"] != body.get("line")]
                    return self._send(200, {"ok": True}, cookies=cookies)
                if u.path == "/api/contact":
                    app.messages.append(body if isinstance(body, dict) else {})
                    return self._send(200, {"ok": True})
                if u.path == "/api/order":  # (protected: a test must never reach it)
                    return self._send(200, {"id": secrets.randbelow(10 ** 6)})
                return self._send(404, {"error": "not found"})

        return Handler


if __name__ == "__main__":
    shop = ModalShop(int(sys.argv[1]) if len(sys.argv) > 1 else 8771, bugs="bugs" in sys.argv[2:]).start()
    print(f"ModalShop running at {shop.url}{' (with its 6 planted bugs)' if shop.bugs else ''} - account "
          f"{USERNAME} / {PASSWORD} - Ctrl+C to stop")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        shop.stop()
