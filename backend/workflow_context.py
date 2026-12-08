"""Structured business-workflow context: values a test READ on one page and must find again on later pages.

A multi-page workflow (cart -> checkout -> confirmation -> order history -> order details) is only verified when what
each page shows agrees with what earlier pages showed: the product, its variant, quantity and unit price, the
subtotal / discount / shipping / tax / total and their arithmetic, the order number the confirmation gave, its payment
and order status. Nothing here is website-specific: values are read from the page's own text (labels a person reads)
and compared with Decimal arithmetic, to the cent.

SOURCE is executed here (so it is unit-tested) AND embedded verbatim in the generated test files
(script_generator.ORDER_HELPERS), where pytest rewrites its asserts - each comparison then counts as an executed check.
The helpers never assert by themselves: they return (ok, message) and the caller asserts, so a test cannot pass
without the comparison having run.
"""
from __future__ import annotations

SOURCE = r'''
import json as _json
import re as _re
from decimal import Decimal as _D, InvalidOperation as _Bad

CENT = _D('0.01')
# an amount with a currency (before or after): $1,234.50  1.234,50 €  Rs. 500  ₹240  -$5.00  ($5.00)  USD 12.00
MONEY_RX = _re.compile(
    r'(?P<neg>[-−(])?\s*(?P<cur>[$€£¥₹]|rs\.?|inr|usd|eur|gbp|aud|cad)?\s*'
    r'(?P<num>\d{1,3}(?:[,.  ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)'
    r'(?:\s*(?P<cur2>€|usd|eur|gbp|inr|[$£¥₹](?!\s*\d)))?\)?', _re.I)  # ($ £ ¥ ₹ written before the NEXT
    # amount are not this number's: 'Item 141 $12.00', '- 1 $18.50' -> 12.00 / 18.50, never 141 / -1; '500 € 2' keeps €)
LABELS = (  # (key, label pattern) - the first that matches a line names it; 'total' is tried last
    ('subtotal', r'sub\s*-?\s*total|items?\s+total|merchandise'),
    ('discount', r'discount|coupon|promo|voucher|savings?|you save'),
    ('shipping', r'shipping|delivery|postage|freight|handling'),
    ('tax', r'\btax(es)?\b|\bvat\b|\bgst\b|sales tax'),
    ('refund', r'refund(ed)?'),
    ('total', r'(grand|order|final|amount due|estimated)?\s*total\b|amount (payable|due)|to pay'),
)
ORDER_ID_RX = _re.compile(
    r'order\s*(?:number|no\.?|id|reference|ref\.?|#|confirmation(?:\s+number)?)?\s*(?:is|:|#)?\s*'
    r'#?\s*(?P<id>(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{2,30})\b', _re.I)
STATUS_WORDS = (r'pending|processing|confirmed|paid|unpaid|placed|received|on hold|shipped|dispatched|in transit|'
                r'out for delivery|delivered|completed?|cancell?ed|refunded|partially refunded|returned|'
                r'return requested|failed|declined|awaiting payment')
STATUS_RX = _re.compile(r'(?P<what>order|payment)?\s*status\s*:?\s*(?P<s>' + STATUS_WORDS + r')\b', _re.I)


def parse_money(text, last=False):
    """The first (or last) amount in a text as a Decimal (None = no amount). '1.234,50 €' and '$1,234.50' are both
    1234.50; '-$5.00' and '($5.00)' are negative. A bare number counts only with a currency or two decimals."""
    found = []
    for m in MONEY_RX.finditer(text or ''):
        num, cur = m.group('num'), m.group('cur') or m.group('cur2')
        if not cur and not _re.search(r'[.,]\d{2}$', num):
            continue
        last_sep = max(num.rfind('.'), num.rfind(','))
        if last_sep >= 0 and len(num) - last_sep - 1 in (1, 2):
            whole, frac = num[:last_sep], num[last_sep + 1:]
        else:
            whole, frac = num, ''
        whole = _re.sub(r'[^\d]', '', whole)
        try:
            value = _D(whole + ('.' + frac if frac else ''))
        except _Bad:
            continue
        found.append(-value if m.group('neg') else value)
        if not last:
            break
    return (found[-1] if last else found[0]) if found else None


BARE_AMOUNT = _re.compile(r'\s*[-−]?\s*\d[\d,.]*\s*')


def amounts(text):
    """{key: Decimal} for every labelled amount a page shows ('Subtotal $49.90', 'Tax: $4.39', a label on one line and
    its amount on the next). A table's heading row ('Price  Qty  Total') carries no amount and is skipped."""
    lines = [l.strip() for l in (text or '').split('\n') if l.strip()]
    out = {}
    for n, line in enumerate(lines):
        for key, rx in LABELS:
            if not _re.search(rx, line, _re.I):
                continue
            if key == 'total' and _re.search(LABELS[0][1], line, _re.I):
                break  # (a subtotal is no total)
            value = parse_money(line, last=True)
            nxt = lines[n + 1] if n + 1 < len(lines) else ''
            if value is None and _re.fullmatch(r'\s*(?:' + rx + r')\s*:?\s*', line, _re.I) and nxt:
                # a label alone, its amount alone on the next line (a bare number too: 'Total' / '360')
                value = parse_money(nxt) if parse_money(nxt) is not None and len(nxt) < 25 else (
                    _D(nxt.strip().replace(',', '')) if BARE_AMOUNT.fullmatch(nxt) and
                    _re.fullmatch(r'-?\d+(\.\d+)?', nxt.strip().replace(',', '')) else None)
            if value is not None:
                out[key] = abs(value)  # ('-$5.00' discount, '($5.00)' charge: the label says which way it goes)  # (the LAST occurrence: a summary is usually below the lines)
            break
    return out


def order_id(text):
    """The order number a page announces ('Your order number is AB-9001', 'Order #1042', 'Order ID: AB12C')."""
    for m in ORDER_ID_RX.finditer(text or ''):
        oid = m.group('id').strip('-')
        if not _re.fullmatch(r'(19|20)\d{2}', oid):  # (a year is no order number)
            return oid
    return None


def statuses(text):
    """{'order': 'Processing', 'payment': 'Paid'} - the statuses a page states ('Order status: Shipped',
    'Payment: Paid')."""
    out = {}
    for m in STATUS_RX.finditer(text or ''):
        out.setdefault((m.group('what') or 'order').lower(), m.group('s').strip().title())
    m = _re.search(r'payment\s*:?\s*(' + STATUS_WORDS + r')\b', text or '', _re.I)
    if m and 'payment' not in out:
        out['payment'] = m.group(1).title()
    return out


def same_money(a, b):
    return a is not None and b is not None and abs(_D(a) - _D(b)) < CENT


class WorkflowContext:
    """What a workflow captured, step by step: {key: (value, where)}; every comparison is recorded too."""

    def __init__(self):
        self.values, self.comparisons = {}, []

    def capture(self, key, value, where):
        if value is not None:
            self.values[key] = (value, where)
        return value

    def get(self, key):
        return self.values.get(key, (None, ''))[0]

    def compare(self, key, observed, where, money=None):
        """(ok, message): does what `where` shows for `key` equal what was captured before?"""
        expected, origin = self.values.get(key, (None, ''))
        is_money = money if money is not None else isinstance(expected, _D)
        if expected is None:
            ok, msg = False, f"{key}: nothing was captured before {where}"
        elif observed is None:
            ok, msg = False, f"{key}: {where} does not show it (captured {expected} on {origin})"
        elif is_money:
            ok = same_money(expected, observed)
            msg = f"{key}: {where} shows {observed}, {origin} showed {expected}"
        else:
            ok = str(observed).strip().lower() == str(expected).strip().lower()
            msg = f"{key}: {where} shows {observed!r}, {origin} showed {expected!r}"
        self.comparisons.append({'key': key, 'expected': str(expected), 'observed': str(observed), 'where': where,
                                 'ok': ok})
        return ok, msg

    def arithmetic(self, parts, where):
        """(ok, message, expected_total): total = subtotal - discount + shipping + tax, to the cent. Needs at least a
        subtotal and a total; a part the page does not show counts as 0 (said in the message)."""
        if parts.get('subtotal') is None or parts.get('total') is None:
            return None, f"{where} shows no subtotal and total to check", None
        want = parts['subtotal'] - parts.get('discount', _D(0)) + parts.get('shipping', _D(0)) + parts.get('tax', _D(0))
        ok = same_money(want, parts['total'])
        shown = ', '.join(f'{k} {v}' for k, v in parts.items())
        self.comparisons.append({'key': 'total arithmetic', 'expected': str(want), 'observed': str(parts['total']),
                                 'where': where, 'ok': ok})
        return ok, (f"{where}: subtotal - discount + shipping + tax = {want}, the page's total is {parts['total']} "
                    f"({shown})"), want

    def as_json(self):
        return _json.dumps({'values': {k: [str(v), w] for k, (v, w) in self.values.items()},
                            'comparisons': self.comparisons})
'''

exec(compile(SOURCE, __name__ + ".SOURCE", "exec"), globals())  # noqa: S102 - our own constant, unit-tested


# R4: the execution group of tests that change the signed-in account's own state (the generated tests and the
# conftest template's pool split both use this label; the engine reads it from here)
ACCOUNT_STATE_GROUP = "cart"
