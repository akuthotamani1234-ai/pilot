"""OrderShop - a small local shop with a COMPLETE test-order lifecycle, for deterministic end-to-end validation.

No internet. Nothing in Qpilot knows this shop: its tests prove the generic checkout / order engine on it.

  public:      /  /shop?q=&sort=  /product/<id>  /signin  /cart (works for a visitor too)
  checkout:    /cart: lines (quantity box + Update), coupon box (code from COUPONS), Subtotal / Discount / Total,
               "Proceed to checkout" -> /checkout: name, email, address, city, postal code, country; shipping
               methods (radios with their charge); card number / expiry / CVC; an order summary (Subtotal, Discount,
               Shipping, Tax, Total) that follows the chosen shipping; "Place order"
  payment:     sandbox cards only: 4242424242424242 succeeds, 4000000000000002 is declined (a message, no order);
               any other number is refused as "not a test card" - this shop never takes real money
  orders:      /order/complete/<id> "Thank you for your order!" + its order number + totals + "Payment: Paid"
               /orders (history: number, date, total, status)   /orders/<id> (items, totals, payment and order status,
               Track / Invoice links, "Cancel order" while Processing, "Request return" when Delivered)
               /orders/<id>/tracking   /orders/<id>/invoice   cancel -> Cancelled + "Refund: <total> (Refunded)"
               return -> "Return requested" + "Refund: <amount> (Refunded)"
  signed in:   user shopper@orders.test / Orders#2024 (the order history belongs to the account)
  wishlist:    "Add to wishlist" in the product form (its size too); /wishlist lines with "Move to cart" / "Remove";
               "Wishlist (n)" in the menu; saving the same item twice says "This item is already in your wishlist."
  sale:        Summit Tent: $200.00 struck through, $160.00, "-20%" (list, product page, cart, checkout)
  guests:      a visitor can check out (no history; the confirmation names the order)
  duplicates:  every checkout carries a one-time token: submitting it again shows the same order, never a new one

OrderShop(deliver=True): new orders are Delivered at once (so the return / refund path can be tested).
OrderShop(steps=True): a checkout of TWO steps - address + shipping, "Continue" -> /checkout/review (card + summary +
"Place order"), as many real shops have.
OrderShop(bugs={...}) plants ONE kind of wrong behaviour each (the engine must FAIL on it, never heal it away):
  cart_total   the cart's subtotal ignores the quantity        tax       the tax is charged on the pre-discount amount
  order_id     the confirmation shows a different number than the history / details
  history      a new order is missing from the order history   status    the details say Shipped, the history Processing
  refund       the refunded amount is 1.00 short               total     the checkout total forgets the shipping charge
  variant      the cart keeps another size than the one chosen size_ignored  "Please choose a size." although one was
  add_ignored  "Add to cart" is accepted but adds nothing                    chosen
  wish_dup     the same item is saved twice                    wish_price  the wishlist shows the price + 1.00
  wish_remove  "Remove" leaves the item in the wishlist         wish_move   "Move to cart" loses the item
  empty_badge  the cart badge keeps a count after the last line is removed
  abandon_cart leaving the checkout empties the cart            abandon_order  opening the checkout records an order
  double_order a repeated checkout submission places a second order
  no_validation the checkout takes empty required fields        sale_price  the cart charges the old (struck) price
  sale_badge   the "-n%" badge does not match the two prices
W8 options (each off by default, so the shop above is unchanged without them):
OrderShop(stock=True)     Trail Water Bottle: "Only 3 left in stock"; the cart holds at most 3 ("Only 3 left in stock.");
                          a placed order takes its quantity off the stock
OrderShop(custom=True)    Canvas Backpack: an optional "Name to print" box (maxlength 20); the cart line says "Print: <text>"
OrderShop(ajax=True)      the checkout is sent by JavaScript (fetch POST /api/order, JSON, the same one-time token); the
                          button is disabled while it is sent and enabled again when sending fails; "Cancel payment"
                          ends the payment and keeps the cart
OrderShop(after_sales=True) a Delivered order offers a PARTIAL return (quantity per item; refund = that quantity's share
                          of what was paid: unit price - coupon share + its tax) and an exchange for another size
                          (no charge)
More planted bugs for them:
  wish_lost      an account's wishlist is kept only in the browser    oversell     the cart takes more than the stock
  custom_html    the cart shows the print text as HTML
  custom_cut     the cart keeps only the first 8 characters        ajax_double  the button is not disabled and the API
  api_replay     the API places an order again for a token already used    places every request (double click)
  ajax_stuck     after a failed send the button stays disabled     cancel_places "Cancel payment" records an order
  partial_refund a partial return refunds the whole order          exchange_charge an exchange charges $5.00 more
  recancel       a cancelled order still offers 'Cancel order' and refunds it a second time (W10)
R4-R8 options (each off by default):
OrderShop(cod=True)       every product page says "Cash on delivery available"; the checkout offers a payment method:
                          "Card" or "Cash on delivery (+$2.00 fee)" - with cash on delivery the fee is a line of the
                          summary and the total, the card boxes are not required, and the order says
                          "Payment: Due on delivery" (never Paid)
OrderShop(compare=True)   "Add to compare" on every product page; /compare lists the products (name, price) with
                          "Remove"; adding one already compared says so and lists it once; "Compare (n)" in the menu
OrderShop(variant_prices=True) Wool Hiking Socks: size L costs $1.50 more ("L (+$1.50)"); the page price follows the
                          chosen size and the cart charges it
OrderShop(promos=True)    OLD10 has expired ("This coupon has expired."); BIG20 takes 20% from a subtotal of $100.00
                          ("BIG20 needs a subtotal of at least $100.00."); one coupon per order ("Only one coupon can be
                          used per order."); standard delivery is free from a subtotal of $150.00
A placed order always takes its quantity off the stated stock; cancelling it puts it back.
More planted bugs for them:
  stock_not_taken  a placed order leaves the stock as it was      stock_not_restored  a cancelled order's stock is lost
  cod_paid       a cash-on-delivery order says "Payment: Paid"    cod_fee   the fee is shown but not in the total
  cod_card       cash on delivery still requires the card boxes
  compare_price  the comparison shows the price + 1.00            compare_dup  adding again lists the product twice
  compare_remove "Remove" leaves the product in the comparison
  variant_cart   the cart charges the base price for L            variant_display  the page price ignores the size
  guest_cart_lost signing in empties the cart a visitor filled
  expired_ok     OLD10 still gives 10%                            min_ignored  BIG20 applies below $100.00
  stacking       a second coupon is added to the first            free_ship_ignored  delivery is charged above $150.00
Every request is recorded (shop.requests) so tests can check what was really sent.

Start by hand:  python tests/order_shop.py 8768 [deliver] [bug=cart_total,...]
In tests:       shop = OrderShop().start(); ...; shop.stop()
"""
from __future__ import annotations

