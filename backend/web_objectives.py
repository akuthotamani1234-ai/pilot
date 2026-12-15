"""Translate explicit English instructions into reviewable, page-bound operations."""

import hashlib
import re
from urllib.parse import urlsplit

from .qa_contracts import evaluate, parse_contract, protected
from .safety import Scope, guard_context
from .swarm import open_guarded


def observe(url):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = browser.new_context(service_workers="block")
            guard_context(context, Scope(url, []), [])
            page = context.new_page()
            response, blocked = open_guarded(page, url, timeout=15000)
            if blocked or not response or not response.ok or page.url.rstrip("/") != url.rstrip("/"):
                raise ValueError("Use the exact accessible public page URL.")
            return page.evaluate("""() => {
              const controls = [];
              const nodes = document.querySelectorAll('[id],button,input,select,textarea,a[href],li,[role=alert],[role=status]');
              for (const el of nodes) {
                if (controls.length >= 200) break;
                if (el.matches('input[type=password],input[type=hidden],input[type=file]')) continue;
                const tag = el.localName;
                const name = el.getAttribute('aria-label') || el.labels?.[0]?.firstChild?.textContent?.trim() ||
                    el.getAttribute('placeholder') || (['a','button'].includes(tag) && el.innerText) || el.id || tag;
                const selector = el.id ? '#' + CSS.escape(el.id) : el.name ?
                    tag + '[name=' + CSS.escape(el.name) + ']' : tag;
                controls.push({name:name.slice(0,100), selector, tag, type:el.type || '',
                    submits:!!el.form && el.type === "submit", id:el.id, unique:document.querySelectorAll(selector).length === 1,
                    options:tag === 'select' ? Array.from(el.options,o=>[o.text,o.value]) : []});
              }
              return controls;
            }""")
        finally:
            browser.close()


def normalize(text):
    return " ".join(re.findall(r"\w+", text.lower().replace("_", " ")))


def compile_objectives(url, text, controls, suggest=None):
    flows, review = [], []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        steps, descriptions = [], []
        for clause in re.split(r'\s+then\s+|;\s*', line, flags=re.I):
            clause = clause.strip().rstrip(".")
            action, target, value = parse_clause(clause)
            inferred = False
            if action == "assert_url":
                if not value.startswith("/") or value.startswith("//") or urlsplit(value).netloc:
                    raise ValueError("Specify an exact same-site URL path beginning with /.")
                selector = "html"
                label = "current URL"
            else:
                key = normalize(target)
                matches = [c for c in controls if key in (normalize(c["name"]), normalize(c["id"]))]
                if action == "assert_count":
                    tags = {c["tag"] for c in controls if c["tag"] == key}
                    if not tags:
                        raise ValueError("Name an observed collection tag such as li.")
                    selector = label = key
                else:
                    candidates = [c for c in controls if c["unique"] and
                                  set(key.split()) & set(normalize(c["name"]).split())]
                    if not matches and len(candidates) == 1:
                        matches = candidates
                    if len(matches) != 1 and suggest and 1 < len(candidates) <= 8:
                        matches = [suggest(target, candidates)]
                        inferred = True
                    if len(matches) != 1 or not matches[0]["unique"]:
                        raise ValueError(f"Use a unique observed label for {target}.")
                    control = matches[0]
                    label, selector = control["name"], control["selector"]
                    if re.search(r'password|secret|token|credit.card|otp|passcode', label + selector, re.I):
                        raise ValueError("Sensitive controls are unsupported.")
                    if action in ("fill", "assert_value", "assert_valid") and control["tag"] not in ("textarea", "input", "select"):
                        raise ValueError("Expected a form field.")
                    if action == "select":
                        values = [v for name, v in control["options"] if name == value]
                        if len(values) != 1:
                            raise ValueError("Select an observed option by its exact label.")
                        value = values[0]
                    if action == "tap" and control.get("submits"):
                        raise ValueError("Generated submissions require a separate authorization path.")
                    if action in ("check", "uncheck") and control["type"] not in ("radio", "checkbox"):
                        raise ValueError("Choose a checkbox or radio button.")
                    if action in ("tap", "check", "uncheck") and protected(label):
                        raise ValueError("Protected actions are unavailable.")
            steps.append(dict(action=action, locator=dict(strategy="css", value=selector), value=value))
            source = "AI suggestion, confirm target" if inferred else "observed control"
            descriptions.append(f"{clause} → {label} ({source})")
        identifier = "objective_" + hashlib.sha256((url + line).encode()).hexdigest()[:16]
        flows.append(dict(id=identifier, title=line, steps=steps, approved=True))
        review.append(dict(id=identifier, steps=descriptions))
    contract = parse_contract(dict(test_environment=True, generated_web=True, flows=flows,
                                   approved_web_ids=[flow["id"] for flow in flows]))
    return {"contract": contract.model_dump(exclude_none=True), "review": review}


def parse_clause(clause):
    patterns = [
        (r'(?:enter|type) "([^"]+)" (?:in|into) "([^"]+)"', "fill"),
        (r'select "([^"]+)" (?:from|in) "([^"]+)"', "select"),
        (r'(click|check|uncheck|clear) "([^"]+)"', "action"),
        (r'(?:verify|expect) "([^"]+)" (?:is|equals|says) "([^"]*)"', "assert_text"),
        (r'(?:verify|expect) "([^"]+)" (?:has value|value equals) "([^"]*)"', "assert_value"),
        (r'(?:verify|expect) "([^"]+)" is (visible|hidden|enabled|disabled|checked|unchecked|valid|invalid)', "state"),
        (r'(?:verify|expect) url (?:is|equals) "([^"]+)"', "assert_url"),
        (r'(?:verify|expect) (?:count of) "([^"]+)" is (\d+)', "assert_count"),
        (r'(?:verify|expect) "([^"]+)" equals ([0-9.()+*/ -]+)', "assert_number"),
    ]
    for pattern, action in patterns:
        match = re.fullmatch(pattern, clause, re.I)
        if not match:
            continue
        if action == "assert_url":
            return action, "", match[1]
        first, second = match.groups()
        if action in ("fill", "select"):
            return action, second, first
        if action == "action":
            verb = first.lower()
            if verb == "clear":
                return "fill", second, ""
            return ("tap" if verb == "click" else verb), second, None
        if action == "state":
            states = {"hidden": "visible", "disabled": "enabled", "unchecked": "checked", "invalid": "valid"}
            state = second.lower()
            return "assert_" + states.get(state, state), first, str(state not in states).lower()
        if action == "assert_number":
            second = str(evaluate(second, {}).normalize())
        return action, first, second
    raise ValueError("Unresolved instruction. Quote each control and literal, separate steps with then, and specify the expected result.")
