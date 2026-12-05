"""Test values that FIT each input box - like a tester who reads the label first.

field_kind(box) decides what the box is for, in this order: autocomplete -> type -> label / placeholder / name / id ->
inputmode (a placeholder "1234 5678 9012 3456" is a card number, "MM/YY" an expiry date). values(box) then gives
values with what the website should do with them:
  accept   a valid value: the form must take it          (e.g. the card 4111 1111 1111 1111 - it passes the Luhn check)
  reject   a wrong value: the form must refuse it        (e.g. a card number that fails the Luhn check, 13/30)
  either   a value with no universal rule (0 as an amount): its behaviour is only RECORDED, never a failure
plus boundaries from the box itself (maxlength, min, max, pattern, step, required).

Values come from labels/constraints — never from transient displayed CSS classes or shared-demo snapshots alone.
"""
import re
from datetime import date, timedelta

KINDS = ("email", "password", "card_number", "card_expiry", "cvv", "phone", "zip", "url", "names", "age", "quantity",
         "amount", "number", "search", "date", "city", "state", "identifier", "username", "address", "text")

AUTOCOMPLETE = {"email": "email", "username": "text", "current-password": "password", "new-password": "password",
                "cc-number": "card_number", "cc-exp": "card_expiry", "cc-exp-month": "number", "cc-exp-year": "number",
                "cc-csc": "cvv", "tel": "phone", "tel-national": "phone", "postal-code": "zip", "url": "url",
                "name": "names", "given-name": "names", "family-name": "names", "additional-name": "names",
                "bday": "date", "address-level2": "city", "transaction-amount": "amount"}
TYPES = {"email": "email", "password": "password", "tel": "phone", "url": "url", "date": "date",
         "datetime-local": "date", "month": "date", "week": "date", "search": "search", "time": "date"}
WORDS = [  # (the first that matches the box's label / placeholder / name / id)
    ("card_expiry", r"expir|exp\.? ?date|valid (thru|until)|mm ?/ ?yy"),
    ("cvv", r"\b(cvv|cvc|csc|cvn|security code|card code)\b"),
    ("card_number", r"card ?(no|num|number)|cc-?num|credit ?card|debit ?card|\bpan\b"),
    ("email", r"e-?mail"),
    ("password", r"pass(word|code)|\bpwd\b"),
    ("phone", r"phone|mobile|\btel\b|contact (no|number)|whats ?app|^\s*(home|work)\s*$"),  # (under 'Telephone')
    ("zip", r"\bzip\b|postal|post ?code|\bpin ?code\b"),
    ("url", r"website|\burl\b|homepage|link"),
    ("age", r"\bage\b|years old"),
    ("quantity", r"\bqty\b|quantity|how many|\bcount\b|number of"),
    ("amount", r"amount|price|\btotal\b|\bsum\b|budget|salary|\bfee\b|payment"),
    ("date", r"\bdate\b|\bdob\b|birth|depart|return|check-?in|check-?out|arrival"),
    ("state", r"\bstate\b|province|\bcounty\b|\bregion\b"),
    ("city", r"\bcity\b|town|airport|origin|destination|\bfrom\b|\bto\b|location|station"),
    ("search", r"search|keyword|\bfind\b|\bquery\b"),
    # (an ID / licence / passport box takes a code, not a person's name: 'QA Tester' in 'Driver's License Number')
    ("username", r"user ?name|login (id|name)|\buser id\b"),
    ("identifier", r"\bid\b|identifier|licen[cs]e|passport|\bssn\b|\bnic\b|\btax (id|no|number)\b|"
                   r"registration (no|number)|employee (no|number)|reference (no|number)"),
    ("address", r"street|address|\baddr\b|\bline ?[12]\b"),
    ("names", r"\bname\b|first ?name|last ?name|surname|full ?name|nick ?name"),
]
# a placeholder that shows a date format ('yyyy-dd-mm', 'dd/mm/yyyy'): the box takes a date in THAT order
DATE_FORMAT = re.compile(r"^\s*(yyyy|yy|dd|mm)([/\-. ])(yyyy|yy|dd|mm)\2(yyyy|yy|dd|mm)\s*$", re.I)
CARD_PLACEHOLDER = re.compile(r"^\s*\d{4}([ -]?\d{4}){3}\s*$")
EXPIRY_PLACEHOLDER = re.compile(r"^\s*mm\s*/\s*yy(yy)?\s*$", re.I)