import html
import http.server
import secrets
import sys
import threading
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import parse_qs, quote, urlparse

EMAIL, PASSWORD = "shopper@orders.test", "Orders#2024"
TAX_RATE = Decimal("0.08")
COUPONS = {"SAVE10": Decimal("0.10")}
PROMOS = {"BIG20": Decimal("0.20"), "OLD10": Decimal("0.10")}  # (promos=True: BIG20 from $100.00; OLD10 has expired)
PROMO_MIN, FREE_SHIP_FROM, COD_FEE = Decimal("100.00"), Decimal("150.00"), Decimal("2.00")
VARIANT_EXTRA = {103: {"L": Decimal("1.50")}}  # (variant_prices=True)
SHIPPING = {"standard": ("Standard delivery", Decimal("5.00")), "express": ("Express delivery", Decimal("15.00"))}
CARDS = {"4242424242424242": "ok", "4000000000000002": "declined"}
PRODUCTS = [
    {"id": 101, "name": "Canvas Backpack", "price": Decimal("49.90"), "sizes": ["S", "M", "L"]},
    {"id": 102, "name": "Trail Water Bottle", "price": Decimal("12.50"), "sizes": []},
    {"id": 103, "name": "Wool Hiking Socks", "price": Decimal("8.75"), "sizes": ["S", "M", "L"]},
    {"id": 104, "name": "Camping Lantern", "price": Decimal("23.40"), "sizes": []},
    {"id": 105, "name": "Rain Jacket", "price": Decimal("89.00"), "sizes": ["M", "L", "XL"]},
    {"id": 106, "name": "Summit Tent", "price": Decimal("160.00"), "was": Decimal("200.00"), "sizes": []},
]


def price_html(x, bugs=()) -> str:
    """A product's price; a product on sale shows its old price struck through, the new one and its discount."""
    if not x.get("was"):
        return f'<p class="price">{money(x["price"])}</p>'
    off = ((x["was"] - x["price"]) / x["was"] * 100).quantize(Decimal("1"))
    badge = off + (5 if "sale_badge" in bugs else 0)
    return (f'<p class="price"><del class="was-price">{money(x["was"])}</del> <span class="now-price">'
            f'{money(x["price"])}</span> <span class="badge">-{badge}%</span></p>')
CENT = Decimal("0.01")


