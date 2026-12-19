"""Browser adapter for the same approved contracts used by native and hybrid QA."""

import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urldefrag, urlsplit

from .browser_lifecycle import close_guarded_browser, close_guarded_context
from .qa_contracts import contract_cases, membership_control, navigation_assertion, origin, parse_contract
from .qa_oracles import resolve_private_inputs
from .qa_runtime import ContractRuntime
from .safety import Scope, guard_context, redact, read_only_request


def range_rejection(observation, expression):
    """Check rejection, not an assumed presentation of an invalid number."""
    from decimal import Decimal, InvalidOperation

    try:
        attempted, low, high = map(Decimal, expression.split(":"))
        if (not isinstance(observation, dict) or
                any(type(observation.get(key)) is not bool for key in ("valid", "underflow", "overflow", "required"))
                or not all(x.is_finite() for x in (attempted, low, high))
                or low >= high or not (attempted < low or attempted > high)
                or observation["type"] != "number" or Decimal(observation["min"]) != low
                or Decimal(observation["max"]) != high):
            return None
        if observation["value"] == "":
            # Empty optional fields do not establish a validated range rejection.
            return "rejected" if observation["required"] and not observation["valid"] else None
        actual = Decimal(observation["value"])
        if not actual.is_finite():
            return None
    except (InvalidOperation, KeyError, TypeError, ValueError, AttributeError):
        return None
    if actual == attempted:
        invalid_range = observation["underflow"] if actual < low else observation["overflow"]
        return "rejected" if invalid_range and not observation["valid"] else "accepted"
    if low <= actual <= high and observation["valid"]:
        return "rejected"  # clamped or otherwise normalized to a valid number
    return None


def row_verdict(rule, facts):
    """Recompute the relation from redacted aggregate evidence, never a click receipt."""
    if not isinstance(facts, dict) or not isinstance(rule, str):
        return None
    keys = ("before", "after", "added", "removed", "mismatches")
    if any(type(facts.get(k)) is not int or facts[k] < 0 for k in keys):
        return None
    old, new, added, removed, bad = (facts[k] for k in keys)
    if not old or not new or old - removed != new - added or removed > old or bad > new:
        return None
    kind = rule.split(":")[0]
    if facts.get("transport") not in ("GET", "local"):
        return None
    if facts["transport"] == "GET" and (type(facts.get("response")) is not int or not 200 <= facts["response"] < 300):
        return None
    if kind == "expanded":
        limit = facts.get("limit")
        ok = type(limit) is int and new == limit and new > old and removed == 0
    elif kind == "disjoint":
        ok = new > 0 and added == new
    elif kind == "matches":
        ok = new > 0 and bad == 0 and removed > 0
    elif kind == "visible_matches":
        column = re.fullmatch(r"visible_matches:(\d{1,2})", rule)
        matching, retained = facts.get("matching"), facts.get("retained")
        if (not column or facts["transport"] != "local" or facts.get("column") != int(column[1])
                or type(matching) is not int or type(retained) is not int
                or not 0 < matching < old or not 0 <= retained <= min(matching, new)):
            return None
        ok = bad == 0 and matching == retained
    elif kind in ("ascending", "descending"):
        ok = old == new and added == removed == 0 and facts.get("reordered") is True and facts.get("direction") == kind
    elif kind == "difference":
        sample = facts.get("sample")
        if not isinstance(sample, list) or len(sample) != 3 or not all(type(x) is int for x in sample):
            return None
        ok = old == new and added == removed == 0 and bad == 0 and sample[0] - sample[1] == sample[2]
    else:
        return None
    return rule if ok else "inconsistent"


