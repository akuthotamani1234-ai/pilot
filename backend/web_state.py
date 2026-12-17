"""Bounded, public browser observations. Never store field values or request bodies."""
from hashlib import sha256
import json
import re
import time
from urllib.parse import urlsplit

from .qa_contracts import origin
from .safety import read_only_request
from .payment_nav import open_falling_back


class AccessRestricted(ValueError):
    pass


def ready(page, url, selector=None, *, deadline=None):
    def timeout(cap):
        if deadline is None:
            return cap
        remaining = int((deadline - time.monotonic())*1000)
        if remaining <= 0:
            raise TimeoutError("navigation budget")
        return min(cap, remaining)

    from playwright.sync_api import TimeoutError as BrowserTimeout
    for attempt in range(2):
        try:
            response, blocked = open_falling_back(page, url, timeout=timeout(30000), wait_until="commit")
            break
        except BrowserTimeout:
            # Retry only an uncommitted initial GET, never a dispatched interaction.
            if attempt or page.url != "about:blank":
                raise
    if blocked or origin(page.url) != origin(url) or (response and response.status in (401, 403, 429)):
        raise AccessRestricted("Navigation restricted by policy or application")
    if not response or not response.ok:
        if response:
            # A commit precedes subresource dispatch. Let the guarded parser settle
            # before draining routes on a failed document.
            try:
                page.wait_for_load_state("domcontentloaded", timeout=timeout(3000))
            except BrowserTimeout:
                pass
        raise ConnectionError("Document unavailable")
    page.locator(selector or "body").first.wait_for(state="visible", timeout=timeout(35000))
    if origin(page.url) != origin(url):
        raise AccessRestricted("Unexpected destination")


SNAPSHOT = r"""(pick) => {
 const out=[], edges=[], roots=[document], seen=new Map();
 for (const root of roots) {
   for (const e of Array.from(root.querySelectorAll('*')).slice(0,4000)) {
     if (e.shadowRoot && roots.length<16) roots.push(e.shadowRoot);
     if (out.length>=350 || e.closest('time,[role=timer],[role=banner] [data-ad], [data-ad-slot], [aria-label=Advertisement]')) continue;
     if (!e.matches('a[href],button,input,select,textarea,form,dialog,details,summary,[role], [popover], [popovertarget], [aria-modal],[aria-expanded],[aria-controls],iframe,ul,ol,table,h1,h2,h3,[aria-live],[rel=next]') ||
         e.matches('input[type=password],input[type=hidden],input[type=file]')) continue;
     const tag=e.localName, role=e.getAttribute('role')||tag;
     const key=(e.id||e.name||e.getAttribute('aria-label')||e.placeholder||e.getAttribute('rel')||e.getAttribute('data-testid')||'').slice(0,80);
     const kind=e.rel==='next'||e.closest('[class*=pagination]')?'pagination':
        e.hasAttribute('aria-expanded')?'disclosure':role;
     const id=out.length;
     seen.set(e,id);
     const local=!e.form && !e.closest('form,[contenteditable=true],a[href]') && !e.hasAttribute('formaction');
     const words=[key,e.name,e.title,e.labels?.[0]?.innerText,e.getAttribute('aria-label'),
        tag==='button'||tag==='summary'?e.innerText:''].join(' ').replace(/[_-]/g,' ');
     const risky=/buy|cart|save|order|delete|remove|submit|confirm|pay|agree|consent|terms|privacy|subscribe|login|sign|logout|account|email|password|billing|send|upload|accept|register|checkout|permission|install|transfer|reset|apply|purchase/i.test(words);
     const panel=e.getAttribute('aria-controls')||e.getAttribute('popovertarget');
     const declared=panel && root.getElementById(panel);
     const reverse=!declared&&e.id?[...root.querySelectorAll('[aria-labelledby]')].filter(
        n=>n.getAttribute('aria-labelledby')===e.id && n.id && !n.contains(e)):[];
     const target=declared||(reverse.length===1?reverse[0]:null);
     let probe=null;
     if(tag==='select' && e.form && e.form.method==='get' && !risky && !e.multiple &&
         /sort/i.test(words) && !e.onclick && !e.onchange) probe='select';
     if(local && !risky && !e.hasAttribute('onclick')) {
       if(tag==='summary' && e.parentElement.localName==='details' && !e.parentElement.open) probe='expand';
       if(tag==='button' && target && (role==='tab'||e.hasAttribute('aria-expanded')||e.hasAttribute('popovertarget'))
          && e.getAttribute('aria-selected')!=='true' && !target.getClientRects().length) probe='reveal';
       if(tag==='select' && !e.multiple && [...e.options].some(o=>!o.disabled&&!o.selected&&o.value &&
          !/[:/?#]/.test(o.value))) probe='select';
       if(tag==='input' && e.type==='checkbox' && !e.checked) probe='check';
       if(tag==='button' && (e.closest('[role=dialog],dialog') || e.closest('[popover]')) &&
          /^(close|dismiss|×)$/i.test((e.getAttribute('aria-label')||e.innerText).trim())) probe='dismiss';
       if(tag==='button' && kind==='pagination' && /^(next|›|»|next page)$/i.test((e.getAttribute('aria-label')||e.innerText).trim())) probe='paginate';
     }
     if(pick && pick.index===id) return probe===pick.action && key===pick.key ? e : null;
     const anchor=tag==='a'&&e.hasAttribute('href');
     const audit=anchor ? {url:e.href,raw:e.getAttribute('href'),label:(e.innerText||'').trim(),
       unsafe:!!(e.closest('form,[contenteditable],[role=dialog]')||e.hasAttribute('download')||e.onclick||
                   (e.target&&e.target!=='_self')), number:/^\d+$/.test(e.innerText.trim())} : null;
     out.push({audit,kind,tag,key,probe,risky,unbound:tag==="button"&&!!panel&&!target,open:tag==='details'||tag==='dialog'?e.open:null,
       content:e.matches('a[href]:has(h5),a[href]:has(h4),table,[role=tabpanel],[role=list],[aria-live],[role=dialog]')?
         (e.innerText||'').slice(0,1500).replace(/\b\d{1,2}:\d{2}(:\d{2})?\b/g,''):null,
       shadow:root!==document,visible:!!e.getClientRects().length&&getComputedStyle(e).visibility==='visible',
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
 return pick ? null : {components:out,edges};
}"""