def _hint(box: dict) -> str:
    return " ".join(str(box.get(k) or "") for k in ("label", "placeholder", "name", "id", "accname")).lower()


def field_kind(box: dict) -> str:
    """What the box is for (one of KINDS); '' for boxes that take no typed value (checkbox, radio, file, select...)."""
    t = (box.get("type") or "").lower()
    if box.get("tag") == "select" or t in ("checkbox", "radio", "file", "submit", "button", "hidden", "image",
                                            "reset", "color", "range"):
        return ""
    ac = (box.get("autocomplete") or "").lower().split()
    ac = next((AUTOCOMPLETE[a] for a in ac if a in AUTOCOMPLETE), "")
    if ac and ac != "text":
        return ac
    if t in TYPES:
        return TYPES[t]
    ph = box.get("placeholder") or ""
    if DATE_FORMAT.match(ph):  # (before the words: 'License Expiry Date' with 'yyyy-dd-mm' is a date, not a card)
        return "date"
    if CARD_PLACEHOLDER.match(ph):
        return "card_number"
    if EXPIRY_PLACEHOLDER.match(ph):
        return "card_expiry"
    hint = _hint(box)
    for kind, rx in WORDS:
        if re.search(rx, hint) and not (t == "number" and kind in ("names", "city", "search", "url")):
            return kind
    if t == "number" or (box.get("inputmode") or "") in ("numeric", "decimal"):
        return "number"
    return "text"


def luhn_ok(number: str) -> bool:
    digits = [int(d) for d in re.sub(r"\D", "", number)]
    if len(digits) < 12:
        return False
    total = 0
    for n, d in enumerate(reversed(digits)):
        if n % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _v(value, expect: str, why: str, edge: bool = False) -> dict:
    """edge: a boundary value ON the box's own limit (W10 boundary value analysis) - it must be accepted."""
    return {"value": value, "expect": expect, "why": why} | ({"edge": True} if edge else {})


def _date_value(box: dict) -> str:
    """A date/time string that fits the control's type and birth-vs-booking hint."""
    t = (box.get("type") or "").lower()
    hint = _hint(box)
    past = bool(re.search(r"birth|dob|born", hint))
    day = date(1995, 6, 15) if past else date.today() + timedelta(days=7)
    if t == "datetime-local":
        return f"{day.isoformat()}T10:00"
    if t == "month":
        return day.strftime("%Y-%m")
    if t == "week":
        iso = day.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    if t == "time":
        return "10:00"
    # Prefer an explicit format / placeholder hint when present (dd/mm/yyyy vs ISO).
    fmt = (box.get("format") or box.get("placeholder") or "").lower()
    m = DATE_FORMAT.match(fmt)
    if m and {m.group(1), m.group(3), m.group(4)} >= {"dd", "mm"}:  # (any order the box shows: yyyy-dd-mm too)
        code = {"yyyy": "%Y", "yy": "%y", "dd": "%d", "mm": "%m"}
        return day.strftime(m.group(2).join(code[m.group(i)] for i in (1, 3, 4)))
    if re.search(r"dd[/\-.]mm[/\-.]yyyy", fmt):
        return day.strftime("%d/%m/%Y")
    if re.search(r"mm[/\-.]dd[/\-.]yyyy", fmt):
        return day.strftime("%m/%d/%Y")
    return day.isoformat()


def _fits_pattern(value: str, pattern: str) -> bool:
    if not pattern:
        return True
    try:
        return bool(re.fullmatch(pattern, value))
    except re.error:
        return True