class BrowserContractAdapter:
    def __init__(self, page, start_url, contract, stop_path=None):
        if contract.android_package:
            raise ValueError('These test flows target a native Android app, not a Playwright website')
        if contract.test_mode:
            raise ValueError('These flows were made by Android test mode; run them in an Android Chrome test-mode run')
        self.surface = page
        self.numbers = {}
        self.marker = None
        self.reserved = False
        self.cart_post = None
        self.local_disclosure_url = None
        self.owned_items = {}
        self.expected_form = None
        self.component_trace = []
        self.page, self.start_url, self.contract = page, start_url, contract
        self.stop_path = Path(stop_path) if stop_path else None
        self.origins = {origin(start_url), *[origin(u) for u in contract.allowed_origins]}
        self.approved_destination = None
        self.local_table_only = False
        self.local_result_only = False
        self.workflow_table = None
        self.workflow_grid = False
        self.local_result_request_blocked = False
        self.catalog_search_active = False
        self.search_destination = None
        self.search_status = None
        self.search_response_url = None
        self.document_error = None
        self.document_statuses = []
        self.range_observation = None
        if hasattr(page, "on"):
            page.on("response", self.observe_document_response)

    def observe_document_response(self, response):
        # A successful DOM read does not establish a successful HTTP document.
        # Keep the first bad document response, even if later navigation recovers.
        request = response.request
        try:
            top = request.is_navigation_request() and request.frame == self.page.main_frame
        except Exception:
            # A detached frame or service-worker request is not proof of a top-level document.
            top = False
        if top:
            if (self.search_destination and self.approved_destination == self.search_destination
                    and request.url == self.search_destination and request.method == "GET"
                    and not request.redirected_from and 200 <= response.status < 300):
                self.search_status = response.status
                self.search_response_url = request.url
            if len(self.document_statuses) < 100:
                self.document_statuses.append(response.status)
            if response.status >= 400 and self.document_error is None:
                self.document_error = {"status": response.status, "scope": "main_document"}
                if (self.approved_destination and request.url == self.approved_destination
                        and request.method == "GET" and not request.redirected_from):
                    self.document_error["context"] = "approved_navigation"

    def guard(self):
        from .qa_runtime import _user_stopped

        if _user_stopped(self.stop_path):
            raise InterruptedError("The approved browser flow was stopped by the user")
        if getattr(self, "document_error", None):
            if self.document_error["status"] in (401, 403, 429):
                from .web_state import AccessRestricted
                raise AccessRestricted("Main document access restricted")
            raise ConnectionError("Main document HTTP " + str(self.document_error["status"]))
        if origin(self.page.url) not in self.origins:
            raise ValueError("The browser contract left its approved origins")

        if getattr(self, "local_disclosure_url", None) and self.page.url != self.local_disclosure_url:
            raise ValueError("Disclosure flow left its approved document")
        if getattr(self, "local_result_only", False) and self.page.url != self.start_url:
            raise ValueError("Local collection flow left its approved document")
        if getattr(self, "local_result_request_blocked", False):
            raise ValueError("Collection activity required a request outside its approved local scope")
        if self.contract.strict_web and urldefrag(self.page.url)[0] != self.document_url:
            raise ValueError("The strict flow left its approved document")

    @property
    def document_url(self):
        parsed = urlsplit(self.start_url)
        return parsed._replace(path=parsed.path or "/", fragment="").geturl()

    def context(self, target):
        if target != "native":
            raise ValueError("WebView context steps belong to Android; browser flows use CSS directly")

    def find(self, locator, optional=False):
        self.guard()
        if locator.strategy != "css":
            raise ValueError("Browser contracts require CSS locators")
        selected = self.surface.locator(locator.value)
        if locator.component_tag or locator.item_path:
            if not self.contract.advanced_web or not self.contract.approved_web_ids:
                raise ValueError("Component binding requires reviewed advanced execution")
            if not optional:
                selected.first.wait_for(state="attached", timeout=8000)
            # Resolve in one DOM snapshot. A shared ancestor spanning peers is never a row.
            snapshot = self.page.evaluate_handle("""([nodes,tag,path])=>{
                const visible=nodes.filter(e=>e.getClientRects().length && getComputedStyle(e).visibility==='visible');
                const hits=visible.filter(e=>{
                    if(tag && e.localName!==tag) return false;
                    if(!path) return true;
                    for(let n=e.parentElement;n && n!==document.body;n=n.parentElement){
                        if(visible.some(other=>other!==e && n.contains(other))) return false;
                        const keys=new Set([...n.querySelectorAll('a[href]')].filter(a=>
                            a.origin===location.origin && a.pathname!==location.pathname && !a.search && !a.hash && a.getClientRects().length)
                            .map(a=>a.pathname));
                        if(keys.size) return keys.size===1 && keys.has(path);
                        if(n.matches('article,tr,li,[role=row],[role=listitem]')) return false;
                    }
                    return false;
                });
                return {count:visible.length, matches:hits.length, node:hits.length===1?hits[0]:null}
            }""", [selected.element_handles(), locator.component_tag, locator.item_path])
            info = snapshot.evaluate("s=>({count:s.count,matches:s.matches})")
            self.component_trace.append(dict(**info, binding="item" if locator.item_path else "tag"))
            if not info["matches"] and optional:
                return None
            if info["matches"] != 1:
                raise ValueError("Component identity missing or ambiguous")
            return snapshot.get_property("node").as_element()
        deadline = time.monotonic() + (0 if optional else 8)
        while True:
            self.guard()
            visible = [selected.nth(i) for i in range(selected.count()) if selected.nth(i).is_visible()]
            if visible or time.monotonic() >= deadline:
                break
            self.page.wait_for_timeout(100)
        if not visible and optional:
            return None
        if self.contract.strict_web and len(visible) == 1 and selected.count() == 1:
            return selected
        if self.contract.strict_web or len(visible) != 1:
            raise ValueError("The browser locator must select exactly one visible control")
        return visible[0]

    def validate_price_sort(self, element, value):
        """Scoped to a reviewed native sort selection. No submission or generic tap."""
        import re
        from .qa_contracts import protected
        identity = self.identity(element)
        if (not self.contract.advanced_web or not self.contract.approved_web_ids
                or protected(re.sub(r"\bsort\b", "", identity, flags=re.I))
                or not re.fullmatch(r"price[,_ -](?:asc|desc)", value, re.I)
                or not element.evaluate(r"""(e,v)=>{
                  const option=[...e.options||[]].filter(o=>o.value===v && !o.disabled);
                  return e.matches('select:not([multiple]):enabled') && !e.onchange && !e.onclick &&
                    [e.id,e.name,e.ariaLabel].some(x=>/^sort(?:[ _-]?by)?$/i.test(x||'')) &&
                    (!e.form || (e.form.method==='get' && !e.form.hasAttribute('action') && !e.form.onsubmit &&
                      !e.form.querySelector('input,textarea,button,[type=submit]'))) &&
                    option.length===1 && (/asc$/i.test(v)?/price.*(low.*high|asc)/i:/price.*(high.*low|desc)/i).test(option[0].text)
                }""", value)):
            raise ValueError("Expected a reviewed local price direction control")

    def validate_control(self, element, action):
        from .qa_contracts import protected
        kind = element.evaluate("e => e.type || e.localName")
        if protected(self.identity(element)) or kind in ("password", "file", "hidden", "reset"):
            raise ValueError("Protected or submitting control")
        if action == "fill" and kind == "date" and self.contract.advanced_web:
            if not element.evaluate("""e=>e.required && !e.min && !e.max && !e.readOnly &&
                !e.onchange && !e.oninput && ['', '1', 'any'].includes(e.step)"""):
                raise ValueError("Date constraints changed")
            return
        if action == "fill" and kind not in ("text", "textarea", "search", "number"):
            raise ValueError("Unsupported input type")
        if action == "search":
            if not element.evaluate("""el => /\\bsearch\\b/i.test([el.id,el.name,el.innerText,el.ariaLabel]
                    .join(' ').replace(/[_-]/g,' ')) && (!el.form || el.form.method === 'get')"""):
                raise ValueError("Only an identified read-only search is permitted")
        if action == "tap" and element.evaluate("e => !!e.form || !!e.closest('form')"):
            raise ValueError("Generated form submissions are unavailable")

    def bind_table(self, flow, *, filled=False):
        """Recompile the approved observations, including exact destination, before dispatch."""
        from .web_objectives import TABLE_SAMPLE, table_cases
        from .qa_contracts import Flow

        self.guard()
        if self.page.url != self.start_url or self.surface != self.page:
            raise ValueError("Table entry changed")
        self.page.wait_for_load_state("domcontentloaded", timeout=8000)
        selector = flow.steps[-1].locator.value
        self.page.locator(selector).wait_for(state="visible", timeout=5000)
        self.table_id = selector.split(":")[0].partition("#")[2] or None
        sample = self.page.evaluate(TABLE_SAMPLE, self.table_id)
        if not sample:
            raise ValueError("No unambiguous public table")
        if filled:
            field = flow.steps[3]
            matches = [c for c in sample["controls"] if c.get("id") and "#" + c["id"] == field.locator.value]
            if len(matches) != 1 or matches[0]["initial"] != field.value:
                raise ValueError("Changed query input")
            matches[0]["initial"] = ""
        candidates = table_cases(sample, self.page.url)
        if not any(Flow.model_validate(raw) == flow for raw in candidates):
            raise ValueError("Control, route, schema or witness differs from approval")
        self.table_before = sample
        self.table_flow = flow
        route = next((s.value for s in flow.steps if s.action == "assert_url"), None)
        self.local_table_only = not route
        if route:
            self.approved_destination = self.search_destination = self.page.url + "?" + route.split("?", 1)[1]
            self.search_status = None

    def observe_rows(self, rule):
        from .web_objectives import TABLE_SAMPLE

        current = self.page.evaluate(TABLE_SAMPLE, self.table_id)
        if not current or current["columns"] != self.table_before["columns"]:
            return None
        if self.search_destination and (not self.search_status or self.page.url != self.search_destination):
            return None
        before = self.table_before["rows"]
        after = current["rows"]
        from collections import Counter

        previous, observed = (Counter(map(tuple, rows)) for rows in (before, after))
        added = sum((observed - previous).values())
        removed = sum((previous - observed).values())
        facts = dict(
            before=len(before),
            after=len(after),
            added=added,
            removed=removed,
            response=self.search_status,
            transport="GET" if self.search_destination else "local",
            mismatches=0,
        )
        kind, *indices = rule.split(":")
        if kind == "expanded":
            facts["limit"] = int(next(s.value for s in self.table_flow.steps if s.action == "select"))
        elif kind == "matches":
            control = next(s for s in self.table_flow.steps if s.action in ("select", "fill"))
            term = control.value
            if control.action == "select":
                term = next(
                    label
                    for c in self.table_before["controls"]
                    if c.get("selector") == control.locator.value
                    for v, label in c["options"]
                    if v == term
                )
            facts["mismatches"] = sum(row[int(indices[0])].casefold() != term.casefold() for row in after)
        elif kind == "visible_matches":
            from .qa_values import fingerprint, snapshot_witness

            column = int(indices[0])
            term = self.table_flow.steps[1].value
            matching = Counter({row: count for row, count in previous.items()
                                if term.casefold() in row[column].casefold()})
            facts.update(column=column, query_digest=fingerprint(term),
                         before_rows_digest=fingerprint(snapshot_witness(self.table_before)),
                         matching=sum(matching.values()), retained=sum((matching & observed).values()),
                         mismatches=sum(term.casefold() not in row[column].casefold() for row in after))
        elif kind in ("ascending", "descending"):
            from .qa_contracts import finite_decimal

            values = [finite_decimal(r[int(indices[0])]) for r in after]
            facts["reordered"] = before != after
            facts["direction"] = (
                "ascending"
                if values == sorted(values)
                else "descending"
                if values == sorted(values, reverse=True)
                else "unordered"
            )
        elif kind == "difference":
            a, b, c = map(int, indices)
            facts["mismatches"] = sum(int(r[a]) - int(r[b]) != int(r[c]) for r in after)
            facts["sample"] = [int(after[0][a]), int(after[0][b]), int(after[0][c])]
        self.rows_observation = facts
        return row_verdict(rule, facts)

    def validate_retrieval(self, flow, button, *, filled):
        if flow.basis == "Reviewed catalog retrieval":
            from .web_objectives import CATALOG_SEARCH
            from urllib.parse import quote

            field = flow.steps[2]
            observed = self.page.evaluate(CATALOG_SEARCH, field.value if filled else "")
            here = urlsplit(self.page.url)
            if (self.page.url != self.document_url or here.query or here.fragment or len(observed) != 1
                    or observed[0]["field"] != field.locator.value
                    or observed[0]["button"] != flow.steps[4].locator.value):
                raise ValueError("Catalog search control changed")
            path = (here.path or "/") + "?" + observed[0]["key"] + "=" + quote(field.value, safe="")
            if path != flow.steps[5].value:
                raise ValueError("Catalog search destination differs from approval")
            self.search_destination = here._replace(query=path.split("?", 1)[1]).geturl()
            self.catalog_search_active = True
            if filled:
                self.approved_destination = self.search_destination
            return
        from .web_objectives import GET_SEARCH, safe_detail
        from urllib.parse import urlencode
        term = flow.steps[2].value
        form = button.evaluate(GET_SEARCH, term if filled else "")
        if not form or "#" + form["id"] != flow.steps[2].locator.value:
            raise ValueError("Search form changed before submission")
        path = form["path"] + "?" + urlencode({form["name"]:term})
        if path != flow.steps[5].value or not safe_detail(self.page.url, origin(self.page.url)+form["path"]):
            raise ValueError("Search destination differs from reviewed route")
        self.search_destination = urlsplit(self.page.url)._replace(
            path=form["path"], query=urlencode({form["name"]:term}), fragment="").geturl()
        if filled:
            self.approved_destination = self.search_destination

    def validate_disclosure(self, element, button, panel):
        """Revalidate the declared link between the live button and hidden panel."""
        from .web_state import REPLAY_REVEAL, reveal_steps
        observed = reveal_steps(element.evaluate(REPLAY_REVEAL))
        if (not observed or not self.contract.advanced_web or not self.contract.approved_web_ids
                or observed[1]["locator"]["value"] != button or observed[0]["locator"]["value"] != panel):
            raise ValueError("Observed disclosure binding no longer matches the approved path")
        self.local_disclosure_url = self.page.url

    def validate_isolated_navigation(self, element, expected_path, *, numbered=False):
        """Recheck the live link before a concurrent worker may follow it."""
        from .qa_contracts import public_destination
        from .web_objectives import safe_detail
        if numbered:
            from .qa_contracts import public_route_path
            here = urlsplit(self.page.url)
            if (here.query or here.fragment or not public_route_path(here.path)
                    or expected_path != here.path + "?page=2"
                    or not element.evaluate("""a=>a.innerText.trim()==='2' && a.matches('a[href]') && (
                       (a.matches('li > a[href]') && a.parentElement.parentElement.matches('ul,ol,nav,[role=navigation]')
                       && a.parentElement.parentElement.querySelector(':scope > li[aria-current=page]')?.innerText.trim()==='1')
                       || (a.parentElement.matches('nav,[role=navigation],.pagination,.paging')
                       && a.parentElement.querySelector(':scope > a:not([href])')?.innerText.trim()==='1'))""")):
                raise ValueError("Numbered destination no longer matches the approved collection")
        elif not public_destination(expected_path):
            raise ValueError("Concurrent navigation needs an exact approved destination")
        address = element.evaluate("""e=>{
          const a=e.closest('a[href]');
          if(!a || a.closest('form,[contenteditable],[role=dialog]') ||
             a.hasAttribute('download') || a.hasAttribute('onclick') || a.onclick ||
             e.hasAttribute('onclick') || e.onclick ||
             (a.target && a.target!=='_self')) return null;
          return a.href;
        }""")
        if not address:
            raise ValueError("Concurrent navigation requires an ordinary public link")
        target = urlsplit(address)
        actual_route = target.path + ("?" + target.query if target.query else "")
        if (actual_route != expected_path or target.fragment
                or not safe_detail(self.start_url, address)):
            raise ValueError("Concurrent navigation no longer matches the approved public link")
        self.approved_destination = address
        if target.query:
            # Reuse the strict GET response gate; history.pushState is insufficient.
            self.search_destination = address
            self.search_status = None

    def observe_public_destination(self, destination, deadline):
        """Use only the exact public GET just bound to the current link."""
        from .web_state import ready
        self.guard()
        if not destination or destination != self.approved_destination:
            raise ValueError("No matching live navigation approval")
        self.approved_destination = None
        ready(self.page, destination, deadline=deadline)
        self.guard()

    def observe_state(self, assertion):
        try:
            self.guard()
            self.model.sample(assertion, assertion)
        except Exception:
            self.model.data["unknown"].append("State unavailable at " + assertion)

    def track_membership(self, flow):
        """Join visible links to read-only list responses. Retain no response bodies."""
        import re
        self.filter_locator = membership_control(flow.steps)
        if self.filter_locator is None:
            raise ValueError("Membership filter is not independently specified")
        from .qa_contracts import facet_order_control, property_start
        self.facet_order_active = facet_order_control(flow.steps) is not None
        start = property_start(flow.steps)
        self.membership_path = next((step.value for step in reversed(flow.steps[:start])
                                     if step.action == "assert_url"), urlsplit(self.start_url).path or "/")
        self.item_metadata = {}
        self.initial_items = None
        self.membership_trace = []
        self.membership_observation = None
        self.order_observation = None
        pending = {}

        def remember(request):
            # Bind evidence at request dispatch, not just at response arrival:
            # a late entry-page response must not become destination evidence.
            if (len(pending) < 500 and urlsplit(self.page.url).path == self.membership_path
                    and request.resource_type in ("xhr", "fetch")
                    and read_only_request(request, self.start_url)):
                pending[id(request)] = request

        def collect(response):
            request = response.request
            if (pending.pop(id(request), None) is not request
                    or urlsplit(self.page.url).path != self.membership_path
                    or request.resource_type not in ("xhr", "fetch") or not response.ok
                    or not read_only_request(response.request, self.start_url)
                    or not response.headers.get("content-type", "").startswith("application/json")):
                return
            try:
                source = urlsplit(self.start_url)
                remote = urlsplit(response.url)
                if (remote.scheme != source.scheme or not remote.hostname or not source.hostname
                        or (remote.hostname != source.hostname and not remote.hostname.endswith("." + source.hostname))):
                    return
                payload = response.json()
                records = payload.get("data") if isinstance(payload, dict) else payload
                if not isinstance(records, list):
                    return
                for record in records:
                    if not isinstance(record, dict) or "id" not in record:
                        continue
                    key = str(record["id"])
                    if not re.fullmatch(r"[\w-]{1,100}", key):
                        continue
                    for kind in ("category", "brand"):
                        obj = record.get(kind)
                        if isinstance(obj, dict) and obj.get("id") is not None:
                            self.item_metadata.setdefault((key, kind), set()).add(str(obj["id"]))
            except Exception:
                return  # Missing response evidence can never satisfy the assertion.
        self.page.on("request", remember)
        self.page.on("response", collect)

    def observe_membership(self, locator, phase):
        from .qa_values import fingerprint
        self.membership_observation = None
        if urlsplit(self.page.url).path != self.membership_path:
            return None
        field = self.find(self.filter_locator, optional=True)
        if field is None:
            return None
        kind = (field.get_attribute("name") or "").removesuffix("_id")
        value = field.get_attribute("value")
        ids = locator.evaluate_all("""els => els.filter(e=>e.getClientRects().length).map(e=>{
            const link=e.closest('a[href]');
            return link && link.origin===location.origin ? link.pathname.split('/').pop() : null;
        })""")
        if not ids or not value or len(set(ids)) != len(ids):
            return None
        facts = [self.item_metadata.get((key, kind), set()) for key in ids]
        if any(len(values) != 1 for values in facts):
            return None
        matches = sum(value in values for values in facts)
        self.membership_observation = dict(kind=kind, value=fingerprint(value), checked=field.is_checked(),
            rows=[fingerprint(key) for key in ids], matches=[value in values for values in facts])
        if phase == "mixed":
            if not 0 < matches < len(ids):
                return None
            self.initial_items = set(ids)
        elif not self.initial_items:
            return None
        elif phase == "matching" and matches != len(ids):
            return "nonmatching"
        elif phase == "restored" and (set(ids) != self.initial_items or not 0 < matches < len(ids)):
            return "different"
        self.membership_trace.append(dict(phase=phase, visible=len(ids), matching=matches))
        return phase

    def wait_for_order_witness(self, step, timeout_s=14):
        """Do not dispatch sorting against an empty catalog or placeholder shell."""
        deadline = time.monotonic() + timeout_s
        while True:
            self.guard()
            if self.observe_property(step) is not None:
                return
            if time.monotonic() >= deadline:
                raise ConnectionError("Comparable collection unavailable before ordering")
            self.page.wait_for_timeout(150)

    def bind_collection_workflow(self, flow):
        from .qa_contracts import Flow
        from .web_objectives import observed_tables, table_cases
        from .web_operations import local_bindings
        from .web_workflows import compose_table

        self.guard()
        self.page.wait_for_load_state("domcontentloaded", timeout=8000)
        self.workflow_grid = False
        if flow.basis == "Observed product grid":
            # Re-verify the grid workflow against the live page, as the table path re-checks
            # observed_tables. Deterministic and tolerant of unstable sidebar ordering: the
            # entry grid must still be present and unpaginated, the step shape must be the
            # expected subset workflow, and the SPECIFIC collection link the flow taps must
            # still exist on the page and be collection-shaped (never product/cart/account).
            import re
            from .web_objectives import GRID_CONTROLS, GRID_SAMPLE, valid_grid_sample
            from .web_grid_workflows import _COLLECTION_HREF
            sample = self.surface.evaluate(GRID_SAMPLE, None)
            controls = self.surface.evaluate(GRID_CONTROLS)
            tap = next((s for s in flow.steps if s.action == "tap"), None)
            shape = [s.action for s in flow.steps]
            href_match = re.fullmatch(r'a\[href="(/[^"]+)"\]', tap.locator.value) if tap and tap.locator else None
            link_present = bool(href_match) and self.surface.evaluate(
                "(h) => !!document.querySelector('a[href=\"' + h + '\"]')", href_match.group(1))
            if (valid_grid_sample(sample) and isinstance(controls, dict) and not controls.get("hasPager")
                    and shape == ["snapshot_collection", "tap", "snapshot_collection", "assert_relation"]
                    and href_match and _COLLECTION_HREF.search(href_match.group(1)) and link_present):
                self.workflow_grid = True
                return
            raise ValueError("Workflow no longer matches reviewed collection bindings")
        for sample in observed_tables(self.page):
            atomic = table_cases(sample, self.page.url)
            candidates = compose_table(sample, local_bindings(sample, atomic), {})
            if any(Flow.model_validate(raw) == flow for raw in candidates):
                self.workflow_table = sample.get("tableId")
                self.local_table_only = True
                if flow.basis == "Reviewed local collection":
                    self.table_id = self.workflow_table
                    self.table_before = sample
                    self.table_flow = flow
                    self.local_result_only = True
                return
        raise ValueError("Workflow no longer matches reviewed collection bindings")

    def validate_workflow_control(self, step):
        from .qa_contracts import protected
        from .web_objectives import TABLE_SAMPLE
        self.guard()
        if self.workflow_grid:
            # The only control a grid workflow drives is the navigation tap onto a collection
            # page. Re-authorize it the same way bind did: a collection-shaped link that is
            # present on the page. validate_control then confirms the element is tappable.
            import re
            from .web_grid_workflows import _COLLECTION_HREF
            href_match = step.action == "tap" and step.locator and \
                re.fullmatch(r'a\[href="(/[^"]+)"\]', step.locator.value)
            if (href_match and _COLLECTION_HREF.search(href_match.group(1))
                    and self.surface.evaluate(
                        "(h) => !!document.querySelector('a[href=\"' + h + '\"]')", href_match.group(1))):
                return "grid"
            raise ValueError("Workflow control is unavailable or out of scope")
        sample = self.surface.evaluate(TABLE_SAMPLE, self.workflow_table)
        if not sample or self.page.url != self.start_url:
            raise ValueError("Workflow collection changed")
        selector = step.locator.value
        if self.local_result_only:
            local = sample.get("local") or {}
            if self.table_flow.steps[1].action == "fill":
                binding = local.get("filter") or {}
                approved = self.table_before["local"]["filter"]
                if {k: v for k, v in binding.items() if k != "initial"} == {
                    k: v for k, v in approved.items() if k != "initial"
                }:
                    if selector == binding["field"] and not binding["initial"] and step.action == "fill":
                        return "local"
                    apply, reset = binding["apply"]["selector"], binding["reset"]["selector"]
                    if binding["initial"] == self.table_flow.steps[1].value:
                        if step.action == "tap" and selector == apply:
                            return "local"
                        if step.action == "reset_collection" and selector == reset:
                            return "local_reset"
            elif step.action == "tap" and selector == (local.get("expand") or {}).get("selector"):
                return "local"
            raise ValueError("Local collection control or its prerequisite changed")
        if step.action == "tap" and self.workflow_table:
            from .web_operations import sort_selector
            if any(selector == sort_selector(self.workflow_table, i) for i in sample.get("sortControls", [])):
                return "order"
            for label in ("2", "3", "4"):
                if (sample.get("pageLabels", []).count(label) == 1
                        and selector == f':is(button,a)[aria-controls="{self.workflow_table}"]:text-is("{label}")'):
                    return
        if step.action == "select" and str(step.value).isdigit() and int(step.value) <= 100:
            if any(c.get("linked") and c["kind"] == "select" and c["selector"] == selector
                   and [step.value, step.value] in c["options"] for c in sample["controls"]):
                return
        if step.action == "fill" and isinstance(step.value, str) and 1 <= len(step.value) <= 80 and not protected(step.value):
            if any(c["kind"] == "local_search" and c["selector"] == selector and not c["initial"]
                   for c in sample["controls"]):
                return
        raise ValueError("Workflow control is unavailable or out of scope")

    def record_identity(self, locator, *, canonical=False):
        from .qa_contracts import public_route_path
        from .qa_values import fingerprint

        self.guard()
        selected = self.surface.locator(locator.value)
        if canonical:
            if selected.count() != 1 or not self.search_status or self.page.url != self.search_destination:
                return None
            address = selected.evaluate("e=>e.href")
            if address != self.page.url:
                return None
        else:
            element = self.find(locator, optional=True)
            if element is None:
                return None
            address = element.evaluate("e=>e.closest('a[href]')?.href")
        if not address:
            return None
        route = urlsplit(address)
        if route.query or route.fragment or origin(address) != origin(self.start_url) or not public_route_path(route.path):
            return None
        return fingerprint(address)

    def snapshot_collection(self, locator, *, witness=None):
        from .qa_values import snapshot_witness
        from .web_objectives import TABLE_SAMPLE
        self.guard()
        if locator.value.split(":")[0] == "grid":
            return self._snapshot_grid(witness)
        table_id = locator.value.split(":")[0].partition("#")[2] or None
        sample = self.surface.evaluate(TABLE_SAMPLE, table_id)
        if not sample or len(sample["rows"]) > 100:
            raise ValueError("Collection missing or outside snapshot budget")
        import time
        deadline = time.monotonic() + 3
        while sample and len(sample["rows"]) <= 100:
            rows = snapshot_witness(sample, witness)
            self.page.wait_for_timeout(120)
            self.guard()
            again = self.surface.evaluate(TABLE_SAMPLE, table_id)
            if again and rows == snapshot_witness(again, witness):
                if getattr(self, "local_result_only", False) and getattr(self, "local_entry", None) is not None:
                    restored = self.table_flow.steps[-1].relation == "restored"
                    if (rows == self.local_entry) != restored and time.monotonic() < deadline:
                        sample = again
                        continue
                elif getattr(self, "local_result_only", False):
                    self.local_entry = rows
                return rows
            if time.monotonic() >= deadline:
                break
            sample = again
        raise ValueError("Collection changed during snapshot")

    def _snapshot_grid(self, witness=None):
        """Snapshot a product-card grid (shops that render cards, not a <table>), so the
        same relation oracles (subset, contains, restored, partition) run on real
        listings. Read-only and twice-stable, like the table path; a missing or
        unstable grid is a ValueError, never a silent empty snapshot."""
        from .qa_values import snapshot_witness
        from .web_objectives import GRID_SAMPLE, valid_grid_sample
        import time
        # A grid snapshot can follow a navigation tap (onto a category page), so let the new
        # document settle and retry once if the context is torn down mid-navigation.
        try:
            self.page.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:
            pass
        try:
            sample = self.surface.evaluate(GRID_SAMPLE, None)
        except Exception:
            self.page.wait_for_timeout(300)
            sample = self.surface.evaluate(GRID_SAMPLE, None)
        if not valid_grid_sample(sample) or len(sample["rows"]) > 500:
            raise ValueError("Collection missing or outside snapshot budget")
        deadline = time.monotonic() + 3
        while valid_grid_sample(sample):
            rows = snapshot_witness(sample, witness)
            self.page.wait_for_timeout(120)
            self.guard()
            again = self.surface.evaluate(GRID_SAMPLE, None)
            if valid_grid_sample(again) and rows == snapshot_witness(again, witness):
                return rows
            if time.monotonic() >= deadline:
                break
            sample = again
        raise ValueError("Collection changed during snapshot")

    def observe_property(self, step):
        from .qa_contracts import displayed_number
        if step.action in ("assert_detail_name", "assert_detail_price"):
            from .web_objectives import DETAIL_PRODUCT
            # The first detail assertion follows the navigation tap, so let the product page settle
            # and retry once if the context is torn down mid-navigation.
            try:
                self.page.wait_for_load_state("domcontentloaded", timeout=8000)
            except Exception:
                pass
            self.guard()
            try:
                info = self.surface.evaluate(DETAIL_PRODUCT)
            except Exception:
                self.page.wait_for_timeout(300)
                info = self.surface.evaluate(DETAIL_PRODUCT)
            if not info:
                return None  # Detail page could not be read cleanly: inconclusive, never a pass.
            if step.action == "assert_detail_name":
                return " ".join((info.get("name") or "").split())
            try:
                return format(displayed_number(info.get("price") or "").normalize(), "f")
            except Exception:
                return None
        if step.action == "assert_query_filter":
            from .web_objectives import SEARCH_RESULT_HIT
            if not self._await_search_navigation():
                return None  # The search did not navigate to a results page: cannot judge it.
            self.guard()
            try:
                result = self.surface.evaluate(SEARCH_RESULT_HIT, step.value)
            except Exception:
                self.page.wait_for_timeout(300)
                result = self.surface.evaluate(SEARCH_RESULT_HIT, step.value)
            if not result or not result.get("any"):
                return None  # No readable product names on the results page: inconclusive.
            return "true" if result.get("hit") else "false"
        if step.action == "assert_category_count":
            from .web_objectives import PRODUCT_COUNT
            try:
                self.page.wait_for_load_state("domcontentloaded", timeout=8000)
            except Exception:
                pass
            self.guard()
            try:
                result = self.surface.evaluate(PRODUCT_COUNT)
            except Exception:
                self.page.wait_for_timeout(300)
                result = self.surface.evaluate(PRODUCT_COUNT)
            if not result or result.get("pager") or not result.get("count"):
                return None  # Paginated or no products readable: cannot judge the total here.
            return str(result["count"])
        if step.action == "assert_empty_search":
            from .web_objectives import EMPTY_SEARCH_STATE
            if not self._await_search_navigation():
                return None  # The search did not navigate to a results page: cannot judge it.
            self.guard()
            try:
                state = self.surface.evaluate(EMPTY_SEARCH_STATE)
            except Exception:
                self.page.wait_for_timeout(300)
                state = self.surface.evaluate(EMPTY_SEARCH_STATE)
            if not state or not state.get("hasSearchBox"):
                return None  # Results page did not render normally: inconclusive, never a pass.
            try:
                catalogue = int(step.value)
            except (TypeError, ValueError):
                return None
            # A correctly applied no-match query returns fewer than the whole catalogue.
            return "true" if state.get("count", 0) < catalogue else "false"
        if step.action == "assert_rows":
            return self.observe_rows(step.value)
        if step.action == "assert_record":
            from .web_objectives import catalog_records

            self.guard()
            self.record_resolution = "approved_collection"
            if self.search_destination and (not self.search_status or self.page.url != self.search_destination):
                return None

            def names(observation):
                return {item["name"] for item in observation.get("entities", ())
                        if origin(item["href"]) == origin(self.start_url)
                        and urlsplit(item["href"]).path == step.locator.item_path}

            matches = names(catalog_records(self.surface, {"selector": step.locator.value,
                                                            "path": step.locator.item_path}))
            if not matches:
                # Reobserve once by structure if the approved container was replaced.
                # Preserve record identity and expected text and never replay the action.
                matches = names(catalog_records(self.surface))
                if len(matches) == 1:
                    self.record_resolution = "collection_reidentified"
            if len(matches) != 1:
                return None
            return next(iter(matches))
        if step.action == "assert_url":
            from playwright.sync_api import TimeoutError as PlaywrightTimeout

            def route(address):
                parts = urlsplit(address)
                return parts.path + ("?" + parts.query if parts.query else "")

            try:
                self.page.wait_for_url(lambda address: route(address) == step.value, wait_until="commit", timeout=250)
            except PlaywrightTimeout:
                pass  # The runtime owns the overall assertion deadline.
            self.guard()
            if self.search_destination and not self.search_status:
                return None  # History API changes alone cannot prove that the form was submitted.
            return route(self.page.url)
        locator = self.surface.locator(step.locator.value)
        if step.action == "assert_membership":
            return self.observe_membership(locator, step.value)
        if step.action == "assert_order":
            import re
            from .qa_values import fingerprint
            self.order_observation = None
            pairs = []
            if getattr(self, "facet_order_active", False):
                pairs = locator.evaluate_all("""es=>es.map(e=>{
                    const a=e.closest('a[href]');
                    return [e.innerText.trim(),a&&a.origin===location.origin?a.pathname.split('/').pop():null];
                })""")
                labels = [pair[0] for pair in pairs]
            else:
                labels = [v.strip() for v in locator.all_inner_texts()]
            if not labels or any(not re.fullmatch(r"[^\d\s]\s*\d+(?:\.\d{1,2})?", v) for v in labels):
                return None
            numbers = [displayed_number(v) for v in labels]
            if len({v[0] for v in labels}) != 1 or len(set(numbers)) < 2:
                return None
            if pairs and all(pair[1] for pair in pairs):
                self.order_observation = dict(rows=[fingerprint(pair[1]) for pair in pairs],
                                              values=[str(v) for v in numbers])
            if numbers == sorted(numbers):
                return "ascending"
            if numbers == sorted(numbers, reverse=True):
                return "descending"
            return "unordered"
        if step.action == "assert_items":
            names = [" ".join(value.split()) for value in locator.all_inner_texts()]
            if not names:
                return None
            return step.value if all(name == step.value for name in names) else next(
                name for name in names if name != step.value)
        if step.action == "assert_count":
            return str(locator.count())
        element = self.find(step.locator, optional=True)
        if step.action == "assert_visible":
            return str(element is not None).lower()
        if element is None:
            return None
        if step.action in ("assert_same", "assert_title"):
            if self.input_sensitive(element):
                raise ValueError("Cannot compare input contents")
            if step.action == "assert_title":
                return element.get_attribute("title")
            return " ".join(self.text(element).split())
        if step.action == "assert_number":
            return format(displayed_number(self.text(element)).normalize(), "f")
        if step.action == "assert_value":
            if any(flow.basis in ("Reviewed price sort direction", "Declared numeric ordering")
                   and any(s is step or s == step for s in flow.steps) for flow in self.contract.flows):
                self.validate_price_sort(element, step.value)
                return element.input_value()
            self.validate_control(element, "read")
            return element.input_value()
        if step.action == "assert_range_rejected":
            self.validate_control(element, "read")
            observation = element.evaluate("""e => ({
                type:e.type, min:e.min, max:e.max, value:e.value,
                valid:e.validity.valid, underflow:e.validity.rangeUnderflow,
                overflow:e.validity.rangeOverflow, required:e.required
            })""")
            import re
            self.range_observation = {key: value for key, value in observation.items()
                                      if isinstance(value, bool) or (key == "type" and value == "number") or (key in ("value", "min", "max")
                                      and re.fullmatch(r"-?\d{0,8}(?:\.\d{1,8})?", str(value)))}
            return range_rejection(observation, step.value)
        if step.action == "assert_valid":
            return str(element.evaluate("e => e.validity.valid")).lower()
        return str(self.checked(element) if step.action == "assert_checked" else self.enabled(element)).lower()

    def assert_screen(self, title):
        assert self.page.title().casefold() == title.casefold(), "The expected page title was not reached."

    @staticmethod
    def identity(element):
        return " ".join(
            [element.inner_text(), *[(element.get_attribute(k) or "") for k in ("id", "name", "aria-label", "type")]]
        )

    @staticmethod
    def input_sensitive(element):
        return element.evaluate("element => ['INPUT','TEXTAREA'].includes(element.tagName)")

    def reserve_action(self):
        if self.marker and not self.reserved:
            self.guard()
            self.marker.touch(exist_ok=False)
            self.reserved = True

    def add_local_unit(self, element, path):
        from .safety import private_cart_target
        self.guard()
        target = origin(self.start_url) + path
        if (not private_cart_target(self.start_url) or not self.contract.advanced_web
                or not self.contract.approved_web_ids or not element.evaluate(r"""(e,target)=>{
            const f=e.form;
            return e.matches('button[type=submit]') && !e.onclick && !e.hasAttribute('formaction') &&
              /^add to (basket|cart)$/i.test(e.innerText.trim()) && f && !f.onsubmit && !f.target &&
              f.method==='post' && f.action===target && f.elements.quantity?.value==='1' &&
              [...f.elements].every(n=>n===e||n.type==='hidden'&&/^(quantity|csrf[\w-]*)$/i.test(n.name))
        }""", target)):
            raise ValueError("Local add-to-basket form not approved")
        paths = element.evaluate("""e=>[...new Set([...e.closest('article,li,tr')
            .querySelectorAll('a[href]')].filter(a=>a.origin===location.origin).map(a=>a.pathname))]""")
        self.submit_basket(element, target)
        if len(paths) == 1:
            self.owned_items[paths[0]] = self.owned_items.get(paths[0], 0) + 1

    def update_local_unit(self, field, path, quantity):
        from .safety import private_cart_target
        import re
        self.guard()
        target = self.page.url
        if (not private_cart_target(self.start_url) or origin(target) != origin(self.start_url)
                or not re.fullmatch(r"/(?:[\w-]+/)*(basket|cart)/?", target[len(origin(target)):])
                or path not in self.owned_items or quantity not in ("0", "2")
                or not self.contract.advanced_web or not self.contract.approved_web_ids):
            raise ValueError("Only session-owned basket lines may change")
        self.page.wait_for_load_state("load", timeout=8000)
        payload = field.evaluate(r"""(e,[owned,q,path])=>{
            const f=e.form;
            if(!f || f.method!=='post'|| f.action!==location.href || f.target ||
               !e.matches('input[type=number]:enabled') || e.readOnly || +e.min>+q) return;
            const lines=[...f.querySelectorAll('input[name$="quantity"]')];
            if(!lines.includes(e) || lines.length!==Object.keys(owned).length) return;
            const seen=new Set();
            for(const line of lines){
                let n=line.parentElement, key;
                while(n && n!==f && !key){
                    if(lines.some(l=>l!==line && n.contains(l))) return;
                    key=[...n.querySelectorAll('a[href]')].find(a=>a.origin===location.origin && Object.hasOwn(owned,a.pathname))?.pathname;
                    n=n.parentElement;
                }
                if(!key || (line===e && key!==path) || seen.has(key) || line.value!==String(owned[key])) return;
                seen.add(key);
            }
            const entries=[...new FormData(f)];
            if(entries.some(([k,v])=> !/^csrf[\w-]*$/i.test(k) &&
               !(/^[\w-]+-(?:TOTAL_FORMS|INITIAL_FORMS|MIN_NUM_FORMS|MAX_NUM_FORMS|\d+-(?:id|quantity))$/.test(k) && /^\d*$/.test(v)))) return;
            if(new Set(entries.map(([k])=>k)).size!==entries.length || !entries.some(([k])=>k===e.name)) return;
            return Object.fromEntries(entries.map(([k,v])=>[k,[k===e.name?q:v]]))
        }""", [self.owned_items,quantity,path])
        if not payload:
            raise ValueError("Unrecognized or changed quantity form")
        self.submit_basket(field, target, payload, quantity)
        if quantity == "0":
            del self.owned_items[path]
        else:
            self.owned_items[path] = int(quantity)

    def submit_basket(self, element, target, payload=None, quantity=None):
        self.reserve_action()
        self.expected_form = payload
        self.cart_post = target
        try:
            with self.page.expect_response(lambda r: r.url == target and r.request.method == "POST", timeout=10000) as reply:
                if payload:
                    element.fill(quantity, timeout=5000)
                    element.evaluate("e=>e.form.requestSubmit()")
                else:
                    element.click(timeout=8000)
            if self.cart_post or not 200 <= reply.value.status < 400:
                raise ValueError("Basket submission not confirmed")
        finally:
            self.cart_post = self.expected_form = None

    def consume_cart_post(self, request):
        if (not self.cart_post or request.url != self.cart_post or request.method != "POST"
                or request.frame != self.page.main_frame or request.redirected_from
                or not (request.is_navigation_request() or
                        self.expected_form is not None and request.resource_type in ("xhr", "fetch"))
                or request.headers.get("content-type", "").split(";")[0].strip() != "application/x-www-form-urlencoded"):
            return False
        from urllib.parse import parse_qs
        import re
        data = parse_qs(request.post_data or "", keep_blank_values=True)
        if self.expected_form is not None:
            if data != self.expected_form:
                return False
        elif data.get("quantity") != ["1"] or any(not re.fullmatch(r"quantity|csrf[\w-]*", key, re.I) for key in data):
            return False
        self.cart_post = None
        return True

    def tap(self, element):
        self.reserve_action()
        if self.contract.advanced_web:
            # The next explicit condition owns readiness after dispatch.
            element.click(timeout=10000, no_wait_after=True)
        else:
            element.click(timeout=10000)

    def _await_search_navigation(self):
        """Wait for a search submit (dispatched with no_wait_after) to actually navigate to a
        results page before the page is read. Returns True once the URL has left the start
        listing, False if no navigation is observed. Waiting on the URL (rather than running
        page scripts) avoids interrupting the in-flight navigation, and confirming the move
        off the listing is what proves the query was applied rather than reading the stale page.
        """
        from playwright.sync_api import TimeoutError as PlaywrightTimeout
        if self.page.url != self.start_url:
            pass  # Already navigated.
        else:
            try:
                self.page.wait_for_url(lambda address: address != self.start_url, timeout=5000)
            except PlaywrightTimeout:
                return False
        try:
            self.page.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:
            pass
        return self.page.url != self.start_url

    def open(self, url):
        """Open a page inside the approved origins (an `open` flow step).

        A checkout document, including one reached by a redirect, is not loaded.
        """
        if origin(url) not in self.origins:
            raise ValueError("The browser contract may open only pages of its approved origins")
        from .swarm import open_guarded
        _response, blocked = open_guarded(self.page, url, timeout=30000)
        if blocked:
            raise ValueError("checkout, payment and placing an order are never tested")
        self.guard()

    @staticmethod
    def fill(element, value):
        element.fill(value, timeout=10000)

    @staticmethod
    def select(element, value):
        element.select_option(value=value, timeout=10000)
        assert element.input_value() == value, "Dropdown selection was not retained"

    @staticmethod
    def swipe(element, direction):
        raise ValueError("Swipe steps currently require native Android testing")

    @staticmethod
    def drag(element, target):
        raise ValueError("Drag steps currently require native Android testing")

    @staticmethod
    def scroll_to(container, target, direction):
        raise ValueError("Scroll-to-target steps currently require native Android testing")

    @staticmethod
    def text(element):
        return element.inner_text()

    @staticmethod
    def enabled(element):
        return element.is_enabled()

    @staticmethod
    def checked(element):
        if element.get_attribute('type') in {'checkbox', 'radio'}:
            return element.is_checked()
        if element.get_attribute('role') in {'switch', 'checkbox', 'radio'}:
            return element.get_attribute('aria-checked') == 'true'
        raise ValueError('Checked-state assertions require a checkbox, switch or radio control')

    @staticmethod
    def visible(element):
        return element.is_visible()