def digest(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:20]


def candidate_evidence(node, audit, url, entry_path, frame):
    """Persist predicates and hashes only. Never store link text or query values."""
    from .web_objectives import route_value, safe_detail
    from .qa_contracts import protected
    row = dict(document=digest(urlsplit(url).path), key=node["key"], visible=node["visible"], enabled=node["enabled"], risky=node["risky"])
    if audit:
        try:
            target = urlsplit(audit["url"])
            same_origin = target.scheme in ("https", "http") and origin(audit["url"]) == origin(url)
        except ValueError:
            return dict(row, condition="invalid_destination")
        path = target.path + ("?" + target.query if target.query else "")
        row.update(address=digest(audit["url"]), route=digest(path), numbered=audit["number"])
    if not node["visible"]:
        reason = "hidden"
    elif not node["enabled"]:
        reason = "disabled"
    elif node.get("unbound"):
        reason = "no_unique_disclosure_target"
    elif node["risky"]:
        reason = "risk_guard"
    elif frame or node["shadow"]:
        reason = "no_root_document_binding"
    elif not audit:
        reason = ("observation_only" if node["tag"] in ("ul", "ol", "table") else
                  "probe_without_contract" if node["probe"] else "no_authorized_typed_binding")
    elif audit["unsafe"]:
        reason = "unsafe_anchor"
    elif not same_origin:
        reason = "outside_origin"
    elif audit["url"] == url:
        reason = "current_document"
    elif target.fragment or not re.fullmatch(r"[a-zA-Z0-9_./:?&=-]{1,240}", audit["raw"]) or ".." in audit["raw"]:
        reason = "unsupported_reference"
    elif target.query:
        reason = "requires_typed_query_binding"
    elif not route_value(audit["url"]):
        reason = "query_or_path_not_allowlisted"
    elif protected(audit["label"]) or not safe_detail(url, audit["url"]):
        reason = "protected_destination"
    elif entry_path != "/" and not (target.path == entry_path or target.path.startswith(entry_path+"/")):
        reason = "outside_navigation_subtree"
    else:
        reason = "not_bound_by_record_or_link_extractor"
    row["condition"] = reason
    return row


