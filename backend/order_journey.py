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
                if el.is_visible() and rx.search(said.strip()):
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
            if r.is_visible() and parse_money(label) is not None:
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


def _checkout_form(page):
    place = _control(page, PLACE_CTL)
    form = place.locator('xpath=ancestor::form[1]') if place is not None else None
    return place, (form if form is not None and form.count() else page.locator('body'))


def _rows_with(page, text):
    return page.locator('tr, li, [role=row], [class*=order i]').filter(has_text=text)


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


def _place(page, card, ship_label, what):
    """Fill the checkout with this card, keep the chosen shipping method, press the order button."""
    place, form = _checkout_form(page)
    if ship_label:
        _shipping_choice(page, form)
        place, form = _checkout_form(page)
    _fill_checkout(page, form, card)
    said = _messages(page)
    _leaving(page)
    place.click(timeout=10000)
    page.wait_for_timeout(1000)
    _settle(page)
    return said


def _order_journey(page, console_errors, J):
    ctx = WorkflowContext()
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
    ctx.capture('unit_price', parse_money(found['cards'][pick]), 'the product list')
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
    said = _messages(page)
    page.locator(J['add']).first.click(timeout=5000)
    page.wait_for_timeout(800)
    _settle(page)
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
    ok, msg = ctx.compare('unit_price', unit, 'the cart line')
    assert _ctx_step(ok, msg), msg
    if _one_more(row):
        page.wait_for_timeout(800)
        _settle(page)
        row = _cart_row(page, shown[:40])
    qty = _line_qty(row) if row is not None else None
    assert qty is not None, f"The quantity of '{shown}' in the cart cannot be read"
    ctx.capture('quantity', _D(str(int(qty))), 'the cart')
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
    go = _control(page, CHECKOUT_CTL)
    if go is None:
        _note('the cart offers no checkout control: the checkout was not tested')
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
    _place(page, card, ship_label, 'ok')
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
    item = _cart_row(page, shown[:40])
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
    print('[qa-context] ' + ctx.as_json())
    _no_new_errors(console_errors, errors_before, 'The order journey')
    return ctx
'''


def order_journey_test(c: dict) -> list[str]:
    from .agents.script_generator import CART_GROUP, _ident
    j = c["spec"]
    return [CART_GROUP, f"def test_{_ident(c['id'])}(page, console_errors):",
            f'    """{c["title"].replace(chr(34), chr(39)).replace(chr(92), "/")}"""',
            f"    J = {pformat(j, width=100, sort_dicts=False)}".replace("\n", "\n        "),
            "    _order_journey(page, console_errors, J)", "", ""]


def order_journey_script(cases: list[dict]) -> str:
    from .agents.script_generator import CART_HELPERS, JOURNEY_HELPERS, RESULT_HELPERS
    out = ['"""The checkout and order journey: one session, values carried from page to page (backend/order_journey.py)."""',
           "import re", "import pytest", "from playwright.sync_api import expect", "", JOURNEY_HELPERS, RESULT_HELPERS,
           CART_HELPERS, ORDER_HELPERS, ""]
    for c in cases:
        out += order_journey_test(c)
    return "\n".join(out).rstrip() + "\n"