def _contract_paths_linked(run_dir) -> bool:
    """True when the contract or its result files follow a link out of this run."""
    from .finalization import folder_is_linked
    run = Path(run_dir)
    private = run / ".private"
    if folder_is_linked(run) or private.is_symlink():
        return True
    return any(path.is_symlink() for path in (
        private / "qa_contract.json", run / "qa_contracts.json", run / "contract_results.json"))


def _write_contract_text(run_dir, name: str, text: str) -> bool:
    from .finalization import folder_is_linked, write_text_unless_linked
    folder = Path(run_dir)
    if folder_is_linked(folder):
        return False
    return write_text_unless_linked(folder, name, text)


def flow_parallel_eligible(flow):
    """Read-only actions; exact path and live anchor checks for navigation."""
    local = {"select", "check", "uncheck", "fill", "clear", "capture_text", "capture_title", "capture_number"}
    return all(step.action.startswith("assert_") or step.action in local or
               (step.action == "tap" and navigation_assertion(flow.steps, index))
               for index, step in enumerate(flow.steps))


def parallel_eligible(contract):
    """Compatibility: whether an entire batch has eligible read-only cases."""
    return contract.advanced_web and len(contract.flows) > 1 and all(
        flow_parallel_eligible(flow) for flow in contract.flows)