class ApplicationModel:
    def __init__(self, page, url):
        self.page, self.origin = page, origin(url)
        self.start = time.monotonic()
        self.data = dict(states={}, transitions=[], network=[], unknown=[], workflows=[], pages=[])
        self.data["features"] = {}
        self.data["inaccessible_frames"] = []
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
        self.candidates = []
        for ordinal, frame in enumerate(self.page.frames[:6]):
            if not frame.url.startswith(("http:", "https:")) or origin(frame.url) != self.origin:
                if ordinal not in self.data["inaccessible_frames"]:
                    self.data["inaccessible_frames"].append(ordinal)
                continue
            try:
                snapshot = frame.evaluate(SNAPSHOT)
            except Exception:
                self.data["unknown"].append("Detached or unavailable frame")
                continue
            occurrences = {}
            for index, node in enumerate(snapshot["components"]):
                audit = node.pop("audit", None)
                raw_key = node["key"]
                if node["content"] is not None:
                    node["content"] = digest(node["content"])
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
                role_action = {"button": "activate", "link": "navigate", "menuitem": "activate",
                               "checkbox": "check", "radio": "select", "switch": "check", "tab": "activate",
                               "combobox": "select", "listbox": "select", "textbox": "validate",
                               "slider": "validate", "spinbutton": "validate"}
                name = kind + " " + node["id"]
                feature = self.data["features"].setdefault(name, dict(
                    action=node["probe"] or actions.get(tag) or role_action.get(kind, "inspect"),
                    source="observed", preconditions=["visible", "enabled"],
                    status="Requirements needed" if tag in ("form", "button", "input", "select") else "Not tested"))
                if self.data.get("trace_candidates"):
                    trace = self.data.setdefault("candidate_trace", {})
                    trace[name] = candidate_evidence(node, audit, self.page.url, self.data["entry_path"], ordinal)
                if node.get("unbound"):
                    feature.update(exploration="blocked", status="Blocked", reason="no_unique_disclosure_target")
                elif not node["visible"] or not node["enabled"]:
                    feature.setdefault("exploration", "inaccessible")
                elif node["risky"]:
                    feature.update(exploration="blocked", status="Blocked")
                else:
                    if feature.get("exploration") in (None, "inaccessible"):
                        feature["exploration"] = "unexplored"
                    if node["probe"]:
                        self.candidates.append((name, frame, dict(index=index, action=node["probe"], key=raw_key)))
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
        for frame in frames:
            for node in frame["components"]:
                name = node["kind"] + " " + node["id"]
                if name in self.data["features"]:
                    observations = self.data["features"][name].setdefault("states", [])
                    if key not in observations:
                        observations.append(key)
        for frame in frames:
            for edge in frame["edges"]:
                trigger, target = (frame["components"][edge[field]] for field in ("from", "to"))
                feature = self.data["features"].get(trigger["kind"] + " " + trigger["id"])
                if feature is not None:
                    feature.setdefault("dependencies", {})[edge["relation"]] = target["id"]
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


