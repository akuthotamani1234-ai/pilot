"""The generic checkout and order-lifecycle journey (test_order_journey.py) - no website is named anywhere here.

One test, one browser session, a structured WorkflowContext (backend/workflow_context.py) carried from page to page:

  product list -> product (name, price, option) -> cart (line, quantity, unit price, line total, subtotal; quantity
  + 1; an owner-given test coupon) -> checkout (shipping method and its charge, address fields, order summary:
  subtotal - discount + shipping + tax = total) -> [authorized only] sandbox payment: a declined test card must NOT
  place an order, the succeeding test card does -> confirmation (its order number, total, payment status) ->
  order history (THAT order is listed, with the same total) -> its details (items, quantity, price, every amount,
  order and payment status consistent with the history) -> tracking / invoice when offered -> [authorized only]
  cancel or return THAT order and check its status and refunded amount.

What decides how far it goes (never the website's name):
  QA_CHECKOUT_FLOW  form (default)  the checkout is filled and checked up to the order button, which is NOT pressed
                    demo / sandbox  staging + ALLOW_ACTIONS=pay + TEST_PAYMENT=1 (+ a declared payment sandbox): the
                                    test order is placed with official test instruments only, then followed through
  Cancelling / returning is done only for the order THIS test placed (conftest: _own_order_action); deleting,
  logging out and live payment pages stay protected in every mode.
A step a website does not offer is written down (_note: 'not offered here'), never counted as passed; a value that
disagrees fails the test - self-healing may repair a locator, never one of these comparisons (healing.py keeps every
assert of a journey).
"""
from __future__ import annotations

from pprint import pformat

from .workflow_context import SOURCE as CONTEXT_SOURCE

ORDER_FILE = "test_order_journey.py"