BASE = {
    "email": [_v("qa.tester@example.com", "accept", "a valid e-mail"),
              _v("qa.tester", "reject", "no @ and no domain"), _v("a@", "reject", "no domain after the @")],
    "password": [_v("Qa-Test#2026x", "accept", "a strong password")],
    "card_number": [_v("4111 1111 1111 1111", "accept", "a test card number that passes the Luhn check"),
                    _v("4111 1111 1111 1112", "reject", "fails the Luhn check"),
                    _v("abcd efgh ijkl mnop", "reject", "letters instead of digits")],
    "card_expiry": [_v("12/30", "accept", "a future month"), _v("13/30", "reject", "there is no 13th month")],
    "cvv": [_v("123", "accept", "3 digits"), _v("12", "reject", "too short")],
    "phone": [_v("+1 555 010 0199", "accept", "an international phone number"),
              _v("5550100199", "accept", "digits-only national phone"),
              _v("phone", "reject", "letters instead of digits")],
    "zip": [_v("10001", "accept", "a postal code"), _v("!!!", "reject", "only symbols")],
    "url": [_v("https://example.com", "accept", "a valid web address"), _v("not a url", "reject", "not an address")],
    "names": [_v("QA Tester", "accept", "a person's name")],
    "age": [_v("30", "accept", "an adult age"), _v("-5", "reject", "a negative age"), _v("abc", "reject", "not a number")],
    "quantity": [_v("1", "accept", "one"), _v("-1", "reject", "a negative quantity"), _v("abc", "reject", "not a number"),
                 _v("0", "either", "zero: allowed by some forms")],
    "amount": [_v("100", "accept", "an amount"), _v("-1", "reject", "a negative amount"),
               _v("abc", "reject", "letters"), _v("0", "either", "zero: allowed by some forms")],
    "number": [_v("5", "accept", "a number"), _v("abc", "reject", "letters instead of a number")],
    "date": [_v("2030-06-15", "accept", "a date in the future")],
    "city": [_v("London", "accept", "a place")],
    "state": [_v("California", "accept", "a state / province")],
    "identifier": [_v("QA12345", "accept", "an ID-like code (letters and digits)")],
    "username": [_v("qa.tester01", "accept", "a user name")],
    "address": [_v("12 Test Street", "accept", "a street address")],
    "search": [_v("test", "accept", "a search word")],
    "text": [_v("QA test text", "accept", "ordinary text")],
}


def values(box: dict) -> list[dict]:
    """The values to try in this box, each with accept / reject / either - plus the box's own boundaries."""
    kind = field_kind(box)
    if not kind:
        return []
    out = [dict(v) for v in BASE[kind]]
    if kind == "date":
        fitted = _date_value(box)
        out = [_v(fitted, "accept", "a date that fits the control's type/format")] + [
            v for v in out if v["expect"] != "accept"]
    t = (box.get("type") or "").lower()
    if box.get("required"):
        out.append(_v("", "reject", "required, left empty"))
        if kind in ("names", "text", "email", "city", "phone", "zip", "url", "search"):  # (the browser's 'required'
            out.append(_v("   ", "reject", "only spaces: it looks filled in, but it is empty"))  # lets spaces through)
    ml = box.get("maxlength")
    if ml and kind in ("text", "names", "search", "city") and int(ml) < 500:
        out.append(_v("x" * int(ml), "accept", f"exactly the maximum length ({ml})", edge=True))
    mn = box.get("minlength")
    if mn and kind in ("text", "names", "search", "city") and 1 < int(mn) < 500:
        out.append(_v("x" * int(mn), "accept", f"exactly the minimum length ({mn})", edge=True))
        out.append(_v("x" * (int(mn) - 1), "reject", f"one character below the minimum length ({mn})"))
    lo, hi = box.get("min"), box.get("max")
    if t == "number" or kind in ("age", "quantity", "amount", "number"):
        try:
            if lo not in (None, ""):
                out = [v for v in out if not (v["expect"] == "accept" and float(v["value"] or 0) < float(lo))]
                out += [_v(str(_num(lo)), "accept", f"the minimum ({lo})", edge=True),
                        _v(str(_num(lo) - 1), "reject", f"below the minimum ({lo})")]
            if hi not in (None, ""):
                out = [v for v in out if not (v["expect"] == "accept" and v["value"] and float(v["value"]) > float(hi))]
                out += [_v(str(_num(hi)), "accept", f"the maximum ({hi})", edge=True),
                        _v(str(_num(hi) + 1), "reject", f"above the maximum ({hi})")]
        except ValueError:
            pass
        if not any(v["expect"] == "accept" for v in out):
            out.insert(0, _v(str(_num(lo or 1)), "accept", "a number in range"))
    if t == "number":  # (a number box can't hold letters: the browser keeps it empty - nothing to learn)
        out = [v for v in out if not re.search(r"[a-z]", v["value"] or "", re.I)]
    pattern = box.get("pattern") or ""
    if pattern:
        # Prefer accept values that already match; otherwise synthesise a short accept candidate when safe.
        matched = [v for v in out if v["expect"] != "accept" or _fits_pattern(str(v["value"]), pattern)]
        if not any(v["expect"] == "accept" and _fits_pattern(str(v["value"]), pattern) for v in matched):
            for candidate in ("1", "a", "qa", "10001", "qa@example.com", "2030-06-15"):
                if _fits_pattern(candidate, pattern):
                    matched.insert(0, _v(candidate, "accept", f"fits the box pattern ({pattern})"))
                    break
        out = matched
    seen, uniq = set(), []
    for v in out:
        if v["value"] not in seen:
            seen.add(v["value"])
            uniq.append(v)
    return uniq


