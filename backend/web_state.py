"""Bounded, public browser observations. Never store field values or request bodies."""
from hashlib import sha256
import json
import re
import time
from urllib.parse import urlsplit

from .qa_contracts import origin
from .payment_nav import open_falling_back


class AccessRestricted(ValueError):
    pass


def ready(page, url, selector=None):
    from playwright.sync_api import TimeoutError as BrowserTimeout
    for attempt in range(2):
        try:
            response, blocked = open_falling_back(page, url, timeout=30000, wait_until="commit")
            break
        except BrowserTimeout:
            # Retry only an uncommitted initial GET, never a dispatched interaction.
            if attempt or page.url != "about:blank":
                raise
    if blocked or origin(page.url) != origin(url) or (response and response.status in (401, 403, 429)):
        raise AccessRestricted("Navigation restricted by policy or application")
    if not response or not response.ok:
        raise ConnectionError("Document unavailable")
    page.locator(selector or "body").first.wait_for(state="visible", timeout=35000)
    if origin(page.url) != origin(url):
        raise AccessRestricted("Unexpected destination")


SNAPSHOT = r"""() => {
 const out=[], edges=[], roots=[document], seen=new Map();
 for (const root of roots) {
   for (const e of Array.from(root.querySelectorAll('*')).slice(0,4000)) {
     if (e.shadowRoot && roots.length<16) roots.push(e.shadowRoot);
     if (out.length>=350 || e.closest('time,[role=timer],[role=banner] [data-ad], [data-ad-slot], [aria-label=Advertisement]')) continue;
     if (!e.matches('a[href],button,input,select,textarea,form,dialog,details,summary,[role],[aria-expanded],[aria-controls],iframe,ul,ol,table,h1,h2,h3,[aria-live],[rel=next]') ||
         e.matches('input[type=password],input[type=hidden],input[type=file]')) continue;
     const tag=e.localName, role=e.getAttribute('role')||tag;
     const key=(e.id||e.name||e.getAttribute('aria-label')||e.placeholder||e.getAttribute('rel')||'').slice(0,80);
     const kind=e.rel==='next'||e.closest('[class*=pagination]')?'pagination':
        e.hasAttribute('aria-expanded')?'disclosure':role;
     const id=out.length;
     seen.set(e,id);
     out.push({kind,tag,key,shadow:root!==document,visible:!!e.getClientRects().length&&getComputedStyle(e).visibility==='visible',
       valid:e.willValidate?e.validity.valid:null,enabled:!e.disabled&&e.getAttribute('aria-disabled')!=='true',required:!!e.required,
       selection:tag==="select"?e.selectedIndex:null,type:e.type||'',expanded:e.getAttribute('aria-expanded'),selected:e.getAttribute('aria-selected'),
       checked:e.matches('[type=checkbox],[type=radio]')?e.checked:null,
       count:e.matches('ol,ul,table,[role=list],[role=grid]')?e.children.length:null,
       route:tag==='a'&&e.origin===location.origin?e.pathname:null});
   }
 }
 for(const [e,i] of seen) {
   for(const [relation,target] of [['controls',e.getRootNode().getElementById(e.getAttribute('aria-controls')||'')],['belongs_to',e.form]]) {
     if(seen.has(target)) edges.push({from:i,to:seen.get(target),relation});
   }
 }
 return {components:out,edges};
}"""


def digest(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:20]