def money(d: Decimal) -> str:
    return f"${d.quantize(CENT, ROUND_HALF_UP):,.2f}"


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title} - OrderShop</title>
<style>body{{font-family:system-ui;margin:0}} nav{{background:#123;padding:10px}} nav a{{color:#fff;margin-right:12px}}
main{{padding:16px}} .card{{display:inline-block;border:1px solid #ccc;margin:6px;padding:8px;width:180px}}
.error{{color:#b00}} table{{border-collapse:collapse}} td,th{{border:1px solid #ccc;padding:4px 8px}}</style></head>
<body><nav>{nav}</nav><main><h1>{title}</h1>{body}</main></body></html>"""


class OrderShop:
    def __init__(self, deliver: bool = False, bugs: set | list | tuple = (), steps: bool = False, stock: bool = False,
                 custom: bool = False, ajax: bool = False, after_sales: bool = False, cod: bool = False,
                 compare: bool = False, variant_prices: bool = False, promos: bool = False):
        self.deliver, self.bugs, self.steps = deliver, set(bugs), steps
        self.cod, self.compare, self.variant_prices, self.promos = cod, compare, variant_prices, promos
        self.ajax, self.after_sales, self.custom = ajax, after_sales, custom
        self.stock = {102: 3} if stock else {}  # product id -> units left
        self.wishes: dict[str, list] = {}  # a signed-in account's wishlist (planted 'wish_lost': kept per browser)
        self.sessions: dict[str, dict] = {}
        self.orders: list[dict] = []
        self.requests: list[tuple[str, str]] = []
        self.tokens: dict[str, str] = {}  # checkout token -> the order it placed (a repeated submission is not new)
        self._server = None
        self._seq = 7000

    # ------------------------------------------------------------------ money of one cart / order
    def rate(self, code):
        return COUPONS.get(code) or (PROMOS.get(code, Decimal("0")) if self.promos else Decimal("0"))

    def ship_charge(self, key, sub):
        if self.promos and key == "standard" and sub >= FREE_SHIP_FROM and "free_ship_ignored" not in self.bugs:
            return Decimal("0.00")
        return SHIPPING[key][1]

    def totals(self, lines, coupon, shipping_key, cod=False):
        sub = sum((l["price"] * l["qty"] for l in lines), Decimal("0"))
        if "cart_total" in self.bugs:
            sub = sum((l["price"] for l in lines), Decimal("0"))
        rate = sum((self.rate(c) for c in (coupon or "").split("+") if c), Decimal("0"))
        disc = (sub * rate).quantize(CENT, ROUND_HALF_UP)
        ship = self.ship_charge(shipping_key, sub) if shipping_key else Decimal("0")
        taxed = sub if "tax" in self.bugs else sub - disc
        tax = (taxed * TAX_RATE).quantize(CENT, ROUND_HALF_UP)
        total = sub - disc + tax + (Decimal("0") if "total" in self.bugs else ship)
        out = {"subtotal": sub, "discount": disc, "shipping": ship, "tax": tax, "total": total}
        if cod:
            out["fee"] = COD_FEE
            out["total"] = total + (Decimal("0") if "cod_fee" in self.bugs else COD_FEE)
        return out

    def coupon_post(self, s, code):
        """Apply a coupon code (promos=True: an expired code, a minimum subtotal, one coupon per order)."""
        sub = sum((l["price"] * l["qty"] for l in s["cart"]), Decimal("0"))
        if self.promos and code == "OLD10" and "expired_ok" not in self.bugs:
            s["msg"] = "This coupon has expired."
        elif self.promos and code == "BIG20" and sub < PROMO_MIN and "min_ignored" not in self.bugs:
            s["msg"] = f"BIG20 needs a subtotal of at least {money(PROMO_MIN)}."
        elif code in COUPONS or (self.promos and code in PROMOS):
            if s["coupon"] and code not in s["coupon"].split("+") and self.promos:
                if "stacking" in self.bugs:
                    s["coupon"] = s["coupon"] + "+" + code  # (planted: the second coupon is added to the first)
                else:
                    s["msg"] = "Only one coupon can be used per order."
            else:
                s["coupon"] = code
        else:
            s["msg"] = "This coupon code is not valid."

    def unit_price(self, x, size):
        price = x.get("was") if "sale_price" in self.bugs and x.get("was") else x["price"]
        if self.variant_prices and "variant_cart" not in self.bugs:
            price += VARIANT_EXTRA.get(x["id"], {}).get(size, Decimal("0"))
        return price

    def print_html(self, line) -> str:
        """The personalization text of a cart / order line, shown as TEXT (escaped) - or, planted, as HTML."""
        if not line.get("custom"):
            return ""
        shown = line["custom"] if "custom_html" in self.bugs else html.escape(line["custom"])
        return f' <span class="print">Print: {shown}</span>'

    def cap(self, line) -> bool:
        """At most the units left in stock (planted 'oversell': no limit). True when the quantity was lowered."""
        left = self.stock.get(line["id"])
        if left is None or "oversell" in self.bugs or line["qty"] <= left:
            return False
        line["qty"] = max(left, 0)
        return True

    def refund_of(self, order, line, qty) -> Decimal:
        """A partial return's refund: that quantity's share of what was paid (its price less its coupon share, plus
        its tax); shipping is not refunded. Planted 'partial_refund': the whole order is refunded."""
        if "partial_refund" in self.bugs:
            return order["totals"]["total"]
        t = order["totals"]
        net = line["price"] * qty
        if t["subtotal"]:
            net -= (t["discount"] * net / t["subtotal"])
        return (net * (1 + TAX_RATE)).quantize(CENT, ROUND_HALF_UP)

    def after_sales_html(self, o) -> str:
        """A Delivered order's partial return (a quantity of one item) and exchange (another size) forms."""
        out = ['<h2>Return or exchange an item</h2>']
        for n, l in enumerate(o["lines"]):
            left = l["qty"] - l.get("returned", 0)
            if left > 0:
                out.append(f'<form method="post" action="/orders/{o["id"]}/return-item" class="return-item">'
                           f'<input type="hidden" name="n" value="{n}"><label for="rq{n}">Quantity to return '
                           f'({html.escape(l["name"])})</label> <select id="rq{n}" name="qty">'
                           + "".join(f"<option>{k}</option>" for k in range(1, left + 1))
                           + f'</select> <label for="rr{n}">Reason</label> <select id="rr{n}" name="reason" required>'
                           '<option value="">Choose</option><option>Damaged</option><option>Too big</option></select>'
                           ' <button type="submit">Return item</button></form>')
            sizes = next((x["sizes"] for x in PRODUCTS if x["id"] == l["id"]), [])
            others = [z for z in sizes if z != l["size"]]
            if others:
                out.append(f'<form method="post" action="/orders/{o["id"]}/exchange" class="exchange">'
                           f'<input type="hidden" name="n" value="{n}"><label for="ex{n}">Exchange for size '
                           f'({html.escape(l["name"])})</label> <select id="ex{n}" name="size" required>'
                           '<option value="">Choose</option>' + "".join(f"<option>{z}</option>" for z in others)
                           + '</select> <button type="submit">Request exchange</button></form>')
        for r in o.get("returns", []):
            out.append(f'<p class="returned">Returned: {r["qty"]} × {html.escape(r["name"])}</p>')
        if o.get("exchange_charge"):
            out.append(f'<p class="charge">Exchange charge: {money(o["exchange_charge"])}</p>')
        return "".join(out)

    def after_sales_post(self, o, what, f) -> None:
        try:
            line = o["lines"][int(f.get("n") or -1)]
        except (ValueError, IndexError):
            return
        if what == "return-item" and f.get("reason"):
            qty = min(max(1, int(f.get("qty") or 1)), line["qty"] - line.get("returned", 0))
            if qty <= 0:
                return
            line["returned"] = line.get("returned", 0) + qty
            o.setdefault("returns", []).append({"name": line["name"], "qty": qty})
            o["refund"] = self.refund_of(o, line, qty)
            o["status"] = "Partially returned"
        elif what == "exchange" and f.get("size"):
            sizes = next((x["sizes"] for x in PRODUCTS if x["id"] == line["id"]), [])
            if f["size"] in sizes:
                line["size"] = f["size"]
                o["status"] = "Exchange requested"
                if "exchange_charge" in self.bugs:
                    o["exchange_charge"] = Decimal("5.00")
                    o["totals"] = dict(o["totals"], total=o["totals"]["total"] + Decimal("5.00"))

    def summary_html(self, t, with_shipping=True):
        rows = [("Subtotal", t["subtotal"])] + ([("Discount", -t["discount"])] if t["discount"] else [])
        if with_shipping:
            rows += [("Shipping", t["shipping"]), ("Tax", t["tax"])]
            if t.get("fee"):
                rows += [("Cash on delivery fee", t["fee"])]
        rows += [("Total", t["total"] if with_shipping else t["subtotal"] - t["discount"])]
        return '<table class="summary">' + "".join(
            f'<tr><th>{k}</th><td>{"-" + money(-v) if v < 0 else money(v)}</td></tr>' for k, v in rows) + "</table>"

    # ------------------------------------------------------------------ server
    def start(self, port: int = 0):
        shop = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _session(self):
                cookie = self.headers.get("Cookie") or ""
                sid = next((c.split("=", 1)[1] for c in cookie.split("; ") if c.startswith("osid=")), "")
                if sid not in shop.sessions:
                    sid = secrets.token_hex(8)
                    shop.sessions[sid] = {"user": None, "cart": [], "coupon": "", "msg": "", "wish": []}
                self._sid = sid
                s = shop.sessions[sid]
                if s["user"] and "wish_lost" not in shop.bugs:  # (a signed-in account's wishlist is the account's)
                    s["wish"] = shop.wishes.setdefault(s["user"], s["wish"])
                return s

            def _send(self, code, body, ctype="text/html", headers=()):
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Set-Cookie", f"osid={self._sid}; Path=/; HttpOnly")
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def _go(self, where):
                self._send(303, "", headers=[("Location", where)])

            def _page(self, title, body, s, code=200):
                n = sum(l["qty"] for l in s["cart"])
                if not s["cart"] and "empty_badge" in shop.bugs:
                    n = s.get("stale", 0)  # (planted: the badge keeps the count of the last line removed)
                nav = ('<a href="/">Home</a><a href="/shop">Shop</a>'
                       f'<a href="/cart" id="cart-link">Cart (<span class="cart-count">{n}</span>)</a>'
                       f'<a href="/wishlist" id="wish-link">Wishlist (<span class="wish-count">{len(s["wish"])}</span>)</a>'
                       + (f'<a href="/compare" id="compare-link">Compare ({len(s.get("compare", []))})</a>'
                          if shop.compare else "")
                       + ('<a href="/orders">My orders</a><a href="/logout">Log out</a>' if s["user"]
                          else '<a href="/signin">Sign in</a>'))
                msg = s.pop("msg", "") or ""
                s["msg"] = ""
                body = (f'<p role="alert" class="error">{html.escape(msg)}</p>' if msg else "") + body
                self._send(code, PAGE.format(title=html.escape(title), nav=nav, body=body))

            def _form(self):
                n = int(self.headers.get("Content-Length") or 0)
                self._raw = self.rfile.read(n).decode()
                if (self.headers.get("Content-Type") or "").startswith("application/json"):
                    import json
                    try:
                        return {k: str(v) for k, v in json.loads(self._raw or "{}").items()}
                    except ValueError:
                        return {}
                return {k: v[0] for k, v in parse_qs(self._raw, keep_blank_values=True).items()}

            def _ajax_js(self):
                """The checkout sent by JavaScript (fetch, JSON) + 'Cancel payment' (W8)."""
                guard = "false" if "ajax_double" in shop.bugs else "true"
                stuck = "true" if "ajax_stuck" in shop.bugs else "false"
                return ('<p><a href="/checkout/cancel" id="cancel-pay">Cancel payment</a></p>'
                        '<p id="pay-msg" role="alert"></p><script>(() => {'
                        "const f = document.getElementById('checkout'), b = document.getElementById('place'),"
                        " m = document.getElementById('pay-msg');"
                        "f.addEventListener('submit', async e => { e.preventDefault(); m.textContent = '';"
                        f" if ({guard}) b.disabled = true;"
                        " try { const r = await fetch('/api/order', {method: 'POST', headers: {'Content-Type':"
                        " 'application/json'}, body: JSON.stringify(Object.fromEntries(new FormData(f)))});"
                        " const j = await r.json(); if (j.ok) { location.href = j.redirect; return; }"
                        " m.textContent = j.message; } catch (err) {"
                        " m.textContent = 'The payment could not be completed. Please try again.'; }"
                        f" if (!{stuck}) b.disabled = false; }}); }})();</script>")

            def _place_order(self, s, f, api=False):
                """Place the order of this checkout: {"go": where to, "ok": placed, "message": why not}."""
                used = shop.tokens.get(f.get("token") or "")
                if used and "double_order" not in shop.bugs and not (api and "api_replay" in shop.bugs) \
                        and not (api and "ajax_double" in shop.bugs):  # (a repeated submission: the same order, not a new one)
                    return {"go": f"/order/complete/{quote(used)}", "ok": True}
                if used:  # (planted: the repeated submission is placed AGAIN, as a second order of the same items)
                    first = next(o for o in shop.orders if o["id"] == used)
                    shop._seq += 1
                    oid = f"OS-{shop._seq}"
                    shop.orders.append({**first, "id": oid, "lines": [dict(l) for l in first["lines"]],
                                        "status": "Delivered" if shop.deliver else "Processing", "refund": None})
                    return {"go": f"/order/complete/{quote(oid)}", "ok": True}
                cod = shop.cod and f.get("payment") == "cod"
                card_boxes = () if cod and "cod_card" not in shop.bugs else ("card", "expiry", "cvc")
                missing = [k for k in ("fullname", "email", "address", "city", "postal", "country") + card_boxes
                           if not (f.get(k) or "").strip()]
                ship = f.get("shipping") if f.get("shipping") in SHIPPING else "standard"
                if missing and "no_validation" in shop.bugs:
                    missing, f["card"] = [], f.get("card") or "4242424242424242"  # (planted: nothing is checked)
                if missing:
                    s["msg"] = "Please fill in: " + ", ".join(missing)
                    return {"go": f"/checkout?shipping={ship}", "message": s["msg"]}
                card = "".join(c for c in (f.get("card") or "") if c.isdigit())
                if cod:
                    card = "4242424242424242"  # (nothing is charged: paid in cash on delivery)
                if card not in CARDS:
                    s["msg"] = "This is a test shop: use a sandbox test card."
                    return {"go": f"/checkout?shipping={ship}", "message": s["msg"]}
                if CARDS[card] == "declined":
                    s["msg"] = "Your card was declined. No order was placed."
                    return {"go": f"/checkout?shipping={ship}", "message": s["msg"]}
                if not s["cart"]:
                    return {"go": "/cart", "message": "Your cart is empty."}
                shop._seq += 1
                oid = f"OS-{shop._seq}"
                shop.orders.append({"id": oid, "user": s["user"], "date": "2026-12-03", "new": True,
                                    "lines": [dict(l) for l in s["cart"]], "shipping": ship,
                                    "totals": shop.totals(s["cart"], s["coupon"], ship, cod),
                                    "payment": "Due on delivery" if cod and "cod_paid" not in shop.bugs else "Paid",
                                    "status": "Delivered" if shop.deliver else "Processing", "refund": None})
                if f.get("token"):
                    shop.tokens[f["token"]] = oid
                for line in s["cart"]:  # (a placed order takes its quantity off the stock)
                    if line["id"] in shop.stock and "stock_not_taken" not in shop.bugs:
                        shop.stock[line["id"]] = max(0, shop.stock[line["id"]] - line["qty"])
                s["cart"], s["coupon"] = [], ""
                return {"go": f"/order/complete/{quote(oid)}", "ok": True}

            def _order(self, s, oid):
                return next((o for o in shop.orders if o["id"] == oid and o["user"] == s["user"]), None)

            def do_GET(self):
                s = self._session()
                u = urlparse(self.path)
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                shop.requests.append(("GET", self.path))
                p = u.path
                if s.get("in_checkout") and not p.startswith(("/checkout", "/order")):
                    s["in_checkout"] = False
                    if "abandon_cart" in shop.bugs:
                        s["cart"] = []  # (planted: leaving the checkout loses the cart)
                if p == "/":
                    return self._page("Welcome", '<p>Outdoor gear for every trip.</p><p><a href="/shop">Browse all '
                                      'products</a></p>', s)
                if p == "/shop":
                    items = [x for x in PRODUCTS if q.get("q", "").lower() in x["name"].lower()]
                    if q.get("sort") == "price":
                        items.sort(key=lambda x: x["price"])
                    cards = "".join(f'<div class="card product"><a class="name" href="/product/{x["id"]}">'
                                    f'{x["name"]}</a>{price_html(x, shop.bugs)}</div>' for x in items)
                    return self._page("Shop", '<form action="/shop" role="search"><label for="q">Search products'
                                      f'</label> <input id="q" name="q" type="search" value="{html.escape(q.get("q", ""))}">'
                                      '<button type="submit">Search</button></form>'
                                      + (cards or "<p>No products match your search.</p>"), s)
                if p.startswith("/product/"):
                    x = next((x for x in PRODUCTS if str(x["id"]) == p.rsplit("/", 1)[1]), None)
                    if not x:
                        return self._page("Not found", "<p>No such product.</p>", s, 404)
                    extra = VARIANT_EXTRA.get(x["id"], {}) if shop.variant_prices else {}
                    size = ('<label for="size">Size</label> <select id="size" name="size" required>'
                            '<option value="">Choose a size</option>'
                            + "".join(f'<option value="{z}" data-extra="{extra.get(z, 0)}">{z}'
                                      + (f" (+{money(extra[z])})" if z in extra else "") + "</option>"
                                      for z in x["sizes"]) + "</select>") if x["sizes"] else ""
                    left = shop.stock.get(x["id"])
                    stock = ("" if left is None else f'<p class="stock">Only {left} left in stock</p>' if left else
                             '<p class="stock">Out of stock</p>')
                    if shop.custom and x["id"] == 101:
                        size += (' <label for="custom">Name to print (optional)</label> <input id="custom" name="custom"'
                                 ' maxlength="20">')
                    more = ('<p class="delivery">Cash on delivery available</p>' if shop.cod else "")
                    if extra and "variant_display" not in shop.bugs:  # (the shown price follows the chosen size)
                        more += ("<script>document.getElementById('size').addEventListener('change', e => {"
                                 "const o = e.target.selectedOptions[0]; const v = " + str(x["price"]) + " + "
                                 "Number(o.dataset.extra || 0); document.querySelector('main .price').textContent = "
                                 "'$' + v.toFixed(2); });</script>")
                    if shop.compare:
                        more += (f'<form method="post" action="/compare/add"><input type="hidden" name="id" '
                                 f'value="{x["id"]}"><button type="submit" id="compare">Add to compare</button></form>')
                    return self._page(x["name"], f'{price_html(x, shop.bugs)}{stock}<p>SKU: OS-{x["id"]}</p>'
                                      f'<form method="post" action="/cart/add"><input type="hidden" name="id" value="{x["id"]}">'
                                      f'{size} <label for="qty">Quantity</label> <input id="qty" name="qty" type="number" '
                                      'value="1" min="1"> <button type="submit" id="add">Add to cart</button> '
                                      '<button type="submit" formaction="/wishlist/add" id="wish">Add to wishlist</button>'
                                      '</form>' + more, s)
                if p == "/wishlist":
                    if not s["wish"]:
                        return self._page("Your wishlist", "<p>Your wishlist is empty.</p>", s)
                    rows = "".join(
                        f'<tr class="wish-item"><td class="name">{w["name"]}{" (" + w["size"] + ")" if w["size"] else ""}'
                        f'</td><td class="price">{money(w["price"] + (Decimal("1") if "wish_price" in shop.bugs else 0))}'
                        f'</td><td><form method="post" action="/wishlist/move"><input type="hidden" name="n" value="{n}">'
                        '<button type="submit">Move to cart</button></form></td><td><form method="post" '
                        f'action="/wishlist/remove"><input type="hidden" name="n" value="{n}"><button type="submit">'
                        'Remove</button></form></td></tr>' for n, w in enumerate(s["wish"]))
                    return self._page("Your wishlist", '<table class="wishlist"><tr><th>Product</th><th>Price</th><th>'
                                      f'</th><th></th></tr>{rows}</table>', s)
                if p == "/compare" and shop.compare:
                    items = s.get("compare", [])
                    if not items:
                        return self._page("Compare products", "<p>No products to compare yet.</p>", s)
                    rows = "".join(
                        f'<tr class="compare-item"><td class="name">{c["name"]}</td><td class="price">'
                        f'{money(c["price"] + (Decimal("1") if "compare_price" in shop.bugs else 0))}</td>'
                        f'<td>{"Sizes " + ", ".join(c["sizes"]) if c["sizes"] else "One size"}</td><td><form '
                        f'method="post" action="/compare/remove"><input type="hidden" name="n" value="{n}">'
                        '<button type="submit">Remove</button></form></td></tr>' for n, c in enumerate(items))
                    return self._page("Compare products", '<table class="compare"><tr><th>Product</th><th>Price</th>'
                                      f'<th>Sizes</th><th></th></tr>{rows}</table>', s)
                if p == "/signin":
                    return self._page("Sign in", '<form method="post" action="/signin"><label for="email">Email</label>'
                                      '<input id="email" name="email" type="email"><label for="password">Password</label>'
                                      '<input id="password" name="password" type="password">'
                                      '<button type="submit">Sign in</button></form>', s)
                if p == "/logout":
                    s["user"] = None
                    return self._go("/")
                if p == "/cart":
                    if not s["cart"]:
                        return self._page("Your cart", "<p>Your cart is empty.</p>", s)
                    t = shop.totals(s["cart"], s["coupon"], None)
                    rows = "".join(
                        f'<tr class="cart-item"><td class="name">{l["name"]}{" (" + l["size"] + ")" if l["size"] else ""}'
                        f'{shop.print_html(l)}</td><td><form method="post" action="/cart/update"><input type="hidden" name="n" value="{n}">'
                        f'<label for="qty{n}">Qty</label> <input id="qty{n}" name="qty" type="number" value="{l["qty"]}" '
                        f'min="1"> <button type="submit">Update</button></form></td><td class="price">{money(l["price"])}'
                        f'</td><td class="line-total">{money(l["price"] * l["qty"])}</td><td><form method="post" '
                        f'action="/cart/remove"><input type="hidden" name="n" value="{n}"><button type="submit">Remove'
                        '</button></form></td></tr>' for n, l in enumerate(s["cart"]))
                    coupon = ('<form method="post" action="/cart/coupon"><label for="coupon">Coupon code</label> '
                              '<input id="coupon" name="coupon"> <button type="submit">Apply coupon</button></form>'
                              + (f'<p class="coupon">Coupon {s["coupon"]} applied</p>' if s["coupon"] else ""))
                    return self._page("Your cart", '<table class="cart"><tr><th>Product</th><th>Quantity</th>'
                                      f'<th>Price</th><th>Line total</th><th></th></tr>{rows}</table>{coupon}'
                                      + shop.summary_html(t, with_shipping=False)
                                      + '<p><a href="/checkout" class="checkout">Proceed to checkout</a></p>', s)
                if p == "/checkout":
                    if not s["cart"]:
                        return self._go("/cart")
                    s["in_checkout"] = True
                    s["token"] = secrets.token_hex(8)
                    if "abandon_order" in shop.bugs and s["user"]:
                        shop._seq += 1  # (planted: every opening of the checkout records an order)
                        s["pending"] = f"OS-{shop._seq}"
                        shop.orders.append({"id": s["pending"], "user": s["user"], "date": "2026-12-03", "new": False,
                                            "lines": [dict(l) for l in s["cart"]], "shipping": "standard",
                                            "totals": shop.totals(s["cart"], s["coupon"], "standard"),
                                            "status": "Pending payment", "refund": None})
                    ship = q.get("shipping") if q.get("shipping") in SHIPPING else "standard"
                    cod = shop.cod and q.get("payment") == "cod"
                    t = shop.totals(s["cart"], s["coupon"], ship, cod)
                    sub = sum((l["price"] * l["qty"] for l in s["cart"]), Decimal("0"))
                    keep = "const u = new URLSearchParams(location.search); u.set('{k}', '{v}'); location.search = u;"
                    radios = "".join(
                        f'<label><input type="radio" name="shipping" value="{k}" {"checked" if k == ship else ""} '
                        f'onchange="{keep.format(k="shipping", v=k)}"> {name} ({money(shop.ship_charge(k, sub))})'
                        '</label><br>' for k, (name, c) in SHIPPING.items())
                    pay = ""
                    if shop.cod:
                        pay = ('<fieldset class="payment-method"><legend>Payment method</legend>'
                               + "".join(f'<label><input type="radio" name="payment" value="{k}" '
                                         f'{"checked" if (k == "cod") == cod else ""} '
                                         f'onchange="{keep.format(k="payment", v=k)}"> {name}</label><br>'
                                         for k, name in (("card", "Card"),
                                                         ("cod", f"Cash on delivery (+{money(COD_FEE)} fee)")))
                               + "</fieldset>")
                    items = "".join(f'<tr class="summary-item"><td>{l["name"]}</td><td>{l["qty"]}</td>'
                                    f'<td>{money(l["price"] * l["qty"])}</td></tr>' for l in s["cart"])
                    optional = {"card", "expiry", "cvc"} if cod and "cod_card" not in shop.bugs else set()
                    field = lambda i, label, kind="text", ac="": (  # noqa: E731
                        f'<p><label for="{i}">{label}</label> <input id="{i}" name="{i}" type="{kind}"'
                        f'{"" if "no_validation" in shop.bugs or i in optional else " required"}'
                        f'{" autocomplete=" + chr(34) + ac + chr(34) if ac else ""}></p>')
                    address = ("<h2>Shipping address</h2>" + field("fullname", "Full name", ac="name")
                               + field("email", "Email", "email", "email") + field("address", "Street address",
                                                                                   ac="street-address")
                               + field("city", "City", ac="address-level2") + field("postal", "Postal code",
                                                                                    ac="postal-code")
                               + '<p><label for="country">Country</label> <select id="country" name="country"'
                               + ('' if "no_validation" in shop.bugs else ' required') + '><option value="">Choose</option><option>United States</option>'
                               '<option>Canada</option></select></p>')
                    if shop.steps:
                        return self._page("Checkout: address", '<form method="post" action="/checkout/address">'
                                          + address + f'<h2>Shipping method</h2><fieldset>{radios}</fieldset>'
                                          '<button type="submit">Continue</button></form>', s)
                    return self._page("Checkout", '<form method="post" action="/order" id="checkout">'
                                      f'<input type="hidden" name="token" value="{s["token"]}">'
                                      "<h2>Shipping address</h2>" + field("fullname", "Full name", ac="name")
                                      + field("email", "Email", "email", "email") + field("address", "Street address",
                                                                                          ac="street-address")
                                      + field("city", "City", ac="address-level2")
                                      + field("postal", "Postal code", ac="postal-code")
                                      + '<p><label for="country">Country</label> <select id="country" name="country"'
                                      + ('' if "no_validation" in shop.bugs else ' required') + '><option value="">Choose</option><option>United States</option>'
                                      '<option>Canada</option></select></p>'
                                      f'<h2>Shipping method</h2><fieldset>{radios}</fieldset>'
                                      "<h2>Payment</h2>" + pay + field("card", "Card number", ac="cc-number")
                                      + field("expiry", "Expiry (MM/YY)", ac="cc-exp") + field("cvc", "CVC", ac="cc-csc")
                                      + f'<h2>Order summary</h2><table class="items"><tr><th>Item</th><th>Qty</th>'
                                      f'<th>Amount</th></tr>{items}</table>' + shop.summary_html(t)
                                      + '<button type="submit" id="place">Place order</button></form>'
                                      + (self._ajax_js() if shop.ajax else ""), s)
                if p == "/checkout/cancel":
                    s["in_checkout"] = False
                    if "cancel_places" in shop.bugs and s["cart"] and s["user"]:
                        shop._seq += 1  # (planted: cancelling the payment still records an order)
                        shop.orders.append({"id": f"OS-{shop._seq}", "user": s["user"], "date": "2026-12-03",
                                            "new": False, "lines": [dict(l) for l in s["cart"]], "shipping": "standard",
                                            "totals": shop.totals(s["cart"], s["coupon"], "standard"),
                                            "status": "Pending payment", "refund": None})
                    s["msg"] = "Payment cancelled. Your cart is kept."
                    return self._go("/cart")
                if p == "/checkout/review" and shop.steps:
                    a = s.get("address") or {}
                    if not s["cart"] or not a:
                        return self._go("/checkout")
                    t = shop.totals(s["cart"], s["coupon"], a.get("shipping", "standard"))
                    field = lambda i, label, ac="": (  # noqa: E731
                        f'<p><label for="{i}">{label}</label> <input id="{i}" name="{i}"{"" if "no_validation" in shop.bugs else " required"} autocomplete="{ac}"></p>')
                    return self._page("Checkout: review and pay", f'<p>Deliver to {html.escape(a.get("fullname", ""))}, '
                                      f'{html.escape(a.get("city", ""))} ({SHIPPING[a.get("shipping", "standard")][0]})</p>'
                                      f'<form method="post" action="/order"><input type="hidden" name="token" '
                                      f'value="{s.get("token", "")}"><h2>Payment</h2>'
                                      + field("card", "Card number", "cc-number") + field("expiry", "Expiry (MM/YY)", "cc-exp")
                                      + field("cvc", "CVC", "cc-csc") + "<h2>Order summary</h2>" + shop.summary_html(t)
                                      + '<button type="submit">Place order</button></form>', s)
                if p.startswith("/order/complete/"):
                    o = self._order(s, p.rsplit("/", 1)[1]) or next(
                        (o for o in shop.orders if o["id"] == p.rsplit("/", 1)[1] and o["user"] is None), None)
                    if not o:
                        return self._page("Not found", "<p>No such order.</p>", s, 404)
                    shown = ("X" + o["id"][1:]) if "order_id" in shop.bugs else o["id"]
                    return self._page("Thank you for your order!", f'<p class="confirmation">Your order number is '
                                      f'<strong id="order-number">{shown}</strong>.</p><p>Payment: {o.get("payment", "Paid")}</p>'
                                      + shop.summary_html(o["totals"])
                                      + '<p><a href="/orders">View my orders</a></p>', s)
                if p == "/orders":
                    if not s["user"]:
                        return self._go("/signin")
                    mine = [o for o in shop.orders if o["user"] == s["user"]
                            and not ("history" in shop.bugs and o.get("new"))]
                    rows = "".join(f'<tr class="order-row"><td><a href="/orders/{o["id"]}">{o["id"]}</a></td>'
                                   f'<td>{o["date"]}</td><td>{money(o["totals"]["total"])}</td><td class="status">'
                                   f'{o["status"]}</td></tr>' for o in reversed(mine))
                    return self._page("My orders", '<table class="orders"><tr><th>Order</th><th>Date</th>'
                                      f'<th>Total</th><th>Status</th></tr>{rows}</table>'
                                      if rows else "<p>You have no orders yet.</p>", s)
                if p.startswith("/orders/"):
                    parts = p.split("/")
                    o = self._order(s, parts[2]) if s["user"] else None
                    if not o:
                        return self._page("Not found", "<p>No such order.</p>", s, 404)
                    if len(parts) > 3 and parts[3] == "tracking":
                        steps = {"Processing": "Ordered → Processing", "Shipped": "Ordered → Processing → Shipped",
                                 "Delivered": "Ordered → Processing → Shipped → Delivered"}.get(o["status"], o["status"])
                        return self._page(f"Tracking for order {o['id']}", f'<p class="tracking">Status: {o["status"]}'
                                          f'</p><p>{steps}</p>', s)
                    if len(parts) > 3 and parts[3] == "invoice":
                        return self._page(f"Invoice for order {o['id']}", f'<p>Invoice INV-{o["id"]}</p>'
                                          + "".join(f'<p class="item">{l["name"]} × {l["qty"]}</p>' for l in o["lines"])
                                          + shop.summary_html(o["totals"]), s)
                    status = "Shipped" if "status" in shop.bugs and o["status"] == "Processing" else o["status"]
                    lines = "".join(f'<tr class="order-item"><td>{l["name"]}'
                                    f'{" (" + l["size"] + ")" if shop.after_sales and l["size"] else ""}'
                                    f'{shop.print_html(l)}</td><td class="qty">{l["qty"]}</td>'
                                    f'<td class="price">{money(l["price"])}</td><td>{money(l["price"] * l["qty"])}</td>'
                                    '</tr>' for l in o["lines"])
                    actions = ""
                    if o["status"] == "Processing" or (o["status"] == "Cancelled" and "recancel" in shop.bugs):
                        actions = (f'<form method="post" action="/orders/{o["id"]}/cancel">'
                                   '<button type="submit">Cancel order</button></form>')
                    elif o["status"] == "Delivered":
                        actions = (f'<form method="post" action="/orders/{o["id"]}/return"><label for="reason">'
                                   'Reason for return</label> <select id="reason" name="reason" required><option value="">'
                                   'Choose</option><option>Damaged</option><option>Changed my mind</option></select>'
                                   '<button type="submit">Request return</button></form>')
                    if shop.after_sales and o["status"] in ("Delivered", "Partially returned", "Exchange requested"):
                        actions += shop.after_sales_html(o)
                    refund = (f'<p class="refund">Refund: {money(o["refund"])} (Refunded)</p>'
                              if o.get("refund") is not None else "")
                    return self._page(f"Order {o['id']}", f'<p>Order status: <span class="status">{status}</span></p>'
                                      f'<p>Payment status: {o.get("payment", "Paid")}</p><table class="items"><tr><th>Item</th><th>Qty</th>'
                                      f'<th>Price</th><th>Amount</th></tr>{lines}</table>' + shop.summary_html(o["totals"])
                                      + refund + f'<p><a href="/orders/{o["id"]}/tracking">Track this order</a> '
                                      f'<a href="/orders/{o["id"]}/invoice">View invoice</a></p>' + actions, s)
                return self._page("Not found", "<p>Page not found.</p>", s, 404)

            def do_POST(self):
                s = self._session()
                f = self._form()
                shop.requests.append(("POST", self.path))
                p = urlparse(self.path).path
                if p == "/signin":
                    if f.get("email") == EMAIL and f.get("password") == PASSWORD:
                        s["user"] = EMAIL
                        if "guest_cart_lost" in shop.bugs:
                            s["cart"] = []  # (planted: signing in loses what the visitor put in the cart)
                        return self._go("/shop")
                    s["msg"] = "Wrong email or password."
                    return self._go("/signin")
                if p == "/cart/add":
                    x = next((x for x in PRODUCTS if str(x["id"]) == f.get("id")), None)
                    if not x:
                        return self._go("/shop")
                    if (x["sizes"] and f.get("size") not in x["sizes"]) or ("size_ignored" in shop.bugs and x["sizes"]):
                        s["msg"] = "Please choose a size."
                        return self._go(f"/product/{x['id']}")
                    if "add_ignored" in shop.bugs:  # (planted: the add is accepted, nothing is added)
                        return self._go(f"/product/{x['id']}")
                    size = f.get("size", "")
                    if "variant" in shop.bugs and x["sizes"] and size != x["sizes"][-1]:
                        size = x["sizes"][-1]  # (planted: the cart keeps another size than the one chosen)
                    qty = max(1, int(f.get("qty") or 1))
                    custom = (f.get("custom") or "")[:20] if shop.custom else ""
                    if "custom_cut" in shop.bugs:
                        custom = custom[:8]
                    line = next((l for l in s["cart"] if l["id"] == x["id"] and l["size"] == size
                                 and l.get("custom", "") == custom), None)
                    if line:
                        line["qty"] += qty
                    else:
                        line = {"id": x["id"], "name": x["name"], "price": shop.unit_price(x, size), "size": size,
                                "qty": qty}
                        if custom:
                            line["custom"] = custom
                        s["cart"].append(line)
                    s["msg"] = ""
                    if shop.cap(line):
                        s["msg"] = f"Only {shop.stock[x['id']]} left in stock."
                    return self._go("/cart")
                if p == "/cart/update":
                    n = int(f.get("n") or -1)
                    if 0 <= n < len(s["cart"]):
                        s["cart"][n]["qty"] = max(1, int(f.get("qty") or 1))
                        if shop.cap(s["cart"][n]):
                            s["msg"] = f"Only {shop.stock[s['cart'][n]['id']]} left in stock."
                    return self._go("/cart")
                if p == "/cart/remove":
                    n = int(f.get("n") or -1)
                    if 0 <= n < len(s["cart"]):
                        s["stale"] = s["cart"][n]["qty"]
                        s["cart"].pop(n)
                    return self._go("/cart")
                if p == "/wishlist/add":
                    x = next((x for x in PRODUCTS if str(x["id"]) == f.get("id")), None)
                    if not x:
                        return self._go("/shop")
                    size = f.get("size", "")
                    if x["sizes"] and size not in x["sizes"]:
                        s["msg"] = "Please choose a size."
                        return self._go(f"/product/{x['id']}")
                    if any(w["id"] == x["id"] and w["size"] == size for w in s["wish"]) and "wish_dup" not in shop.bugs:
                        s["msg"] = "This item is already in your wishlist."
                    else:
                        s["wish"].append({"id": x["id"], "name": x["name"], "price": x["price"], "size": size})
                    return self._go("/wishlist")
                if p in ("/wishlist/move", "/wishlist/remove"):
                    n = int(f.get("n") or -1)
                    if 0 <= n < len(s["wish"]):
                        if p == "/wishlist/remove" and "wish_remove" in shop.bugs:
                            return self._go("/wishlist")  # (planted: "Remove" leaves the item in the wishlist)
                        w = s["wish"].pop(n)
                        if p == "/wishlist/move" and "wish_move" not in shop.bugs:
                            line = next((l for l in s["cart"] if l["id"] == w["id"] and l["size"] == w["size"]), None)
                            if line:
                                line["qty"] += 1
                            else:
                                s["cart"].append({"id": w["id"], "name": w["name"], "price": w["price"],
                                                  "size": w["size"], "qty": 1})
                            s["msg"] = "Moved to your cart."
                    return self._go("/wishlist")
                if p == "/cart/coupon":
                    shop.coupon_post(s, (f.get("coupon") or "").strip().upper())
                    return self._go("/cart")
                if p in ("/compare/add", "/compare/remove") and shop.compare:
                    items = s.setdefault("compare", [])
                    if p == "/compare/add":
                        x = next((x for x in PRODUCTS if str(x["id"]) == f.get("id")), None)
                        if x and any(c["id"] == x["id"] for c in items) and "compare_dup" not in shop.bugs:
                            s["msg"] = "This product is already in your comparison."
                        elif x:
                            items.append({"id": x["id"], "name": x["name"], "price": x["price"], "sizes": x["sizes"]})
                    else:
                        n = int(f.get("n") or -1)
                        if 0 <= n < len(items) and "compare_remove" not in shop.bugs:
                            items.pop(n)
                    return self._go("/compare")
                if p == "/checkout/address" and shop.steps:
                    s["address"] = {k: f.get(k, "") for k in ("fullname", "email", "address", "city", "postal",
                                                              "country", "shipping")}
                    if not all(s["address"][k] for k in ("fullname", "email", "address", "city", "postal", "country")):
                        s["msg"] = "Please fill in your address."
                        return self._go("/checkout")
                    return self._go("/checkout/review")
                if p == "/order" and shop.steps:
                    f = {**(s.get("address") or {}), **f}
                    if CARDS.get("".join(c for c in f.get("card", "") if c.isdigit())) == "declined":
                        s["msg"] = "Your card was declined. No order was placed."
                        return self._go("/checkout/review")
                if p in ("/order", "/api/order"):
                    res = self._place_order(s, f, api=p == "/api/order")
                    if p == "/order":
                        return self._go(res["go"])
                    import json
                    if not res.get("ok"):
                        s["msg"] = ""  # (said in the JSON answer, on the checkout page itself)
                    return self._send(200, json.dumps({"ok": bool(res.get("ok")), "redirect": res["go"],
                                                       "message": res.get("message") or ""}), "application/json")
                if p.startswith("/orders/") and s["user"]:
                    parts = p.split("/")
                    o = self._order(s, parts[2])
                    if o and parts[-1] == "cancel" and o["status"] == "Processing":
                        for line in o["lines"]:  # (a cancelled order's units are back in stock)
                            if line["id"] in shop.stock and "stock_not_restored" not in shop.bugs:
                                shop.stock[line["id"]] += line["qty"]
                        o["status"] = "Cancelled"
                        o["refund"] = o["totals"]["total"] - (Decimal("1") if "refund" in shop.bugs else 0)
                    elif o and parts[-1] == "cancel" and o["status"] == "Cancelled" and "recancel" in shop.bugs:
                        o["refund"] += o["totals"]["total"]  # (planted: a cancelled order is refunded again)
                    elif o and parts[-1] in ("return-item", "exchange") and shop.after_sales:
                        shop.after_sales_post(o, parts[-1], f)
                    elif o and parts[-1] == "return" and o["status"] == "Delivered" and f.get("reason"):
                        o["status"] = "Return requested"
                        o["refund"] = o["totals"]["total"] - (Decimal("1") if "refund" in shop.bugs else 0)
                    return self._go(f"/orders/{parts[2]}")
                return self._go("/")

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        return self

    def stop(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()


if __name__ == "__main__":
    args = sys.argv[1:]
    bugs = next((a.split("=", 1)[1].split(",") for a in args if a.startswith("bug=")), [])
    shop = OrderShop(deliver="deliver" in args, bugs=bugs).start(int(args[0]) if args and args[0].isdigit() else 8768)
    print("OrderShop on", shop.url)
    threading.Event().wait()
