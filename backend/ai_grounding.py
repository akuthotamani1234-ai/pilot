"""Reject common unsupported AI assertions before they become executable tests.

Grounding rules (reusable — never site-specific hardcoding):
  * selectors / headings / controls / expected messages must appear in observed page state or an explicit contract
  * invented business records (e.g. "John Doe") are refused unless seeded/observed
  * brittle toast-wrapper / icon class matches are refused; prefer message text + semantic severity
  * role-based tables are fine without assuming a native <table>
  * failures here are exploratory/unsupported reasons — never confirmed product defects
"""
import ast
import json
import re
from urllib.parse import urlparse

# Common invented demo people — not evidence unless the page/contract actually lists them.
INVENTED_PEOPLE = re.compile(
    r"\b(john(?:\s+doe)?|jane(?:\s+doe)?|foo\s+bar|asdf|lorem(?:\s+ipsum)?|test\s+user\s+1)\b",
    re.I,
)
# Toast / snackbar wrapper shells that AI often matches by class instead of message+severity.
TOAST_WRAPPER = re.compile(
    r"(?:^|[.#\[ ])(?:oxd-toast|toast(?:-container)?|snackbar|MuiSnackbar|alert-wrapper|notification-wrapper)\b",
    re.I,
)
NATIVE_TABLE_ONLY = re.compile(r"^table(?:\s|>|$)|^\s*table\b", re.I)


def account_permission_reason(case: dict, *, allow_signup: bool, has_account: bool) -> str:
    text = " ".join([str(case.get("title") or ""), str(case.get("expected") or ""),
                     *map(str, case.get("steps") or [])]).lower()
    signup = re.search(r"sign ?up|register|registration|create an account", text)
    submits = re.search(r"submit|register|creat|success", text)
    if signup and submits and not allow_signup:
        return "Account creation was not approved for this run"
    negative = re.search(r"wrong|invalid|incorrect|reject|nonexistent|does not exist|not log|fail", text)
    if re.search(r"log ?in|sign ?in", text) and not negative and not has_account:
        if re.search(r"logged in|welcome|dashboard|success|test account", text):
            return "A successful login needs an approved test account"
    return ""


def _observed_text(pages: list[dict], requirements: str = "") -> str:
    bits = [requirements or ""]
    for page in pages:
        bits.append(str(page.get("title") or ""))
        for h in page.get("headings", []):
            bits.append(str(h.get("text", "") if isinstance(h, dict) else h))
        for b in page.get("behaviour", []):
            bits.append(str(b.get("message") or ""))
        bits.extend(str(m) for m in (page.get("seen") or {}).get("messages", []) or [])
        for group in ("buttons", "inputs", "links", "forms", "assertion_elements"):
            for el in page.get(group, []) or []:
                bits.append(str(el.get("text") or el.get("label") or el.get("name") or el.get("placeholder") or ""))
        for name in (page.get("itemNames") or page.get("productNames") or [])[:40]:
            bits.append(str(name))
        for row in (page.get("tables") or []):
            for cell in (row.get("sample") or row.get("headers") or row.get("columns") or [])[:40]:
                bits.append(str(cell))
            for sample in (row.get("sample_rows") or [])[:5]:  # (values the table really showed)
                bits.extend(str(cell) for cell in sample[:12])
    return " ".join(bits).casefold()


