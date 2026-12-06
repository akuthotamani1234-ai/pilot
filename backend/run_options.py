"""Opt-in checks a person turns on for ONE run in the Studio (C2) - the same settings as .env, one catalog for the
controls, their validation, what each needs before it may run, what this machine supports, and the effective run
configuration the Studio shows before a run starts.

  catalog()        every option with its label, description, default, kind, the targets it applies to, what it needs
                   (authorization) and the capability of this machine (a browser that is not installed, a device
                   profile Playwright does not know, an engine that does not support it) - for the Studio's controls
  validate()       the values a person gave: each checked like .env would be read (a value that would be silently
                   dropped there is an error here); an option that needs an authorization this run does not have is
                   refused with the reason, never turned on quietly
  env_for()        the validated values as the environment of the run's process (.env stays the default: an option
                   left out keeps the installation's value)
  effective()      what will really be used - this run's value, .env's or the default - with every secret shown only
                   as 'set' / 'not set' (a token never leaves the server, never reaches a report or a log)

Tokens are protected inputs: given for this run only, kept in the run's process environment, never written to disk,
never returned by the API, never shown in the browser-visible configuration.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
from typing import Any

# danger levels: what must be true before the option may run
#   "orders"   places TEST orders on the owner's own test shop: staging + 'test copy' confirmation + test payment mode
OPTIONS: list[dict] = [
    # ---- web: the order journeys of the owner's own test shop
    {"key": "stock_order", "env": "TEST_STOCK_ORDER", "kind": "bool", "default": False, "targets": ["web"],
     "group": "Shop (your own test shop)", "label": "Stock decrease / restore",
     "help": "Places one test order and checks the product's stated stock goes down, then back after cancelling "
             "(or a declared return).", "needs": "orders"},
    {"key": "cod_orders", "env": "TEST_COD_ORDERS", "kind": "bool", "default": False, "targets": ["web"],
     "group": "Shop (your own test shop)", "label": "Cash-on-delivery test orders",
     "help": "Places a cash-on-delivery test order (not shown as paid, cancelled after) and checks the declared COD "
             "limits.", "needs": "orders"},
    {"key": "duplicate_submit", "env": "TEST_DUPLICATE_SUBMIT", "kind": "bool", "default": False, "targets": ["web"],
     "group": "Shop (your own test shop)", "label": "Duplicate order submission",
     "help": "Replays the placed test order once: a second order must not be created.", "needs": "orders"},
    {"key": "after_sales", "env": "TEST_AFTER_SALES", "kind": "bool", "default": False, "targets": ["web"],
     "group": "Shop (your own test shop)", "label": "Partial return and exchange",
     "help": "One more test order: a partial return and an exchange, checked in the order history.",
     "needs": "orders"},
    {"key": "promo_rules", "env": "TEST_PROMO_RULES", "kind": "json", "default": "", "targets": ["web"],
     "group": "Shop (your own test shop)", "label": "Declared coupon rules (JSON)",
     "help": 'Coupons you made for testing and their rules, e.g. {"percent": {"code": "SAVE10", "percent": 10}, '
             '"expired": "OLD10"}. Undeclared rules are never guessed.',
     "placeholder": '{"percent": {"code": "SAVE10", "percent": 10}}'},
    {"key": "shop_rules", "env": "TEST_SHOP_RULES", "kind": "json", "default": "", "targets": ["web"],
     "group": "Shop (your own test shop)", "label": "Declared shop rules (JSON)",
     "help": 'Your shop\'s own rules, e.g. {"max_qty": 5, "compare_limit": 4, "return_restocks": true, "cod": '
             '{"min": 10, "max": 500, "regions_blocked": ["Canada"]}}.',
     "placeholder": '{"max_qty": 5, "compare_limit": 4}'},
    # ---- web: visual, performance, network
    {"key": "visual_browsers", "env": "VISUAL_BROWSERS", "kind": "list", "default": "", "targets": ["web"],
     "group": "Visual check", "label": "Also compare the look in",
     "help": "Each browser keeps its own approved look. WebKit is Playwright's WebKit build - not Safari.",
     "choices": ["firefox", "webkit", "chrome", "msedge"]},
    {"key": "visual_devices", "env": "VISUAL_DEVICES", "kind": "text", "default": "", "targets": ["web"],
     "group": "Visual check", "label": "Device profiles (comma-separated)",
     "help": "Playwright device profiles, e.g. Pixel 7, iPhone 13 - an emulation, each with its own approved look; "
             "a new profile waits for your approval.", "placeholder": "Pixel 7, iPhone 13"},
    {"key": "visual_mask", "env": "VISUAL_MASK", "kind": "text", "default": "", "targets": ["web"],
     "group": "Visual check", "label": "Areas left out (CSS selectors)",
     "help": "Blocks that change on every visit (a clock, an avatar): their pixels are not compared.",
     "placeholder": "#clock, .user-avatar"},
    {"key": "perf_budgets", "env": "PERF_BUDGETS", "kind": "text", "default": "", "targets": ["web"],
     "group": "Performance", "label": "Performance budgets",
     "help": "Lab limits over the defaults, e.g. lcp_ms=2500,cls=0.1,inp_ms=200 (a lab measurement, not real users).",
     "placeholder": "lcp_ms=2500,cls=0.1,inp_ms=200"},
    {"key": "network_checks", "env": "NETWORK_CHECKS", "kind": "bool", "default": False, "targets": ["web"],
     "group": "Network", "label": "Network resilience checks",
     "help": "Offline, slow network, an interrupted request and recovery on the first pages (test browser only, "
             "never production).", "true": "true", "false": "false"},
    {"key": "network_device", "env": "NETWORK_DEVICE", "kind": "text", "default": "", "targets": ["web"],
     "group": "Network", "label": "As Android Chrome (device profile)",
     "help": "A Chromium device profile, e.g. Pixel 7: Android Chrome simulated in Chromium - not a real phone.",
     "placeholder": "Pixel 7"},
    # ---- REST API
    {"key": "api_auth_matrix", "env": "API_AUTH_MATRIX", "kind": "bool", "default": False, "targets": ["api"],
     "group": "API security", "label": "401 / 403 matrix",
     "help": "Every secured operation documenting 401 / 403 is also sent without a credential, with an invalid one "
             "and with the tokens below."},
    {"key": "api_limited_token", "env": "API_LIMITED_TOKEN", "kind": "secret", "default": "", "targets": ["api"],
     "group": "API security", "label": "Lower-role token",
     "help": "A second account of a lower role: operations documenting 403 must refuse it. This run only, never "
             "stored or shown."},
    {"key": "api_expired_token", "env": "API_EXPIRED_TOKEN", "kind": "secret", "default": "", "targets": ["api"],
     "group": "API security", "label": "Expired token",
     "help": "A token that has expired (you supply it - one is never made up): must be refused with 401."},
    {"key": "api_role_tokens", "env": "API_ROLE_TOKENS", "kind": "secret", "default": "", "targets": ["api"],
     "group": "API security", "label": "Role tokens (JSON)",
     "help": 'One token per role, {"viewer": "...", "admin": "..."}. This run only, never stored or shown.'},
    {"key": "api_role_access", "env": "API_ROLE_ACCESS", "kind": "json", "default": "", "targets": ["api"],
     "group": "API security", "label": "Role access (JSON)",
     "help": 'What each role may / may not do: {"viewer": {"allow": ["GET /orders"], "deny": ["GET /admin"]}}.'},
    {"key": "api_cross_account", "env": "API_CROSS_ACCOUNT", "kind": "json", "default": "", "targets": ["api"],
     "group": "API security", "label": "Cross-account reads (JSON)",
     "help": 'Resources your account owns that another must not read: [{"operation": "GET /orders/{id}", '
             '"path_params": {"id": 17}, "other": "limited"}].'},
    # ---- mobile
    {"key": "android_network_check", "env": "ANDROID_NETWORK_CHECK", "kind": "bool", "default": False,
     "targets": ["android"], "group": "Network", "label": "Network interruption on the phone",
     "help": "Wi-Fi and mobile data are switched off with the app open, then on: no crash, recovery, session kept. "
             "The phone's network is always put back."},
    {"key": "android_network_action", "env": "ANDROID_NETWORK_ACTION", "kind": "json", "default": "",
     "targets": ["android"], "group": "Network", "label": "Action made offline (JSON)",
     "help": 'A safe action tapped without a network: {"tap": "Add to cart", "result": "Added to cart"} - done once, '
             'twice (duplicate) or lost? Never a protected action.'},
    {"key": "ios_network_check", "env": "IOS_NETWORK_CHECK", "kind": "bool", "default": False, "targets": ["ios"],
     "group": "Network", "label": "Network interruption (support report)",
     "help": "Reports what an iOS run can do: today unsupported (the Simulator shares the Mac's network; XCUITest has "
             "no network switch). Nothing on the host is changed."},
]
BY_KEY = {o["key"]: o for o in OPTIONS}
SECRET_KEYS = {o["key"] for o in OPTIONS if o["kind"] == "secret"}


def _env_value(o: dict) -> str:
    return os.environ.get(o["env"], "")


def capability(o: dict) -> dict:
    """What this machine supports for the option: {"status": "available" | "partial" | "unsupported", "note"}."""
    key = o["key"]
    if key == "visual_browsers":
        try:
            from .browsers import installed
            have = installed()
        except Exception:
            have = {}
        missing = [b for b in ("firefox", "webkit", "chrome", "msedge") if not have.get(b)]
        return {"status": "partial" if missing else "available",
                "note": (f"not installed here: {', '.join(missing)} (chosen anyway: reported as not verified)"
                         if missing else "every listed browser is installed"), "installed": have}
    if key == "android_network_check" or key == "android_network_action":
        adb = shutil.which("adb") or os.environ.get("ANDROID_HOME")
        return {"status": "available" if adb else "partial",
                "note": "adb found" if adb else "adb not found on this machine: needs a connected phone or emulator"}
    if key == "ios_network_check":
        return {"status": "unsupported", "note": "a report only - iOS network switching is not automated "
                                                 f"({'macOS' if platform.system() == 'Darwin' else 'not macOS here'})"}
    if key == "network_device":
        return {"status": "available", "note": "Chromium device profiles only (Android Chrome is simulated)"}
    return {"status": "available", "note": ""}


def catalog(target: str | None = None) -> list[dict]:
    """The options for the Studio's controls (a secret's value never: only whether .env has one)."""
    out = []
    for o in OPTIONS:
        if target and target not in o["targets"]:
            continue
        item = {k: v for k, v in o.items() if k not in ("true", "false")}
        if o["kind"] == "secret":
            item["env_set"] = bool(_env_value(o))
        else:
            item["env_value"] = _env_value(o)
        item["capability"] = capability(o)
        out.append(item)
    return out


def _check(o: dict, value: Any) -> tuple[Any, str]:
    """(the normalised value, an error or '')."""
    kind, key = o["kind"], o["key"]
    if kind == "bool":
        if isinstance(value, bool):
            return value, ""
        return None, f"{o['label']}: on or off"
    text = "" if value is None else str(value)
    if len(text) > 8000:
        return None, f"{o['label']}: too long"
    if not text.strip():
        return "", ""
    if kind == "list":
        from .browsers import normalize_browser
        names = []
        for part in text.split(","):
            if not part.strip():
                continue
            try:
                name = normalize_browser(part.strip())
            except ValueError as e:
                return None, f"{o['label']}: {e}"
            if name not in o["choices"]:
                return None, f"{o['label']}: {name} is the crawl's own browser - choose from {', '.join(o['choices'])}"
            if name not in names:
                names.append(name)
        return ",".join(names), ""
    if key == "perf_budgets":
        from .portfolio_gates import perf_budgets
        try:
            perf_budgets(text)
        except ValueError as e:
            return None, f"{o['label']}: {e}"
        return text.strip(), ""
    if key in ("visual_devices", "network_device"):
        names = [" ".join(p.split()) for p in text.split(",") if p.strip()]
        if key == "network_device" and len(names) > 1:
            return None, f"{o['label']}: one device profile"
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                known = {k.lower(): (k, v.get("default_browser_type")) for k, v in pw.devices.items()}
        except Exception:
            known = {}
        if known:
            for n in names:
                if n.lower() not in known:
                    return None, f"{o['label']}: '{n}' is not a device profile Playwright knows"
                if key == "network_device" and known[n.lower()][1] != "chromium":
                    return None, f"{o['label']}: '{n}' is not a Chromium profile (network emulation is Chromium's)"
            names = [known[n.lower()][0] for n in names]
        return ", ".join(names), ""
    if key == "visual_mask":
        return text.strip(), ""
    if kind in ("json", "secret") and key not in ("api_limited_token", "api_expired_token"):
        try:
            data = json.loads(text)
        except ValueError:
            return None, f"{o['label']}: not valid JSON"  # (never repeats the value: it may be a secret)
        try:
            if key == "promo_rules":
                from .order_journey import promo_rules
                kept = promo_rules(text)
                dropped = [k for k in (data if isinstance(data, dict) else {}) if k not in kept]
                if not isinstance(data, dict) or dropped:
                    return None, (f"{o['label']}: not in the documented shape: {', '.join(dropped) or 'a JSON object'}"
                                  " (it would be left out)")
            elif key == "shop_rules":
                from .order_journey import shop_rules
                kept = shop_rules(text)
                dropped = [k for k in (data if isinstance(data, dict) else {}) if k not in kept]
                if not isinstance(data, dict) or dropped:
                    return None, (f"{o['label']}: not in the documented shape: {', '.join(dropped) or 'a JSON object'}"
                                  " (it would be left out)")
            elif key == "api_role_tokens":
                from .api_testing import parse_role_tokens
                parse_role_tokens(text)
            elif key == "api_role_access":
                from .api_testing import parse_role_access
                parse_role_access(text)
            elif key == "api_cross_account":
                from .api_testing import parse_cross_account
                parse_cross_account(text)
            elif key == "android_network_action":
                from .actions import action_risk
                from .android_checks import parse_network_action
                action = parse_network_action(text)
                if action and action_risk(action["tap"], "") == "protected":
                    return None, f"{o['label']}: '{action['tap']}' is a protected action - it is never tapped"
        except ValueError as e:
            return None, f"{o['label']}: {str(e)[:200]}"
        return text.strip(), ""
    return text.strip(), ""


def _authorized(o: dict, context: dict) -> str:
    """'' when the option may run in this run, else why not."""
    if o.get("needs") == "orders":
        if context.get("environment") != "staging":
            return "places test orders: only on a staging / test copy (Environment: Staging)"
        if not context.get("writes_confirmed"):
            return "places test orders: confirm 'This really is a test copy'"
        if not context.get("test_payment"):
            return "places test orders: the payment provider must be in its test mode (and a sandbox chosen)"
    return ""


def validate(target: str, values: dict | None, context: dict | None = None) -> tuple[dict, list[str]]:
    """(the values to use, errors). Unknown keys, a value of the wrong shape, an option of another target and an
    option this run is not authorized for are errors - nothing is dropped silently."""
    values, context = dict(values or {}), dict(context or {})
    out, errors = {}, []
    for key, value in values.items():
        o = BY_KEY.get(key)
        if o is None:
            errors.append(f"unknown option '{str(key)[:40]}'")
            continue
        if target not in o["targets"]:
            errors.append(f"{o['label']}: not for a {target} run")
            continue
        clean, error = _check(o, value)
        if error:
            errors.append(error)
            continue
        if clean in (False, "") and o["kind"] != "bool":
            continue
        if clean is True:
            why = _authorized(o, context)
            if why:
                errors.append(f"{o['label']}: {why}")
                continue
        out[key] = clean
    return out, errors


def env_for(values: dict) -> dict[str, str]:
    """The validated values as the run's environment (an option left out keeps .env's value)."""
    env = {}
    for key, value in values.items():
        o = BY_KEY[key]
        if o["kind"] == "bool":
            env[o["env"]] = (o.get("true", "1") if value else o.get("false", "0"))
        else:
            env[o["env"]] = str(value)
    return env


def effective(target: str, values: dict | None, context: dict | None = None) -> dict:
    """What a run would use: per option its value and where it comes from, with secrets as 'set' / 'not set' only,
    and whether it is on, off or blocked (why). Plus the validation errors."""
    chosen, errors = validate(target, values, context)
    rows = []
    for o in OPTIONS:
        if target not in o["targets"]:
            continue
        if o["key"] in chosen:
            raw, source = chosen[o["key"]], "this run"
        elif _env_value(o):
            raw, source = _env_value(o), ".env"
        else:
            raw, source = o["default"], "default"
        if o["kind"] == "bool" and isinstance(raw, str):
            raw = raw.strip().lower() in ("1", "true", "yes")
        shown = ("set" if raw else "not set") if o["kind"] == "secret" else raw
        on = bool(raw)
        status = "on" if on else "off"
        if on and o["kind"] == "bool":
            why = _authorized(o, context or {})
            if why:
                status = f"blocked: {why}"
        if on and capability(o)["status"] == "unsupported":
            status = "unsupported: " + capability(o)["note"]
        rows.append({"key": o["key"], "label": o["label"], "group": o["group"], "value": shown, "source": source,
                     "status": status})
    return {"target": target, "options": rows, "errors": errors}