def _num(v) -> int:
    f = float(v)
    return int(f) if f.is_integer() else f


def valid_value(box: dict, tag: str = "") -> str:
    """A value the form should accept - names and texts carry the run's tag (qa-<run>-<n>) so the record can be found
    again and cleaned up."""
    kind = field_kind(box)
    if kind in ("names", "text") and tag:
        ml = int(box.get("maxlength") or 0)
        v = f"QA {tag}" if kind == "names" else f"QA test {tag}"
        return v[:ml] if ml else v
    if kind == "email" and tag:
        local = re.sub(r"[^a-z0-9.-]", "", tag.lower()) or "qa"
        return f"{local}@example.com"
    if kind == "phone" and tag:
        # Digits from the tag keep the value unique without inventing a shared-demo person.
        digits = re.sub(r"\D", "", tag)[-7:] or "0100199"
        return f"+1 555 {digits[:3].ljust(3, '0')} {digits[3:].ljust(4, '0')}"
    if kind == "date":
        return _date_value(box)
    accept = next((v["value"] for v in values(box) if v["expect"] == "accept"), "")
    return accept


# ---------------------------------------------------------------- realistic, unique values (per run, per website)

def name_part(box: dict) -> str:
    """Which part of a name a box takes: 'first', 'middle', 'last' or '' (the whole name)."""
    hint = " ".join(str(box.get(k) or "") for k in ("label", "placeholder", "name", "id")).lower()
    for part, rx in (("first", r"first|given|fore"), ("middle", r"middle"), ("last", r"last|sur|family")):
        if re.search(rx, hint):
            return part
    return ""