def _observed_selectors(pages: list[dict]) -> set[str]:
    out: set[str] = set()
    for page in pages:
        for group in ("buttons", "inputs", "links", "forms", "hovers", "draggables", "assertion_elements"):
            for el in page.get(group, []) or []:
                sel = el.get("selector")
                if isinstance(sel, str) and sel.strip():
                    out.add(sel.strip())
                if group == "forms":
                    sub = (el.get("submit") or {}).get("selector")
                    if isinstance(sub, str) and sub.strip():
                        out.add(sub.strip())
                    for field in el.get("fields") or []:
                        fsel = field.get("selector")
                        if isinstance(fsel, str) and fsel.strip():
                            out.add(fsel.strip())
        cards = (page.get("itemLinks") or {}).get("selector")  # the listed items (product cards), in display order
        if isinstance(cards, str) and cards.strip():
            out.add(cards.strip())
            out.add(re.split(r"\s*>\s*|\s+", cards.strip())[-1])  # (the card on its own: div.inventory_item)
        for t in page.get("tables") or []:
            for key in ("selector", "search", "page_size", "row_selector", "cell_selector"):
                sel = t.get(key)
                if isinstance(sel, str) and sel.strip():
                    out.add(sel.strip())
            if t.get("selector") and t.get("row_selector"):  # (the rows of THIS table)
                row = t["row_selector"].strip()
                bare = re.sub(r":has\([^()]*(\([^()]*\))?[^()]*\)", "", row).strip()  # (the AI may drop the filter)
                for r in {row, bare}:
                    out.add(f"{t['selector'].strip()} {r}")
                    out.add(r)
                    if t.get("cell_selector"):
                        out.add(f"{t['selector'].strip()} {r} {t['cell_selector'].strip()}")
    return out


def invented_record_problem(text: str, pages: list[dict], requirements: str = "") -> str | None:
    """Reject invented business people/records unless they appear in observation or requirements."""
    known = _observed_text(pages, requirements)
    for match in INVENTED_PEOPLE.finditer(text or ""):
        name = match.group(0).strip()
        if name.casefold() not in known:
            return (f"Invented business record {name!r} was not observed or seeded. "
                    "Use run-owned tagged data or an observed/required name — unsupported, not a product defect")
    return None


