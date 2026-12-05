"""R9: the API contract beyond status and schema.

  openapi_diff        two versions of an OpenAPI document compared: removed operations, a new required input, a
                      removed success answer, a removed or retyped response field, a removed enum value are BREAKING;
                      what was only added is listed as added (api_testing.operations reads both documents)
  page_consistency    a web page and the JSON its own API calls returned while it loaded: each listed item the page
                      shows by name must show the API's price (or stated stock) next to that name - the page and its
                      API must not disagree. Only what the page shows is compared; nothing is kept but the findings

No network, no AI: pure functions over what was already fetched."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from .api_testing import SECRET_KEYS, operations

LABEL_KEYS = re.compile(r"^(name|title|label|product_?name|display_?name|productTitle)$", re.I)
MONEY_KEYS = re.compile(r"^(price|unit_?price|sale_?price|amount|total|cost)$", re.I)
STOCK_KEYS = re.compile(r"^(stock|in_?stock|inventory|available|quantity_?available|qty_?available)$", re.I)
AMOUNT = r"(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"
MONEY_AMOUNT = re.compile(r"[$€£₹]\s?" + AMOUNT + r"|" + AMOUNT + r"\s?[$€£₹]|\b(?:USD|EUR|GBP|INR|Rs\.?)\s?" + AMOUNT,
                          re.I)  # (an amount written next to a currency: '$12.50', '1,250.00 €'; comma decimals are not read)
MONEY_NEAR = re.compile(r"[$€£₹]\s?\d|\d\s?[$€£₹]|\b(?:USD|EUR|GBP|INR|Rs\.?)\s?\d", re.I)
STOCK_NEAR = re.compile(r"\b(\d{1,5})\s+(?:left|in stock|available|items? left)\b", re.I)
MAX_ITEMS = 40


# ---------------------------------------------------------------- spec versions

def _props(schema: dict, depth: int = 0) -> dict[str, str]:
    """{'field.path': 'type'} of a response schema (an array's items; nested objects one level deep)."""
    if not isinstance(schema, dict) or depth > 2:
        return {}
    if schema.get("type") == "array" or "items" in schema:
        return {f"[]{'.' + k if k else ''}": v for k, v in _props(schema.get("items") or {}, depth + 1).items()} \
            or ({"[]": str((schema.get("items") or {}).get("type") or "")} if depth == 0 else {})
    out = {}
    for name, sub in (schema.get("properties") or {}).items():
        if not isinstance(sub, dict):
            continue
        out[name] = str(sub.get("type") or ("object" if sub.get("properties") else ""))
        for k, v in _props(sub, depth + 1).items():
            out[f"{name}.{k}"] = v
    return out


def _enum(p: dict) -> list:
    s = p.get("schema") or {}
    return list(s.get("enum") or (s.get("items") or {}).get("enum") or [])


def openapi_diff(previous: dict, current: dict) -> dict:
    """{"breaking": [...], "added": [...], "compared": n} between two OpenAPI documents (each finding names its
    operation and what changed)."""
    old = {(o["method"], o["path"]): o for o in operations(previous or {})}
    new = {(o["method"], o["path"]): o for o in operations(current or {})}
    breaking, added = [], []
    for key in sorted(set(old) - set(new)):
        breaking.append({"operation": " ".join(key), "change": "operation removed"})
    for key in sorted(set(new) - set(old)):
        added.append({"operation": " ".join(key), "change": "operation added"})
    for key in sorted(set(old) & set(new)):
        a, b, name = old[key], new[key], " ".join(key)
        pa = {(p["in"], p["name"]): p for p in a["params"]}
        pb = {(p["in"], p["name"]): p for p in b["params"]}
        for k in sorted(set(pb) - set(pa)):
            if pb[k]["required"]:
                breaking.append({"operation": name, "change": f"new REQUIRED {k[0]} parameter '{k[1]}'"})
            else:
                added.append({"operation": name, "change": f"optional {k[0]} parameter '{k[1]}' added"})
        for k in sorted(set(pa) - set(pb)):
            breaking.append({"operation": name, "change": f"{k[0]} parameter '{k[1]}' removed"})
        for k in sorted(set(pa) & set(pb)):
            if pb[k]["required"] and not pa[k]["required"]:
                breaking.append({"operation": name, "change": f"{k[0]} parameter '{k[1]}' is now required"})
            gone = [v for v in _enum(pa[k]) if v not in _enum(pb[k])]
            if gone and _enum(pb[k]):
                breaking.append({"operation": name, "change": f"{k[0]} parameter '{k[1]}' no longer accepts "
                                                              f"{', '.join(map(str, gone[:5]))}"})
        ra = set((a.get("body") or {}).get("required") or [])
        rb = set((b.get("body") or {}).get("required") or [])
        for f in sorted(rb - ra):
            breaking.append({"operation": name, "change": f"request body field '{f}' is now required"})
        ok_a = {c for c in a["responses"] if c.isdigit() and 200 <= int(c) < 300}
        ok_b = {c for c in b["responses"] if c.isdigit() and 200 <= int(c) < 300}
        for c in sorted(ok_a - ok_b):
            breaking.append({"operation": name, "change": f"success answer {c} removed"})
        for c in sorted(ok_a & ok_b):
            fa, fb = _props(a["responses"][c]), _props(b["responses"][c])
            for f in sorted(set(fa) - set(fb)):
                breaking.append({"operation": name, "change": f"response {c} field '{f}' removed"})
            for f in sorted(set(fa) & set(fb)):
                if fa[f] and fb[f] and fa[f] != fb[f]:
                    breaking.append({"operation": name, "change": f"response {c} field '{f}' changed type "
                                                                  f"{fa[f]} -> {fb[f]}"})
            for f in sorted(set(fb) - set(fa)):
                added.append({"operation": name, "change": f"response {c} field '{f}' added"})
    return {"compared": len(set(old) & set(new)), "breaking": breaking, "added": added}


# ---------------------------------------------------------------- the page and its own API

def _number(text: str) -> Decimal | None:
    try:
        return Decimal(text.replace(",", "").replace(" ", ""))
    except InvalidOperation:
        return None


def _items(data, depth: int = 0) -> list[dict]:
    """The listed objects of a JSON answer: a top-level list, or a list one or two levels inside an object."""
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)][:MAX_ITEMS]
    if isinstance(data, dict) and depth < 2:
        found = []
        for v in data.values():
            found += _items(v, depth + 1)
        return found[:MAX_ITEMS]
    return []