def execution_groups(items, eligible):
    """Contiguous eligible cases may overlap; every other case is a barrier."""
    groups = []
    concurrent = []
    for item in items:
        if eligible(item):
            concurrent.append(item)
        else:
            if concurrent:
                groups.append(concurrent)
                concurrent = []
            groups.append([item])
    if concurrent:
        groups.append(concurrent)
    return groups


def preview_parallel_ids(contract):
    """Do not mark a serial-only case isolated or promise concurrency across it."""
    if not contract.advanced_web:
        return set()
    return {flow.id for group in execution_groups(contract.flows, flow_parallel_eligible)
            if len(group) > 1 for flow in group}


def run_contracts(run_dir, url, contract_value, headless=True, completed=None, slow_mo_ms=0, on_first_page=None, *, workers=1, selected=None):
    if _contract_paths_linked(run_dir):
        return {"test_cases": [], "results": []}
    from playwright.sync_api import sync_playwright

    contract = parse_contract(contract_value)
    from .android_design import normalize_case

    from .approved_web import coverage_scope
    scopes = coverage_scope(contract)
    cases = [normalize_case(c) for c in contract_cases(contract)]
    for case in cases:
        if case["contract_id"] in scopes:
            case["coverage_scope"] = scopes[case["contract_id"]]
    for case in cases:
        case.update(
            target_type="web",
            platform="web",
            url=url,
            page="contract",
            preconditions=["Approved test environment", "Target website reachable"],
            pages=["contract"],
            files=["qa_contracts.json"],
            tests=["test_" + case["id"]],
            script_source="contract",
        )
    if selected is None:
        _write_contract_text(run_dir, "qa_contracts.json", contract.model_dump_json(indent=2))
    pending = [(c, f) for c, f in zip(cases, contract.flows)
               if "qa_contracts.json::test_" + c["id"] not in (completed or ())]
    groups = execution_groups(pending, lambda pair: pair[1].isolated and flow_parallel_eligible(pair[1]))
    parallel = (workers > 1 and headless and contract.advanced_web
                and any(len(group) > 1 for group in groups) and on_first_page is None)
    if (contract.strict_web or parallel) and selected is None and len(cases) > 1:
        from concurrent.futures import ThreadPoolExecutor
        from .approved_web import pending_row

        def run_one(pair):
            case, flow = pair
            if contract.strict_web and not flow.isolated:
                return pending_row(case, "blocked", "Confirm independent data isolation for batch execution.")
            from .runctl import stopping
            marker = Path(run_dir) / (("strict-started-" if contract.strict_web else "started-") + case["id"])
            # An interrupted case still needs a durable blocked receipt from the worker.
            if not (marker.exists() or marker.is_symlink()) and (stopping() or (Path(run_dir) / "STOP").exists()):
                return pending_row(case, "not_run", "Stopped before dispatch")
            try:
                return run_contracts(run_dir, url, contract, headless, slow_mo_ms=slow_mo_ms,
                                     selected=case["id"])["results"][0]
            except Exception as exc:
                return dict(pending_row(case, "inconclusive", "Worker interrupted: " + type(exc).__name__),
                            worker_shutdown_unverified=True)

        if contract.strict_web:
            with ThreadPoolExecutor(max_workers=max(1, min(workers if headless else 1, len(pending)))) as pool:
                rows = list(pool.map(run_one, pending))
        else:
            rows = []
            cleanup_uncertain = False
            for group in groups:
                # A serial-only case is a barrier: the prior pool has joined
                # and the next pool starts only after this case has returned.
                if cleanup_uncertain:
                    rows.extend(pending_row(case, "not_run", "Prior worker shutdown was not established")
                                for case, _ in group)
                    continue
                if len(group) == 1:
                    batch = [run_one(group[0])]
                else:
                    with ThreadPoolExecutor(max_workers=min(workers, 2, len(group))) as pool:
                        batch = list(pool.map(run_one, group))
                rows.extend(batch)
                cleanup_uncertain = any(row.get("browser_cleanup") or row.get("worker_shutdown_unverified")
                                        for row in batch)
        _write_contract_text(run_dir, "contract_results.json", json.dumps(rows, indent=2))
        return {"test_cases": cases, "results": rows}
    if selected:
        cases = [case for case in cases if case["id"] == selected]
    private = resolve_private_inputs(contract)
    results = []
    from . import approved_web
    from .safety import secret_values
    flows = {flow.id: flow for flow in contract.flows}
    secrets = list(private["secrets"].values())
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless, slow_mo=0 if headless else slow_mo_ms)
        try:
            for case in cases:
                if "qa_contracts.json::test_" + case["id"] in (completed or set()):
                    continue
                if contract.approved_web_ids:
                    from .runctl import stopping
                    prefix = "strict-started-" if contract.strict_web else "started-"
                    marker = Path(run_dir) / (prefix + case["id"])
                    if marker.exists() or marker.is_symlink():
                        interrupted = approved_web.pending_row(case, "blocked", "Interrupted action needs reconciliation")
                        results.append(interrupted)
                        receipt = Path(run_dir) / ("results-" + case["id"] + ".jsonl")
                        if not receipt.exists():
                            _write_contract_text(run_dir, receipt.name, json.dumps(interrupted) + "\n")
                        continue
                    if stopping() or (Path(run_dir) / "STOP").exists():
                        results.append(approved_web.pending_row(case, "not_run", "Stopped before execution"))
                        continue
                started = time.monotonic()
                record = {
                    "id": case["id"],
                    "contract_id": case["contract_id"],
                    "title": case["title"],
                    **({"coverage_scope": case["coverage_scope"]} if case.get("coverage_scope") else {}),
                    "file": "qa_contracts.json",
                    "test": "test_" + case["id"],
                    "nodeid": "qa_contracts.json::test_" + case["id"],
                    "url": url,
                    "outcome": "blocked" if case["blocked"] else "passed",
                    "checks": 0,
                    "error": "",
                }
                if not case["blocked"]:
                    context = browser.new_context(**({"service_workers": "block"} if contract.approved_web_ids else {}))
                    scope = Scope(url, [urlsplit(u).hostname for u in contract.allowed_origins])
                    guard_context(context, scope, [])
                    if (contract.approved_web_ids and flows[case["contract_id"]].basis in
                            ("Reviewed local collection", "Reviewed catalog retrieval")):
                        context.route_web_socket("**/*", lambda socket: socket.close())

                    # Enforce approved origins on every navigation, before sending its request.
                    def route_request(route):
                        request = route.request
                        from .swarm import is_payment_url
                        if (contract.approved_web_ids and request.is_navigation_request()
                                and is_payment_url(request.url)):
                            route.abort("blockedbyclient")
                        elif runtime.adapter.local_result_only:
                            if request.is_navigation_request() or (
                                    request.resource_type in ("fetch", "xhr")
                                    and origin(request.url) == origin(url)):
                                runtime.adapter.local_result_request_blocked = True
                            route.abort("blockedbyclient")
                        elif runtime.adapter.local_table_only and request.is_navigation_request():
                            route.abort("blockedbyclient")
                        elif (runtime.adapter.search_destination and request.is_navigation_request() and
                              (request.method != "GET" or request.frame != page.main_frame or request.redirected_from
                               or request.url != runtime.adapter.approved_destination)):
                            route.abort("blockedbyclient")
                        elif (runtime.adapter.catalog_search_active and not request.is_navigation_request()
                              and (request.method not in ("GET", "HEAD")
                                   or request.resource_type not in ("stylesheet", "image", "font", "script", "media"))):
                            route.abort("blockedbyclient")
                        elif contract.advanced_web and not read_only_request(request, url) and not runtime.adapter.consume_cart_post(request):
                            route.abort("blockedbyclient")
                        elif request.is_navigation_request() and origin(request.url) not in {
                            origin(url),
                            *[origin(u) for u in contract.allowed_origins],
                        }:
                            route.abort("blockedbyclient")
                        elif (runtime.adapter.local_disclosure_url and request.is_navigation_request()
                              and request.frame.parent_frame is None):
                            route.abort("blockedbyclient")
                        elif (contract.strict_web and request.is_navigation_request()
                              and request.frame.parent_frame is None and request.url != runtime.adapter.document_url):
                            route.abort("blockedbyclient")
                        else:
                            route.fallback()

                    context.route("**/*", route_request)
                    if contract.approved_web_ids:
                        context._qpilot_payment_guarded = True
                    page = context.new_page()
                    runtime = ContractRuntime(
                        BrowserContractAdapter(page, url, contract, stop_path=Path(run_dir) / "STOP"), contract.model_dump(), private
                    )
                    if contract.approved_web_ids:
                        runtime.adapter.marker = marker
                        if flows[case["contract_id"]].frame:
                            runtime.adapter.surface = page.frame_locator(flows[case["contract_id"]].frame)
                    try:
                        if contract.advanced_web or contract.generated_web:
                            from .web_state import ApplicationModel, ready
                            runtime.adapter.model = ApplicationModel(page, url)
                            if flows[case["contract_id"]].basis == "Reviewed item membership":
                                runtime.adapter.track_membership(flows[case["contract_id"]])
                            first = flows[case["contract_id"]].steps[0]
                            target = first.locator.value if first.action in ("assert_text", "assert_title", "fill", "tap", "capture_text", "capture_number") else None
                            if not flows[case["contract_id"]].frame and first.action in ("assert_enabled", "assert_checked"):
                                target = first.locator.value
                            ready(page, url, target)
                            blocked = False
                            runtime.adapter.guard()
                            runtime.adapter.model.sample("initial")
                        elif contract.strict_web:
                            from .payment_nav import open_falling_back
                            _response, blocked = open_falling_back(page, url, timeout=20000)
                            runtime.adapter.guard()
                        else:
                            from .swarm import open_guarded
                            _response, blocked = open_guarded(page, url, timeout=20000)
                        if blocked:
                            raise ValueError("checkout, payment and placing an order are never tested")
                        from .live_frames import write_frame
                        if not contract.approved_web_ids:
                            write_frame(page, run_dir, "contract-browser", force=True)
                        if on_first_page is not None:
                            on_first_page()
                            on_first_page = None
                        record["assertions_started_ns"] = time.time_ns()
                        try:
                            runtime.execute(case["contract_id"])
                            if contract.approved_web_ids:
                                page.evaluate("() => true")  # drain pending navigation response events
                                if not any(200 <= status < 300 for status in runtime.adapter.document_statuses):
                                    raise ConnectionError("No successful main document response was observed")
                            runtime.adapter.guard()
                        finally:
                            record["assertions_finished_ns"] = time.time_ns()
                            if not runtime.sensitive and not contract.approved_web_ids:
                                write_frame(page, run_dir, "contract-browser", force=True)
                    except Exception as error:
                        record.update(
                            outcome="failed" if isinstance(error, AssertionError) else "error",
                            exception_type=type(error).__name__,
                            error_type=type(error).__name__,
                            error=redact(str(error), secrets),
                        )
                    finally:
                        record.update(
                            checks=runtime.checks,
                            contract_evidence=runtime.evidence,
                            live_steps=runtime.steps,
                            authentication_verified=runtime.authentication_verified,
                        )
                        cleanup = close_guarded_context(context)
                        if contract.approved_web_ids:
                            record["document_statuses"] = runtime.adapter.document_statuses
                            if runtime.adapter.search_destination:
                                record["retrieval_response"] = dict(method="GET", status=runtime.adapter.search_status)
                                if (runtime.adapter.search_response_url
                                        and any(s.action in ("assert_identity", "assert_record")
                                                for s in flows[case["contract_id"]].steps)):
                                    from .qa_values import fingerprint
                                    record["retrieval_response"]["destination_digest"] = fingerprint(
                                        runtime.adapter.search_response_url)
                        if runtime.adapter.document_error:
                            record["document_response_error"] = runtime.adapter.document_error
                        if cleanup:
                            record["browser_cleanup"] = cleanup
                        if contract.approved_web_ids:
                            approved_web.finish(record, runtime, flows[case["contract_id"]], secrets + secret_values())
                            if (record["outcome"] == "inconclusive" and not runtime.adapter.document_error
                                    and (record.get("exception_type") == "InterruptedError"
                                         or stopping() or (Path(run_dir) / "STOP").exists())):
                                uncertain = runtime.adapter.reserved and not flow_parallel_eligible(flows[case["contract_id"]])
                                record.update(outcome="inconclusive" if uncertain else "stopped",
                                              failure_kind="uncertain_action" if uncertain else "user_stop",
                                              error="Stopped after possible mutation. Reconcile before retry." if uncertain
                                                    else "Stopped by user during execution")
                                for item in record["contract_evidence"]:
                                    if item.get("comparison") == "unobserved":
                                        item["reason"] = record["error"]
                            if runtime.adapter.component_trace:
                                record["component_trace"] = runtime.adapter.component_trace
                            if hasattr(runtime.adapter, "membership_trace"):
                                record["membership_trace"] = runtime.adapter.membership_trace
                            model = getattr(runtime.adapter, "model", None)
                            if model:
                                model.finish(flows[case["contract_id"]], record)
                                _write_contract_text(run_dir, "model-" + case["id"] + ".json", json.dumps(model.data, indent=2))
                            if contract.strict_web and ("assertions_started_ns" not in record or (record["outcome"] != "stopped" and
                                    not marker.exists() and (Path(run_dir) / "STOP").exists())):
                                record["outcome"] = "not_run"
                record["duration_s"] = round(time.monotonic() - started, 3)
                results.append(record)
                if contract.approved_web_ids and record["outcome"] != "not_run":
                    _write_contract_text(run_dir, "results-" + case["id"] + ".jsonl", json.dumps(record) + "\n")
        finally:
            shutdown = close_guarded_browser(browser)
        if shutdown:
            for record in results:
                record.setdefault("browser_cleanup", []).extend(shutdown)
                if contract.approved_web_ids and record.get("outcome") == "passed":
                    record.update(outcome="inconclusive", failure_kind="automation",
                                  error="Browser shutdown was not established")
                if contract.approved_web_ids and record.get("outcome") != "not_run":
                    _write_contract_text(run_dir, "results-" + record["id"] + ".jsonl", json.dumps(record) + "\n")
    if selected is None:
        _write_contract_text(run_dir, "contract_results.json", redact(json.dumps(results, indent=2), secrets))
    return {"test_cases": cases, "results": results}