def grounding_problem(code: str, pages: list[dict], requirements: str = "") -> str | None:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None  # the existing syntax validator reports this
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    messages = [str(b.get("message") or "") for page in pages for b in page.get("behaviour", [])]
    messages += [str(message) for page in pages for message in (page.get("seen") or {}).get("messages", [])]
    messages.append(requirements)
    known_messages = " ".join(messages).casefold()
    known_text = _observed_text(pages, requirements)
    headings = {str(h.get("text", "") if isinstance(h, dict) else h).strip().casefold()
                for page in pages for h in page.get("headings", [])}
    headings.update(str(c["name"]).strip().casefold() for p in pages
                    for c in (p.get("component_inventory") or {}).get("components", [])
                    if c.get("kind") == "heading" and c.get("name") and c.get("visible"))
    import json
    evidence = json.dumps(pages, ensure_ascii=False).casefold() + " " + requirements.casefold()
    observed_selectors = [str(item.get("selector") or "") for page in pages
                          for group in ("inputs", "buttons", "links", "forms", "tables", "behaviour")
                          for item in page.get(group, []) if isinstance(item, dict)]
    observed_sels = _observed_selectors(pages)
    collections = {(p.get("itemLinks") or {}).get("selector") for p in pages
                   if len((p.get("itemLinks") or {}).get("links") or []) > 1}
    # Case / step text may also invent people outside the script AST constants — checked on whole code.
    # (a value the test TYPES into a form - a checkout's first name - is its own test data, not a record it claims
    # exists; checking later that the page shows what it typed is fine too)
    typed = {a.value for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr in ("fill", "type", "press_sequentially") for a in n.args[-1:]
             if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.strip()}
    scan = code
    for value in sorted(typed, key=len, reverse=True):
        scan = scan.replace(value, " ")
    people = invented_record_problem(scan, pages, requirements)
    if people:
        return people

    row_selectors = {sel for sel in observed_sels if "[role=row]" in sel or sel.endswith(("tbody tr", " tr"))}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_expect_new_message"
                and len(node.args) >= 3 and isinstance(node.args[2], ast.Constant)):
            wording = str(node.args[2].value).strip().casefold()
            if not wording or wording not in known_messages:
                return "The expected feedback was not observed or required."
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        expect_call = node.func.value
        if (isinstance(expect_call, ast.Call) and isinstance(expect_call.func, ast.Name)
                and expect_call.func.id == "expect" and expect_call.args):
            target = expect_call.args[0]
            if (isinstance(target, ast.Call) and isinstance(target.func, ast.Attribute)
                    and target.func.attr == "locator" and target.args and isinstance(target.args[0], ast.Constant)):
                sel = target.args[0].value
                if sel in collections and node.func.attr in ("to_be_visible", "to_be_hidden"):
                    return "A single-element assertion targets a known collection. Verify the expected item identities."
                if (sel == "body" and node.func.attr in ("to_contain_text", "to_have_text")
                        and node.args and isinstance(node.args[0], ast.Constant) and pages):
                    value = str(node.args[0].value).strip().casefold()
                    if value and ((value not in evidence and value not in {t.casefold() for t in typed})
                                  or "alert: " + value in known_messages):
                        return "Body text is not evidence for this message. Check the newly observed dialog or visible feedback."
        # expect(<a table's rows>).to_have_count(3): how many rows a search shows is not known in advance
        if node.func.attr == "to_have_count" and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, int) and node.args[0].value > 0:
            target = node.func.value
            if isinstance(target, ast.Call) and target.args:
                inner = target.args[0]
                if isinstance(inner, ast.Call) and inner.args and isinstance(inner.args[0], ast.Constant) \
                        and str(inner.args[0].value).strip() in row_selectors:
                    return ("Do not assume how many rows a search or list shows (to_have_count with a number). "
                            "Check that EVERY shown row contains the searched value (loop over rows.all()), or "
                            "that at least one row is shown - unsupported assertion, not a product defect")
        if node.func.attr == "goto" and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str) and pages:
            host = urlparse(node.args[0].value).hostname
            hosts = {urlparse(str(page.get(k) or "")).hostname for page in pages for k in ("url", "final_url")}
            if host and host not in hosts:
                return ("page.goto to a website that was not explored: " + node.args[0].value +
                        " - use the full url of an observed page from PAGES")
        if node.func.attr == "locator" and node.args and isinstance(node.args[0], ast.Constant):
            selector = node.args[0].value
            if not isinstance(selector, str):
                continue
            qualified = re.fullmatch(r"([a-zA-Z][\w-]*)#([\w-]+)", selector)
            if qualified:
                tagged = {s for s in _dom(pages, "tag_ids") if s.endswith("#" + qualified[2].casefold())}
                if tagged and selector.casefold() not in tagged:
                    return "The tag conflicts with the observed element: " + selector
            heading = re.fullmatch(r"""h[1-6]:has-text\((["'])(.+?)\1\)""", selector, re.I)
            if heading and heading[2].strip().casefold() not in headings and pages:
                return "The heading name was not observed: " + heading[2]
            if re.fullmatch(r"#[\w-]+", selector) and not any(selector in known for known in observed_selectors) \
                    and selector[1:].casefold() not in _dom(pages, "ids"):
                return "The selector was not observed: " + selector
            if re.search(r"(^|[\s>,])(?:table|thead|tbody|th)(?=[\s>.#\[:]|$)", selector) and not any(
                    re.match(r"(?:table|thead|tbody|th)\b", known) for known in observed_selectors):
                return "Native table selectors are unsupported by the captured controls; use observed table roles and selectors"
            if selector.strip().startswith("text=") or ">> text=" in selector:
                return ("Use observed link selectors or get_by_role with an exact name; "
                        "broad text= locators also match descriptions")
            if TOAST_WRAPPER.search(selector) and "text=" not in selector and "has-text" not in selector:
                return ("Prefer the toast/alert message text and semantic severity "
                        "(error/ok via role=alert / status), not a brittle toast wrapper/icon selector")
            bare = re.sub(r"\[[^\]]*\]|\"[^\"]*\"|'[^']*'|:has-text\([^)]*\)|:text\([^)]*\)", " ", selector)
            classes = re.findall(r"\.([A-Za-z_][\w-]*)", bare)
            unseen = [c for c in classes if c.casefold() not in evidence and c.casefold() not in _dom(pages, "classes")]
            if unseen and pages:
                return ("The selector was not observed: " + selector + " (class ." + unseen[0] +
                        " is in no observed page) - use a selector from PAGES")
            if NATIVE_TABLE_ONLY.match(selector.strip()) and "role" not in selector:
                # Allow only when a native table was observed; otherwise ask for role-based grid.
                has_native = any((t.get("selector") or "").startswith("table") or t.get("native")
                                 for page in pages for t in page.get("tables") or [])
                if not has_native:
                    return ("Do not assume a native <table>; use an observed role=table / grid / rowgroup "
                            "selector from the page model")
            if re.fullmatch(r"h[1-6]", selector.strip(), re.I):
                parent = node
                count_only = False
                for _ in range(5):
                    parent = parents.get(parent)
                    if parent is None:
                        break
                    if isinstance(parent, ast.Attribute) and parent.attr in ("count", "to_have_count"):
                        count_only = True
                if not count_only:
                    return ("Bare heading selectors are ambiguous and the document title is not a heading. "
                            "Use observed heading names or expect(page).to_have_title")
            # Long CSS ids/classes that look recorded but never appeared in observation — reject (hard).
            in_dom = bool(_ident_values(selector)) and all(
                v.casefold() in _dom(pages, "classes") | _dom(pages, "ids") | _dom(pages, "test_ids")
                for v in _ident_values(selector))  # (every class / id / test id it names is in a real page's DOM)
            if (observed_sels and selector.strip() not in observed_sels and not in_dom
                    and re.search(r"[#.\[]", selector) and len(selector.strip()) > 3
                    and not selector.strip().startswith(("text=", "xpath=", "internal:"))):
                return (f"Selector {selector.strip()!r} was not observed on the page. "
                        "Use get_by_role / get_by_label against an observed control — "
                        "unsupported locator, not a product defect")
        if node.func.attr == "get_by_text":
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                value = node.args[0].value.strip()
                if value and value.casefold() not in evidence:
                    return "The text or business record was not observed or required: " + repr(value)
            if not any(k.arg == "exact" and isinstance(k.value, ast.Constant) and k.value.value is True for k in node.keywords):
                return "Use exact=True for text locators, or an observed role/name or href selector"
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                needle = node.args[0].value.strip()
                if needle and needle.casefold() not in known_text:
                    people = invented_record_problem(needle, pages, requirements)
                    if people:
                        return people
                    if INVENTED_PEOPLE.search(needle):
                        return (f"Text {needle!r} was not observed on the page or in requirements. "
                                "Unsupported assertion — not a confirmed product defect")
        if (node.func.attr == "get_by_role" and node.args and isinstance(node.args[0], ast.Constant)
                and node.args[0].value == "heading"):
            name = next((k.value.value for k in node.keywords
                         if k.arg == "name" and isinstance(k.value, ast.Constant)), None)
            if isinstance(name, str) and name.strip().casefold() not in headings:
                return ("The heading name was not observed: " + repr(name)
                        + ". Document titles and menu labels are not heading evidence")
        if (node.func.attr == "get_by_role" and node.args and isinstance(node.args[0], ast.Constant)
                and node.args[0].value in ("table", "grid", "row", "rowgroup", "columnheader", "cell")):
            # Role-based tables are explicitly allowed even when no native <table> exists.
            pass
    for assertion in (n for n in ast.walk(tree) if isinstance(n, ast.Assert)):
        if not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_said"
                   for n in ast.walk(assertion)):
            continue
        for compare in (n for n in ast.walk(assertion) if isinstance(n, ast.Compare)):
            if isinstance(compare.left, ast.Constant) and isinstance(compare.left.value, str) and any(
                    isinstance(op, ast.In) for op in compare.ops):
                expected = compare.left.value.casefold().removeprefix("alert: ").strip()
                if expected and expected not in known_messages:
                    return ("The asserted message text was not observed or required: "
                            + repr(compare.left.value)
                            + ". Check a grounded result or explicitly skip unknown evidence")
    return None