def _label(item: dict) -> str:
    for k, v in item.items():
        if LABEL_KEYS.match(str(k)) and isinstance(v, str) and 2 <= len(v.strip()) <= 80:
            return v.strip()
    return ""


def page_consistency(bodies: list, page_text: str) -> dict:
    """Compare each item the page shows by name with the values its API returned for it. A money field must appear
    as one of the amounts shown next to the name (when an amount is shown there); a stock field must match a stated
    stock ('3 left') there. {"compared": n, "mismatches": [{"item", "field", "api", "page"}]}."""
    text = page_text or ""
    low = text.casefold()
    items = [x for body in bodies for x in _items(body)]
    labels = {id(x): _label(x) for x in items}
    spots = sorted((low.find(lab.casefold()), lab) for lab in set(labels.values()) if lab and lab.casefold() in low)
    compared, mismatches = 0, []
    seen = set()
    for x in items:
        lab = labels[id(x)]
        if not lab or lab.casefold() not in low or lab in seen:
            continue
        seen.add(lab)
        start = low.find(lab.casefold())
        after = [pos for pos, other in spots if pos > start and other != lab]
        window = text[start + len(lab): min(after[0] if after else len(text), start + len(lab) + 250)]
        for key, value in x.items():
            if SECRET_KEYS.search(str(key)) or isinstance(value, bool) or not isinstance(value, (int, float, str)):
                continue
            want = _number(str(value)) if isinstance(value, (int, float)) or re.fullmatch(r"\d+(\.\d+)?", str(value)) \
                else None
            if want is None:
                continue
            if MONEY_KEYS.match(str(key)) and MONEY_NEAR.search(window):
                shown = [n for n in (_number(next(g for g in m.groups() if g)) for m in MONEY_AMOUNT.finditer(window))
                         if n is not None]
                compared += 1
                if not any(abs(n - want) < Decimal("0.005") for n in shown):
                    mismatches.append({"item": lab, "field": str(key), "api": str(value),
                                       "page": ", ".join(str(n) for n in shown[:4])})
            elif STOCK_KEYS.match(str(key)) and STOCK_NEAR.search(window):
                shown = int(STOCK_NEAR.search(window).group(1))
                compared += 1
                if shown != want:
                    mismatches.append({"item": lab, "field": str(key), "api": str(value), "page": str(shown)})
    return {"compared": compared, "mismatches": mismatches[:20]}