def property_ledger(results, cases=()):
    from .adjudication import case_verdict

    approved = {case["id"]: case for case in cases if case.get("manifest_digest")}
    groups = {}
    for result in results:
        if "observed_features" not in result and not result.get("coverage_scope"):
            continue
        cid = result.get("contract_id")
        if not cid:
            continue
        case = approved.get(result.get("id"))
        scope = (case or {}).get("coverage_scope") or dict(property_id=cid, members=[cid])
        key = "Property " + scope["property_id"]
        group = groups.setdefault(key, dict(basis=scope.get("basis"), planned=scope["members"], cases={}))
        evidence = result.get("contract_evidence", [])
        verdict = case_verdict(case, [result]) if case is not None else None
        passed = verdict is not None and verdict.verified
        control = verdict is not None and verdict.kind == "control_verified"
        failed = verdict is not None and verdict.kind == "application_defect"
        status = {"passed": "Fully verified" if passed else "Control verified" if control else "Inconclusive",
                  "failed": "Failed" if failed else "Inconclusive",
                  "blocked": "Blocked", "not_run": "Not tested", "stopped": "Stopped"}.get(result["outcome"], "Inconclusive")
        if cid in group["cases"] or cid not in group["planned"] or scope["members"] != group["planned"]:
            status = "Inconclusive"
        group["cases"][cid] = dict(status=status, reason=result.get("failure_kind") or
            ("complete_evidence" if status in ("Fully verified", "Control verified") else "incomplete_evidence"),
            assertions=[e.get("assertion_id") for e in evidence if e.get("comparison") == "passed"])
    for group in groups.values():
        group["missing"] = sorted(set(group["planned"]) - group["cases"].keys())
        states = {c["status"] for c in group["cases"].values()}
        if group["missing"]:
            states.add("Not tested")
        group["status"] = ("Failed" if "Failed" in states else
            "Partially verified" if len(states) > 1 and "Fully verified" in states else
            next(status for status in ("Inconclusive", "Blocked", "Stopped", "Not tested", "Fully verified",
                                       "Control verified") if status in states))
    return groups


def feature_coverage(results, cases=()):
    rows = {}
    for result in results:
        for feature, status in result.get("observed_features", {}).items():
            rows.setdefault(feature, status)
    rows.update({key: value["status"] for key, value in property_ledger(results, cases).items()})
    return rows



# Retain only a declaratively bound, uniquely identified disclosure. Other
# interactions remain observations and cannot become executable prerequisites.
REPLAY_REVEAL = r"""e=>{
 const id=e.id, d=e.ownerDocument;
 let dest=e.getAttribute('aria-controls');
 if(!dest || !d.getElementById(dest)){
   const reverse=[...d.querySelectorAll('[aria-labelledby]')].filter(
      n=>n.getAttribute('aria-labelledby')===id && n.id && !n.contains(e));
   if(reverse.length!==1) return null;
   dest=reverse[0].id;
 }
 const safe=s=>/^[a-zA-Z][\w-]{0,60}$/.test(s||'');
 if(!safe(id)||!safe(dest)||e.getRootNode()!==d||e.localName!=='button'||
    e.form||e.closest('form,[contenteditable],a[href]')||e.onclick||
    (e.getAttribute('aria-expanded')!=='false'&&e.getAttribute('aria-selected')!=='false')||
    d.querySelectorAll('#'+id).length!==1||d.querySelectorAll('#'+dest).length!==1) return null;
 const panel=d.getElementById(dest);
 if(panel.getClientRects().length&&getComputedStyle(panel).visibility==='visible') return null;
 return [id,dest];
}"""


def reveal_steps(identity):
    if not identity or len(identity) != 2 or not all(
            isinstance(key, str) and re.fullmatch(r"[a-zA-Z][\w-]{0,60}", key)
            for key in identity):
        return None
    button, panel = identity
    if button == panel:
        return None
    return [
        dict(action="assert_visible", locator=dict(strategy="css", value="#" + panel), value="false"),
        dict(action="tap", locator=dict(strategy="css", value="#" + button), value=None, reveal_panel="#" + panel),
        dict(action="assert_visible", locator=dict(strategy="css", value="#" + panel), value="true"),
    ]