def unsupported_reason(problem: str) -> str:
    """Human-facing skip/block reason: exploratory/unsupported, never a product-defect claim."""
    text = (problem or "").strip() or "The proposed script is not grounded in observed page state or a contract"
    if text.lower().startswith("unsupported"):
        return text
    return f"Unsupported (exploratory): {text}. Not reported as a product defect."


# ---------------------------------------------------------------- selector recovery (before a test is given up)
#
# The AI often names a REAL element with the wrong attribute ('[data-testid="cart-link"]' where the page has
# '[data-test="cart-link"]', '#cart-link' for '[data-test="cart-link"]'). Before the code is refused, every selector
# the pages do not have is matched to the observed controls by its identifying value: exactly one observed selector
# carrying the same value -> it is used instead. Only HOW an element is found changes; no check changes; a value that
# matches nothing or several controls is left as it is (and the code is then refused / retried as before).
SELECTOR_VALUES = re.compile(r"""\[\s*[\w:-]+\s*[*^$~|]?=\s*["']?([^"'\]]+)["']?\s*\]|#([\w-]+)|\.([\w-]+)""")
ADDRESS_METHODS = {"locator", "query_selector", "query_selector_all", "wait_for_selector", "click", "fill", "check",
                   "uncheck", "hover", "select_option", "is_visible", "text_content", "inner_text", "type", "press"}