def real_value(kind, tag, observed=None, keep=False, part=""):
    """A value a real person could type - different every run (from the run's tag) and fitting what the WEBSITE
    shows: an ID box whose column holds '0295', '0312' gets another 4-digit number that is not one of them.
    keep=True (a run that really saves records): a name keeps the tag as its last name, so the record can be found
    and cleaned up. Self-contained: the generated tests carry a copy of this function."""
    import re as _re
    first = ["Aarav", "Maya", "Liam", "Priya", "Noah", "Sofia", "Ethan", "Ananya", "Lucas", "Zara", "Omar", "Elena",
             "Ravi", "Chloe", "Mateo", "Aisha", "Daniel", "Meera", "Hugo", "Leila", "Arjun", "Nina", "Kenji", "Isla"]
    last = ["Sharma", "Patel", "Garcia", "Nguyen", "Okafor", "Fischer", "Rossi", "Kim", "Silva", "Haddad", "Novak",
            "Reddy", "Moreau", "Tanaka", "Kowalski", "Mensah", "Larsen", "Iyer", "Costa", "Murphy"]
    streets = ["Maple Avenue", "Station Road", "Park Lane", "Hill Street", "Lake View Road", "Church Street",
               "Mill Lane", "Oak Drive", "River Road", "Market Street"]
    cities = ["Springfield", "Riverton", "Lakewood", "Fairview", "Greenville", "Bridgeport", "Ashford", "Milton"]
    seed = 0xcbf29ce484222325  # (FNV-1a of the tag: the same tag -> the same values, another tag -> others)
    for ch in str(tag).encode():
        seed = ((seed ^ ch) * 0x100000001b3) % (1 << 64)
    pick = lambda pool, k=0: pool[(seed >> (8 * k)) % len(pool)]  # noqa: E731
    f, l_ = pick(first, 1), pick(last, 2)
    seen = {str(v).strip() for v in (observed or []) if str(v).strip()}
    if kind == "names":  # (a box for one part of the name gets only that part: First / Middle / Last Name)
        if part == "first":
            return f
        if part == "middle":
            return pick(first, 5)
        if part == "last":
            return str(tag) if keep else l_
        return f"{f} {tag}" if keep else f"{f} {l_}"
    if kind == "state":
        return pick(["California", "Ontario", "Victoria", "Bavaria", "Karnataka", "Texas", "Queensland"], 6)
    if kind == "email":  # (a run that saves records keeps the tag: the record can be found and cleaned up)
        if keep:
            return (_re.sub(r"[^a-z0-9.-]", "", str(tag).lower()) or "qa") + "@example.com"
        return f"{f.lower()}.{l_.lower()}{seed % 10000:04d}@example.com"
    if kind == "username":
        return f"{f.lower()}.{l_.lower()}{seed % 1000:03d}"
    if kind == "address":
        return f"{seed % 899 + 100} {pick(streets, 3)}"
    if kind == "city":
        return pick(cities, 4)
    if kind == "phone":
        return f"+1 555 {seed % 1000:03d} {(seed >> 10) % 10000:04d}"
    if kind == "identifier":
        # the website's own format: the longest common shape of the values it shows (0295 -> 4 digits;
        # EMP-0042 -> 'EMP-' + 4 digits); a number none of them has
        shapes = [_re.fullmatch(r"([A-Za-z]*[-_/]?)(\d+)", v) for v in seen]
        shapes = [m for m in shapes if m]
        prefix, width = "QA", 5
        if shapes and len(shapes) == len(seen):
            prefixes = {m.group(1) for m in shapes}
            if len(prefixes) == 1:
                prefix, width = prefixes.pop(), max(len(m.group(2)) for m in shapes)
        for n in range(50):
            number = (seed + n * 7919) % (10 ** width)
            value = f"{prefix}{number:0{width}d}"
            if value not in seen and number:
                return value
        return f"{prefix}{seed % (10 ** width):0{width}d}"
    return ""


REAL_KINDS = ("names", "email", "username", "address", "city", "state", "phone", "identifier")


def observed_values(pages: list[dict], box: dict) -> list[str]:
    """What the website shows for this box's field elsewhere: the cells of a table column named like the box's
    label ('Employee Id' -> column 'Id'). Used to make a NEW value in the same format, never one that exists."""
    label = re.sub(r"[^a-z0-9 ]", " ", str(box.get("label") or box.get("accname") or "").lower()).split()
    if not label:
        return []
    out: list[str] = []
    for p in pages:
        for t in p.get("tables") or []:
            cols = [re.sub(r"[^a-z0-9 ]", " ", str(c).lower()).split() for c in t.get("columns") or []]
            for i, col in enumerate(cols):
                # the column's words are all in the label ('Id' in 'Employee Id'), and it is a short header
                if col and len(col) <= 3 and all(w in label for w in col):
                    out += [str(r[i]) for r in t.get("sample_rows") or [] if i < len(r) and str(r[i]).strip()]
    return list(dict.fromkeys(out))[:20]