class ApplicationModel:
    def __init__(self, page, url):
        self.page, self.origin = page, origin(url)
        self.start = time.monotonic()
        self.data = dict(states={}, transitions=[], network=[], unknown=[], workflows=[], pages=[])
        self.data["features"] = {}
        self.previous = None
        page.on("response", self.response)

    def response(self, response):
        kind = response.request.resource_type
        if (kind in ("document", "xhr", "fetch") and len(self.data["network"]) < 60
                and response.url.startswith(("https:", "http:")) and origin(response.url) == self.origin):
            self.data["network"].append(dict(kind=kind, status=response.status,
                                             ms=int((time.monotonic()-self.start)*1000)))

    def sample(self, event, evidence=None):
        if origin(self.page.url) != self.origin:
            raise AccessRestricted("Outside observation scope")
        route = urlsplit(self.page.url).path
        frames = []
        for frame in self.page.frames[:6]:
            if not frame.url.startswith(("http:", "https:")) or origin(frame.url) != self.origin:
                continue
            try:
                snapshot = frame.evaluate(SNAPSHOT)
            except Exception:
                self.data["unknown"].append("Detached or unavailable frame")
                continue
            occurrences = {}
            for node in snapshot["components"]:
                # Retain stable identities without exporting arbitrary page text or URLs.
                node["key"] = digest(node["key"]) if node["key"] else ""
                if node["route"]:
                    node["route"] = digest(node["route"])
                kind = node["kind"]
                tag = node["tag"]
                if not re.fullmatch("[a-z-]{1,32}", kind):
                    kind = "control"
                identity = digest([route, len(frames), kind, node["key"], node["route"], node["type"]])
                occurrences[identity] = occurrences.get(identity, 0) + 1
                node["id"] = identity + "-" + str(occurrences[identity])
                if tag in ("h1", "h2", "h3"):
                    continue
                actions = {"a": "navigate", "button": "activate", "select": "select",
                           "input": "validate", "textarea": "validate", "form": "validate",
                           "details": "expand", "dialog": "inspect", "summary": "expand"}
                name = kind + " " + node["id"]
                self.data["features"].setdefault(name, dict(action=actions.get(tag, "inspect"),
                    source="observed", preconditions=["visible", "enabled"],
                    status="Requirements needed" if tag in ("form", "button", "input", "select") else "Not tested"))
            frames.append(snapshot)
        if not frames:
            return
        for frame in frames:
            for control in frame["components"]:
                if control["kind"] in ("dialog", "menu", "tab", "disclosure", "pagination", "form"):
                    item = control["kind"] + " interaction unverified"
                    if item not in self.data["unknown"]:
                        self.data["unknown"].append(item)
        key = digest([route, frames])
        if route not in self.data["pages"]:
            self.data["pages"].append(route)
        state = self.data["states"].setdefault(key, dict(route=route, frames=frames, source="observed"))
        if self.previous != key and self.previous:
            self.data["transitions"].append(dict(before=self.previous, after=key, event=event, source="observed"))
        self.previous = key
        if evidence:
            state.setdefault("evidence", []).append(evidence)
        return key

    def finish(self, flow, record):
        record["observed_features"] = {name: info["status"] for name, info in self.data["features"].items()}
        verified = record["outcome"] == "passed" and record["checks"] > 0
        assertions = [item["assertion_id"] for item in record["contract_evidence"] if item["comparison"]=="passed"]
        self.data["relationships"] = []
        captures = {}
        for index, step in enumerate(flow.steps, 1):
            if step.action.startswith("capture_"):
                captures[step.value] = index
            if step.action in ("assert_same", "assert_number"):
                for name in re.findall(r"[a-z][a-z0-9_]*", step.value):
                    if name in captures:
                        ref = f"{flow.id}:{index}"
                        self.data["relationships"].append(dict(capture=captures[name], assertion=ref,
                            variable=name, source="verified" if ref in assertions else "inferred"))
        self.data["workflows"].append(dict(id=flow.id, expected_property=flow.title, source="verified" if verified else "observed",
            features=[s.action for s in flow.steps], preconditions=[e["assertion_id"] for e in
            record["contract_evidence"] if e["state"]=="precondition"], evidence=assertions))
        if not verified:
            self.data["unknown"].append("Workflow outcome unverified")


def explore_scroll(page, model, limit=2):
    """Observe lazy rendering without interpreting growth as a passing assertion."""
    from playwright.sync_api import TimeoutError as BrowserTimeout
    for _ in range(min(3, limit)):
        before = model.sample("before scroll")
        height, count = page.evaluate("()=>[document.documentElement.scrollHeight,document.links.length]")
        page.mouse.wheel(0, height)
        try:
            page.wait_for_function("([h,n]) => document.documentElement.scrollHeight > h && document.links.length > n",
                                   arg=[height, count], timeout=8000)
        except BrowserTimeout:
            model.data["unknown"].append("No further scroll growth observed within budget")
        after = model.sample("scroll")
        if after == before:
            break


def feature_coverage(results):
    """A verified workflow covers its stated property, never the entire containing page."""
    rows = {}
    for result in results:
        if "observed_features" not in result:
            continue
        for feature, status in result["observed_features"].items():
            rows.setdefault(feature, status)
        evidence = result.get("contract_evidence", [])
        complete = bool(evidence) and len(evidence) == result.get("checks") and all(
            item.get("actual") is not None and item.get("comparison") == "passed" for item in evidence)
        status = {"passed": "Fully verified" if complete else "Inconclusive", "failed": "Failed",
                  "blocked": "Blocked", "not_run": "Not tested"}.get(result["outcome"], "Inconclusive")
        if status == "Inconclusive" and any(item.get("comparison") == "passed" and
                item.get("state") == "postcondition" for item in evidence) and result["outcome"] != "passed":
            status = "Partially verified"
        rows["Property " + result["contract_id"]] = status
    return rows