def _ident_values(selector: str) -> list[str]:
    return [v for g in SELECTOR_VALUES.findall(selector or "") for v in g if v and len(v) >= 3]


DOM_ATTR = re.compile(r"""\b(class|id|data-test|data-testid|data-qa|data-cy|name)\s*=\s*["']([^"']{1,200})["']""", re.I)


# A scalar field's observed component, for reads immediately following an exact route check.
# Keep only unambiguous fields and static CSS identifiers. Never collect text or field values.
COMPONENT_READS = """() => {
    const reads = {};
    const repeated = new Set();
    const nodes = [...document.querySelectorAll('[data-test],[data-testid]')].slice(0, 1500);
    for (const el of nodes) {
        const attr = el.hasAttribute('data-test') ? 'data-test' : 'data-testid';
        const id = el.getAttribute(attr);
        if (!/^[a-zA-Z][a-zA-Z0-9_-]{0,79}$/.test(id)) continue;
        const selector = '[' + attr + '="' + id + '"]';
        if (repeated.has(selector)) continue;
        if (document.querySelectorAll(selector).length !== 1) { repeated.add(selector); continue; }
        const parent = el.parentElement;
        if (!parent) continue;
        for (const name of parent.classList) {
            if (!/^[a-zA-Z][a-zA-Z0-9_-]{0,79}$/.test(name)) continue;
            if (document.querySelectorAll('.' + name).length === 1) {
                reads[selector] = '.' + name + ' ' + selector;
                break;
            }
        }
    }
    return {url: location.href, reads, repeated: [...repeated]};
}"""


def dom_tokens(html: str, limit: int = 3000) -> dict:
    """The class names, ids and test ids a page's real DOM has (from the HTML the crawler saw) - so a selector built from
    them is grounded in evidence even when the crawler did not list that element as a control."""
    classes, ids, tests = set(), set(), set()
    for attr, value in DOM_ATTR.findall(html or ""):
        attr = attr.lower()
        if attr == "class":
            classes.update(v for v in value.split() if re.fullmatch(r"[A-Za-z_][\w-]*", v))
        elif attr == "id":
            ids.add(value.strip())
        else:
            tests.add(value.strip())
    from html.parser import HTMLParser

    class Tags(HTMLParser):
        def handle_starttag(self, tag, attrs):
            ident = dict(attrs).get("id")
            if ident:
                tags.add(f"{tag}#{ident}")

    tags = set()
    Tags().feed(html or "")
    return {"classes": sorted(classes)[:limit], "ids": sorted(ids)[:limit], "test_ids": sorted(tests)[:limit],
            "tag_ids": sorted(tags)[:limit]}