ORDER_HELPERS = CONTEXT_SOURCE + r'''

# this run's order settings, from the conftest (mode, sandbox test cards, test coupon, declared tax rule) - a generated
# test reads no environment itself
SETTINGS = pytest.qa_order_settings() if hasattr(pytest, 'qa_order_settings') else {}
CHECKOUT_MODE = (SETTINGS.get('mode') or 'form').lower()
CHECKOUT_CTL = _re.compile(r'^\s*(proceed to |go to |continue to )?check\s*-?\s*out\b', _re.I)
PLACE_CTL = _re.compile(r'^\s*(place (my |the |your )?order|complete (my |the )?(order|purchase)|confirm (the )?(order|'
                        r'purchase)|submit order|pay( now)?|buy now|finish)\s*[.!]?\s*$', _re.I)
DONE_RX = _re.compile(r'thank(s| you)|order (has been |was )?(placed|confirmed|received|complete)|order confirmation|'
                      r'your order number', _re.I)
NEXT_CTL = _re.compile(r'^\s*(continue|next|proceed)( to (shipping|delivery|payment|review|summary|checkout))?\s*[>›»]?\s*$',
                      _re.I)
ORDERS_LINK = _re.compile(r'^\s*(my orders|orders|order history|my order history|purchase history|your orders)\s*$', _re.I)
CANCEL_CTL = _re.compile(r'^\s*cancel( this| my| the)? order\s*$', _re.I)
RETURN_CTL = _re.compile(r'^\s*(request (a )?return|return (this |my |the )?(items?|order)|start (a )?return)\s*$', _re.I)
COUPON_BOX = 'input[name*=coupon i], input[id*=coupon i], input[placeholder*=coupon i], input[name*=promo i], ' \
             'input[id*=promo i], input[placeholder*=promo i], input[name*=voucher i], input[aria-label*=coupon i]'
FIELD_JS = """e => [e.getAttribute('autocomplete'), e.name, e.id, e.getAttribute('placeholder'),
  e.getAttribute('aria-label'), (e.labels && e.labels[0] && e.labels[0].innerText) || ''].join(' ').toLowerCase()"""
FIELD_VALUES = (  # (pattern on autocomplete / name / id / placeholder / label, value) - the first that matches
    (r'cc-?number|card ?number|cardnumber|\bcard\b', 'CARD'),
    (r'cc-?exp|expir|exp(iry)? ?date|mm ?/ ?yy', '12/34'),
    (r'cc-?csc|cvc|cvv|security code|\bcsc\b', '123'),
    (r'e-?mail', 'EMAIL'),
    (r'first ?name|given', 'QA'), (r'last ?name|family|surname', 'Tester'),
    (r'\bname\b|full ?name|cc-name|card ?holder', 'QA Tester'),
    (r'phone|\btel\b|mobile', '5555550100'),
    (r'postal|post ?code|\bzip\b|pin ?code', '94105'),
    (r'city|town|address-level2', 'Testville'),
    (r'state|province|region|county|address-level1', 'CA'),
    (r'address|street|line ?1|house', '1 Test Street'),
)


def _ctx_step(ok, msg):
    """One comparison of the workflow: asserted by the caller, written down when it held."""
    if ok:
        _step_ok(msg)
    return ok


def _text(page):
    try:
        return page.locator('main').first.inner_text() if page.locator('main').count() else page.locator('body').inner_text()
    except Exception:
        return page.locator('body').inner_text()


def _control(page, rx, scope=None):
    """The first visible button / link / submit whose own words match rx (None = the page offers none)."""
    scope = scope or page
    for sel in ('button', 'input[type=submit]', 'a', '[role=button]'):
        loc = scope.locator(sel)
        for n in range(min(loc.count(), 60)):
            el = loc.nth(n)
            try:
                said = (el.inner_text() if sel != 'input[type=submit]' else el.get_attribute('value')) or ''
                said = _re.sub(r'^[^\w×✕]+', '', said.strip())  # (an icon before the words: '🗑 Remove')
                if not said:
                    said = (el.get_attribute('aria-label') or el.get_attribute('title') or '').strip()
                if el.is_visible() and rx.search(said):
                    return el
            except Exception:
                continue
    return None


def _sandbox_card(kind):
    """An official TEST card of the declared sandbox ('ok' / 'declined'): never anything else."""
    cards = list(SETTINGS.get('cards') or [])
    named = dict(SETTINGS.get('card_kinds') or {})
    for c in cards:
        if named.get(c, '').startswith('declin' if kind == 'declined' else 'succeed'):
            return c
    return cards[0] if cards and kind == 'ok' else None


def _fill_checkout(page, form, card):
    """Fill every empty visible box of the checkout like a person (test values; a card only when given)."""
    filled = []
    for el in form.locator('input, select, textarea').all():
        try:
            if not el.is_visible() or el.is_disabled():
                continue
            kind = (el.get_attribute('type') or '').lower()
            if kind in ('hidden', 'submit', 'button', 'image', 'reset', 'radio', 'file', 'search'):
                continue
            if kind == 'checkbox':
                if el.get_attribute('required') is not None and not el.is_checked():
                    el.check()
                continue
            said = el.evaluate(FIELD_JS)
            if _re.search(r'coupon|promo|voucher|gift', said):
                continue
            tag = el.evaluate('e => e.tagName.toLowerCase()')
            if tag == 'select':
                if el.input_value():
                    continue
                values = [v for v in el.evaluate("e => [...e.options].filter(o => !o.disabled).map(o => o.value)") if v]
                if values:
                    el.select_option(values[0])
                    filled.append(said.split()[-1] if said.split() else 'a list')
                continue
            if el.input_value():
                continue
            value = next((v for rx, v in FIELD_VALUES if _re.search(rx, said)), None)
            if value == 'CARD':
                if not card:
                    continue  # (no authorized test card: payment details are never typed)
                value = card
            elif value == 'EMAIL':
                user = SETTINGS.get('user') or ''
                value = user if '@' in user else 'qa.buyer@example.test'
            elif value is None:
                if el.get_attribute('required') is None:
                    continue
                value = 'QA test'
            el.fill(value)
            filled.append(said.strip().split()[-1] if said.strip() else 'a box')
        except Exception:
            continue
    return filled


def _shipping_choice(page, form):
    """The shipping methods offered (radios whose label names a charge): choose the LAST one (so its charge must show
    in the total). Returns (label, charge) - (None, None) when the checkout offers no choice."""
    options = []
    for r in form.locator('input[type=radio]').all():
        try:
            label = r.evaluate("e => ((e.labels && e.labels[0] && e.labels[0].innerText) || "
                               "(e.parentElement && e.parentElement.innerText) || '').trim()")
            name = r.get_attribute('name') or ''
            if r.is_visible() and parse_money(label) is not None and not COD_RX.search(label) \
                    and not _re.search(r'pay', name, _re.I):  # (a payment method with a fee is no shipping method)
                options.append((r, label))
        except Exception:
            continue
    if not options:
        return None, None
    radio, label = options[-1]
    if not radio.is_checked():
        _leaving(page)
        radio.check()
        page.wait_for_timeout(800)
        _settle(page)
    return label.split('(')[0].strip()[:60], abs(parse_money(label))


def _checkout_entry(page):
    go = _control(page, CHECKOUT_CTL)
    if go is not None:
        return go
    # A transaction-labelled modal opener can also have application click handlers.
    # Identify its destination without clicking it or exempting it from the action guard.
    candidate = _control(page, PLACE_CTL)
    if candidate is not None:
        target = candidate.get_attribute('data-bs-target') or candidate.get_attribute('data-target')
        if not target and candidate.get_attribute('aria-controls'):
            target = '#' + candidate.get_attribute('aria-controls')
        if target and _re.fullmatch(r'#[A-Za-z][\w-]*', target):
            panel = page.locator(target)
            if panel.count() == 1 and panel.locator('input, select, textarea').count():
                pytest.skip('Blocked: checkout form found behind a protected order control')
    return None


def _checkout_form(page):
    dialogs = page.locator('[role=dialog]:visible, dialog:visible, .modal:visible')
    if dialogs.count() > 1:
        pytest.skip('Inconclusive: multiple visible checkout dialogs')
    panel = dialogs.first if dialogs.count() else None
    place = _control(page, PLACE_CTL, panel)
    if place is None and panel is not None:
        place = _control(page, _re.compile(r'^\s*purchase\s*$', _re.I), panel)
    form = place.locator('xpath=ancestor::form[1]') if place is not None else None
    return place, (panel or (form if form is not None and form.count() else page.locator('body')))


def _rows_with(page, text):
    """The rows naming `text`: table rows / list items / ARIA rows first; a block with 'order' in its class only when
    none - and then the innermost one (a whole order table names every order: its last amount is another order's)."""
    rows = page.locator('tr, li, [role=row]').filter(has_text=text)
    if rows.count():
        return rows
    blocks = page.locator('[class*=order i]').filter(has_text=text)
    return blocks.filter(has_not=page.locator('[class*=order i]').filter(has_text=text))


def _item_row(page, name):
    """An order's item line on its details page: a table row naming it WITHOUT form controls first (a return or
    exchange form next to it also names the item and has a quantity list of its own), else the cart-style line."""
    rows = page.locator('tr').filter(has_text=name).filter(has_not=page.locator('select, input, textarea, button'))
    return rows.first if rows.count() else _cart_row(page, name)


def _line_unit(row):
    """A cart line's unit price: the cell under its 'Price' / 'Unit price' heading, else the line's first amount."""
    try:
        heads = row.locator('xpath=ancestor::table[1]//th').all_inner_texts()
        col = next((n for n, h in enumerate(heads) if _re.fullmatch(r'\s*(unit\s+)?price\s*', h, _re.I)), None)
        cells = row.locator('td, th')
        if col is not None and cells.count() > col:
            cell = cells.nth(col).inner_text()
            value = parse_money(cell)
            if value is None and BARE_AMOUNT.fullmatch(cell):
                value = parse_money(cell.strip() + ' $')
            if value is not None:
                return abs(value)
    except Exception:
        pass
    value = parse_money(row.inner_text())
    return abs(value) if value is not None else None


def _row_status(text):
    m = _re.search(r'\b(' + STATUS_WORDS + r')\b', text or '', _re.I)
    return m.group(1).title() if m else None


FORM_SNAP_JS = """b => { const f = b.form || b.closest('form'); if (!f) return null;
  return {action: f.action, method: (f.getAttribute('method') || 'get').toLowerCase(),
          fields: [...new FormData(f, b.name ? b : undefined)].filter(([k, v]) => typeof v === 'string')}; }"""
RESUBMIT_JS = """s => { const f = document.createElement('form'); f.action = s.action; f.method = s.method;
  for (const [k, v] of s.fields) { const i = document.createElement('input'); i.type = 'hidden'; i.name = k;
    i.value = v; f.appendChild(i); }
  document.body.appendChild(f); f.submit(); }"""
_PLACED = {}  # the order form as it was sent (fields, address) - for the opt-in duplicate-submission check


def _place(page, card, ship_label, what, twice=False):
    """Fill the checkout with this card, keep the chosen shipping method, press the order button (`twice`: a double
    click, as an impatient buyer does - only on a run that allowed duplicate-order checks). An order request sent by
    the page's script (fetch / XHR) is kept in _PLACED['api'] for the replay check."""
    place, form = _checkout_form(page)
    if ship_label:
        _shipping_choice(page, form)
        place, form = _checkout_form(page)
    _fill_checkout(page, form, card)
    try:
        _PLACED['form'] = place.evaluate(FORM_SNAP_JS)
    except Exception:
        _PLACED['form'] = None
    _PLACED['api'] = None

    def sent(req):
        if _PLACED.get('api') is None and req.method == 'POST' and req.resource_type in ('fetch', 'xhr'):
            _PLACED['api'] = {'url': req.url, 'body': req.post_data or '',
                              'type': req.headers.get('content-type') or 'application/json'}
    page.on('request', sent)
    said = _messages(page)
    _leaving(page)
    try:
        if twice:
            place.dblclick(timeout=10000)
        else:
            place.click(timeout=10000)
        page.wait_for_timeout(1500 if twice else 1000)
        _settle(page)
    finally:
        page.remove_listener('request', sent)
    return said


PAY_CANCEL_CTL = _re.compile(r'^\s*(cancel (the |my )?payment|cancel and return( to (the )?(cart|basket|store|shop))?|'
                             r'return to (the )?(cart|basket)|back to (the )?(cart|basket))\s*$', _re.I)


def _back_to_checkout(page, J):
    """The cart, then its checkout control again (after leaving the checkout on purpose)."""
    _open_cart(page, J)
    go = _checkout_entry(page)
    assert go is not None, 'Back in the cart, the checkout control is gone'
    _leaving(page)
    go.click(timeout=10000)
    _settle(page)


def _interrupted_place(page, card, ship_label):
    """The order request is cut by the TEST BROWSER before it reaches the website (a simulated time-out: nothing was
    sent, so no order can exist; the run's conftest does the cutting). Returns the address cut, or None."""
    place, form = _checkout_form(page)
    if ship_label:
        _shipping_choice(page, form)
        place, form = _checkout_form(page)
    _fill_checkout(page, form, card)
    cut = pytest.qa_cut_next_post(page) if hasattr(pytest, 'qa_cut_next_post') else {'stop': lambda: None}
    try:
        _leaving(page)
        place.click(timeout=10000, no_wait_after=True)
        page.wait_for_timeout(1500)
    finally:
        cut['stop']()
    return cut.get('url')


def _order_journey(page, console_errors, J):
    ctx = WorkflowContext()
    placing = CHECKOUT_MODE in ('demo', 'sandbox')
    history0 = _history_ids(page, J.get('orders_url')) if placing else None  # (to count the orders placed)
    page.goto(J['url'])
    _settle(page)
    errors_before = len(console_errors)
    # 1) a product from the list - its name and price as the list shows them
    if J.get('search'):
        box = page.locator(J['search']).first
        box.fill(J['word'])
        _submit_search(page, box)
        page.wait_for_timeout(800)
        _settle(page)
    found = _listed(page, hints=J.get('hints'))
    names = found.get('names') or []
    assert names, 'The product list shows no items'
    pick = next((n for n, x in enumerate(names) if J.get('word') and J['word'].lower() in x.lower()), 0)
    picked = names[pick]
    listed_now, _listed_was = _price_now(page.locator(f'[data-qa-item="{pick}"]').first)  # (never a struck old price)
    ctx.capture('unit_price', listed_now if listed_now is not None else parse_money(found['cards'][pick]),
                'the product list')
    page.locator(f'[data-qa-item="{pick}"]').first.click(timeout=10000)
    _settle(page)
    shown = _product_name(page, picked)
    assert _same_name(picked, shown), f"'{picked}' was clicked, its page shows '{shown}'"
    ctx.capture('product', shown, 'the product page')
    ctx.capture('product_ref', _key(page.url), 'the product page')
    if ctx.get('unit_price') is None:
        ctx.capture('unit_price', parse_money(_text(page)), 'the product page')
    chosen = _choose_options(page, J['add'])
    if chosen:
        ctx.capture('variant', ', '.join(chosen), 'the product page')
    _step_ok(f"product '{shown}' at {ctx.get('unit_price')}" + (f" ({', '.join(chosen)})" if chosen else ''))
    _options_ready(page, J['add'], f"'{shown}'")
    said = _messages(page)
    page.locator(J['add']).first.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    _add_refused(page, said, f"Adding '{shown}' to the cart")
    _judge(page, said, f"Adding '{shown}' to the cart", J.get('guest'))
    # 2) the cart: its line, quantity + 1, the line total and the subtotal follow
    _leaving(page)
    if J.get('cart_url'):
        page.goto(J['cart_url'])
    else:
        page.locator(J['cart']).first.click(timeout=10000)
    _arrived(page)
    _settle(page)
    row = _cart_row(page, shown[:40])
    assert row is not None, f"The cart does not list '{shown}' after adding it"
    unit = _line_unit(row)
    if unit is None or ctx.get('unit_price') is None:
        _inconclusive('Product and cart unit prices could not both be read for comparison')
        return ctx
    ok, msg = ctx.compare('unit_price', unit, 'the cart line')
    assert _ctx_step(ok, msg), msg
    if chosen:  # the variant it was added with: a cart line showing ANOTHER value of that option is wrong
        same, why = _variant_shown(row.inner_text(), chosen)
        assert _ctx_step(same, why or f"the cart line keeps {', '.join(chosen)}"), why
    prior_qty = _line_qty(row)
    increased = _one_more(row)
    if increased:
        page.wait_for_timeout(800)
        _settle(page)
        row = _cart_row(page, shown[:40])
    qty = _line_qty(row) if row is not None else None
    if qty is None:
        _inconclusive(f"The cart exposes no readable quantity for '{shown}'")
        return ctx
    if increased:
        if prior_qty is None:
            _inconclusive('Starting quantity unavailable for the increment comparison')
            return ctx
        assert qty == prior_qty + 1, f"Expected quantity {prior_qty + 1} after increment, got {qty}"
    ctx.capture('quantity', _D(str(qty)), 'the cart')
    line_total = _line_total(row)
    if line_total is not None:
        want = ctx.get('unit_price') * ctx.get('quantity')
        assert _ctx_step(same_money(_D(str(line_total)), want),
                         f"cart line total {line_total} = {ctx.get('quantity')} x {ctx.get('unit_price')}"), (
            f"The cart line total of '{shown}' is {line_total}, {ctx.get('quantity')} x {ctx.get('unit_price')} = {want}")
    cart = amounts(_text(page))
    lines = [_line_total(page.locator(ROW).filter(has=page.locator(QTY_BOX)).nth(n))
             for n in range(page.locator(ROW).filter(has=page.locator(QTY_BOX)).count())]
    lines = [x for x in lines if x is not None]
    if cart.get('subtotal') is not None and lines:
        want = sum((_D(str(x)) for x in lines), _D(0))
        assert _ctx_step(same_money(cart['subtotal'], want), f"cart subtotal {cart['subtotal']} = the sum of its lines"), (
            f"The cart subtotal is {cart['subtotal']}, the sum of its line totals is {want}")
    ctx.capture('cart_subtotal', cart.get('subtotal'), 'the cart')
    # 3) a test coupon the owner gave for this run (never guessed)
    code = SETTINGS.get('coupon') or ''
    box = page.locator(COUPON_BOX)
    if code and box.count() and box.first.is_visible():
        box.first.fill(code)
        apply = _control(page, _re.compile(r'^\s*(apply|redeem|use)( coupon| code| promo)?\s*$', _re.I),
                         box.first.locator('xpath=ancestor::form[1]') if box.first.locator('xpath=ancestor::form[1]').count() else None)
        assert apply is not None, 'The coupon box has no Apply button'
        apply.click(timeout=5000)
        page.wait_for_timeout(800)
        _settle(page)
        after = amounts(_text(page))
        assert after.get('discount'), f"Applying the test coupon '{code}' shows no discount: {after}"
        ctx.capture('discount', after['discount'], 'the cart after the coupon')
        _step_ok(f"the test coupon gave a discount of {after['discount']}")
    elif box.count():
        _note('the cart has a coupon box, but no test coupon was given for this run (TEST_COUPON): not tested')
    # 4) the checkout: shipping method, address, order summary arithmetic
    go = _checkout_entry(page)
    if go is None:
        _inconclusive('No checkout entry was identified')
        _no_new_errors(console_errors, errors_before, 'The order journey')
        return ctx
    _leaving(page)
    go.click(timeout=10000)
    _arrived(page)
    _settle(page)
    if _logged_out(page):
        _note('the checkout asks to sign in: a guest checkout is not offered here')
        return ctx
    ship_label = None
    for _step in range(5):  # a checkout of several steps: address -> Continue -> shipping -> Continue -> review
        place, form = _checkout_form(page)
        scope = form if place is not None else page.locator('body')
        label, cost = _shipping_choice(page, scope)
        if label:
            ship_label = label
            ctx.capture('shipping', cost, f"the shipping method '{label}'")
            _step_ok(f"shipping method '{label}' costs {cost}")
            place, form = _checkout_form(page)
            scope = form if place is not None else page.locator('body')
        filled = _fill_checkout(page, scope, None)
        if filled:
            _step_ok('the checkout boxes accept normal values: ' + ', '.join(filled[:8]))
        if place is not None:
            break
        nxt = _control(page, NEXT_CTL)
        if nxt is None:
            break
        said = _messages(page)
        _leaving(page)
        nxt.click(timeout=10000)
        _arrived(page)
        _settle(page)
        _judge(page, said, 'Continuing the checkout', J.get('guest'))  # (a refused step: its message fails it)
    assert place is not None, 'The checkout shows no order button (Place order / Pay / Complete purchase / Finish)'
    summary = amounts(_text(page))
    for key in ('subtotal', 'discount', 'shipping', 'tax', 'total'):
        if summary.get(key) is not None:
            if key == 'subtotal' and ctx.get('cart_subtotal') is not None:
                ok, msg = ctx.compare('cart_subtotal', summary[key], 'the checkout summary')
                assert _ctx_step(ok, msg), msg
            elif key in ('shipping', 'discount') and ctx.get(key) is not None:
                ok, msg = ctx.compare(key, summary[key], 'the checkout summary')
                assert _ctx_step(ok, msg), msg
            ctx.capture(key, summary[key], 'the checkout summary')
    ok, msg, _want = ctx.arithmetic(summary, 'the checkout summary')
    if ok is None:
        _note(msg)
    else:
        assert _ctx_step(ok, msg), msg
    rate = SETTINGS.get('tax_rate') or ''  # (the owner's declared tax rate: without it only the arithmetic holds)
    if rate and summary.get('tax') is not None and summary.get('subtotal') is not None:
        base = summary['subtotal'] - summary.get('discount', _D(0)) + (
            summary.get('shipping', _D(0)) if SETTINGS.get('tax_on_shipping') else _D(0))
        want = (base * _D(rate)).quantize(CENT, rounding='ROUND_HALF_UP')
        assert _ctx_step(same_money(want, summary['tax']), f'tax {summary["tax"]} = {rate} x {base}'), (
            f"The tax is {summary['tax']}, the declared rate {rate} of {base} is {want}")
    elif summary.get('tax') is not None:
        _note('no tax rate was declared for this run (TEST_TAX_RATE): the tax amount itself was not checked, only '
              'that the total adds up')
    if CHECKOUT_MODE not in ('demo', 'sandbox'):
        expect(place, 'the order button should be shown').to_be_visible()
        _note('placing the test order was not authorized for this run (staging + ALLOW_ACTIONS=pay + TEST_PAYMENT=1 '
              '+ a payment sandbox): the checkout was checked up to the order button')
        _no_new_errors(console_errors, errors_before, 'The checkout journey')
        return ctx
    # 5) sandbox payment: a declined test card places no order; the succeeding one does
    has_card = bool(form.locator('input[autocomplete*=cc-number], input[name*=card i], input[id*=card i]').count())
    declined = _sandbox_card('declined') if has_card else None
    if declined:
        _place(page, declined, ship_label, 'declined')
        text = _text(page)
        assert not (DONE_RX.search(text) and order_id(text)), 'A DECLINED sandbox card placed an order: ' + text[:200]
        assert _re.search(r'declin|fail|not (be )?(processed|authori[sz]ed)|unsuccessful|error', text, _re.I), (
            'The declined sandbox card gave no message that the payment failed')
        _step_ok('the declined sandbox card placed no order and the payment failure was shown')
    elif has_card:
        _note('the payment sandbox names no declining test card: payment failure was not tested')
    card = _sandbox_card('ok') if has_card else None
    assert card or not has_card, 'The checkout asks for a card, but no sandbox test card is authorized for this run'
    # 5b) the payment cancelled by the buyer: no order, the cart is kept (when the checkout offers it)
    cancel = _control(page, PAY_CANCEL_CTL)
    if cancel is not None:
        _leaving(page)
        cancel.click(timeout=10000)
        _settle(page)
        if history0 is not None:
            new = _new_orders(history0, _history_ids(page, J.get('orders_url')) or [])
            assert not new, f'Cancelling the payment created order(s) {new}'
        _open_cart(page, J)
        assert _cart_row(page, shown[:40]) is not None, f"After cancelling the payment the cart no longer lists '{shown}'"
        _step_ok('cancelling the payment placed no order and kept the cart')
        _back_to_checkout(page, J)
    # 5c) the order request cut before it reached the website (a simulated time-out), then sent again: the buyer can
    # retry and exactly ONE order results (checked with the order history below) - opt-in, like the replay
    if SETTINGS.get('duplicate_submit'):
        mark = len(console_errors)
        cut = _interrupted_place(page, card, ship_label)
        # (the failed request the test itself cut is no website error; every other message still counts)
        console_errors[mark:] = [e for e in console_errors[mark:] if 'ERR_TIMED_OUT' not in e]
        if cut is None:
            _note('pressing the order button sent nothing the test browser could cut: the time-out was not simulated')
        else:
            if page.url.startswith(('chrome-error:', 'about:')) or _checkout_form(page)[0] is None:
                page.go_back()
                _settle(page)
            if _checkout_form(page)[0] is None:
                _back_to_checkout(page, J)
            place, form = _checkout_form(page)
            assert place is not None, 'After the interrupted payment the checkout cannot be reached again to retry'
            assert place.is_enabled(), ('After the interrupted payment the order button stays disabled: the buyer '
                                        'cannot retry the order')
            _step_ok('after a payment request that timed out (simulated) the order button works again (retry)')
    _place(page, card, ship_label, 'ok', twice=bool(SETTINGS.get('duplicate_submit')))
    sent = _PLACED.get('form')
    text = _text(page)
    assert DONE_RX.search(text), 'After placing the test order no confirmation is shown: ' + text[:300]
    oid = order_id(text)
    confirm = amounts(text)
    if confirm.get('total') is not None:
        ok, msg = ctx.compare('total', confirm['total'], 'the confirmation')
        assert _ctx_step(ok, msg), msg
    if not oid:  # (a demo shop may confirm without a number: nothing to find again in an order history)
        _step_ok('the test order was placed and confirmed')
        _note('the confirmation shows no order number: the order history, details and cancellation could not be '
              'followed for this order')
        _no_new_errors(console_errors, errors_before, 'The order journey')
        return ctx
    pytest.qa_own_order(oid)  # (this test placed it: only this order may be cancelled / returned)
    ctx.capture('order_id', oid, 'the confirmation')
    _step_ok(f'the test order was placed: order number {oid}')
    pay = statuses(text).get('payment')
    if pay:
        ctx.capture('payment_status', pay, 'the confirmation')
        assert _re.search(r'paid|captured|complete|success|authori', pay, _re.I), f'The confirmation says payment: {pay}'
    # 6) the order history lists THIS order, with the same total
    link = _control(page, ORDERS_LINK)
    if link is None and J.get('orders_url'):
        page.goto(J['orders_url'])
    elif link is not None:
        link.click(timeout=10000)
    else:
        _note('no order history link was found after the order: order history was not tested')
        return ctx
    _settle(page)
    assert not _logged_out(page), 'The order history asks to sign in again'
    rows = _rows_with(page, oid)
    assert rows.count(), f"The order history does not list order {oid}"
    if history0 is not None:
        new = _new_orders(history0, _history_ids(page, page.url) or [])
        assert new.count(oid) <= 1, f'The order history lists order {oid} {new.count(oid)} times'
        for extra in new:
            pytest.qa_own_order(extra)
        assert new == [oid], (f'One checkout should place ONE order; the order history shows new order(s) {new}'
                              + (' (duplicate order)' if len(new) > 1 else ''))
        _step_ok(f'exactly one new order ({oid}) appeared in the order history'
                 + (' after a double click on the order button' if SETTINGS.get('duplicate_submit') else ''))
        api = _PLACED.get('api')
        if SETTINGS.get('duplicate_submit') and api:
            # (the order was sent by the page's script: the SAME request - every byte as it was sent - once more, with
            # this browser's cookies, as a retrying script or a resent API call would)
            status = pytest.qa_replay_order(page, api) if hasattr(pytest, 'qa_replay_order') else None
            assert status is not None, 'The order request could not be sent again (not allowed for this website)'
            again = _new_orders(history0, _history_ids(page, J.get('orders_url') or page.url) or [])
            for extra in again:
                pytest.qa_own_order(extra)
            assert again == [oid], (f'Sending the same order request again (the API) placed another order: the history '
                                    f'now shows {again} (duplicate order)')
            _step_ok('sending the same order request to the API again placed no second order')
        elif SETTINGS.get('duplicate_submit') and sent:
            # (the owner allowed it for this run: the SAME order form - every value as it was sent - submitted once
            # more from the browser, as a double click or a resubmit after 'Back' would)
            _leaving(page)
            page.evaluate(RESUBMIT_JS, sent)
            page.wait_for_timeout(1000)
            _settle(page)
            again = _new_orders(history0, _history_ids(page, J.get('orders_url') or page.url) or [])
            for extra in again:
                pytest.qa_own_order(extra)
            assert again == [oid], (f'Submitting the same checkout again placed another order: the history now shows '
                                    f'{again} (duplicate order)')
            _step_ok('submitting the same checkout again placed no second order')
        elif SETTINGS.get('duplicate_submit'):
            _note('the order is not sent by a form: duplicate submission was not tested')
        rows = _rows_with(page, oid)
    row_text = rows.first.inner_text()
    row_total = parse_money(row_text, last=True)
    ok, msg = ctx.compare('total', row_total, 'the order history')
    assert _ctx_step(ok, msg), msg
    ctx.capture('history_status', _row_status(row_text), 'the order history')
    # 7) its details: the same items, quantity, price, amounts and a consistent status
    open_it = rows.first.locator('a').filter(has_text=oid)
    (open_it if open_it.count() else rows.first.locator('a')).first.click(timeout=10000)
    _settle(page)
    detail = _text(page)
    assert oid in detail, f'The order details page does not show order number {oid}'
    assert shown.lower() in detail.lower(), f"The details of order {oid} do not list '{shown}'"
    item = _item_row(page, shown[:40])
    if item is not None and _line_qty(item) is not None:
        ok, msg = ctx.compare('quantity', _D(str(int(_line_qty(item)))), 'the order details')
        assert _ctx_step(ok, msg), msg
    got = amounts(detail)
    for key in ('subtotal', 'discount', 'shipping', 'tax', 'total'):
        if ctx.get(key) is not None and got.get(key) is not None:
            ok, msg = ctx.compare(key, got[key], 'the order details')
            assert _ctx_step(ok, msg), msg
    state = statuses(detail)
    if state.get('order') and ctx.get('history_status'):
        ok, msg = ctx.compare('history_status', state['order'], 'the order details (order status)')
        assert _ctx_step(ok, msg), msg
    if state.get('payment') and ctx.get('payment_status'):
        ok, msg = ctx.compare('payment_status', state['payment'], 'the order details (payment status)')
        assert _ctx_step(ok, msg), msg
    details_url = page.url
    # 8) tracking and invoice, when the order offers them
    for rx, what in ((_re.compile(r'\btrack', _re.I), 'tracking'), (_re.compile(r'invoice|receipt', _re.I), 'invoice')):
        sub = _control(page, rx)
        if sub is None:
            _note(f'the order offers no {what} page: not applicable here')
            continue
        sub.click(timeout=10000)
        _settle(page)
        body = _text(page)
        assert oid in body, f'The {what} page does not name order {oid}'
        if what == 'invoice':
            inv = amounts(body)
            assert inv.get('total') is not None, 'The invoice shows no total'
            ok, msg = ctx.compare('total', inv['total'], 'the invoice')
            assert _ctx_step(ok, msg), msg
        else:
            st = statuses(body).get('order') or _row_status(body)
            if st and ctx.get('history_status'):
                ok, msg = ctx.compare('history_status', st, 'the tracking page')
                assert _ctx_step(ok, msg), msg
        page.goto(details_url)
        _settle(page)
    # 9) cancel or return THIS test order, when the website offers it: status and refunded amount
    act = _control(page, CANCEL_CTL) or _control(page, RETURN_CTL)
    if act is None:
        _note(f"order {oid} offers no cancellation or return in status '{ctx.get('history_status')}': not tested")
    else:
        cancelling = bool(CANCEL_CTL.search((act.inner_text() or '').strip()))
        scope = act.locator('xpath=ancestor::form[1]')
        if scope.count():
            _fill_checkout(page, scope, None)  # (a return's reason list / text)
        act.click(timeout=10000)
        page.wait_for_timeout(800)
        _settle(page)
        after = _text(page)
        new = statuses(after).get('order') or _row_status(after)
        want = r'cancell?ed|refunded' if cancelling else r'return|refund'
        assert new and _re.search(want, new, _re.I), (
            f"After {'cancelling' if cancelling else 'requesting a return of'} order {oid} its status is {new!r}")
        _step_ok(f"order {oid} is now '{new}'")
        refund = amounts(after).get('refund')
        if refund is not None:
            ok, msg = ctx.compare('total', refund, 'the refunded amount')
            assert _ctx_step(ok, msg), msg
        else:
            _note('no refunded amount is shown after the cancellation / return: refund not verified')
        if cancelling:
            _no_second_cancel(page, oid, new, refund)
    print('[qa-context] ' + ctx.as_json())
    _no_new_errors(console_errors, errors_before, 'The order journey')
    return ctx


def _no_second_cancel(page, oid, status, refund):
    """State transition check (an invalid transition): a cancelled order is a final state. Cancelling it again
    must be impossible - no control offered - or refused: the status stays and no second refund is booked."""
    again = _control(page, CANCEL_CTL)
    if again is None:
        _step_ok(f'cancelled order {oid} offers no second cancellation (Cancelled is a final state)')
        return
    again.click(timeout=10000)
    page.wait_for_timeout(800)
    _settle(page)
    after = _text(page)
    st = statuses(after).get('order') or _row_status(after)
    assert st and _re.search(r'cancell?ed|refunded', st, _re.I), (
        f"Invalid state transition: cancelling the already cancelled order {oid} again changed its status to {st!r}")
    again_refund = amounts(after).get('refund')
    assert refund is None or again_refund is None or same_money(again_refund, refund), (
        f"Invalid state transition: cancelling the already cancelled order {oid} again changed its refund from "
        f"{refund} to {again_refund} (a second refund)")
    _step_ok(f'cancelling the cancelled order {oid} again was offered but changed nothing (status {st!r})')


# ------------------------------------------------------------------ shared steps of the other shop journeys
STRUCK = ('del, s, strike, [class*=was i], [class*=old-price i], [class*=original i], [class*=regular-price i], '
          '[class*=compare i], [class*=strike i], [style*=line-through]')
NOW_PRICE_JS = """(e, struck) => { let n = e; for (let k = 0; k < 4 && n.parentElement; k++) {
    if (/\\d/.test(n.innerText || '') && n.querySelector('*') && /[$€£¥₹]|\\d[.,]\\d\\d/.test(n.innerText)) break;
    n = n.parentElement; }
  const c = n.cloneNode(true); const was = [...c.querySelectorAll(struck)].map(x => x.innerText);
  c.querySelectorAll(struck).forEach(x => x.remove());
  return [c.innerText || c.textContent || '', was.join(' | ')]; }"""
OFF_RX = _re.compile(r'(?:-\s*|save\s+|)(\d{1,2}(?:[.,]\d)?)\s*%\s*(?:off)?', _re.I)
EMPTY_RX = _re.compile(r'(cart|basket|bag|trolley) is (currently )?empty|no (items|products) in (your|the) (cart|basket|bag)|'
                       r'nothing in (your|the) (cart|basket|bag)|empty (cart|basket|bag)|wish ?list is empty', _re.I)
REMOVE_CTL = _re.compile(r'^\s*(remove|delete|×|✕|x)(\s+(item|from (my )?(cart|basket|bag|wish ?list|favou?rites)))?\s*$', _re.I)
MOVE_CTL = _re.compile(r'^\s*(move|add) to (cart|basket|bag)\s*$', _re.I)
WISH_LINK = _re.compile(r'^\s*(my )?(wish ?list|favou?rites|saved items)\b', _re.I)
ID_LINK = _re.compile(r'^#?\s*(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{2,30}$', _re.I)


def _price_now(loc):
    """(current price, struck 'was' price) of a product card / page: an old price struck through is never the price."""
    try:
        now, was = loc.evaluate(NOW_PRICE_JS, STRUCK)
    except Exception:
        return None, None
    return parse_money(now), parse_money(was)


def _count_in(loc):
    """The number a badge / menu link shows ('Cart (3)', 'Wishlist 2'): None when it shows none."""
    try:
        m = _re.search(r'\d+', loc.inner_text() or '')
    except Exception:
        return None
    return int(m.group(0)) if m else None


def _open_product(page, J, prefer=None, avoid=''):
    """Open a product from the list (the one whose card matches `prefer`, else the search word's, else the first -
    never one whose name is in `avoid`, e.g. already in the wishlist): (its name, its current price, its struck price)."""
    page.goto(J['url'])
    _settle(page)
    if J.get('guest') and _logged_out(page):  # (a visitor's journey on a shop whose product list needs an account)
        pytest.skip('not testable as a visitor: the product list needs an account')
    if J.get('search') and prefer is None and not avoid:
        box = page.locator(J['search']).first
        box.fill(J['word'])
        _submit_search(page, box)
        page.wait_for_timeout(800)
        _settle(page)
    found = _listed(page, hints=J.get('hints'))
    names = found.get('names') or []
    assert names, 'The product list shows no items'
    pick = 0
    if prefer is not None:
        pick = prefer
    elif avoid:  # (one text, or several in order of preference: the first one that leaves a product wins)
        free = []
        for text in ([avoid] if isinstance(avoid, str) else avoid):
            free = [n for n, x in enumerate(names) if x.strip() and x.strip().lower()[:40] not in text.lower()]
            if free:
                break
        if not free:
            pytest.skip('not testable here: every listed product is already in the wishlist')
        pick = free[0]
    elif J.get('word'):
        pick = next((n for n, x in enumerate(names) if J['word'].lower() in x.lower()), 0)
    item = page.locator(f'[data-qa-item="{pick}"]').first
    now, was = _price_now(item)
    if now is None:
        now = parse_money(found['cards'][pick])
    item.click(timeout=10000)
    _settle(page)
    shown = _product_name(page, names[pick])
    assert _same_name(names[pick], shown), f"'{names[pick]}' was clicked, its page shows '{shown}'"
    return shown, now, was


def _add_current(page, J, shown):
    """Choose its options (size, colour ...) and add it; a refused add fails with the website's words."""
    chosen = _choose_options(page, J['add'])
    _options_ready(page, J['add'], f"'{shown}'")
    said = _messages(page)
    page.locator(J['add']).first.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    _add_refused(page, said, f"Adding '{shown}' to the cart")
    _judge(page, said, f"Adding '{shown}' to the cart", J.get('guest'))
    return chosen


def _open_cart(page, J):
    _leaving(page)
    if J.get('cart_url'):
        page.goto(J['cart_url'])
    else:
        page.locator(J['cart']).first.click(timeout=10000)
    _arrived(page)
    _settle(page)


def _remove_line(page, J, name):
    """Take the line of `name` out of the cart again (the line this journey added)."""
    row = _cart_row(page, name[:40])
    if row is None:
        return False
    ctl = _control(page, REMOVE_CTL, row)
    if ctl is None:
        return False
    _leaving(page)
    ctl.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    return True


def _history_ids(page, url):
    """The order numbers an order history lists (each link whose words are an order number), in page order."""
    if not url:
        return None
    page.goto(url)
    _settle(page)
    if _logged_out(page):
        return None
    ids = []
    for a in page.locator('main a, table a, [role=row] a, li a').all()[:400]:
        try:
            t = (a.inner_text() or '').strip().lstrip('#').strip()
            if ID_LINK.fullmatch(t) and not _re.fullmatch(r'(19|20)\d{2}', t):
                ids.append(t)
        except Exception:
            continue
    return ids


def _new_orders(before, after):
    """The order numbers that appeared (a number listed twice counts twice)."""
    left = list(before)
    out = []
    for x in after:
        if x in left:
            left.remove(x)
        else:
            out.append(x)
    return out


# ------------------------------------------------------------------ empty cart
def _empty_cart_journey(page, console_errors, J):
    """Add one product, remove that line again: the cart then says it is empty, shows no total (or 0), its badge 0,
    and offers no way to check out an empty cart. As a visitor (pytest.mark.guest): a fresh cart nobody else uses -
    the test account's cart is never emptied."""
    errors_before = len(console_errors)
    _open_cart(page, J)
    if _logged_out(page):
        pytest.skip("not testable as a visitor: the cart needs an account (the test account's cart is never emptied)")
    if page.locator(ROW).filter(has=page.locator(QTY_BOX)).count() and not EMPTY_RX.search(_text(page)):
        pytest.skip("not testable here: the cart already holds items this test did not add - emptying it would "
                    'remove them')
    _empty_cart_steps(page, J)
    _no_new_errors(console_errors, errors_before, 'The empty cart journey')


def _empty_cart_steps(page, J):
    shown, _now, _was = _open_product(page, J)
    _add_current(page, J, shown)
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    assert row is not None, f"The cart does not list '{shown}' after adding it"
    badge = page.locator(J['cart']).first
    if _count_in(badge) is not None:
        assert _count_in(badge) >= 1, f"The cart badge shows {_count_in(badge)} with '{shown}' in the cart"
    if not _remove_line(page, J, shown):  # (an unsupported control, not a defect)
        pytest.skip(f"not testable here: the cart line of '{shown}' offers no Remove control")
    text = _text(page)
    assert _cart_row(page, shown[:40]) is None, f"After removing it, the cart still lists '{shown}'"
    assert EMPTY_RX.search(text), "After removing its last line the cart does not say it is empty: " + text[:200]
    _step_ok('the cart says it is empty after its last line was removed')
    total = amounts(text).get('total') or amounts(text).get('subtotal')
    assert total is None or total == 0, f"The empty cart still shows a total of {total}"
    n = _count_in(page.locator(J['cart']).first)
    assert n in (None, 0), f"The cart badge still shows {n} for an empty cart"
    if n is not None:
        _step_ok('the cart badge shows 0')
    go = _checkout_entry(page)
    if go is not None and go.is_enabled():
        _leaving(page)
        go.click(timeout=10000)
        _arrived(page)
        _settle(page)
        place, _form = _checkout_form(page)
        assert place is None, 'An EMPTY cart can be checked out: the checkout shows its order button'
        _step_ok('checkout is not offered for an empty cart (it does not open the order form)')
    else:
        _step_ok('the empty cart offers no checkout')


# ------------------------------------------------------------------ leaving the checkout
def _abandon_journey(page, console_errors, J):
    """Add a product, open the checkout, leave it for another page, come back to the cart: the cart still holds the
    line (same quantity) and NO order was created by leaving."""
    errors_before = len(console_errors)
    before = _history_ids(page, J.get('orders_url'))
    _open_cart(page, J)
    in_cart = _text(page).lower()  # (a line that was there before is not removed afterwards: it is not this test's)
    shown, _now, _was = _open_product(page, J)
    _add_current(page, J, shown)
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    assert row is not None, f"The cart does not list '{shown}' after adding it"
    qty = _line_qty(row)
    go = _checkout_entry(page)
    if go is None:
        _inconclusive('No checkout entry was identified for abandonment')
        return
    _leaving(page)
    go.click(timeout=10000)
    _arrived(page)
    _settle(page)
    if _logged_out(page):
        pytest.skip('not testable as this user: the checkout asks to sign in')
    place, form = _checkout_form(page)
    if place is None:
        _inconclusive('The entry was used but a checkout form with a final order control was not identified')
        return
    filled = _fill_checkout(page, form, None)
    _step_ok('the checkout was opened' + (f' and {len(filled)} field(s) filled' if filled else ''))
    page.goto(J['url'])  # leave it like a person who changed their mind
    _settle(page)
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    assert row is not None, f"After leaving the checkout the cart no longer lists '{shown}'"
    if qty is not None and _line_qty(row) is not None:
        assert _line_qty(row) == qty, f"After leaving the checkout the quantity of '{shown}' is {_line_qty(row):g}, it was {qty:g}"
    _step_ok(f"after leaving the checkout the cart still holds '{shown}'")
    if before is not None:
        new = _new_orders(before, _history_ids(page, J.get('orders_url')) or [])
        assert not new, f"Leaving the checkout created order(s) {new} although no order was placed"
        _step_ok('no order was created by leaving the checkout (the order history is unchanged)')
    else:
        _inconclusive('Cart persistence was checked, but there is no order history to verify absence of a new order')
    if shown.lower()[:40] not in in_cart:
        _open_cart(page, J)
        _remove_line(page, J, shown)  # (the cart as it was)
    _no_new_errors(console_errors, errors_before, 'The checkout abandonment journey')


# ------------------------------------------------------------------ wishlist
def _wish_rows(page, name):
    """The wishlist lines of `name`: rows with their own controls - or, on a plain list with none (names only), its
    innermost list items / table rows that name it."""
    rows = page.locator('tr, li, [role=row], [class*=item i], [class*=product i]').filter(has_text=name[:40])
    with_ctl = rows.filter(has=page.locator('button, a, input[type=submit]'))
    if with_ctl.count():
        return with_ctl
    return page.locator('main li, main tr, ul li, ol li, table tr').filter(has_text=name[:40]).filter(
        has_not=page.locator('li, tr'))


def _open_wishlist(page, J):
    _leaving(page)
    if J.get('wishlist_url'):
        page.goto(J['wishlist_url'])
    else:
        link = _control(page, WISH_LINK)
        assert link is not None, 'No wishlist page or link was found'
        link.click(timeout=10000)
    _settle(page)


def _wishlist_journey(page, console_errors, J):
    """Save a product to the wishlist: it is listed with the same name and price and the count goes up; saving it again
    does not list it twice; 'Move to cart' puts it in the cart at the same price; 'Remove' takes it out again."""
    errors_before = len(console_errors)
    _open_wishlist(page, J)
    count0 = _count_in(page.locator(J['wish_link']).first) if J.get('wish_link') else None
    listed = _text(page)  # (a product already saved is never used: the test only adds and removes its own line;
    _open_cart(page, J)   # one already in the cart is used only when no other is left)
    in_cart = _text(page)
    shown, now, _was = _open_product(page, J, avoid=(listed + '\n' + in_cart, listed))
    had = shown.lower()[:40] in in_cart.lower()
    product_url = page.url

    def save():
        _choose_options(page, J['add'])
        _options_ready(page, J['wish'], f"'{shown}'")
        said = _messages(page)
        page.locator(J['wish']).first.click(timeout=5000)
        page.wait_for_timeout(800)
        _settle(page)
        _judge(page, said, f"Saving '{shown}' to the wishlist", J.get('guest'))
    save()
    _open_wishlist(page, J)
    rows = _wish_rows(page, shown)
    assert rows.count() >= 1, f"The wishlist does not list '{shown}' after saving it"
    _step_ok(f"the wishlist lists '{shown}'")
    price = _line_unit(rows.first)
    if price is not None and now is not None:
        assert same_money(price, now), f"The wishlist shows '{shown}' for {price}, the product list showed {now}"
        _step_ok(f'its wishlist price is the product price ({now})')
    if count0 is not None:
        n = _count_in(page.locator(J['wish_link']).first)
        assert n == count0 + 1, f"The wishlist count went {count0} -> {n} after saving one item"
        _step_ok(f'the wishlist count went {count0} -> {n}')
    # kept: after a reload, and - for a signed-in account - in a NEW browser signed in as the same account
    page.reload()
    _settle(page)
    assert _wish_rows(page, shown).count() >= 1, f"After reloading the page the wishlist no longer lists '{shown}'"
    _step_ok('the wishlist keeps it after a reload')
    fresh = None
    if not J.get('guest') and hasattr(pytest, 'qa_fresh_signed_in'):
        fresh = pytest.qa_fresh_signed_in(page)
    if fresh is None:
        _note('the wishlist was not checked in a new browser (a visitor, or no recorded login): only that this '
              'browser keeps it')
    else:
        try:
            _open_wishlist(fresh, J)
            kept = _wish_rows(fresh, shown).count()
        finally:
            fresh.context.close()
        assert kept >= 1, (f"Signed in as the same account in a new browser, the wishlist no longer lists '{shown}' "
                           '(it is kept only in the browser it was saved in)')
        _step_ok('signed in as the same account in a new browser, the wishlist still lists it')
    # saving it again: still one line (or one line with its quantity) - never the same item twice
    page.goto(product_url)
    _settle(page)
    save()
    _open_wishlist(page, J)
    twice = _wish_rows(page, shown).count()
    assert twice == 1, f"Saving '{shown}' twice lists it {twice} times in the wishlist"
    _step_ok('saving it again does not list it twice')
    # move to cart
    row = _wish_rows(page, shown).first
    move = _control(page, MOVE_CTL, row)
    if move is not None:
        moving = 'move' in (move.inner_text() or '').lower()
        _open_cart(page, J)
        items0 = _count_in(page.locator(J['cart']).first)  # (the cart's item count before moving)
        _open_wishlist(page, J)
        move = _control(page, MOVE_CTL, _wish_rows(page, shown).first)
        _leaving(page)
        move.click(timeout=5000)
        page.wait_for_timeout(800)
        _settle(page)
        if moving:
            _open_wishlist(page, J)
            assert _wish_rows(page, shown).count() == 0, f"After 'Move to cart' the wishlist still lists '{shown}'"
        _open_cart(page, J)
        line = _cart_row(page, shown[:40])
        assert line is not None, f"After moving '{shown}' from the wishlist the cart does not list it"
        items1 = _count_in(page.locator(J['cart']).first)
        if items0 is not None and items1 is not None:
            assert items1 == items0 + 1, f"Moving '{shown}' to the cart changed its item count {items0} -> {items1}"
            _step_ok(f'the cart item count went {items0} -> {items1}')
        elif had:
            _note(f"'{shown}' was already in the cart and the cart shows no item count: that the move added it was not "
                  'verified')
        unit = _line_unit(line)
        if unit is not None and now is not None:
            assert same_money(unit, now), f"Moved from the wishlist, '{shown}' costs {unit} in the cart, {now} before"
        _step_ok(f"'{shown}' moved from the wishlist to the cart at the same price")
        if not had:
            _remove_line(page, J, shown)  # (the cart as it was)
        if moving:  # (saved again, so that 'Remove' can be tested too)
            page.goto(product_url)
            _settle(page)
            save()
    else:
        _note('the wishlist line offers no Move to cart: moving was not tested')
    # remove
    _open_wishlist(page, J)
    row = _wish_rows(page, shown).first
    ctl = _control(page, REMOVE_CTL, row)
    if ctl is None:  # (an unsupported control, not a defect: the website offers no removal on the line)
        _note(f"the wishlist line offers no Remove control: removing was not tested and '{shown}' was left saved")
    else:
        _leaving(page)
        ctl.click(timeout=5000)
        page.wait_for_timeout(800)
        _settle(page)
        _open_wishlist(page, J)
        assert _wish_rows(page, shown).count() == 0, f"After 'Remove' the wishlist still lists '{shown}'"
        _step_ok(f"'Remove' took '{shown}' out of the wishlist")
        if count0 is not None:
            n = _count_in(page.locator(J['wish_link']).first)
            assert n == count0, f"After removing it the wishlist count is {n}, it was {count0} before"
    _no_new_errors(console_errors, errors_before, 'The wishlist journey')


# ------------------------------------------------------------------ product discounts
def _discount_journey(page, console_errors, J):
    """A product on sale (an old price struck through): the list, its page, the cart and the checkout all charge the
    SAME current price; a percentage the website states ('-20%') matches the two prices (to the cent, rounding allowed).
    No pricing rule the website does not state is assumed."""
    errors_before = len(console_errors)
    page.goto(J['url'])
    _settle(page)
    found = _listed(page, hints=J.get('hints'))
    names = found.get('names') or []
    sale = None
    for n in range(min(len(names), 60)):
        now, was = _price_now(page.locator(f'[data-qa-item="{n}"]').first)
        if now is not None and was is not None and was > now:
            sale = n, now, was
            break
    if sale is None:
        pytest.skip('not applicable: no product on the list shows a discounted (struck-through) price')
    pick, now, was = sale
    _open_cart(page, J)
    in_cart = _text(page).lower()  # (a line that was there before is not removed afterwards: it is not this test's)
    shown, now_card, _w = _open_product(page, J, prefer=pick)
    ctx = WorkflowContext()
    ctx.capture('unit_price', now, 'the product list (current price)')
    ctx.capture('was_price', was, 'the product list (struck price)')
    main = page.locator('main').first if page.locator('main').count() else page.locator('body')
    struck = main.locator(STRUCK)
    p_now, p_was = _price_now(struck.first) if struck.count() else _price_now(main)
    if p_now is not None:
        ok, msg = ctx.compare('unit_price', p_now, 'the product page')
        assert _ctx_step(ok, msg), msg
    if p_was is not None:
        ok, msg = ctx.compare('was_price', p_was, 'the product page (struck price)')
        assert _ctx_step(ok, msg), msg
    m = OFF_RX.search(main.inner_text())
    if m:
        stated = _D(m.group(1).replace(',', '.'))
        actual = ((was - now) / was * 100)
        assert abs(actual - stated) <= _D('0.6'), (
            f"'{shown}' says -{stated}%, but {was} -> {now} is {actual.quantize(_D('0.1'))}% off")
        _step_ok(f'the stated discount of {stated}% matches {was} -> {now}')
    else:
        _note('the website states no discount rate: only that the same current price is charged was checked')
    _add_current(page, J, shown)
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    assert row is not None, f"The cart does not list '{shown}' after adding it"
    ok, msg = ctx.compare('unit_price', _line_unit(row), 'the cart line')
    assert _ctx_step(ok, msg), msg
    go = _checkout_entry(page)
    if go is not None:
        _leaving(page)
        go.click(timeout=10000)
        _arrived(page)
        _settle(page)
        item = _cart_row(page, shown[:40])
        if item is not None and not _logged_out(page):
            line = parse_money(item.inner_text(), last=True)
            q = _line_qty(item) or 1
            if line is not None:
                assert same_money(line, now * _D(str(int(q)))), (
                    f"The checkout charges {line} for {int(q)} x '{shown}', the sale price is {now}")
                _step_ok(f'the checkout charges the sale price ({now})')
        page.goto(J['url'])
        _settle(page)
        _open_cart(page, J)
    if shown.lower()[:40] not in in_cart:
        _remove_line(page, J, shown)  # (the cart as it was)
    _no_new_errors(console_errors, errors_before, 'The product discount journey')


# ------------------------------------------------------------------ guest checkout
def _guest_journey(page, console_errors, J):
    """A visitor (a fresh session, never signed in): the checkout is offered to guests, its required boxes refuse an
    empty order, and - when this run may place test orders - a guest order is placed with a sandbox card and confirmed."""
    gp = page  # (the test runs as a visitor: pytest.mark.guest - a fresh browser session, never signed in)
    shown, _now, _was = _open_product(gp, {**J, 'guest': True})
    _add_current(gp, {**J, 'guest': True}, shown)
    _open_cart(gp, J)
    assert _cart_row(gp, shown[:40]) is not None, f"A visitor's cart does not list '{shown}' after adding it"
    go = _checkout_entry(gp)
    if go is None:
        _inconclusive('No checkout entry was identified for guest checkout')
        return
    _leaving(gp)
    go.click(timeout=10000)
    _arrived(gp)
    _settle(gp)
    for _step in range(5):
        place, form = _checkout_form(gp)
        if place is not None or _logged_out(gp):
            break
        nxt = _control(gp, NEXT_CTL)
        if nxt is None:
            break
        _fill_checkout(gp, gp.locator('body'), None)
        _leaving(gp)
        nxt.click(timeout=10000)
        _arrived(gp)
        _settle(gp)
    if _logged_out(gp) and place is None:
        pytest.skip('not applicable: guest checkout is not offered - the checkout asks a visitor to sign in')
    assert place is not None, 'The guest checkout shows no order button'
    required = form.locator('input[required], select[required], textarea[required], [aria-required=true]').count()
    _step_ok(f'a visitor reaches the checkout ({required} required box(es))')
    if CHECKOUT_MODE not in ('demo', 'sandbox'):
        expect(place).to_be_visible()
        _note('placing a test order was not authorized for this run: the guest checkout was checked up to the '
              'order button')
        return
    said = _messages(gp)
    _leaving(gp)
    place.click(timeout=10000)  # an EMPTY checkout must be refused (by the browser or by the website)
    gp.wait_for_timeout(1000)
    _settle(gp)
    text = _text(gp)
    assert not (DONE_RX.search(text) and order_id(text)), 'A guest order was placed with the required boxes EMPTY'
    refused = gp.evaluate("() => [...document.querySelectorAll('input, select, textarea')].some(e => e.willValidate && !e.checkValidity())") \
        or bool(_new_messages(gp, said, 1000))
    assert refused, 'Pressing the order button with empty required boxes gave no validation at all'
    _step_ok('an empty guest checkout is refused (required boxes)')
    card = _sandbox_card('ok')
    place, form = _checkout_form(gp)
    _shipping_choice(gp, form)
    place, form = _checkout_form(gp)
    _fill_checkout(gp, form, card)
    _leaving(gp)
    place.click(timeout=10000)
    gp.wait_for_timeout(1000)
    _settle(gp)
    text = _text(gp)
    assert DONE_RX.search(text), 'The guest order was not confirmed: ' + text[:300]
    oid = order_id(text)
    assert oid, 'The guest order confirmation shows no order number'
    pytest.qa_own_order(oid)
    _step_ok(f'the guest test order was placed and confirmed: order number {oid}')
    _note(f'guest order {oid} stays as placed: a visitor has no order page to cancel it from')


# ------------------------------------------------------------------ stock (W8)
STOCK_RX = _re.compile(r'\b(?:only\s+)?(\d{1,4})\s+(?:left(?:\s+in\s+stock)?|in\s+stock|available|items?\s+left)\b', _re.I)


def _stock_left(page):
    m = STOCK_RX.search(_text(page))
    return int(m.group(1)) if m else None


def _stock_journey(page, console_errors, J):
    """A product that states its stock ('Only 3 left'): asking for one more than that must not put more than the stock
    in the cart - not when adding, not when raising the cart line. The line this test added is removed afterwards."""
    page.goto(J['product_url'])
    _settle(page)
    errors_before = len(console_errors)
    left = _stock_left(page)
    if left is None or left < 1:
        _inconclusive('the product page no longer states a stock of 1 or more: nothing to compare with')
        return
    shown = _heading_name(page) or 'the product'
    _step_ok(f"'{shown}' states {left} in stock")
    box = page.locator(J['add']).first.locator('xpath=ancestor::form[1]').locator(QTY_BOX)
    if not box.count():
        box = page.locator(QTY_BOX)
    if not box.count():
        _inconclusive('the product page has no quantity box: more than the stock could not be asked for')
        return
    _choose_options(page, J['add'])
    box.first.fill(str(left + 1))
    said = _messages(page)
    _leaving(page)
    page.locator(J['add']).first.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    told = _new_messages(page, said, 1500)
    _open_cart(page, J)
    told += [m for m in _messages(page) if m not in told]
    row = _cart_row(page, shown[:40])
    got = _line_qty(row) if row is not None else 0
    try:
        assert got is not None, f"The cart line of '{shown}' shows no quantity"
        assert got <= left, (f"The cart took {int(got)} of '{shown}' although the product page says only {left} are in "
                             'stock (overselling)')
        _step_ok(f'asking for {left + 1} put {int(got)} in the cart (at most the {left} in stock)'
                 + (f" - the website said: '{told[0][:80]}'" if told else ''))
        if row is not None and got:
            box = row.locator(QTY_BOX)
            if box.count():
                box.first.fill(str(left + 1))
                box.first.dispatch_event('change')
                update = box.first.locator('xpath=ancestor::form[1]').locator('button, input[type=submit]').filter(
                    has_text=_re.compile(r'update|recalculate|refresh', _re.I))
                if update.count():
                    _approve(update.first)
                    _leaving(page)
                    update.first.click(timeout=5000)
                    page.wait_for_timeout(800)
                    _settle(page)
                row = _cart_row(page, shown[:40])
                again = _line_qty(row) if row is not None else 0
                assert again is not None and again <= left, (
                    f"Raised in the cart, the line of '{shown}' holds {again} although only {left} are in stock "
                    '(overselling)')
                _step_ok(f'raising the cart line to {left + 1} kept it at {int(again)} (at most the stock)')
            else:
                _note('the cart line has no quantity box: raising it above the stock was not tried')
    finally:
        _open_cart(page, J)
        _remove_line(page, J, shown)  # (the cart as it was)
    _no_new_errors(console_errors, errors_before, 'The stock journey')


# ------------------------------------------------------------------ personalization text (W8)
CUSTOM_MARK = 'A<qa-x>Q</qa-x>&'  # (16 characters: an element name no website uses, an ampersand)


def _custom_journey(page, console_errors, J):
    """A product's personalization box (an engraving, a name to print): text with markup characters is kept and shown
    back as TEXT in the cart - never turned into page elements, never cut without a word. The line is removed."""
    page.goto(J['product_url'])
    _settle(page)
    errors_before = len(console_errors)
    shown = _heading_name(page) or 'the product'
    box = page.locator(J['box']).first
    limit = box.get_attribute('maxlength')
    mark = CUSTOM_MARK[:int(limit)] if limit and limit.isdigit() and int(limit) < len(CUSTOM_MARK) else CUSTOM_MARK
    _choose_options(page, J['add'])
    box.fill(mark)
    typed = box.input_value()
    said = _messages(page)
    _leaving(page)
    page.locator(J['add']).first.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    told = _new_messages(page, said, 1500)
    if any(_tone(m) == 'error' for m in told) and _cart_row(page, shown[:40]) is None:
        _step_ok(f"the website refused the markup characters with a message: '{told[0][:100]}'")
        _no_new_errors(console_errors, errors_before, 'The personalization journey')
        return
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    assert row is not None, f"After adding '{shown}' with a personalization the cart does not list it"
    try:
        made = row.evaluate("r => !!r.querySelector('qa-x')")
        assert not made, ('The cart shows the personalization text as HTML (an element was made from what the buyer '
                          'typed): typed markup must be shown as text')
        text = row.inner_text()
        if typed in text:
            _step_ok(f"the cart shows the personalization exactly as typed ('{typed}'), as text")
        else:
            part = next((typed[:n] for n in range(len(typed) - 1, 2, -1) if typed[:n] in text), '')
            assert not part, (f"The cart keeps only '{part}' of the personalization '{typed}' "
                              f'({len(part)} of {len(typed)} characters) without saying so')
            _inconclusive('the cart line does not show the personalization text: how it is kept could not be seen')
    finally:
        _remove_line(page, J, shown)
    _no_new_errors(console_errors, errors_before, 'The personalization journey')


# ------------------------------------------------------------------ partial return and exchange (W8, opt-in)
RETURN_QTY = _re.compile(r'quantity to return|return quantity|how many|qty to return|items? to return', _re.I)
EXCHANGE_RX = _re.compile(r'exchange', _re.I)


def _form_of(page, rx, name=''):
    """The form of the page with a <select> whose label matches rx - the one naming `name` (an item) first:
    (form, select) or (None, None)."""
    found = []
    for sel in page.locator('form select').all():
        try:
            if sel.is_visible() and rx.search(sel.evaluate(FIELD_JS)):
                form = sel.locator('xpath=ancestor::form[1]')
                near = (form.inner_text() + ' ' + sel.evaluate(FIELD_JS)).lower()
                found.append((0 if name and name.lower()[:40] in near else 1, len(found), form, sel))
        except Exception:
            continue
    if not found:
        return None, None
    _, _, form, sel = min(found, key=lambda x: x[:2])
    return form, sel


def _after_sales_journey(page, console_errors, J):
    """One more TEST order (two units), then on its details: an exchange for another option must not charge more or
    change the total; a PARTIAL return of one unit must refund that unit's share of what was paid (its price less its
    share of the discount, with or without its tax - shipping is not assumed refunded), never the whole order."""
    if not (SETTINGS.get('after_sales') and CHECKOUT_MODE in ('demo', 'sandbox')):
        pytest.skip('after-sales checks place a test order: not authorized for this run')
    # (its own new browser signed in as the test account: an order of ONLY its own cart line - never of what other
    # tests of the run have in the account's cart)
    fresh = pytest.qa_fresh_signed_in(page) if hasattr(pytest, 'qa_fresh_signed_in') else None
    if fresh is None:
        _inconclusive('after-sales checks need a new browser signed in as the test account (no recorded login, or '
                      'signing in did not work): not tested')
        return
    errors_before = len(console_errors)
    try:
        _after_sales_steps(fresh, J)
    finally:
        fresh.context.close()
    _no_new_errors(console_errors, errors_before, 'The after-sales journey')


def _after_sales_steps(page, J):
    _open_cart(page, J)
    if not EMPTY_RX.search(_text(page)):
        _inconclusive("the test account's cart already holds items in a new browser: an order of them is not placed "
                      '(after-sales not tested)')
        return
    history0 = _history_ids(page, J.get('orders_url'))
    if J.get('product_url'):
        page.goto(J['product_url'])
        _settle(page)
        shown = _heading_name(page)
    else:
        shown, _now, _was = _open_product(page, J)
    _add_current(page, J, shown)
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    assert row is not None, f"The cart does not list '{shown}'"
    if (_line_qty(row) or 1) < 2:
        _one_more(row)
        page.wait_for_timeout(800)
        _settle(page)
    go = _checkout_entry(page)
    assert go is not None, 'The cart offers no checkout control'
    _leaving(page)
    go.click(timeout=10000)
    _settle(page)
    place, form = _checkout_form(page)
    has_card = bool(form.locator('input[autocomplete*=cc-number], input[name*=card i], input[id*=card i]').count())
    _place(page, _sandbox_card('ok') if has_card else None, None, 'ok')
    text = _text(page)
    oid = order_id(text)
    assert DONE_RX.search(text) and oid, 'The after-sales test order was not confirmed with an order number'
    pytest.qa_own_order(oid)
    _step_ok(f'after-sales test order {oid} placed (2 units)')
    ids = _history_ids(page, J.get('orders_url')) or []
    if history0 is not None:
        assert _new_orders(history0, ids) == [oid], 'One checkout should place ONE order'
    rows = _rows_with(page, oid)
    assert rows.count(), f'The order history does not list order {oid}'
    rows.first.locator('a').first.click(timeout=10000)
    _settle(page)
    details_url = page.url
    paid = amounts(_text(page))
    total = paid.get('total')
    did = 0
    # an exchange: another option of the same item, no extra charge
    form, pick = _form_of(page, EXCHANGE_RX, shown)
    values = pick.evaluate("s => [...s.options].filter(o => !o.disabled && o.value).map(o => o.value)") if pick else []
    if form is not None and values:
        pick.select_option(values[0])
        _leaving(page)
        _control(page, EXCHANGE_RX, form).click(timeout=10000)
        page.wait_for_timeout(800)
        _settle(page)
        after = _text(page)
        assert _re.search(r'exchang', after, _re.I), 'After requesting an exchange the order says nothing of it'
        now = amounts(after).get('total')
        if total is not None and now is not None:
            assert same_money(now, total), (f'Exchanging the item for another option changed the order total '
                                            f'{total} -> {now} (an extra charge for an exchange)')
        assert not _re.search(r'(exchange|additional|extra)\s+(charge|fee|cost)\D{0,4}[1-9]', after, _re.I), (
            'The exchange shows an extra charge')
        _step_ok(f"exchanging for option '{values[0]}' kept the order total ({total}) with no extra charge")
        did += 1
    else:
        _note(f'order {oid} offers no exchange: not tested')
    # a partial return: one unit
    page.goto(details_url)
    _settle(page)
    form, pick = _form_of(page, RETURN_QTY, shown)
    if form is not None:
        pick.select_option('1')
        _fill_checkout(page, form, None)  # (its reason)
        _leaving(page)
        _control(page, RETURN_CTL, form).click(timeout=10000)
        page.wait_for_timeout(800)
        _settle(page)
        refund = amounts(_text(page)).get('refund')
        assert refund is not None, 'After returning one unit no refunded amount is shown'
        assert total is None or refund < total, (f'Returning ONE of the units refunded {refund}, the whole order '
                                                 f'({total}) - a partial return must refund only its share')
        line = _item_row(page, shown[:40])
        unit, sub = (_line_unit(line) if line is not None else None), paid.get('subtotal')
        if unit is not None and sub:
            net = unit * (1 - (paid.get('discount') or 0) / sub)
            with_tax = net + (paid.get('tax') or 0) * unit / sub
            assert same_money(refund, net) or same_money(refund, with_tax), (
                f'Returning one unit refunded {refund}; its share of what was paid is {net.quantize(_D("0.01"))} '
                f'(or {with_tax.quantize(_D("0.01"))} with its tax)')
            _step_ok(f'returning one unit refunded {refund}: its share of what was paid')
        else:
            _step_ok(f'returning one unit refunded {refund}, less than the order total {total}')
        did += 1
    else:
        _note(f'order {oid} offers no partial return (a quantity to return): not tested')
    if not did:
        _inconclusive(f'order {oid} offers neither an exchange nor a partial return (yet): nothing could be checked')

# ------------------------------------------------------------------ R4: the stock after an order and a cancellation
SOLD_OUT_RX = _re.compile(r'\b(out of stock|sold out|unavailable)\b', _re.I)


def _stock_now(page):
    """The units a product page states as left (0 when it says it is sold out), None when it states nothing."""
    left = _stock_left(page)
    if left is None and SOLD_OUT_RX.search(_text(page)):
        return 0
    return left


def _signed_in_tab(page, what):
    """A NEW browser signed in as the test account with an EMPTY cart (an order of ONLY this test's line), or None."""
    fresh = pytest.qa_fresh_signed_in(page) if hasattr(pytest, 'qa_fresh_signed_in') else None
    if fresh is None:
        _inconclusive(f'{what} needs a new browser signed in as the test account (no recorded login, or signing in '
                      'did not work): not tested')
    return fresh


def _to_checkout(page, J):
    go = _checkout_entry(page)
    assert go is not None, 'The cart offers no checkout control'
    _leaving(page)
    go.click(timeout=10000)
    _arrived(page)
    _settle(page)


def _open_own_order(page, J, oid):
    """The details page of order `oid` (from the order history): False when the run knows no order history."""
    if not J.get('orders_url'):
        return False
    page.goto(J['orders_url'])
    _settle(page)
    rows = _rows_with(page, oid)
    assert rows.count(), f'The order history does not list order {oid}'
    rows.first.locator('a').first.click(timeout=10000)
    _settle(page)
    return True


def _cancel_own_order(page, oid):
    """Cancel THIS test's order on its details page: its new status, or None when no cancellation is offered."""
    act = _control(page, CANCEL_CTL)
    if act is None:
        return None
    _leaving(page)
    act.click(timeout=10000)
    page.wait_for_timeout(800)
    _settle(page)
    after = _text(page)
    new = statuses(after).get('order') or _row_status(after)
    assert new and _re.search(r'cancell?ed|refunded', new, _re.I), f'After cancelling order {oid} its status is {new!r}'
    return new


def _stock_order_journey(page, console_errors, J):
    """One sandbox TEST order of a product that states its stock: the stated stock goes down by exactly the quantity
    ordered, and cancelling that order puts the units back (only when the owner allowed it: TEST_STOCK_ORDER)."""
    if not (SETTINGS.get('stock_order') and CHECKOUT_MODE in ('demo', 'sandbox')):
        pytest.skip('the stock-after-order check places a test order: not authorized for this run (TEST_STOCK_ORDER)')
    fresh = _signed_in_tab(page, 'the stock-after-order check')
    if fresh is None:
        return
    errors_before = len(console_errors)
    try:
        _stock_order_steps(fresh, J)
    finally:
        fresh.context.close()
    _no_new_errors(console_errors, errors_before, 'The stock-after-order journey')


def _stock_order_steps(page, J):
    _open_cart(page, J)
    if not EMPTY_RX.search(_text(page)):
        _inconclusive("the test account's cart already holds items in a new browser: no test order is placed")
        return
    page.goto(J['product_url'])
    _settle(page)
    before = _stock_now(page)
    if not before:
        _inconclusive('the product page states no stock of 1 or more (any more): nothing to compare with')
        return
    shown = _heading_name(page) or 'the product'
    _step_ok(f"'{shown}' states {before} in stock")
    _add_current(page, J, shown)
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    assert row is not None, f"The cart does not list '{shown}'"
    qty = int(_line_qty(row) or 1)
    _to_checkout(page, J)
    _place_, form = _checkout_form(page)
    has_card = bool(form.locator('input[autocomplete*=cc-number], input[name*=card i], input[id*=card i]').count())
    _place(page, _sandbox_card('ok') if has_card else None, None, 'ok')
    text = _text(page)
    oid = order_id(text)
    assert DONE_RX.search(text) and oid, 'The stock test order was not confirmed with an order number'
    pytest.qa_own_order(oid)
    _step_ok(f'test order {oid} placed ({qty} x {shown})')
    page.goto(J['product_url'])
    _settle(page)
    after = _stock_now(page)
    assert after is not None, f"After order {oid} the product page no longer states its stock"
    assert after == before - qty, (f"After order {oid} of {qty} x '{shown}' the product says {after} in stock; it said "
                                   f'{before} before the order (expected {before - qty})')
    _step_ok(f'the stated stock went {before} -> {after} after ordering {qty}')
    if not _open_own_order(page, J, oid):
        _note('no order history is known for this run: cancelling the order (stock put back) was not tested')
        return
    if _cancel_own_order(page, oid) is None:
        _return_restock(page, J, oid, before, qty)
        return
    page.goto(J['product_url'])
    _settle(page)
    back = _stock_now(page)
    assert back == before, (f"After cancelling order {oid} the product says {back} in stock; before the order it said "
                            f'{before} - the {qty} unit(s) were not put back')
    _step_ok(f'cancelling order {oid} put the stock back to {back}')


# ------------------------------------------------------------------ R5: cash on delivery
COD_RX = _re.compile(r'\b(cash|pay(ment)?) on delivery\b|\bcash on arrival\b|\bCOD\b', _re.I)
CARD_BOX = 'input[autocomplete*=cc-number], input[name*=card i], input[id*=card i]'
LABEL_JS = ("e => ((e.labels && e.labels[0] && e.labels[0].innerText) || "
            "(e.parentElement && e.parentElement.innerText) || '').trim()")


def _cod_choice(page):
    """The checkout's 'cash on delivery' payment choice: (radio, its label) or (None, None)."""
    for r in page.locator('input[type=radio]').all():
        try:
            label = r.evaluate(LABEL_JS)
            if r.is_visible() and COD_RX.search(label):
                return r, label
        except Exception:
            continue
    return None, None


def _cod_journey(page, console_errors, J):
    """The website says it takes cash on delivery: the checkout offers it; choosing it adds exactly the fee it names to
    the total (or changes nothing when it names none) and no card number is required. Only when the owner allowed it
    (TEST_COD_ORDERS) a test order is placed: it must not say Paid before delivery, and it is cancelled again."""
    placing = bool(SETTINGS.get('cod_orders') and CHECKOUT_MODE in ('demo', 'sandbox'))
    tab = _signed_in_tab(page, 'a cash-on-delivery test order') if placing else page
    if tab is None:
        return
    errors_before = len(console_errors)
    try:
        _cod_steps(tab, J, placing)
    finally:
        if tab is not page:
            tab.context.close()
    _no_new_errors(console_errors, errors_before, 'The cash-on-delivery journey')


def _cod_steps(page, J, placing):
    _open_cart(page, J)
    in_cart = _text(page)
    if placing and not EMPTY_RX.search(in_cart):
        _inconclusive("the test account's cart already holds items in a new browser: no test order is placed")
        return
    page.goto(J['product_url'])
    _settle(page)
    shown = _heading_name(page) or 'the product'
    had = shown.lower()[:40] in in_cart.lower()
    _add_current(page, J, shown)
    placed = False
    try:
        _open_cart(page, J)
        _to_checkout(page, J)
        if _logged_out(page):
            _inconclusive('the checkout asks to sign in: cash on delivery was not reached')
            return
        radio, label = _cod_choice(page)
        if radio is None:
            _inconclusive(f"the website says '{J.get('cod_text', 'cash on delivery')}', but this checkout offers no "
                          'cash-on-delivery choice (for this product or address)')
            return
        before = amounts(_text(page)).get('total')
        fee = parse_money(label)
        if not radio.is_checked():
            _leaving(page)
            radio.check()
            page.wait_for_timeout(800)
            _settle(page)
        radio, label = _cod_choice(page)
        assert radio is not None and radio.is_checked(), 'Choosing cash on delivery did not stay chosen'
        after = amounts(_text(page)).get('total')
        if before is not None and after is not None:
            want = before + abs(fee) if fee is not None else before
            assert same_money(after, want), (
                f"Choosing cash on delivery made the total {before} -> {after}; "
                + (f'with its stated fee of {abs(fee)} it should be {want}' if fee is not None
                   else 'no fee is stated, so it should not change'))
            _step_ok(f'cash on delivery: the total went {before} -> {after}'
                     + (f' (its stated fee {abs(fee)})' if fee is not None else ' (no fee)'))
        else:
            _note('the checkout shows no total: the cash-on-delivery fee was not compared')
        _place_ctl, form = _checkout_form(page)
        need = [b for b in form.locator(CARD_BOX).all() if b.is_visible() and (
            b.get_attribute('required') is not None or (b.get_attribute('aria-required') or '') == 'true')]
        assert not need, 'With cash on delivery chosen, the checkout still requires a card number'
        _step_ok('with cash on delivery no card details are required')
        if not placing:
            _note('stopped at the order button: placing a cash-on-delivery test order is not authorized '
                  '(TEST_COD_ORDERS)')
            return
        said = _place(page, None, None, 'cod')
        text = _text(page)
        oid = order_id(text)
        if not (DONE_RX.search(text) and oid):
            told = _new_messages(page, said, 1500)
            raise AssertionError('The cash-on-delivery order was not placed'
                                 + (f": the website said '{told[0][:120]}'" if told else ''))
        pytest.qa_own_order(oid)
        placed = True
        _step_ok(f'cash-on-delivery test order {oid} placed')
        pay = _payment_said(text)
        assert not (pay and _re.fullmatch(r'paid', pay, _re.I)), (
            f'Cash-on-delivery order {oid} says its payment is Paid before anything was delivered')
        total = amounts(text).get('total')
        if total is not None and after is not None:
            assert same_money(total, after), f'Order {oid} totals {total}; the checkout said {after} with cash on delivery'
        _step_ok(f"its payment is not shown as paid ({pay or 'no payment status stated'})")
        if _cod_in_history(page, J, oid) and _cancel_own_order(page, oid):
            _step_ok(f'order {oid} was cancelled again (cleanup)')
        else:
            _note(f'order {oid} could not be cancelled again here: it stays as a test order of the test account')
    finally:
        if not placed and not had:
            _open_cart(page, J)
            _remove_line(page, J, shown)  # (the cart as it was)


# ------------------------------------------------------------------ R6: product comparison
COMPARE_CTL = _re.compile(r'^\s*(\+\s*|add to (the )?)compar(e|ison)\b', _re.I)  # (never the menu's 'Compare (2)')
COMPARE_LINK = _re.compile(r'^\s*(compare|comparison|compare products)\b', _re.I)


def _open_compare(page, J):
    _leaving(page)
    if J.get('compare_url'):
        page.goto(J['compare_url'])
    else:
        link = page.get_by_role('link', name=COMPARE_LINK)
        assert link.count(), 'No link opens the product comparison'
        link.first.click(timeout=10000)
    _arrived(page)
    _settle(page)


def _compare_rows(page, name):
    return _rows_with(page, name[:40]).filter(has_not=page.locator('nav'))


def _add_to_compare(page, J, shown):
    ctl = page.locator(J['compare']).first if J.get('compare') else None
    if ctl is None or not ctl.count():
        ctl = _control(page, COMPARE_CTL)
    assert ctl is not None, f"The page of '{shown}' offers no 'compare' control any more"
    said = _messages(page)
    _leaving(page)
    ctl.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    _judge(page, said, f"Adding '{shown}' to the comparison", J.get('guest'))


def _compare_journey(page, console_errors, J):
    """Two products added to the comparison: it lists both with the prices their product pages show; adding one again
    does not list it twice; 'Remove' takes it out. The products this test added are removed again."""
    errors_before = len(console_errors)
    before, was_empty = '', None
    if J.get('compare_url'):
        _open_compare(page, J)
        before = _text(page)
        was_empty = bool(EMPTY_COMPARE_RX.search(before))
    picked = []
    try:
        for _n in range(2):
            taken = '\n'.join([before] + [x[0] for x in picked]).strip()
            shown, now, _was = _open_product(page, J, avoid=taken) if taken else _open_product(page, J)
            main = page.locator('main').first if page.locator('main').count() else page.locator('body')
            p_now, _p_was = _price_now(main)
            product_url = page.url  # (before the click: it may open the comparison)
            _add_to_compare(page, J, shown)
            picked.append((shown, p_now if p_now is not None else now, product_url))
        _open_compare(page, J)
        for shown, price, _url in picked:
            rows = _compare_rows(page, shown)
            assert rows.count() >= 1, f"The comparison does not list '{shown}' after adding it"
            assert rows.count() == 1, f"The comparison lists '{shown}' {rows.count()} times"
            got = _line_unit(rows.first)
            if got is not None and price is not None:
                assert same_money(got, price), f"The comparison shows '{shown}' for {got}, its product page shows {price}"
        _step_ok('the comparison lists ' + ' and '.join(f"'{s}' ({p})" for s, p, _u in picked)
                 + ' at their product-page prices')
        _compare_specs(page, J, picked)
        first, _p, url = picked[0]
        page.goto(url)
        _settle(page)
        _add_to_compare(page, J, first)
        _open_compare(page, J)
        n = _compare_rows(page, first).count()
        assert n == 1, f"Adding '{first}' to the comparison again lists it {n} times"
        _step_ok(f"adding '{first}' again still lists it once")
        row = _compare_rows(page, first).first
        ctl = _control(page, REMOVE_CTL, row)
        if ctl is None:
            _note('the comparison offers no Remove control: removing was not tested')
            return
        _leaving(page)
        ctl.click(timeout=5000)
        page.wait_for_timeout(800)
        _settle(page)
        assert _compare_rows(page, first).count() == 0, f"'Remove' left '{first}' in the comparison"
        _step_ok(f"'Remove' took '{first}' out of the comparison")
        _compare_limit(page, J, picked, was_empty)
        _compare_empty(page, J, picked, was_empty)
    finally:
        try:  # (the comparison as it was)
            _open_compare(page, J)
            for shown, _p, _u in picked:
                rows = _compare_rows(page, shown)
                if rows.count() and shown.lower()[:40] not in before.lower():
                    ctl = _control(page, REMOVE_CTL, rows.first)
                    if ctl is not None:
                        ctl.click(timeout=5000)
                        page.wait_for_timeout(500)
                        _settle(page)
        except Exception:
            pass
    _no_new_errors(console_errors, errors_before, 'The product comparison journey')


# ------------------------------------------------------------------ R7: a variant's own price; a visitor's cart kept
PRICED_RX = _re.compile(r'[+]\s*[$€£₹]\s?\d|[+]\s*\d[\d.,]*\s*[$€£₹]')


def _variant_price_journey(page, console_errors, J):
    """An option that names its own price ('XL (+$10.00)'): choosing it changes the shown price by exactly that much,
    and the cart charges the same. The line this test added is removed again."""
    errors_before = len(console_errors)
    page.goto(J['product_url'])
    _settle(page)
    shown = _heading_name(page) or 'the product'
    main = page.locator('main').first if page.locator('main').count() else page.locator('body')
    base, _was = _price_now(main)
    pick = next((o for o in J.get('options') or [] if PRICED_RX.search(o.get('text') or '')), None)
    if base is None or pick is None:
        _inconclusive('the product page no longer shows its price and an option with its own price')
        return
    m = PRICED_RX.search(pick['text'])
    delta = abs(parse_money(pick['text'][m.start():]))
    want = base + delta
    page.locator(J['box']).first.select_option(pick['value'])
    page.wait_for_timeout(600)
    _settle(page)
    now, _was = _price_now(main)
    assert now is not None and same_money(now, want), (
        f"Choosing '{pick['text']}' for '{shown}' shows the price {now}; {base} + {delta} = {want}")
    _step_ok(f"choosing '{pick['text']}' shows {now} ({base} + {delta})")
    _open_cart(page, J)
    in_cart = _text(page).lower()
    page.goto(J['product_url'])
    _settle(page)
    page.locator(J['box']).first.select_option(pick['value'])
    _add_current(page, J, shown)
    try:
        _open_cart(page, J)
        row = _cart_row(page, shown[:40])
        assert row is not None, f"The cart does not list '{shown}' after adding it"
        unit = _line_unit(row)
        assert unit is not None and same_money(unit, want), (
            f"The cart charges {unit} for '{shown}' ({pick['text']}); the product page charges {want}")
        _step_ok(f'the cart charges {unit} for that option')
    finally:
        if shown.lower()[:40] not in in_cart:
            _open_cart(page, J)
            _remove_line(page, J, shown)
    _no_new_errors(console_errors, errors_before, 'The variant price journey')


def _guest_cart_journey(page, console_errors, J):
    """A visitor puts a product in the cart, then signs in (same browser): the cart still lists it. The line is removed
    again. A product already in the test account's cart is not used (its line would not be this test's)."""
    if not (hasattr(pytest, 'qa_fresh_visitor') and hasattr(pytest, 'qa_sign_in')):
        pytest.skip('this run has no recorded login: a visitor cannot sign in here')
    errors_before = len(console_errors)
    _open_cart(page, J)
    account_cart = _text(page)
    tab = pytest.qa_fresh_visitor(page)
    try:
        shown, _now, _was = _open_product(tab, dict(J, guest=True), avoid=account_cart)
        _add_current(tab, dict(J, guest=True), shown)
        _open_cart(tab, J)
        assert _cart_row(tab, shown[:40]) is not None, f"The visitor's cart does not list '{shown}' after adding it"
        _step_ok(f"as a visitor the cart lists '{shown}'")
        if not pytest.qa_sign_in(tab):
            _inconclusive('signing in from the visitor browser did not work: the cart after signing in was not seen')
            return
        _step_ok('signed in as the test account in the same browser')
        _open_cart(tab, J)
        assert _cart_row(tab, shown[:40]) is not None, (
            f"After signing in, the cart no longer lists '{shown}', which was added as a visitor (the visitor's cart "
            'was lost at sign-in)')
        _step_ok(f"after signing in the cart still lists '{shown}'")
        _remove_line(tab, J, shown)
    finally:
        tab.context.close()
    _no_new_errors(console_errors, errors_before, 'The visitor cart journey')


# ------------------------------------------------------------------ R8: the owner's declared promotion rules
APPLY_CTL = _re.compile(r'^\s*(apply|redeem|use)( coupon| code| promo)?\s*$', _re.I)
UPDATE_CTL = _re.compile(r'update|recalculate|refresh', _re.I)


def _apply_coupon(page, code):
    """Type a coupon code and apply it: (the discount the cart shows now - 0 when none, the website's new words)."""
    box = page.locator(COUPON_BOX)
    assert box.count() and box.first.is_visible(), 'The cart has no coupon box'
    box.first.fill(code)
    form = box.first.locator('xpath=ancestor::form[1]')
    apply = _control(page, APPLY_CTL, form if form.count() else None)
    assert apply is not None, 'The coupon box has no Apply button'
    said = _messages(page)
    _leaving(page)
    apply.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    return amounts(_text(page)).get('discount') or _D('0'), _new_messages(page, said, 1000)


def _raise_line(page, J, shown, qty):
    row = _cart_row(page, shown[:40])
    box = row.locator(QTY_BOX) if row is not None else None
    if box is None or not box.count():
        return False
    box.first.fill(str(qty))
    box.first.dispatch_event('change')
    update = box.first.locator('xpath=ancestor::form[1]').locator('button, input[type=submit]').filter(has_text=UPDATE_CTL)
    if update.count():
        _leaving(page)
        update.first.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    return True


def _promo_journey(page, console_errors, J):
    """The promotion rules the owner declared (TEST_PROMO_RULES), never guessed: an expired code gives no discount; a
    code with a minimum purchase is refused below it and accepted at it; only one coupon per order; free delivery from
    a stated subtotal. In its own cart (a new visitor browser, or a new signed-in one with an empty cart)."""
    rules = SETTINGS.get('promo_rules') or {}
    if not rules:
        pytest.skip('no promotion rules were declared for this run (TEST_PROMO_RULES)')
    if J.get('visitor') and hasattr(pytest, 'qa_fresh_visitor'):
        tab = pytest.qa_fresh_visitor(page)
    else:
        tab = _signed_in_tab(page, 'the promotion rules check')
        if tab is None:
            return
    errors_before = len(console_errors)
    try:
        _promo_steps(tab, dict(J, guest=bool(J.get('visitor'))), rules)
    finally:
        tab.context.close()
    _no_new_errors(console_errors, errors_before, 'The promotion rules journey')


def _promo_steps(page, J, rules):
    _open_cart(page, J)
    if not EMPTY_RX.search(_text(page)):
        _inconclusive('the cart of the new browser already holds items: the promotion rules were not checked')
        return
    shown, now, _was = _open_product(page, J)
    _add_current(page, J, shown)
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    assert row is not None, f"The cart does not list '{shown}'"
    unit = _line_unit(row) or now
    checked = 0
    if rules.get('expired'):
        code = rules['expired']
        got, told = _apply_coupon(page, code)
        assert not got, f"The expired coupon '{code}' was accepted: a discount of {got} is shown"
        _step_ok(f"the expired coupon '{code}' gives no discount" + (f": '{told[0][:80]}'" if told else ''))
        checked += 1
    least = _D(str((rules.get('min_purchase') or {}).get('min') or 0))
    free_from = _D(str(rules.get('free_shipping_over') or 0))
    applied = None
    if least and (rules.get('min_purchase') or {}).get('code'):
        code = rules['min_purchase']['code']
        sub = amounts(_text(page)).get('subtotal') or unit
        if sub < least:
            got, told = _apply_coupon(page, code)
            assert not got, f"'{code}' needs a subtotal of {least}, but it was accepted at {sub} (a discount of {got})"
            _step_ok(f"'{code}' is refused at {sub} (its minimum is {least})"
                     + (f": '{told[0][:80]}'" if told else ''))
        else:
            _note(f'the cart already holds {sub}, at least the minimum {least}: below it was not tried')
    target = max(least, free_from)
    if target and unit:
        need = int((target / unit).to_integral_value(rounding='ROUND_CEILING'))
        if need > 1 and not _raise_line(page, J, shown, need):
            _note('the cart line has no quantity box: a larger subtotal could not be reached')
    sub = amounts(_text(page)).get('subtotal') or _D('0')
    if least and (rules.get('min_purchase') or {}).get('code'):
        code = rules['min_purchase']['code']
        if sub >= least:
            got, told = _apply_coupon(page, code)
            assert got, (f"'{code}' was refused at a subtotal of {sub}; its declared minimum is {least}"
                         + (f": '{told[0][:80]}'" if told else ''))
            _step_ok(f"'{code}' is accepted at {sub} (a discount of {got})")
            applied = (code, got)
            checked += 1
        else:
            _inconclusive(f'the subtotal stays {sub}, below the minimum {least}: acceptance at the minimum not tested')
    codes = [c for c in rules.get('one_coupon') or [] if c]
    if len(codes) >= 2:
        if applied is None or applied[0] not in codes:
            got, _told = _apply_coupon(page, codes[0])
            applied = (codes[0], got) if got else None
        if applied is None:
            _note(f"'{codes[0]}' gave no discount here: one coupon per order was not tested")
        else:
            for code in [c for c in codes if c != applied[0]]:
                got, told = _apply_coupon(page, code)
                text = _text(page)
                stacked = applied[0].lower() in text.lower() and code.lower() in text.lower() and got > applied[1]
                assert not (stacked and got - applied[1] >= _D('0.01')), (
                    f"Two coupons were combined: '{applied[0]}' and '{code}' together give a discount of {got} "
                    f"('{applied[0]}' alone gave {applied[1]}); the declared rule is one coupon per order")
                _step_ok(f"a second coupon '{code}' was not added to '{applied[0]}'"
                         + (f": '{told[0][:80]}'" if told else ''))
                if got != applied[1]:
                    applied = (code, got)
            checked += 1
    if free_from:
        if sub < free_from:
            _inconclusive(f'the subtotal stays {sub}, below the declared free-delivery amount {free_from}: not tested')
        else:
            _to_checkout(page, J)
            if _logged_out(page):
                _inconclusive('the checkout asks to sign in: free delivery was not checked')
            else:
                _place_ctl, form = _checkout_form(page)
                charges = []
                for r in form.locator('input[type=radio]').all():
                    try:
                        label = r.evaluate(LABEL_JS)
                        if r.is_visible() and not COD_RX.search(label) and parse_money(label) is not None:
                            charges.append(abs(parse_money(label)))
                    except Exception:
                        continue
                cheapest = min(charges) if charges else amounts(_text(page)).get('shipping')
                assert cheapest is not None, 'The checkout shows no delivery charge to compare'
                assert cheapest == 0, (f'The subtotal is {sub} (free delivery is declared from {free_from}), but the '
                                       f'cheapest delivery costs {cheapest}')
                _step_ok(f'from a subtotal of {sub} delivery is free (declared from {free_from})')
                checked += 1
    if not checked:
        _inconclusive('none of the declared promotion rules could be checked on this website')

# ------------------------------------------------------------------ C6: inventory (no order) + a return's restocking
OPTIONS_OF_JS = "s => [...s.options].map(o => ({value: o.value, text: (o.text || '').trim(), disabled: o.disabled}))"


def _main_text(page):
    main = page.locator('main')
    return (main.first if main.count() else page.locator('body')).inner_text()


def _try_add(page, add):
    """Click Add to cart without judging the answer (a refusal is what some checks expect): the website's new words."""
    said = _messages(page)
    _leaving(page)
    page.locator(add).first.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    return _new_messages(page, said, 1500)


def _said(told):
    return f" - the website said: '{told[0][:80]}'" if told else ''


def _qty_into(page, add, n):
    box = page.locator(add).first.locator('xpath=ancestor::form[1]').locator(QTY_BOX)
    if not box.count():
        box = page.locator(QTY_BOX)
    if not box.count():
        return False
    box.first.fill(str(n))
    return True


def _inventory_journey(page, console_errors, J):
    """The stock the pages state, never assumed: an out-of-stock product and an out-of-stock option cannot reach the
    cart; an option's own stated stock caps its cart line; the owner's DECLARED maximum quantity (TEST_SHOP_RULES
    max_qty) caps a line; the product list and the product page state the same stock. No order is placed; every cart
    line this test added is removed again. Where visitors may shop: in a new visitor browser, its own empty cart (the
    test account's cart may hold another journey's line, and a product already there cannot be checked)."""
    errors_before = len(console_errors)
    if J.get('visitor') and hasattr(pytest, 'qa_fresh_visitor'):
        tab = pytest.qa_fresh_visitor(page)
        try:
            _inventory_steps(tab, dict(J, guest=True))
        finally:
            tab.context.close()
    else:
        _inventory_steps(page, J)
    _no_new_errors(console_errors, errors_before, 'The inventory journey')


def _inventory_steps(page, J):
    J = _scan_inventory(page, J)
    _open_cart(page, J)
    in_cart = _text(page).lower()
    added, checked = [], 0
    try:
        if J.get('sold_out_url'):
            checked += _sold_out_product(page, J, in_cart, added)
        if J.get('option_url'):
            checked += _sold_out_option(page, J, in_cart, added)
            checked += _option_stock(page, J, in_cart, added)
        if J.get('max_qty') and J.get('plain_url'):
            checked += _max_quantity(page, J, in_cart, added)
        elif not J.get('max_qty'):
            _note('no maximum quantity per order was declared (TEST_SHOP_RULES max_qty): not checked - it requires '
                  'configuration, it is never assumed')
        checked += _stock_everywhere(page, J)
    finally:
        for name in added:
            try:
                _open_cart(page, J)
                _remove_line(page, J, name)
            except Exception:
                pass
    if not checked:
        _inconclusive('none of the stock statements found during discovery could be checked any more')


BOX_SELECTOR_JS = """s => s.id ? '#' + CSS.escape(s.id) : (s.name ? 'select[name="' + s.name.replace(/"/g, '') + '"]' : '')"""


def _scan_inventory(page, J, most=8):
    """What discovery did not open itself (it samples a few products): the listed products' own pages, read now - the
    first that says it is out of stock, the first with an option that says so. J with what was found."""
    if J.get('sold_out_url') and J.get('option_url'):
        return J
    J = dict(J)
    page.goto(J['url'])
    _settle(page)
    names = _listed(page, hints=J.get('hints')).get('names') or []
    for n in range(min(most, len(names))):
        if J.get('sold_out_url') and J.get('option_url'):
            break
        try:
            _open_product(page, J, prefer=n)
        except Exception:
            continue
        main = _main_text(page)
        if not J.get('option_url'):
            for box in page.locator('main select, body select').all():
                try:
                    opts = box.evaluate(OPTIONS_OF_JS)
                    selector = box.evaluate(BOX_SELECTOR_JS)
                except Exception:
                    continue
                if selector and any(o['value'] and SOLD_OUT_RX.search(o['text']) for o in opts):
                    J.update(option_url=page.url, box=selector, option_add=J['add'])
                    break
            if J.get('option_url') == page.url:
                continue
        if not J.get('sold_out_url') and SOLD_OUT_RX.search(main):
            add = page.locator(J['add']) if J.get('add') else None
            if add is None or not add.count():
                add = page.get_by_role('button', name=_re.compile(r'add\b.{0,12}\b(cart|basket|bag|trolley)', _re.I))
            if add.count():
                J.update(sold_out_url=page.url, sold_out_add=J['add'] if J.get('add') and page.locator(
                    J['add']).count() else None)
    return J


def _sold_out_product(page, J, in_cart, added):
    page.goto(J['sold_out_url'])
    _settle(page)
    shown = _heading_name(page) or 'the product'
    if not SOLD_OUT_RX.search(_main_text(page)):
        _note(f"'{shown}' no longer says it is out of stock: not checked")
        return 0
    ctl = page.locator(J['sold_out_add']).first if J.get('sold_out_add') else None
    if ctl is None or not ctl.count() or not ctl.is_visible():
        _step_ok(f"'{shown}' says it is out of stock and offers no Add to cart")
        return 1
    if ctl.is_disabled():
        _step_ok(f"'{shown}' says it is out of stock and its Add to cart is disabled")
        return 1
    if shown.lower()[:40] in in_cart:
        _note(f"'{shown}' is already in the cart: adding the out-of-stock product was not tried")
        return 0
    told = _try_add(page, J['sold_out_add'])
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    if row is not None:
        added.append(shown)
    assert row is None, f"'{shown}' says it is out of stock, but Add to cart put it in the cart"
    _step_ok(f"'{shown}' says it is out of stock: adding it was refused" + _said(told))
    return 1


def _sold_out_option(page, J, in_cart, added):
    page.goto(J['option_url'])
    _settle(page)
    shown = _heading_name(page) or 'the product'
    box = page.locator(J['box']).first
    gone = [o for o in box.evaluate(OPTIONS_OF_JS) if o['value'] and SOLD_OUT_RX.search(o['text'])]
    if not gone:
        _note(f"no option of '{shown}' says it is out of stock any more: not checked")
        return 0
    o = gone[0]
    if o['disabled']:
        _step_ok(f"the option '{o['text']}' of '{shown}' says it is out of stock and cannot be chosen")
        return 1
    if shown.lower()[:40] in in_cart:
        _note(f"'{shown}' is already in the cart: adding its out-of-stock option was not tried")
        return 0
    box.select_option(o['value'])
    told = _try_add(page, J.get('option_add') or J['add'])
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    if row is not None:
        added.append(shown)
    assert row is None, (f"The option '{o['text']}' of '{shown}' says it is out of stock, but it could be chosen and "
                         'Add to cart put it in the cart')
    _step_ok(f"the out-of-stock option '{o['text']}' of '{shown}' was refused" + _said(told))
    return 1


def _option_stock(page, J, in_cart, added):
    """Each option's own stated stock (read after choosing it): asking for one more than an option's stock must not
    put more than that in the cart."""
    page.goto(J['option_url'])
    _settle(page)
    shown = _heading_name(page) or 'the product'
    box = page.locator(J['box']).first
    stated = {}
    for o in box.evaluate(OPTIONS_OF_JS):
        if not o['value'] or o['disabled'] or SOLD_OUT_RX.search(o['text']):
            continue
        box.select_option(o['value'])
        page.wait_for_timeout(300)
        n = _stock_left(page)
        if n is not None:
            stated[o['value']] = (o['text'], n)
    if not stated:
        _note(f"the options of '{shown}' state no stock of their own: a stock per option was not checked")
        return 0
    _step_ok(f"'{shown}' states a stock per option: " + ', '.join(f'{t} {n}' for t, n in stated.values()))
    if shown.lower()[:40] in in_cart:
        _note(f"'{shown}' is already in the cart: more than an option's stock was not asked for")
        return 1
    value, (text, n) = min(((v, x) for v, x in stated.items() if x[1] >= 1), key=lambda vx: vx[1][1],
                           default=(None, (None, None)))
    if value is None:
        return 1
    box.select_option(value)
    if not _qty_into(page, J.get('option_add') or J['add'], n + 1):
        _note('the product page has no quantity box: more than an option\'s stock could not be asked for')
        return 1
    told = _try_add(page, J.get('option_add') or J['add'])
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    if row is not None:
        added.append(shown)
    got = _line_qty(row) if row is not None else 0
    assert got is not None and got <= n, (f"The cart took {got} of '{shown}' ({text}) although that option states only "
                                          f'{n} in stock (its own stock was not applied)')
    _step_ok(f"asking for {n + 1} of '{text}' put {int(got)} in the cart (at most its {n} in stock)" + _said(told))
    return 1


def _max_quantity(page, J, in_cart, added):
    most = int(J['max_qty'])
    page.goto(J['plain_url'])
    _settle(page)
    shown = _heading_name(page) or 'the product'
    if shown.lower()[:40] in in_cart:
        _note(f"'{shown}' is already in the cart: the declared maximum quantity was not tried")
        return 0
    left = _stock_left(page)
    if left is not None and left <= most:
        _note(f"'{shown}' states only {left} in stock: the declared maximum of {most} cannot be told apart from it")
        return 0
    _choose_options(page, J['plain_add'])
    if not _qty_into(page, J['plain_add'], most + 1):
        _note('the product page has no quantity box: the declared maximum quantity was not tried')
        return 0
    told = _try_add(page, J['plain_add'])
    _open_cart(page, J)
    row = _cart_row(page, shown[:40])
    if row is not None:
        added.append(shown)
    got = _line_qty(row) if row is not None else 0
    assert got is not None and got <= most, (f"The cart took {got} of '{shown}'; the declared maximum is {most} per "
                                             'order')
    _step_ok(f'asking for {most + 1} put {int(got)} in the cart (the declared maximum is {most})' + _said(told))
    if row is not None and got and _raise_line(page, J, shown, most + 1):
        row = _cart_row(page, shown[:40])
        again = _line_qty(row) if row is not None else 0
        assert again is not None and again <= most, (f"Raised in the cart, the line of '{shown}' holds {again}; the "
                                                     f'declared maximum is {most}')
        _step_ok(f'raising the cart line to {most + 1} kept it at {int(again)}')
    return 1


def _listed_stock(page, name):
    """The stock the product list states on the card of `name`: units (0 = sold out), or None when it states none."""
    cards = page.locator('li, tr, article, [class*=card i], [class*=product i], [class*=item i]').filter(
        has_text=name[:40])
    if not cards.count():
        return None, False
    text = cards.last.inner_text()
    m = STOCK_RX.search(text)
    if m:
        return int(m.group(1)), True
    return (0 if SOLD_OUT_RX.search(text) else None), True


def _stock_everywhere(page, J):
    """The stock a product page states is the stock the product list states for it (when it states one)."""
    done = 0
    for url in [u for u in (J.get('stock_url'), J.get('sold_out_url')) if u]:
        page.goto(url)
        _settle(page)
        shown = _heading_name(page) or 'the product'
        here = _stock_now(page)
        if here is None:
            continue
        page.goto(J['url'])
        _settle(page)
        listed, found = _listed_stock(page, shown)
        if not found:
            _note(f"the product list does not show '{shown}': its listed stock was not compared")
            continue
        if listed is None:
            _note(f"the product list states no stock for '{shown}': nothing to compare")
            continue
        assert listed == here, (f"The product list says {listed} in stock for '{shown}'; its product page says "
                                f'{here}')
        _step_ok(f"the product list and the product page both state {here} in stock for '{shown}'")
        done += 1
    return done


def _return_restock(page, J, oid, before, qty):
    """A Delivered test order returned: the stock follows the DECLARED rule (TEST_SHOP_RULES return_restocks) - a
    return is never assumed to put the units back."""
    act = _control(page, RETURN_CTL)
    if act is None:
        _note(f'order {oid} offers no cancellation or return: putting the stock back was not tested')
        return
    rule = (SETTINGS.get('shop_rules') or {}).get('return_restocks')
    if rule is None:
        _note(f'order {oid} can be returned, but whether a return puts the units back in stock was not declared '
              '(TEST_SHOP_RULES return_restocks): requires configuration - not assumed, the return was not made')
        return
    scope = act.locator('xpath=ancestor::form[1]')
    if scope.count():
        _fill_checkout(page, scope, None)  # (its reason)
    _leaving(page)
    act.click(timeout=10000)
    page.wait_for_timeout(800)
    _settle(page)
    new = statuses(_text(page)).get('order') or _row_status(_text(page))
    assert new and _re.search(r'return|refund', new, _re.I), f'After requesting a return of order {oid} its status is {new!r}'
    page.goto(J['product_url'])
    _settle(page)
    back = _stock_now(page)
    want = before if rule else before - qty
    assert back == want, (f'After returning order {oid} the product says {back} in stock; the declared rule is that a '
                          + (f'return puts the {qty} unit(s) back ({want})' if rule else
                             f'return does not restock ({want})'))
    _step_ok(f'returning order {oid} left the stock at {back}, as declared ('
             + ('a return restocks' if rule else 'a return does not restock') + ')')


# ------------------------------------------------------------------ C7: cash on delivery in the history; declared limits
def _payment_said(text):
    """The payment status a page states: a known status word, else the words after 'Payment (status):' as written
    ('Due on delivery') - None when it states none."""
    pay = statuses(text).get('payment')
    if not pay:
        m = _re.search(r'payment(?: status)?\s*:\s*([^\n|]{2,40})', text, _re.I)
        pay = m.group(1).strip() if m else None
    return pay


def _cod_in_history(page, J, oid):
    """The order history lists the cash-on-delivery order (its identity); its details do not say Paid; the history and
    the details state the same order status. False when the run knows no order history."""
    if not J.get('orders_url'):
        _note('no order history is known for this run: the order in the history was not checked')
        return False
    page.goto(J['orders_url'])
    _settle(page)
    rows = _rows_with(page, oid)
    assert rows.count(), f'The order history does not list cash-on-delivery order {oid}'
    listed = _row_status(rows.first.inner_text())
    rows.first.locator('a').first.click(timeout=10000)
    _settle(page)
    text = _text(page)
    assert oid in text, f'The details page opened from the history does not name order {oid}'
    pay = _payment_said(text)
    assert not (pay and _re.fullmatch(r'paid', pay, _re.I)), (
        f'The order details of cash-on-delivery order {oid} say its payment is {pay} before anything was delivered')
    state = statuses(text).get('order') or _row_status(text)
    if listed and state:
        assert listed.lower() == state.lower(), (f'The order history says order {oid} is {listed!r}; its details say '
                                                 f'{state!r}')
    _step_ok(f"the order history lists {oid} ({listed or 'no status'}); its details say payment "
             f"'{pay or 'not stated'}', status '{state or 'not stated'}'")
    return True


def _cod_rules_journey(page, console_errors, J):
    """The cash-on-delivery limits the owner DECLARED (TEST_SHOP_RULES cod: min / max order amount, regions where it is
    not / is offered), never guessed: outside them the checkout does not offer it (or refuses the order), inside them it
    does. A cash-on-delivery order is placed only to prove a refusal, only when allowed (TEST_COD_ORDERS)."""
    rules = (SETTINGS.get('shop_rules') or {}).get('cod') or {}
    if not rules:
        pytest.skip('no cash-on-delivery limits were declared for this run (TEST_SHOP_RULES cod)')
    placing = bool(SETTINGS.get('cod_orders') and CHECKOUT_MODE in ('demo', 'sandbox'))
    tab = _signed_in_tab(page, 'the cash-on-delivery limits check')
    if tab is None:
        return
    errors_before = len(console_errors)
    try:
        _cod_rules_steps(tab, J, rules, placing)
    finally:
        tab.context.close()
    _no_new_errors(console_errors, errors_before, 'The cash-on-delivery limits journey')


def _catalog(page, J, most=8):
    """The listed products: [{name, price, url, text}] (their product pages' own words), up to `most`."""
    page.goto(J['url'])
    _settle(page)
    names = _listed(page, hints=J.get('hints')).get('names') or []
    out = []
    for n in range(min(most, len(names))):
        try:
            shown, now, _was = _open_product(page, J, prefer=n)
        except Exception:
            continue
        main = page.locator('main').first if page.locator('main').count() else page.locator('body')
        p_now, _p_was = _price_now(main)
        text = page.evaluate(PAGE_VALUES_JS)
        if SOLD_OUT_RX.search(_main_text(page)) and not _re.search(r'choose|select', _main_text(page), _re.I):
            continue
        out.append({'name': shown, 'price': p_now if p_now is not None else now, 'url': page.url, 'text': text})
    return out


def _fill_cart(page, J, wanted, cat):
    """Empty the cart of every listed product, then put `wanted` [(entry, quantity)] in it."""
    _open_cart(page, J)
    for c in cat:
        for _n in range(3):
            if not _remove_line(page, J, c['name']):
                break
    for c, qty in wanted:
        page.goto(c['url'])
        _settle(page)
        _choose_options(page, J['add'])
        if qty > 1 and not _qty_into(page, J['add'], qty):
            return False
        _try_add(page, J['add'])
    _open_cart(page, J)
    return all(_cart_row(page, c['name'][:40]) is not None for c, _q in wanted)


def _cod_state(page):
    """(offered, the words around it): is a cash-on-delivery choice there and enabled?"""
    radio, label = _cod_choice(page)
    if radio is None:
        return False, ''
    return (not radio.is_disabled()), label


def _cod_rules_steps(page, J, rules, placing):
    _open_cart(page, J)
    if not EMPTY_RX.search(_text(page)):
        _inconclusive("the test account's cart already holds items in a new browser: the limits were not checked")
        return
    cat = [c for c in _catalog(page, J) if c['price']]
    if not cat:
        _inconclusive('no listed product shows a price: the cash-on-delivery limits were not checked')
        return
    least, most = _D(str(rules.get('min') or 0)), _D(str(rules.get('max') or 0))
    checked = 0
    try:
        if least:
            below = min(cat, key=lambda c: c['price'])
            if below['price'] < least and _fill_cart(page, J, [(below, 1)], cat):
                _to_checkout(page, J)
                on, label = _cod_state(page)
                assert not on, (f"Cash on delivery is offered for an order of {below['price']}; the declared minimum "
                                f'is {least}')
                _step_ok(f"for an order of {below['price']} (below the declared minimum {least}) cash on delivery is "
                         'not offered' + (f": '{label[:80]}'" if label else ''))
                checked += 1
            else:
                _note(f'no listed product costs less than the declared minimum {least}: below it was not tried')
        if most:
            top = max(cat, key=lambda c: c['price'])
            qty = int(most / top['price']) + 1
            if qty <= 20 and _fill_cart(page, J, [(top, qty)], cat):
                sub = amounts(_text(page)).get('subtotal')
                if sub is not None and sub > most:
                    _to_checkout(page, J)
                    on, label = _cod_state(page)
                    assert not on, f'Cash on delivery is offered for an order of {sub}; the declared maximum is {most}'
                    _step_ok(f'for an order of {sub} (above the declared maximum {most}) cash on delivery is not '
                             'offered')
                    checked += 1
                else:
                    _note(f'the cart did not reach more than the declared maximum {most}: above it was not tried')
            else:
                _note(f'more than the declared maximum {most} could not be put in the cart: above it was not tried')
        inside = [c for c in cat if (not least or c['price'] >= least) and (not most or c['price'] <= most)]
        if not inside:
            _note('no listed product costs between the declared limits: inside them was not tried')
            return
        if not _fill_cart(page, J, [(inside[0], 1)], cat):
            _inconclusive(f"'{inside[0]['name']}' could not be put in the cart: inside the limits was not tried")
            return
        _to_checkout(page, J)
        on, label = _cod_state(page)
        assert on, (f"For an order of {inside[0]['price']} (inside the declared limits) cash on delivery is not offered"
                    + (f": '{label[:80]}'" if label else ''))
        _step_ok(f"for an order of {inside[0]['price']} (inside the declared limits) cash on delivery is offered")
        checked += 1
        checked += _cod_regions(page, J, rules, placing)
    finally:
        try:
            _fill_cart(page, J, [], cat)  # (the test account's cart empty again)
        except Exception:
            pass
    if not checked:
        _inconclusive('none of the declared cash-on-delivery limits could be checked on this website')


def _region_box(page, name):
    """The checkout's list that offers the region `name` (a country / state list): (its locator, the value) or None."""
    for box in page.locator('select').all():
        try:
            for o in box.evaluate(OPTIONS_OF_JS):
                if o['value'] and not o['disabled'] and o['text'].strip().lower() == name.lower():
                    return box, o['value']
        except Exception:
            continue
    return None


def _cod_regions(page, J, rules, placing):
    done = 0
    radio, _label = _cod_choice(page)
    if radio is None:
        return 0
    if not radio.is_checked():
        _leaving(page)
        radio.check()
        page.wait_for_timeout(800)
        _settle(page)
    for region in rules.get('regions_allowed') or []:
        pick = _region_box(page, region)
        if pick is None:
            _note(f"the checkout offers no region '{region}': the declared region was not tried")
            continue
        pick[0].select_option(pick[1])
        page.wait_for_timeout(600)
        on, _label = _cod_state(page)
        assert on, f"In '{region}' (declared as allowed) cash on delivery is not offered"
        _step_ok(f"in '{region}' (declared as allowed) cash on delivery is offered")
        done += 1
    for region in rules.get('regions_blocked') or []:
        pick = _region_box(page, region)
        if pick is None:
            _note(f"the checkout offers no region '{region}': the declared restriction was not tried")
            continue
        said = _messages(page)
        pick[0].select_option(pick[1])
        page.wait_for_timeout(600)
        told = _new_messages(page, said, 1000)
        on, _label = _cod_state(page)
        if not on:
            _step_ok(f"choosing '{region}' takes cash on delivery away (declared as not offered there)" + _said(told))
            done += 1
            continue
        if not placing:
            _note(f"choosing '{region}' leaves cash on delivery offered; whether the order would be refused was not "
                  'tried (placing a cash-on-delivery test order is not authorized: TEST_COD_ORDERS) - partially '
                  'verified')
            continue
        _place_ctl, form = _checkout_form(page)
        _fill_checkout(page, form, None)
        pick = _region_box(page, region)
        if pick is not None:
            pick[0].select_option(pick[1])  # (filling the form must not have changed the region)
        said = _place(page, None, None, 'cod')
        text = _text(page)
        oid = order_id(text) if DONE_RX.search(text) else None
        if oid:
            pytest.qa_own_order(oid)
            if _open_own_order(page, J, oid):
                _cancel_own_order(page, oid)
        assert not oid, (f"A cash-on-delivery order to '{region}' was placed (order {oid}); the declared rule is that "
                         'cash on delivery is not offered there')
        told = _new_messages(page, said, 1500)
        _step_ok(f"a cash-on-delivery order to '{region}' was refused" + _said(told))
        done += 1
    return done


# ------------------------------------------------------------------ C8: the comparison's details, limit, empty state
EMPTY_COMPARE_RX = _re.compile(r'no products to compare|nothing to compare|(comparison|compare list) is empty|'
                               r'no (items|products) (in|to|for) (your |the )?compar|add (some )?products to compare',
                               _re.I)
CELLS_JS = """r => { const t = r.closest('table'); if (!t) return null;
  const head = t.querySelector('thead tr') || t.querySelector('tr');
  const hs = [...head.children].map(c => (c.innerText || '').trim());
  return [...r.children].map((c, i) => ({head: hs[i] || '', text: (c.innerText || '').trim(),
    control: !!c.querySelector('button, a, input, select')})); }"""
PAGE_VALUES_JS = """() => { const m = document.querySelector('main') || document.body;
  return [m.innerText || ''].concat([...m.querySelectorAll('option')].map(o => o.text)).join('\\n'); }"""
SKIP_HEAD = _re.compile(r'^\s*(product|name|item|price|cost|image|photo|remove|actions?)?\s*$', _re.I)


def _compare_specs(page, J, picked):
    """Each property the comparison states for a product (a specification, its options) is what its product page
    states - for every column whose name the product page also uses."""
    _open_compare(page, J)
    table = []
    for shown, _p, url in picked:
        rows = _compare_rows(page, shown)
        cells = rows.first.evaluate(CELLS_JS) if rows.count() else None
        cells = [c for c in cells or [] if not c['control'] and c['text'] and c['text'] not in ('-', '—')
                 and not SKIP_HEAD.match(c['head']) and shown.lower()[:20] not in c['text'].lower()]
        if cells:
            table.append((shown, url, cells))
    if not table:
        _note('the comparison shows no specification or option columns (or is not a table): they were not compared')
        return
    seen = []
    for shown, url, cells in table:
        page.goto(url)
        _settle(page)
        there = page.evaluate(PAGE_VALUES_JS).lower()
        for c in cells:
            head = c['head'].strip().rstrip(':')
            stem = head[:-1] if len(head) > 3 and head.lower().endswith('s') else head
            if not stem or not _re.search(r'\b' + _re.escape(stem.lower()), there):
                continue  # (the product page does not name this property)
            value = _re.sub(r'^\s*' + _re.escape(head) + r'\s*:?\s*', '', c['text'], flags=_re.I)
            parts = [x.strip() for x in _re.split(r'[,;/|]', value) if x.strip()]
            missing = [x for x in parts
                       if not _re.search(r'(?<![\w.])' + _re.escape(x.lower()) + r'(?![\w.])', there)]
            assert not missing, (f"The comparison says {head} '{value}' for '{shown}'; its product page shows no "
                                 + ', '.join(f"'{m}'" for m in missing))
            seen.append(f"{head} of '{shown}'")
    if seen:
        _step_ok('the comparison states what the product pages state: ' + ', '.join(seen))
    else:
        _note('no comparison column names a property its product pages state: the details were not compared')


def _compare_listed(page, picked):
    return [s for s, _p, _u in picked if _compare_rows(page, s).count()]


def _compare_limit(page, J, picked, was_empty):
    limit = (SETTINGS.get('shop_rules') or {}).get('compare_limit')
    if not limit:
        _note('no comparison limit was declared (TEST_SHOP_RULES compare_limit): not checked - it requires '
              'configuration')
        return
    if not was_empty:
        _note('the comparison was not empty before this test (or its page is unknown): its limit was not tried')
        return
    told = []
    for _n in range(limit + 1):
        _open_compare(page, J)
        listed = _compare_listed(page, picked)
        if len(listed) > limit:
            break
        try:
            shown, _now, _was = _open_product(page, J, avoid='\n'.join(s for s, _p, _u in picked))
        except pytest.skip.Exception:
            _note(f'fewer than {limit + 1} products could be compared: the declared limit of {limit} was not reached')
            return
        url = page.url
        ctl = page.locator(J['compare']).first if J.get('compare') else None
        if ctl is None or not ctl.count():
            ctl = _control(page, COMPARE_CTL)
        if ctl is None:
            _note(f"'{shown}' offers no compare control: the declared limit was not reached")
            return
        said = _messages(page)
        _leaving(page)
        ctl.click(timeout=5000)
        page.wait_for_timeout(800)
        _settle(page)
        picked.append((shown, None, url))
        if len(listed) == limit:  # (this one was over the limit)
            told = _new_messages(page, said, 1000)
            break
    _open_compare(page, J)
    listed = _compare_listed(page, picked)
    assert len(listed) <= limit, (f'The comparison lists {len(listed)} products ({", ".join(listed)}); the declared '
                                  f'limit is {limit}')
    _step_ok(f'a product over the declared limit of {limit} was not added ({len(listed)} compared)' + _said(told))


def _compare_empty(page, J, picked, was_empty):
    """Every product this test compared removed: the comparison shows its empty state; the menu counts no products."""
    if not was_empty:
        return
    _open_compare(page, J)
    for shown, _p, _u in picked:
        for _n in range(3):
            rows = _compare_rows(page, shown)
            ctl = _control(page, REMOVE_CTL, rows.first) if rows.count() else None
            if ctl is None:
                break
            _leaving(page)
            ctl.click(timeout=5000)
            page.wait_for_timeout(500)
            _settle(page)
    left = _compare_listed(page, picked)
    assert not left, f"After removing every compared product the comparison still lists {', '.join(left)}"
    assert EMPTY_COMPARE_RX.search(_text(page)), ('After removing every product the comparison shows no empty state '
                                                  "(no 'nothing to compare' message)")
    link = page.get_by_role('link', name=COMPARE_LINK)
    if link.count():
        m = _re.search(r'\((\d+)\)|\b(\d+)\b', link.first.inner_text())
        if m:
            n = int(m.group(1) or m.group(2))
            assert n == 0, f"After removing every product the menu still says '{link.first.inner_text().strip()}'"
    _step_ok('after removing every product the comparison shows its empty state and counts no products')


# ------------------------------------------------------------------ C9: declared coupon amounts and scopes
REMOVE_COUPON_CTL = _re.compile(r'^\s*(remove|clear|delete|cancel)\s+(the\s+)?(coupon|code|promo(tion)?( code)?|'
                                r'discount|voucher)\b', _re.I)


def _rounded(x):
    return _D(str(x)).quantize(_D('0.01'), rounding='ROUND_HALF_UP')


def _total_holds(page, what):
    """The cart's total is its subtotal - its discount (+ the charges it lists): the final total, computed."""
    a = amounts(_text(page))
    sub, disc, total = a.get('subtotal'), a.get('discount') or _D('0'), a.get('total')
    if sub is None or total is None:
        _note(f'{what}: the cart shows no subtotal and total - the final total was not computed')
        return None
    extra = sum((a.get(k) or _D('0') for k in ('shipping', 'tax', 'fee')), _D('0'))
    want = sub - disc + extra
    assert same_money(total, want), (f'{what}: the total is {total}; subtotal {sub} - discount {disc}'
                                     + (f' + charges {extra}' if extra else '') + f' = {want}')
    return total


def _remove_coupon(page, code, pre_total):
    """Remove the applied coupon: no discount is left and the total is back where it was. False when not offered."""
    ctl = _control(page, REMOVE_COUPON_CTL)
    if ctl is None:
        return False
    _approve(ctl)  # (taking away the code this test applied itself: as reversible as applying it)
    _leaving(page)
    ctl.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
    a = amounts(_text(page))
    disc = a.get('discount') or _D('0')
    assert not disc, f"After removing the coupon '{code}' the cart still shows a discount of {disc}"
    if pre_total is not None and a.get('total') is not None:
        assert same_money(a['total'], pre_total), (f"After removing '{code}' the total is {a['total']}; before the "
                                                   f'coupon it was {pre_total}')
    _step_ok(f"removing '{code}' took its discount away (total {a.get('total')})")
    return True


def _promo_math_journey(page, console_errors, J):
    """The coupon amounts and scopes the owner DECLARED (TEST_PROMO_RULES): known-invalid codes give nothing; a
    percentage, a fixed amount and a capped percentage give exactly what they declare, computed from the cart's own
    values; a product- or category-only code gives nothing without an eligible product and only the eligible lines'
    share with one; the final total adds up; removing a code restores the total. No code or rule is invented."""
    rules = SETTINGS.get('promo_rules') or {}
    if not any(rules.get(k) for k in ('invalid', 'percent', 'fixed', 'cap', 'product_only', 'category_only')):
        pytest.skip('no coupon amounts or scopes were declared for this run (TEST_PROMO_RULES)')
    if J.get('visitor') and hasattr(pytest, 'qa_fresh_visitor'):
        tab = pytest.qa_fresh_visitor(page)
    else:
        tab = _signed_in_tab(page, 'the coupon amounts check')
        if tab is None:
            return
    errors_before = len(console_errors)
    try:
        _promo_math_steps(tab, dict(J, guest=bool(J.get('visitor'))), rules)
    finally:
        tab.context.close()
    _no_new_errors(console_errors, errors_before, 'The coupon amounts journey')


def _eligible(cat, rule):
    if rule.get('products'):
        names = [n.lower() for n in rule['products']]
        yes = [c for c in cat if any(n in c['name'].lower() for n in names)]
    else:
        words = [_re.compile(r'\b' + _re.escape(n.lower()) + r'\b') for n in rule.get('categories') or []]
        yes = [c for c in cat if any(w.search(c['text'].lower()) for w in words)]
    return yes, [c for c in cat if c not in yes]


def _promo_math_steps(page, J, rules):
    _open_cart(page, J)
    if not EMPTY_RX.search(_text(page)):
        _inconclusive('the cart of the new browser already holds items: the coupon amounts were not checked')
        return
    missing = [k for k in ('invalid', 'percent', 'fixed', 'cap', 'product_only', 'category_only') if not rules.get(k)]
    if missing:
        _note('not declared, so not checked (requires configuration or review): ' + ', '.join(
            k.replace('_', ' ') for k in missing))
    cat = [c for c in _catalog(page, J) if c['price']]
    if not cat:
        _inconclusive('no listed product shows a price: the coupon amounts were not checked')
        return
    first = cat[0]
    checked = 0

    def applied(code, want, why):
        """Apply `code` to the cart as it is: its discount must be `want`; the total adds up; removing restores it."""
        pre = amounts(_text(page)).get('total')
        got, told = _apply_coupon(page, code)
        sub = amounts(_text(page)).get('subtotal')
        assert got, f"'{code}' gave no discount on a subtotal of {sub}" + _said(told)
        assert same_money(got, want), f"'{code}' gave a discount of {got} on a subtotal of {sub}; {why} = {want}"
        total = _total_holds(page, f"With '{code}'")
        _step_ok(f"'{code}' gave {got} on {sub} ({why})" + (f'; the total {total} adds up' if total is not None else ''))
        if not _remove_coupon(page, code, pre):
            raise _Stuck(code)

    try:
        for code in rules.get('invalid') or []:
            assert _fill_cart(page, J, [(first, 1)], cat), f"'{first['name']}' could not be put in the cart"
            got, told = _apply_coupon(page, code)
            assert not got, f"The code '{code}', declared invalid, was accepted: a discount of {got}"
            _step_ok(f"the invalid code '{code}' gives no discount" + _said(told))
            checked += 1
        r = rules.get('percent')
        if r:
            assert _fill_cart(page, J, [(first, 1)], cat), f"'{first['name']}' could not be put in the cart"
            sub = amounts(_text(page)).get('subtotal')
            applied(r['code'], _rounded(sub * _D(str(r['percent'])) / 100), f"{r['percent']}% of {sub}")
            checked += 1
        r = rules.get('fixed')
        if r:
            amount = _D(str(r['amount']))
            pick = next((c for c in cat if c['price'] > amount), first)
            assert _fill_cart(page, J, [(pick, 1)], cat), f"'{pick['name']}' could not be put in the cart"
            sub = amounts(_text(page)).get('subtotal')
            applied(r['code'], min(amount, sub), f'a fixed {amount} (at most the subtotal)')
            checked += 1
        r = rules.get('cap')
        if r:
            pct, top = _D(str(r['percent'])) / 100, _D(str(r['max']))
            pick = max(cat, key=lambda c: c['price'])
            qty = int(top / (pick['price'] * pct)) + 1
            if qty > 20 or not _fill_cart(page, J, [(pick, qty)], cat):
                _note(f"a subtotal above {r['code']}'s cap could not be reached: the cap was not checked")
            else:
                sub = amounts(_text(page)).get('subtotal')
                applied(r['code'], min(_rounded(sub * pct), top), f"{r['percent']}% of {sub}, at most {top}")
                checked += 1
        for key in ('product_only', 'category_only'):
            r = rules.get(key)
            if not r:
                continue
            yes, no = _eligible(cat, r)
            scope = ', '.join(r.get('products') or r.get('categories') or [])
            if not yes or not no:
                _note(f"no {'eligible' if not yes else 'ineligible'} listed product for '{r['code']}' ({scope}): "
                      'its scope was not checked')
                continue
            assert _fill_cart(page, J, [(no[0], 1)], cat), f"'{no[0]['name']}' could not be put in the cart"
            got, told = _apply_coupon(page, r['code'])
            assert not got, (f"'{r['code']}' is declared for {scope} only, but with only '{no[0]['name']}' in the cart "
                             f'it gave a discount of {got}')
            _step_ok(f"'{r['code']}' gives nothing for '{no[0]['name']}' (declared for {scope} only)" + _said(told))
            assert _fill_cart(page, J, [(no[0], 1), (yes[0], 1)], cat), 'The two products could not be put in the cart'
            row = _cart_row(page, yes[0]['name'][:40])
            unit = _line_unit(row) if row is not None else None
            qty = _line_qty(row) if row is not None else None
            if unit is None or not qty:
                _note(f"the cart line of '{yes[0]['name']}' shows no price: the eligible share was not computed")
                continue
            base = unit * _D(str(int(qty)))
            applied(r['code'], _rounded(base * _D(str(r['percent'])) / 100),
                    f"{r['percent']}% of the eligible '{yes[0]['name']}' line {base} only")
            checked += 1
    except _Stuck as e:
        _note(f"the cart offers no way to remove the coupon '{e}': the remaining declared rules were not checked")
    finally:
        try:
            _fill_cart(page, J, [], cat)
        except Exception:
            pass
    if not checked:
        _inconclusive('none of the declared coupon amounts or scopes could be checked on this website')


class _Stuck(Exception):
    pass
'''