def explore_states(model, budget=5, depth=4, observe=None):
    """Walk a bounded path through live states. Never replay an uncertain action."""
    from playwright.sync_api import Error
    from .qa_contracts import protected

    page = model.page
    graph = model.data
    visited = set()
    tried = set()
    dispatched = set()
    actions = graph.setdefault("exploration", [])
    relations = graph.setdefault("relationships", [])
    if not 1 <= budget <= 100 or depth < 1:
        raise ValueError("Invalid exploration budget")
    seconds = max(1, budget * 2.4)
    deadline = time.monotonic() + seconds
    families = set()
    reached_depth = False
    start = page.url
    local_active = True

    expected = None
    approved = None
    rejected = False

    def local_only(route):
        nonlocal approved, rejected
        request = route.request
        if local_active and request.is_navigation_request():
            if (expected and approved is None and request.method == "GET"
                    and not request.redirected_from and request.url == expected
                    and request.frame == page.main_frame and origin(request.url) == model.origin):
                approved = request
            else:
                rejected = True
                return route.abort()
        if local_active and not read_only_request(request, start):
            return route.abort()
        route.fallback()  # persistent payment, scope and method guards remain active

    def restore(event):
        nonlocal expected, approved, rejected
        expected, approved, rejected = start, None, False
        try:
            ready(page, start)
            if rejected or page.url != start:
                raise AccessRestricted("Restore refused")
            event["restored"] = model.sample("restore")
        except (Error, ConnectionError, AccessRestricted):
            event["restore_error"] = "entry_unavailable"
            graph["unknown"].append("Exploration entry state unavailable")
        finally:
            expected, approved = None, None

    def walk(state, remaining, replay):
        nonlocal reached_depth, expected, approved, rejected
        if state in visited or not state:
            return
        visited.add(state)
        if observe:
            observe(replay)
        if remaining <= 0:
            reached_depth = True
            return
        while len(actions) < budget and time.monotonic() < deadline:
            available = [c for c in model.candidates if (state, c[0]) not in tried and c[0] not in dispatched]
            if not available:
                if not actions and page.evaluate("document.documentElement.scrollHeight > innerHeight"):
                    explore_scroll(page, model, limit=1)
                    if model.previous != state:
                        walk(model.previous, remaining - 1, None)
                break
            priorities = ["dismiss", "expand", "reveal", "select", "check", "paginate"]
            def family(candidate):
                _, frame, spec = candidate
                return (frame.url, spec["action"], spec["key"])
            # Prefer a newly reachable control family to another sibling checkbox.
            name, frame, spec = min(available, key=lambda c: (
                family(c) in families, priorities.index(c[2]["action"]), c[0]))
            families.add(family((name, frame, spec)))
            tried.add((state, name))
            feature = graph["features"][name]
            event = dict(before=state, feature=name, action=spec["action"], source="observed")
            actions.append(event)
            expected, approved, rejected = None, None, False
            try:
                if page.url != start or frame.is_detached() or origin(frame.url) != model.origin:
                    raise AccessRestricted("Exploration left its approved document")
                element = frame.evaluate_handle(SNAPSHOT, spec).as_element()
                if not element or not element.is_visible() or not element.is_enabled():
                    event["result"] = feature["exploration"] = "inaccessible"
                    continue
                identity = element.evaluate("""e=>[e.id,e.name,e.title,e.getAttribute('aria-label'),
                    e.localName==='select'?'':e.innerText].join(' ')""")
                if spec["action"] == "select" and element.evaluate("""e=>e.form?.method==='get' &&
                    /^sort(?:[_-]?by)?$/i.test(e.name)"""):
                    identity = re.sub(r"\bsort\b", "", identity.replace("_", " "), flags=re.I)
                if protected(identity):
                    event["result"] = feature["exploration"] = "blocked"
                    feature["status"] = "Blocked"
                    continue
                prefix = None
                if replay is not None and spec["action"] == "reveal" and frame == page.main_frame:
                    prefix = reveal_steps(element.evaluate(REPLAY_REVEAL))
                dispatched.add(name)
                if spec["action"] == "select":
                    index = element.evaluate("""e=>[...e.options].findIndex(o=>!o.disabled&&!o.selected &&
                        o.value && !/[:/?#]/.test(o.value) && !/delete|save|buy|pay|account|subscribe/i.test(o.text))""")
                    if index < 0:
                        event["result"] = feature["exploration"] = "blocked"
                        feature["status"] = "Blocked"
                        continue
                    expected = element.evaluate(r"""(e,index)=>{
                        const f=e.form;
                        if(!f) return null;
                        const u=new URL(f.action);
                        if(f.method!=='get'||f.target||f.onsubmit||u.origin!==location.origin||
                           u.pathname!==location.pathname||u.username||u.password||
                           !/^[a-z0-9_-]*sort[a-z0-9_-]*$/i.test(e.name)||
                           !/^[a-z0-9_. -]+$/i.test(e.options[index].value)) return false;
                        const data=new FormData(f);
                        if(data.getAll(e.name).length!==1 || [...data].some(([k,v])=>
                            k!==e.name && (v!=='' || !/^(q|query|search)$/i.test(k)))) return false;
                        data.set(e.name,e.options[index].value);
                        u.hash=''; u.search=new URLSearchParams(data);
                        return u.href;
                    }""", index)
                    if expected is False:
                        event["result"] = feature["exploration"] = "blocked"
                        feature["status"] = "Blocked"
                        continue
                    element.select_option(index=index, timeout=1500)
                else:
                    element.click(timeout=1500)
                until = min(deadline, time.monotonic() + (2.4 if prefix else 1.5))
                proved_reveal = False
                while True:
                    if rejected:
                        raise AccessRestricted("Unexpected navigation during local exploration")
                    if approved or page.url != start:
                        if not approved or page.url not in (start, expected):
                            raise AccessRestricted("Unexpected destination")
                        page.wait_for_url(expected, timeout=3500, wait_until="domcontentloaded")
                        response = approved.response()
                        if rejected or not response or not response.ok or page.url != expected:
                            raise ConnectionError("Unconfirmed read destination")
                        after = model.sample(name)
                        event.update(after=after, result="navigation", method="GET",
                                     destination=urlsplit(expected).path, status=response.status)
                        feature["exploration"] = "explored"
                        relations.append(dict(event, relation="observed read navigation"))
                        restore(event)
                        if event.get("restored") == state:
                            break
                        return
                    after = model.sample(name)
                    if after != state and spec["action"] in ("check", "select", "paginate"):
                        # Rebind candidates after the dependent collection has repainted.
                        page.wait_for_timeout(250)
                        after = model.sample("dependent controls")
                    if rejected or approved or page.url != start:
                        continue
                    if prefix:
                        panel = page.locator(prefix[-1]["locator"]["value"])
                        proved_reveal = panel.count() == 1 and panel.is_visible()
                    if (after != state and (not prefix or proved_reveal)) or time.monotonic() >= until:
                        break
                    page.wait_for_timeout(100)
                if event.get("result") == "navigation":
                    continue
                event.update(after=after, result="changed" if after and after != state else "unchanged")
                feature["exploration"] = "explored"
                if spec["action"]=="reveal" and not (prefix and proved_reveal):
                    event["reason"] = "disclosure_transition_unbound"
                if after and after != state:
                    def nodes(key):
                        return {n["id"]: n for f in graph["states"][key]["frames"] for n in f["components"]}
                    old, new = nodes(state), nodes(after)
                    changed = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
                    next_replay = None
                    if prefix and proved_reveal:
                        event["replay_steps"] = prefix
                        next_replay = (*replay, *prefix)
                    relations.append(dict(event, changed=changed, relation="observed state change"))
                    walk(after, remaining - 1, next_replay)
                    return
            except (Error, AccessRestricted, ConnectionError) as exc:
                if rejected or approved or isinstance(exc, AccessRestricted) or page.url != start:
                    blocked = rejected or isinstance(exc, AccessRestricted)
                    event["result"] = "blocked" if blocked else "inconclusive"
                    feature.update(exploration=event["result"], status=event["result"].title())
                    restore(event)
                    if event.get("restored") == state:
                        continue
                    return
                event["result"] = "inconclusive"
                feature.update(exploration="inaccessible", status="Inconclusive")
                # Re-observe once after a detached/replaced control. Never dispatch it again.
                if page.url != start or page.is_closed():
                    return
                recovered = model.sample("recovery")
                if recovered != state:
                    walk(recovered, remaining - 1, None)
                    return

    page.context.route("**/*", local_only)
    try:
        walk(model.sample("exploration"), min(depth, budget), ())
    finally:
        # Do not unregister a handler while its requests may still be pending.
        # After exploration it delegates to the original persistent guards.
        local_active = False
    graph["visited"] = sorted(visited | set(graph["states"]))
    graph["limits"] = dict(actions=budget, depth=min(depth, budget), seconds=seconds)
    graph["termination"] = ("action_budget" if len(actions) >= budget else "time_budget"
                            if time.monotonic() >= deadline else "depth_budget" if reached_depth else "frontier_exhausted")
    graph["control_families_probed"] = len(families)