def _dom(pages: list[dict], kind: str) -> set[str]:
    return {v.casefold() for p in pages for v in ((p.get("dom_tokens") or {}).get(kind) or [])}


SNAP_PARTS = re.compile(r"""\[\s*([\w:-]+)\s*([*^$~|]?)=\s*["']?([^"'\]]+)["']?\s*\]|#([\w-]+)|\.([\w-]+)""")
IDENTIFIER_ATTRS = {"id", "name", "data-test", "data-testid", "data-test-id", "data-qa", "data-cy"}


def _snap_keys(selector: str) -> list[tuple[str, str]]:
    """(kind, value) of each identifying part. An id, a test id or a name identify ONE control ("ident"); a class names
    a GROUP ("class"); any other attribute only matches the same attribute. A partial match ('*=', '^=' ...) is
    ("partial", ...): it never snaps - an exact selector would mean something narrower."""
    keys = []
    for attr, op, value, ident, cls in SNAP_PARTS.findall(selector or ""):
        if ident:
            keys.append(("ident", ident.lower()))
        elif cls:
            keys.append(("class", cls.lower()))
        elif op:
            keys.append(("partial", value.lower()))
        elif attr.lower() == "class":
            keys.append(("class", value.strip().lower()))
        else:
            keys.append(("ident" if attr.lower() in IDENTIFIER_ATTRS else f"attr:{attr.lower()}", value.strip().lower()))
    return [k for k in keys if len(k[1]) >= 3]


def snap_selectors(code: str, pages: list[dict]) -> tuple[str, list[tuple[str, str]]]:
    """Replace each unobserved CSS selector by the ONE observed selector with the same identifying value.
    Returns (code, [(was, now)])."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code, []
    observed = _observed_selectors(pages)
    by_value: dict[tuple[str, str], set[str]] = {}
    for sel in observed:
        for key in _snap_keys(sel):
            by_value.setdefault(key, set()).add(sel)
    swaps: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in ADDRESS_METHODS and node.args and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            continue
        selector = node.args[0].value.strip()
        if not selector or selector in observed or selector.startswith(("text=", "internal:", "xpath=", "//")) \
                or not re.search(r"[#.\[]", selector) or ">>" in selector:
            continue
        # only a SIMPLE selector naming one element by one value: a compound one ('#a + .b', 'x > y', 'a, b') means
        # something a swap could change
        if re.search(r"[\s+>~,]", re.sub(r"\[[^\]]*\]", "", selector)):
            continue
        keys = _snap_keys(selector)
        if len(keys) != 1 or keys[0][0] == "partial":
            continue
        candidates = by_value.get(keys[0], set())
        if len(candidates) == 1:
            now = next(iter(candidates))
            if (selector, now) not in swaps:
                swaps.append((selector, now))
    for was, now in swaps:
        code = code.replace(repr(was), repr(now)).replace(json.dumps(was), json.dumps(now)) \
            .replace(f"'{was}'", repr(now)).replace(f'"{was}"', json.dumps(now))
    return code, swaps


def observed_controls_hint(pages: list[dict], limit: int = 60) -> str:
    """The real controls (selector + what a person sees), for a retry after an unobserved selector."""
    rows = []
    for page in pages:
        for group in ("buttons", "inputs", "links"):
            for el in page.get(group, []) or []:
                sel = el.get("selector")
                if isinstance(sel, str) and sel.strip():
                    rows.append(f"{page.get('slug') or page.get('url')}: {sel.strip()}  "
                                f"({group[:-1]}: {(el.get('text') or el.get('label') or el.get('name') or '')[:40]})")
    return "\n".join(rows[:limit])