# the shop journeys written to ORDER_FILE (one session each, values carried across pages) -> their driver
SHOP_JOURNEYS = {"order": "_order_journey", "empty_cart": "_empty_cart_journey", "abandon": "_abandon_journey",
                 "wishlist": "_wishlist_journey", "discount": "_discount_journey", "guest": "_guest_journey",
                 "stock": "_stock_journey", "custom": "_custom_journey", "after_sales": "_after_sales_journey",
                 "stock_order": "_stock_order_journey", "cod": "_cod_journey", "compare": "_compare_journey",
                 "variant_price": "_variant_price_journey", "guest_cart": "_guest_cart_journey",
                 "promo": "_promo_journey", "inventory": "_inventory_journey", "cod_rules": "_cod_rules_journey",
                 "promo_math": "_promo_math_journey"}


def _declared(env_text: str):
    import json
    try:
        raw = json.loads(env_text or "{}")
    except ValueError:
        return {}
    return raw if isinstance(raw, dict) else {}


def _code(x):
    return x.strip()[:40] if isinstance(x, str) and x.strip() else None


def _amount(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 else None


def _percent(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and 0 < x <= 100 else None


def _names(x, most=6):
    return [_code(n) for n in x if _code(n)][:most] if isinstance(x, list) else []


def promo_rules(text: str | None = None) -> dict:
    """The owner's declared promotion rules (TEST_PROMO_RULES, R8 + C9), checked for shape: only the known keys, codes
    as short text, amounts as non-negative numbers, percentages in (0, 100]. Anything else is left out - a rule, a code
    or an eligibility condition is never guessed.
      expired "OLD10"   min_purchase {code, min}   one_coupon [code, code]   free_shipping_over 150
      invalid [codes known to be invalid]          percent {code, percent}   fixed {code, amount}
      cap {code, percent, max}   product_only {code, percent, products: [names]}
      category_only {code, percent, categories: [names]}"""
    from .config import settings
    raw = _declared(settings.promo_rules if text is None else text)
    out = {}
    if _code(raw.get("expired")):
        out["expired"] = _code(raw["expired"])
    mp = raw.get("min_purchase")
    if isinstance(mp, dict) and _code(mp.get("code")) and _amount(mp.get("min")):
        out["min_purchase"] = {"code": _code(mp["code"]), "min": _amount(mp["min"])}
    one = _names(raw.get("one_coupon"), 4)
    if len(one) >= 2:
        out["one_coupon"] = one
    if _amount(raw.get("free_shipping_over")):
        out["free_shipping_over"] = _amount(raw["free_shipping_over"])
    if _names(raw.get("invalid"), 4):
        out["invalid"] = _names(raw["invalid"], 4)
    r = raw.get("percent")
    if isinstance(r, dict) and _code(r.get("code")) and _percent(r.get("percent")):
        out["percent"] = {"code": _code(r["code"]), "percent": _percent(r["percent"])}
    r = raw.get("fixed")
    if isinstance(r, dict) and _code(r.get("code")) and _amount(r.get("amount")):
        out["fixed"] = {"code": _code(r["code"]), "amount": _amount(r["amount"])}
    r = raw.get("cap")
    if isinstance(r, dict) and _code(r.get("code")) and _percent(r.get("percent")) and _amount(r.get("max")):
        out["cap"] = {"code": _code(r["code"]), "percent": _percent(r["percent"]), "max": _amount(r["max"])}
    for key, names in (("product_only", "products"), ("category_only", "categories")):
        r = raw.get(key)
        if isinstance(r, dict) and _code(r.get("code")) and _percent(r.get("percent")) and _names(r.get(names)):
            out[key] = {"code": _code(r["code"]), "percent": _percent(r["percent"]), names: _names(r[names])}
    return out


PROMO_BASIC = ("expired", "min_purchase", "one_coupon", "free_shipping_over")  # (the R8 'promo' journey)
PROMO_MATH = ("invalid", "percent", "fixed", "cap", "product_only", "category_only")  # (the C9 'promo_math' journey)


def shop_rules(text: str | None = None) -> dict:
    """The shop's own rules the owner declares (TEST_SHOP_RULES, C6-C8), checked for shape; anything else is left out:
      return_restocks true|false   max_qty 1..999   compare_limit 1..99
      cod {min, max, regions_blocked: [names], regions_allowed: [names]}"""
    from .config import settings
    raw = _declared(settings.shop_rules if text is None else text)

    def whole(x, top):
        return x if isinstance(x, int) and not isinstance(x, bool) and 1 <= x <= top else None
    out = {}
    if isinstance(raw.get("return_restocks"), bool):
        out["return_restocks"] = raw["return_restocks"]
    if whole(raw.get("max_qty"), 999):
        out["max_qty"] = raw["max_qty"]
    if whole(raw.get("compare_limit"), 99):
        out["compare_limit"] = raw["compare_limit"]
    cod = raw.get("cod")
    if isinstance(cod, dict):
        c = {}
        if _amount(cod.get("min")):
            c["min"] = _amount(cod["min"])
        if _amount(cod.get("max")) and (not c.get("min") or _amount(cod["max"]) > c["min"]):
            c["max"] = _amount(cod["max"])
        for key in ("regions_blocked", "regions_allowed"):
            if _names(cod.get(key)):
                c[key] = _names(cod[key])
        if c:
            out["cod"] = c
    return out


def order_journey_test(c: dict) -> list[str]:
    from .agents.script_generator import CART_GROUP, _ident
    j = c["spec"]
    driver = SHOP_JOURNEYS[c.get("journey") or "order"]
    visitor = c.get("journey") in ("guest", "empty_cart")
    return [CART_GROUP] + (["@pytest.mark.guest  # as a visitor: a fresh session, never signed in"] if visitor else []) + [
            f"def test_{_ident(c['id'])}(page, console_errors):",
            f'    """{c["title"].replace(chr(34), chr(39)).replace(chr(92), "/")}"""',
            f"    J = {pformat(j, width=100, sort_dicts=False)}".replace("\n", "\n        "),
            f"    {driver}(page, console_errors, J)", "", ""]


def order_journey_script(cases: list[dict]) -> str:
    from .agents.script_generator import CART_HELPERS, JOURNEY_HELPERS, RESULT_HELPERS
    out = ['"""The checkout and order journey: one session, values carried from page to page (backend/order_journey.py)."""',
           "import re", "import pytest", "from playwright.sync_api import expect", "", JOURNEY_HELPERS, RESULT_HELPERS,
           CART_HELPERS, ORDER_HELPERS, ""]
    for c in cases:
        out += order_journey_test(c)
    return "\n".join(out).rstrip() + "\n"