def execute_pipeline_contracts(state):
    from .config import settings

    if _contract_paths_linked(state["run_dir"]):
        return {"test_cases": [], "results": []}
    path = Path(state["run_dir"]) / ".private" / "qa_contract.json"
    value = path.read_text(encoding="utf-8") if path.exists() else os.environ.get("QA_CONTRACT_JSON", "")
    if not value.strip():
        return {"test_cases": [], "results": []}
    from .approved_web import validate
    if any(c.get("manifest_digest") for c in state.get("test_cases", [])):
        validate(parse_contract(value), state)
    elif "approved_web_ids" in value and parse_contract(value).approved_web_ids:
        raise ValueError("Missing approved case manifest")
    # This is maintained framework code; arbitrary generated Python is never executed here.
    try:
        if state.get("resuming"):
            contract = parse_contract(value)
            pending = [flow for flow in contract.flows if "qa_contracts.json::test_contract_" + flow.id
                       not in state.get("resume_completed", [])]
            if any(not flow.authentication and any(s.action == "tap" and s.purpose == "test_form" for s in flow.steps)
                   for flow in pending):
                raise ValueError("Interrupted submissions need reconciliation before resume; write contracts were not replayed.")
        return run_contracts(
            state["run_dir"], state["url"], value, headless=settings.headless,
            completed=set(state.get("resume_completed") or []), slow_mo_ms=settings.slow_mo_ms, workers=settings.test_workers,
        )
    except Exception as error:
        if any(c.get("manifest_digest") for c in state.get("test_cases", [])):
            from .approved_web import pending_row
            from .finalization import ingest_results

            planned = state["test_cases"]
            saved = {row.get("id"): row for row in ingest_results(state)
                     if row.get("outcome") != "not_run"}
            rows = []
            for case in planned:
                if case["id"] in saved:
                    rows.append(saved[case["id"]])
                elif any((Path(state["run_dir"]) / (prefix + case["id"])).exists()
                         for prefix in ("started-", "strict-started-")):
                    rows.append(pending_row(case, "inconclusive", "Browser execution interrupted"))
                else:
                    rows.append(pending_row(case, "not_run", "Browser execution unavailable"))
            return {"test_cases": planned, "results": rows}
        from .android_design import normalize_case

        try:
            configured = contract_cases(parse_contract(value))
        except ValueError:
            configured = [
                {
                    "id": "contract_configuration",
                    "contract_id": "configuration",
                    "title": "QA contract configuration",
                    "kind": "contract",
                    "expected": "The explicit QA configuration is valid.",
                }
            ]
        cases, results = [], []
        for case in configured:
            case = normalize_case(case)
            case.update(target_type="web", platform="web", url=state["url"], files=["qa_contracts.json"])
            cases.append(case)
            results.append(
                {
                    "id": case["id"],
                    "contract_id": case.get("contract_id"),
                    "file": "qa_contracts.json",
                    "test": "test_" + case["id"],
                    "nodeid": "qa_contracts.json::test_" + case["id"],
                    "url": state["url"],
                    "outcome": "blocked" if case.get("blocked") else "error",
                    "checks": 0,
                    "duration_s": 0,
                    "error_type": "ContractConfigurationError",
                    "exception_type": "ContractConfigurationError",
                    "error": redact(str(error))[:500],
                }
            )
        _write_contract_text(state["run_dir"], "contract_results.json", json.dumps(results, indent=2))
        return {"test_cases": cases, "results": results}
