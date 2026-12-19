"""Translate explicit English instructions into reviewable, page-bound operations."""

import hashlib
import re
from urllib.parse import urlsplit

from .browser_lifecycle import close_guarded_browser
from .qa_contracts import evaluate, origin, parse_contract, protected
from .safety import Scope, guard_context, read_only_request


def public_context(browser, url):
    from .qa_contracts import origin
    from .swarm import is_payment_url

    context = browser.new_context(service_workers="block")
    guard_context(context, Scope(url, []), [])

    def gate(route):
        r = route.request
        if not read_only_request(r, url) or (r.is_navigation_request() and
                (not r.url.startswith(("http:", "https:")) or origin(r.url) != origin(url) or is_payment_url(r.url))):
            route.abort()
        else:
            route.fallback()

    context.route("**/*", gate)
    context._qpilot_payment_guarded = True
    return context


def observe(url, *, model_out=None, scroll=False, link=None):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = public_context(browser, url)
            page = context.new_page()
            from .web_state import ApplicationModel, ready, explore_scroll
            model = ApplicationModel(page, url)
            ready(page, url)
            model.sample("initial")
            if link:
                from .qa_contracts import origin
                from .swarm import is_payment_url
                anchor = page.get_by_role("link", name=link, exact=True)
                anchor.wait_for(state="visible", timeout=12000)
                ref, address, scripted = anchor.evaluate("e=>[e.getAttribute('href'),e.href,!!e.onclick||!!e.target||e.hasAttribute('download')]")
                if (scripted or not re.fullmatch(r"/?[\w/.-]+", ref or "") or ".." in ref or
                        origin(address) != origin(url) or protected(link + " " + address) or is_payment_url(address) or
                        re.search(r"login|logout|sign[-_ ]?(in|up|out)|account|unsubscribe|cart", address, re.I)):
                    raise ValueError("Choose a public, read-only destination")
                selector = f'a[href="{ref}"]'
                if page.locator(selector).count() != 1:
                    raise ValueError("Ambiguous destination")
                ready(page, address)
                if page.url != address:
                    raise ValueError("Review the redirected destination separately")
                model.sample("follow link")
                model.data["relationships"] = [dict(source="observed", relation="link destination",
                    selector=selector, path=urlsplit(address).path)]
            if scroll:
                explore_scroll(page, model)
            if model_out is not None:
                model_out.update(model.data)
            if not link and page.url.rstrip("/") != url.rstrip("/"):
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
            close_guarded_browser(browser)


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


# Match a named record to its nearest unambiguous read-only link and displayed amount.
# Resolve selectors structurally, never select an amount by its expected value.
RECORD = r"""([name, action, allowUnitless]) => {
 const visible=e=>!!e.getClientRects().length && getComputedStyle(e).visibility==='visible';
 const text=e=>e.innerText?.trim().replace(/\s+/g,' ');
 function path(el,root) {
   const parts=[];
   while(el&&el!==root&&el.parentElement) {
     const siblings=[...el.parentElement.children].filter(s=>s.localName===el.localName);
     parts.unshift(el.localName+(siblings.length>1?':nth-of-type('+(siblings.indexOf(el)+1)+')':''));
     el=el.parentElement;
   }
   return parts.join(' > ');
 }
 const hits=[];
 const matches=e=>text(e)===name || (e.localName==='a' && e.title===name && /(?:…|\.\.\.)$/.test(text(e)));
 for(const label of [...document.querySelectorAll('h1,h2,h3,h4,h5,p,strong,span,a,td')].slice(0,3000)) {
   if(!visible(label)||!matches(label)||label.querySelector('a')) continue;
   for(let box=label.parentElement;box && box!==document.body;box=box.parentElement) {
     const links=action?(box.matches('a[href]')?[box]:[...box.querySelectorAll('a[href]')]).filter(e=>visible(e)&&(text(e)===action||(action===name&&matches(e)))):[];
     if(action && links.length!==1) continue;
     const amounts=[...box.querySelectorAll('h1,h2,h3,h4,h5,p,strong,span,td,b,div.price,div[itemprop=price]')].filter(e=>
       visible(e)&&(!e.children.length||e.children.length===1&&/^\p{Sc}$/u.test(e.firstChild?.textContent?.trim()))&&/^(?:\p{Sc}|[A-Za-z]{1,3}\.?)\s*\d[\d,.]*$/u.test(text(e)));
     if(!amounts.length && allowUnitless && action && label.closest('h1,h2,h3,h4,h5,h6') && box.querySelectorAll('a[href]').length===1)
       amounts.push(...[...box.querySelectorAll('.price,[itemprop=price]')].filter(e=>visible(e)&&
         !e.children.length&&/^\d{1,9}\.\d{2}$/.test(text(e))));
     if(!amounts.length) continue;
     const nearby=amounts.filter(e=>e.parentElement===label.parentElement);
     const amount=nearby.length===1?nearby[0]:(amounts.length===1?amounts[0]:null);
     if(!amount) break;
     const link=links[0];
     let root=path(box,document);
     if(link) {
       const ref=link.getAttribute('href');
       if(!/^(?:https?:\/\/[\w.-]+(?::\d+)?\/|\/?)[\w/.-]+$/.test(ref)||ref.includes("..")||link.origin!==location.origin||link.closest("form,[contenteditable]")||link.onclick||link.target||link.hasAttribute('download')) continue;
       const selector='a[href="'+ref+'"]';
       if(document.querySelectorAll(selector).length<1) continue;
       root=box===link?selector:box.localName+':has(> '+path(link,box).replace(/a(:nth-of-type\(\d+\))?$/,selector)+')';
       if(document.querySelectorAll(root).length!==1) continue;
     }
     if(link && hits.some(hit=>hit.url===link.href && hit.display===text(amount))) break;
     hits.push({heading:label.matches('h1,h2,h3,h4,h5,h6')&&!label.closest('a'),
                primary:label.matches('h1,[role=heading][aria-level="1"]'),truncated:text(label)!==name,display:text(amount),name:root+' > '+path(label,box), amount:root+' > '+path(amount,box),
                link:link===box?root+' > '+path(label,box):link?root+' > '+path(link,box):null, url:link?.href});
     break;
   }
 }
 const primary=hits.filter(h=>h.primary);
 return !action && primary.length===1 ? primary : hits;
}"""


def discover_objective(url, text, suggest=None):
    from playwright.sync_api import sync_playwright
    from .web_state import ApplicationModel

    if text == AUTO:
        return autonomous_plan(url)
    match = re.fullmatch(r'(?:open|click) "([^"]+)" for "([^"]+)" then verify (?:the )?same name and price\.?', text.strip(), re.I)
    direct = re.fullmatch(r'open "([^"]+)" then verify (?:the )?same name and price\.?', text.strip(), re.I)
    if direct:
        match = (direct[1], direct[1])
    if not match:
        model = {}
        nav = re.fullmatch(r'open "([^"]+)" then ((?:verify|expect) [^\n]+)', text.strip(), re.I)
        controls = observe(url, model_out=model, link=nav[1] if nav else None)
        plan = compile_objectives(url, nav[2] if nav else text, controls, suggest)
        if nav:
            edge = model["relationships"][0]
            flow, = plan["contract"]["flows"]
            if any(not step["action"].startswith("assert_") for step in flow["steps"]):
                raise ValueError("Only verification may follow a public link")
            flow["title"] = text.strip()
            flow["steps"][:0] = [
                dict(action="tap", locator=dict(strategy="css", value=edge["selector"])),
                dict(action="assert_url", locator=dict(strategy="css", value="html"), value=edge["path"])]
            plan["contract"].pop("generated_web")
            plan["contract"]["advanced_web"] = True
            plan["contract"] = parse_contract(plan["contract"]).model_dump(exclude_none=True)
            plan["review"][0]["steps"].insert(0, f'Open "{nav[1]}" and confirm {edge["path"]}')
        return dict(plan, model=model)
    action, name = match if direct else match.groups()
    if (action != name and not re.match(r'^(view|details|show|read|open)\b', action, re.I)) or protected(action):
        raise ValueError("Only public detail links may be observed")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            context = public_context(browser, url)

            page = context.new_page()
            model = ApplicationModel(page, url)
            return record_plan(page, model, url, text, action, name)
        finally:
            close_guarded_browser(browser)


def safe_detail(url, address):
    from .qa_contracts import origin
    from .swarm import is_payment_url
    return (origin(address) == origin(url) and not protected(address) and not is_payment_url(address)
            and address != url and not re.search(
                r"login|logout|sign[-_ ]?(in|up|out)|account|unsubscribe|cart|subscribe|register|confirm|activate",
                address, re.I))


def record_plan(page, model, url, text, action, name, source=None, deadline=None):
    import time
    from playwright.sync_api import TimeoutError
    from .web_state import ready

    records = [] if source is None else [source]
    address = url if source is None else source["url"]
    for label in ((action, None) if source is None else (None,)):
        if label is None and not safe_detail(url, address):
            raise ValueError("Unavailable destination")
        ready(page, address, **({"deadline": deadline} if deadline else {}))
        if label is None and page.url != address:
            raise ValueError("Review the redirected destination separately")
        model.sample("document")
        for attempt in range(3):
            try:
                remaining = 8000 if not deadline else min(8000, int((deadline-time.monotonic())*1000))
                if remaining <= 0:
                    raise TimeoutError("record budget")
                page.get_by_text(name, exact=True).or_(page.get_by_title(name, exact=True)).first.wait_for(
                    state="visible", timeout=remaining)
                break
            except TimeoutError:
                if attempt == 2:
                    raise
                page.mouse.wheel(0, 800)
                model.sample("scroll")
        if source and source.get("unit_unknown"):
            heading = page.evaluate("""name => {
              const matches = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(e =>
                e.getClientRects().length && !e.closest('a,form,[role=dialog]') && !e.querySelector('a')
                && e.innerText.trim()===name);
              if (matches.length!==1) return null;
              const parts=[];
              for(let e=matches[0]; e; e=e.parentElement) {
                const group=e.parentElement?[...e.parentElement.children].filter(x=>x.localName===e.localName):[e];
                parts.unshift(e.localName+(group.length>1?':nth-of-type('+(group.indexOf(e)+1)+')':''));
              }
              return parts.join(' > ');
            }""", name)
            if not heading:
                raise ValueError("Missing unique detail heading")
            records.append(dict(heading=True, name=heading, amount=None))
            model.sample("detail heading")
            break
        hits = page.evaluate(RECORD, [name, label])
        if len(hits) != 1:
            raise ValueError("Unable to resolve a unique record and displayed price")
        records.append(hits[0])
        model.sample("record visible")
        if label:
            address = hits[0]["url"]
    source, target = records
    compare_price = not source.get("unit_unknown")
    relation = dict(source="inferred", relation="record to detail", action=action, fields=["name"])
    operations = [
        ("assert_title" if source["truncated"] else "assert_text", source["name"], name),
        ("capture_title" if source["truncated"] else "capture_text", source["name"], "name")]
    if compare_price:
        relation["fields"].append("price")
        operations.append(("capture_number", source["amount"], "price"))
    else:
        # A bare amount cannot establish the currency or default variant.
        if not target.get("heading"):
            raise ValueError("Missing unique detail heading")
        relation["price"] = "requirements_needed"
        model.data["unknown"].append("Listing price unit or variant unspecified")
        text = f'Compare selected name "{name}" with its detail heading'
    operations.extend([("tap", source["link"], None), ("assert_url", "html", urlsplit(address).path),
                       ("assert_same", target["name"], "name")])
    if compare_price:
        operations.append(("assert_number", target["amount"], "price"))
    model.data.setdefault("relationships", []).append(relation)
    steps = [dict(action=op, locator=dict(strategy="css", value=selector), value=value)
             for op, selector, value in operations]
    flow = dict(id="compare_record", title=text.strip(), approved=True, steps=steps)
    contract = parse_contract(dict(test_environment=True, advanced_web=True, flows=[flow],
                                   approved_web_ids=[flow["id"]]))
    canonical = page.locator('link[rel="canonical"]')
    identity_available = canonical.count()==1 and canonical.evaluate("e=>e.href")==address
    return dict(contract=contract.model_dump(exclude_none=True), model=model.data, identity_available=identity_available,
                review=[dict(id=flow["id"], steps=[f'Confirm "{name}" and capture its name' + ("" if source.get("unit_unknown") else " and price"),
                        f'Follow "{action}" to {urlsplit(address).path}',
                        'Compare the detail heading to the captured name' if source.get('unit_unknown') else 'Verify the destination, then compare the displayed name and price to the original.'])])


AUTO = "Discover public functional properties"
# Bound the inventory separately from the approved execution batch. A verified
# case must not repeatedly consume a new batch slot on follow-up.
MAX_AUTONOMOUS_PROPOSALS = 1000
MAX_APPROVED_BATCH = 100

# Only public labels and declarative constraints leave the browser. Never sample input values.
CANDIDATES = r"""() => {
 const visible=e=>e.getClientRects().length && getComputedStyle(e).visibility==='visible';
 const list=q=>[...document.querySelectorAll(q)].slice(0,500).filter(visible);
 const fields=[], records=[], filters=[], choices=[], radios=[], sorts=[], facets=[], pages=[], lines=[], memberships=[], catalogs=[];
 const safeId=s=>/^[a-zA-Z][\w-]{0,60}$/.test(s);
 const safe=e=>!e.disabled && !e.matches(':disabled') && !e.closest('[contenteditable],[role=dialog]') &&
   !/pay|account|address|password|token|secret|consent|terms|cart|order|delete|login|subscribe|save|agree|permission|register|submit|remove|billing|shipping/i.test(
     [e.id,e.name,e.getAttribute('aria-label'),e.labels?.[0]?.innerText].join(' '));
 for(const e of list('select[aria-label],select[id],select[name]')) {
   if(!safe(e)||e.multiple||e.hasAttribute('onchange')) continue;
   if(e.form && (e.form.method!=='get'||e.form.hasAttribute('action')||e.form.onsubmit||
      e.form.querySelector('input,textarea,button,[type=submit]'))) continue;
   const attr=['aria-label','id','name'].find(k=>/^sort(?:[ _-]?by)?$/i.test(e.getAttribute(k)||''));
   if(!attr) continue;
   const selector='select['+attr+'="'+e.getAttribute(attr)+'"]';
   if(document.querySelectorAll(selector).length!==1) continue;
   const options=[...e.options].filter(o=>!o.disabled&&!o.parentElement.disabled);
   const pair=['asc','desc'].map(d=>options.filter(o=>
      new RegExp('^price[,_ -]'+d+'$','i').test(o.value) &&
      (d==='asc'?/price.*(low.*high|asc)/i:/price.*(high.*low|desc)/i).test(o.text)));
   if(!pair.every(x=>x.length===1)) continue;
   const prices=[...document.querySelectorAll('a[href] :is(span,b,strong,p)')].filter(n=>
      visible(n)&&!n.children.length&&/^\p{Sc}\s*\d+(?:\.\d{1,2})?$/u.test(n.innerText.trim()));
   let items=null;
   if(prices.length>1 && new Set(prices.map(n=>n.closest('a').parentElement)).size===1){
     for(const key of ['itemprop','data-testid','data-test','class']){
       const v=prices[0].getAttribute(key);
       if(!v||!safeId(v)) continue;
       const q='a[href] ['+key+'="'+v+'"]';
       const nodes=[...document.querySelectorAll(q)];
       if(nodes.length===prices.length&&nodes.every((n,i)=>n===prices[i])) {items=q;break;}
     }
   }
   sorts.push({selector,values:pair.map(x=>x[0].value),items});
 }
 const groups=new Map();
 for(const e of list('input[type=checkbox][name]')){
   if(!safe(e)||e.checked||e.form||e.closest('form')||e.onclick||e.onchange||
      !/^(category|brand|filter|facet)(?:[_-]?id)?$/i.test(e.name)||!safeId('x'+e.value)) continue;
   const q='input[type=checkbox][name="'+e.name+'"][value="'+e.value+'"]';
   if(document.querySelectorAll(q).length!==1) continue;
   const row=e.closest('label')?.parentElement || e.parentElement;
   if(!row||row.querySelectorAll('input').length!==1||e.hasAttribute('aria-controls')) continue;
   if(!groups.has(row.parentElement)) groups.set(row.parentElement,new Map());
   const siblings=groups.get(row.parentElement);
   if(!siblings.has(e.name)) siblings.set(e.name,[]);
   siblings.get(e.name).push(q);
 }
 const sampled=new Set();
 for(const siblings of groups.values()) for(const [name, group] of siblings){
   if(group.length>=2 && !sampled.has(name)) {facets.push(group.slice(0,2));sampled.add(name);}
 }
 for(const nav of list('nav[aria-label],[role=navigation][aria-label]')){
   const label=nav.getAttribute('aria-label');
   if(!/^(pagination|pages|page navigation)$/i.test(label)) continue;
   const root='[aria-label="'+label+'"]';
   if(document.querySelectorAll(root).length!==1) continue;
   const current=nav.querySelector('[aria-current=page]');
   if(!current||!/^\d{1,5}$/.test(current.innerText.trim())) continue;
   const n=Number(current.innerText.trim());
   const next=[...nav.querySelectorAll('button[type=button]')].filter(b=>safe(b)&&!b.form&&!b.onclick &&
     b.getClientRects().length && b.getAttribute('aria-disabled')!=='true' &&
     b.innerText.trim()===String(n+1));
   if(next.length===1) pages.push({root,n});
 }
 for(const t of list('table[id]')){
   if(!safeId(t.id)||document.querySelectorAll('#'+t.id).length!==1) continue;
   const headers=[...t.querySelectorAll('thead th')].map(h=>h.innerText.trim().toLowerCase());
   const indexes=['quantity','unit price','line subtotal'].map(h=>headers.indexOf(h));
   if(headers.length!==3||indexes.includes(-1)||new Set(headers).size!==headers.length) continue;
   const row=t.querySelector('tbody tr');
   if(!row||row.cells.length!==headers.length||row.querySelector('input,[colspan],[rowspan]')) continue;
   const [qty,price,total]=indexes.map(i=>row.cells[i].innerText.trim());
   if(!/^[1-9]\d*$/.test(qty)||!/^\p{Sc}\s*\d+(\.\d{1,2})?$/u.test(price)||
      !/^\p{Sc}\s*\d+(\.\d{1,2})?$/u.test(total)||price[0]!==total[0]) continue;
   lines.push(indexes.map(i=>'#'+t.id+' tbody tr:first-child td:nth-child('+(i+1)+')'));
 }
 for(const e of list('input[type=checkbox][aria-controls][id]')){
   const id=e.getAttribute('aria-controls'), target=document.getElementById(id);
   if(!safeId(id)||!safeId(e.id)||!safe(e)||e.checked||e.form||e.closest('form')||e.onclick||e.onchange||
      !target?.matches('ul,ol')||!visible(target)||!/^\w[\w-]{0,40}$/.test(e.value)||
      !/^(brand|category)$/i.test(e.name)||document.querySelectorAll('#'+id).length!==1||
      document.querySelectorAll('#'+e.id).length!==1||!/^filter\b/i.test(e.ariaLabel||'')) continue;
   const attribute='data-'+e.name.toLowerCase();
   const values=[...target.children].filter(visible).map(row=>row.matches('li')?row.getAttribute(attribute):null);
   if(values.every(Boolean)&&values.includes(e.value)&&values.some(x=>x!==e.value))
     memberships.push({field:'#'+e.id,body:'#'+id,attribute,value:e.value});
 }
 for(const e of list('input[type=search][aria-controls]')) {
   const id=e.getAttribute('aria-controls'), t=document.getElementById(id);
   if(!safe(e)||e.form||e.readOnly||!safeId(id)||!t?.matches('table,ul,ol')||!visible(t)||
      document.querySelectorAll('input[type=search][aria-controls="'+id+'"]').length!==1) continue;
   const isList=t.matches('ul,ol');
   if(isList && !/\b(filter|contains)\b/i.test(e.ariaLabel||e.placeholder||'')) continue;
   const rows=[...t.querySelectorAll(isList?':scope > li':'tbody tr')].filter(visible);
   if(rows.length<2||rows.length>100) continue;
   const cells=isList?[rows[0]]:[...rows[0].cells].reverse();
   const term=cells.map(c=>c.innerText.trim()).find(v=>/^[A-Za-z]{4,24}$/.test(v) &&
        rows.some(r=>!r.innerText.toLowerCase().includes(v.toLowerCase())));
   if(term) filters.push({id,term,isList});
 }
 for(const e of list('select[id],input[type=radio][id]')) {
   if(!safeId(e.id)||!safe(e)||document.querySelectorAll('#'+e.id).length!==1) continue;
   if(e.type==='radio'&&safeId(e.name)) {
     radios.push({id:e.id,group:e.name,form:[...document.forms].indexOf(e.form),checked:e.checked});
   } else if(e.type==='select-one'&&!e.form&&!e.hasAttribute('onchange')&&!e.hasAttribute('aria-controls')) {
     const values=[...e.options].filter(o=>!o.disabled&&!o.parentElement.disabled&&
       /^[\w -]{1,32}$/.test(o.value)&&o.value===o.value.trim()&&!/buy|delete|pay|submit|save|subscribe|account|sign|order/i.test(o.text+o.value))
       .map(o=>o.value);
     if(new Set(values).size>=2 && new Set(values).size===values.length)
       choices.push({id:e.id, values:[values[0],values[values.length-1]],
         middle:values[Math.floor(values.length/2)],size:values.length});
   }
 }
 for (const e of list('input[id],[aria-controls][id]')) {
   if (!safe(e)||!/^[a-zA-Z][\w-]{0,60}$/.test(e.id)||e.disabled||e.readOnly||e.matches(':disabled')||
       document.querySelectorAll('#'+e.id).length!==1||e.closest('[contenteditable], [role=dialog]')) continue;
   const label=e.getAttribute('aria-label')||e.placeholder||e.id;
   if (e.type==='number' && e.willValidate) {
     fields.push({id:e.id,label,type:'number',min:e.min,max:e.max,step:e.step});
   } else if(e.type==='text' && e.required && e.willValidate && !e.pattern && e.minLength<=1 && e.maxLength!==0) {
     fields.push({id:e.id,label,type:'required'});
   } else if(e.matches('button[type=button],[role=tab]') && !e.form && !e.closest('form') &&
             (e.getAttribute('aria-expanded')==='false'||e.getAttribute('aria-selected')==='false')) {
     const dest=e.getAttribute('aria-controls'), target=document.getElementById(dest);
     if(target && !visible(target) && /^[a-zA-Z][\w-]{0,60}$/.test(dest))
        fields.push({id:e.id,label:e.innerText||label,type:'reveal',dest});
   }
 }
 for(const a of list('a[href]')) {
   if(records.length>=12) break;
   const action=a.innerText.trim().replace(/\s+/g,' ');
   if(!action||a.origin!==location.origin||a.target||a.onclick||a.hasAttribute('download')) continue;
   const heading=a.querySelector('h1,h2,h3,h4,h5,h6');
   if(heading && visible(heading) && heading.innerText.trim().length<=75 &&
      /\p{Sc}\s*\d/u.test(action)) {
     records.push([action,heading.innerText.trim()]);
     continue;
   }
   for(let b=a.parentElement, i=0;b&&i<5;b=b.parentElement,i++) {
     if(b.querySelectorAll('a[href]').length>10) break;
     const labels=[...b.querySelectorAll('p,h1,h2,h3,h4,h5,strong,span,b')].filter(visible);
     const money=labels.filter(e=>!e.children.length && /^(?:\p{Sc}|[A-Za-z]{1,3}\.?)\s*\d[\d,.]*$/u.test(e.innerText.trim()));
     if(!money.length && a.closest('h1,h2,h3,h4,h5,h6') && b.querySelectorAll('a[href]').length===1) {
       const priced=[...b.querySelectorAll('.price,[itemprop=price]')].filter(e=>visible(e)&&
         !e.children.length&&/^\d{1,9}\.\d{2}$/.test(e.innerText.trim()));
       if(priced.length===1 && action.length<=75){records.push([action,action]);break;}
     }
     if(!money.length) continue;
     const names=/^(view|show|details|open|read)\b/i.test(action)?
       labels.filter(e=>!e.children.length&&!money.includes(e)&&!e.closest('a,button')).map(e=>e.innerText.trim()):
       [/…$|\.\.\.$/.test(action)?a.title:action];
     for(const name of new Set(names)) if(name && name.length<=75)
       records.push([name===a.title?name:action,name]);
     break;
   }
 }
 const cards=list('a[href]:has(:is(h2,h3,h4,h5,h6))').filter(a=>a.origin===location.origin &&
   /\p{Sc}\s*\d/u.test(a.innerText)&&!a.target&&!a.onclick&&!a.hasAttribute('download'));
 if(cards.length>=2&&cards.every(a=>a.parentElement===cards[0].parentElement)){
   const heading=cards[0].querySelector('h2,h3,h4,h5,h6');
   const names=cards.map(a=>a.querySelector('h2,h3,h4,h5,h6').innerText.trim());
   const titles='a[href] '+heading.localName;
   const ref=cards[0].getAttribute('href');
   if(document.querySelectorAll(titles).length===cards.length && /^[\w/.-]+$/.test(ref) &&
       /^[\p{L}0-9][\p{L}0-9 .-]{2,64}$/u.test(names[0])&&names.filter(x=>x===names[0]).length===1){
     const catalog={titles,term:names[0],first:'a[href="'+ref+'"]'};
     const searches=list('input[id]').filter(e=>safe(e)&&safeId(e.id)&&e.form&&e.form.method==='get'&&
       !e.form.hasAttribute('action')&&!e.value&&['search','text'].includes(e.type)&&
       /^search$/i.test(e.placeholder||e.ariaLabel||'')&&e.form.querySelectorAll('input').length===1);
     if(searches.length===1){
       const field=searches[0], submit=field.form.querySelectorAll('button[type=submit]');
       if(submit.length===1&&/^search$/i.test(submit[0].innerText.trim())&&!submit[0].hasAttribute('formaction')&&
          document.querySelectorAll('#'+field.id).length===1) catalog.search='#'+field.id;
     }
     const pagers=list('ul.pagination,ol.pagination');
     if(pagers.length===1&&pagers[0].querySelector('li.active button')?.innerText.trim()==='1'&&
        [...pagers[0].querySelectorAll('li button[type=button]')].some(b=>!b.form&&!b.onclick&&b.innerText.trim()==='2'))
       catalog.pager=pagers[0].localName+'.pagination';
     catalogs.push(catalog);
   }
 }
 const pairs=[];
 for(const form of list('form')){
   const allowed=[...form.elements].filter(e=>e.matches('input[required]')&&visible(e)&&safe(e)&&
     !e.readOnly&&e.willValidate&&e.value===e.defaultValue&&!e.oninput&&!e.onchange&&
     !/phone|email|login|address|account|otp|card|payment|pass|token|secret|credit|billing|order|checkout/i
       .test([e.name,e.id,e.ariaLabel,e.placeholder].join(' ')));
   const text=allowed.find(e=>e.type==='text'&&safeId(e.id)&&document.querySelectorAll('#'+e.id).length===1&&
      !e.pattern&&e.minLength<=1&&e.maxLength!==0);
   const dates=allowed.filter(e=>e.type==='date'&&!e.value&&!e.min&&!e.max&&(!e.step||['1','any'].includes(e.step))&&
      safeId(e.name)&&form.querySelectorAll('input[type=date][name="'+e.name+'"]').length===1);
   if(text && dates.length===1) pairs.push([text.id,dates[0].name]);
 }
 return {pairs,fields:fields.slice(0,25),records:records.slice(0,12),filters,choices,radios,sorts,facets,pages,lines,memberships,catalogs};
}"""


def property_flows(fields):
    """Enable rules only when the observed markup supports a deterministic oracle."""
    flows = []
    for field in fields:
        key = field["id"]
        if protected(key + " " + field["label"]) or re.search(
                "pass(?!enger)|account|login|token|card|secret|coupon|address|email|phone|payment|order|cart|otp",
                key + field["label"], re.I):
            continue
        steps = []

        def add(action, value, target=key):
            steps.append(dict(action=action, locator=dict(strategy="css", value="#" + target), value=value))

        if field["type"] == "reveal":
            prop = "Activating the control reveals its declared panel"
            add("assert_visible", "false", field["dest"])
            add("tap", None)
            add("assert_visible", "true", field["dest"])
        else:
            if field["type"] == "required":
                values = [("A", True), ("", False)]
                prop = "Required text accepts one character and rejects empty input"
            else:
                if field["step"] not in ("", "1", "any") or not all(
                        re.fullmatch("-?[0-9]{1,6}", field[k]) for k in ("min", "max")):
                    continue
                low, high = int(field["min"]), int(field["max"])
                if low >= high:
                    continue
                values = [(str(x), low <= x <= high) for x in (low-1, low, high, high+1)]
                prop = f"Declared range {low} to {high} accepts both endpoints and rejects adjacent values"
            for value, valid in values:
                add("fill", value)
                if field["type"] != "required" and not valid:
                    add("assert_range_rejected", f"{value}:{low}:{high}")
                else:
                    add("assert_value", value)
                    add("assert_valid", str(valid).lower())
        basis = "Declared control relationship" if field["type"] == "reveal" else "Declared field constraints"
        flows.append(dict(basis=basis, id="property_" + hashlib.sha256(key.encode()).hexdigest()[:12],
                          title=f"{key} — {prop}", steps=steps, approved=True))
        if len(flows) == 3:
            break
    return flows


def plan_dependent_properties(current, initial, replay, data, state, flows, contains):
    """Promote only newly visible, panel-local properties along a proved path.

    The prefix is a prerequisite, not a substitute for the business assertion.
    Unreplayable actions and unknown candidate shapes remain explicit gaps.
    """
    dependent = data.setdefault("dependent_candidates", {})
    existing = {flow["id"] for flow in flows}
    path = list(replay or ())
    panel = path[-1]["locator"]["value"] if path else None
    for group, controls in current.items():
        for control in controls:
            if control in initial.get(group, []):
                continue
            key = hashlib.sha256(repr((group, control, path)).encode()).hexdigest()[:20]
            row = dependent.setdefault(key, dict(group=group, state=state, status="Not tested",
                                                 reason="requires reviewed interaction path"))
            if not panel or row.get("case_ids"):
                continue
            # Each relation needs independent witnesses inside the revealed
            # panel. Do not infer an API, business rule, or submission.
            if group == "fields":
                selectors = ["#" + control["id"]]
                if control["type"] == "reveal":
                    # A hidden nested panel is still in the DOM, but is not
                    # itself an independent business outcome.
                    selectors.append("#" + control["dest"])
            elif group == "filters":
                selectors = ["#" + control["id"], f'input[type=search][aria-controls="{control["id"]}"]']
            elif group == "memberships":
                selectors = [control["field"], control["body"]]
            elif group == "lines":
                selectors = control
            else:
                row["reason"] = "no supported panel-local property"
                continue
            if not contains(panel, selectors):
                row["reason"] = "property not uniquely contained in revealed panel"
                continue
            if group == "fields":
                proposals = property_flows([control])
            else:
                partial = dict(choices=[], filters=[], radios=[])
                partial[group] = [control]
                proposals = relationship_flows(partial, {})
            for proposal in proposals:
                steps = path + proposal["steps"]
                if len(steps) > 40 or len(flows) >= MAX_AUTONOMOUS_PROPOSALS:
                    row["reason"] = "proposal or step budget"
                    break
                suffix = hashlib.sha256(repr(steps).encode()).hexdigest()[:20]
                cid = "dependent_" + suffix
                if cid not in existing:
                    flow = dict(proposal, id=cid, title=("Revealed panel — " + proposal["title"])[:180],
                                steps=steps)
                    # Check the same validator used at the approval boundary.
                    try:
                        parse_contract(dict(test_environment=True, advanced_web=True,
                                            flows=[flow], approved_web_ids=[cid]))
                    except ValueError:
                        row["reason"] = "property contract rejected"
                        continue
                    flows.append(flow)
                    existing.add(cid)
                row.setdefault("case_ids", []).append(cid)
                row["reason"] = "planned; independent assertion evidence required"
            if not proposals:
                row["reason"] = "no independently specified property"


def prioritize_link(page, queue, seen, model, planner, goal, deadline, depth, model_target, prior_paths):
    """Only choose from the current document. Revalidate after inference before dispatch."""
    import time
    from .llm import choose_navigation
    from .qa_web import BrowserContractAdapter
    from .qa_contracts import Locator
    data = model.data["reasoning"]
    if data["status"] != "active" or time.monotonic() >= deadline:
        return None
    options, labels = [], []
    for edge in queue:
        kind, item, before, prefix, path = edge
        if before != model.previous or len(path) >= depth:
            continue
        candidate_url = item[2]["url"] if kind == "record" else item["url"]
        if route_value(candidate_url) in prior_paths and not (kind == "link" and data.get("seek_new_property")):
            continue
        if kind == "record" and item[2].get("unit_unknown") and not model_target:
            if candidate_url not in seen and len(options) < 6:
                labels.append(f"Public heading link {len(options)+1}: {item[1][:42]} (unit unknown)")
                options.append(edge)
            continue
        if (kind == "record" and item[2]["url"] not in seen
                and (model_target == item[1] or not model_target and
                     not data.get("seek_new_property"))):
            queue.remove(edge)
            queue.appendleft(edge)
            return None
        if kind != "link" or item["url"] in seen or len(options) >= 6:
            continue
        if item.get("label") and item["label"] not in labels:
            labels.append(item["label"])
            options.append(edge)
    if data["calls"] >= data["max_calls"]:
        data["status"] = "model_budget"
        return None
    if len(options) < 2 and not any(e[0] == "record" for e in options):
        return None
    from .web_state import digest
    receipt = dict(before=model.previous, candidates=len(options), operation="public_link",
                   options=[digest((e[1][2] if e[0] == "record" else e[1])["url"]) for e in options])
    source_url = page.url
    data["steps"].append(receipt)
    try:
        if any(e[0] == "record" for e in options):
            goal = "Choose an entity to check its heading after opening details. No price inference."
        index = choose_navigation(planner, goal, labels,
            [e.get("result", "unknown") for e in data["steps"][:-1]], data, deadline)
    except Exception as exc:
        data.update(status="model_unavailable_or_invalid", usage_incomplete=True)
        receipt.update(result="no_dispatch", error_type=type(exc).__name__)
        return None
    if index == -1:
        receipt.update(result="abstained")
        data["status"] = "abstained"
        return None
    edge = options[index]
    if edge[0] == "record":
        action, name, hit = edge[1]
        item = dict(url=hit["url"], selector=hit["link"], label=action+" ")
        receipt["operation"] = "compare_selected_identity"
    else:
        item = edge[1]
    receipt.update(index=index, result="stale_target", target=digest(item["url"]))
    from playwright.sync_api import Error as BrowserError
    adapter = BrowserContractAdapter(page, model.origin, parse_contract())
    adapter.guard()
    try:
        if page.url != source_url:
            raise ValueError("document changed")
        locator = Locator(strategy="css", value=item["selector"])
        element = adapter.find(locator, optional=True)
        if element is None or not element.is_enabled(timeout=1000):
            raise ValueError("missing or disabled link")
        adapter.validate_isolated_navigation(element, route_value(item["url"]))
        if adapter.approved_destination != item["url"] or not element.evaluate("""(a, label) =>
            (a.innerText+" "+(a.getAttribute("aria-label")||"")).slice(0,160)===label""",
                item["label"], timeout=1000):
            raise ValueError("changed link")
    except (BrowserError, ValueError) as exc:
        receipt.update(error_type=type(exc).__name__)
        queue.remove(edge)
        model.data["record_gaps"].append(dict(path=urlsplit(item["url"]).path,
                                             reason="stale_target", status="Inconclusive"))
        model.sample("target changed")
        receipt["after"] = model.previous
        return ("retry", edge, source_url)
    queue.remove(edge)
    queue.appendleft(edge)
    receipt["result"] = "selected"
    return receipt, adapter


# Capture only a single rectangular, public result set. Raw cells remain local.
TABLE_SAMPLE = r"""tableId => {
 const visible=e=>e.getClientRects().length && getComputedStyle(e).visibility==='visible';
 const tables=[...document.querySelectorAll('table')].filter(visible);
 if(!tables.length || location.hash || (!tableId && tables.length!==1)) return null;
 const t=tableId?document.getElementById(tableId):tables[0];
 if(!tables.includes(t)||t.closest('form,[contenteditable],[role=dialog]'))return null;
 const headers=[...t.querySelectorAll('th')];
 if(!headers.length || headers.length>24 || new Set(headers.map(h=>h.parentElement)).size!==1 ||
    t.querySelector('table,input,textarea,select,[contenteditable]') || t.rows.length>501) return null;
 const text=e=>e.innerText.trim().replace(/\s+/g,' ');
 const columns=headers.map(text);
 if(columns.some(h=>!h||h.length>60||/email|address|password|secret|token|phone|birth|customer|employee/i.test(h)))return null;
 const rows=[...t.rows].filter(r=>visible(r)&&r.querySelector('td')).map(r=>[...r.cells].map(text));
 if(!rows.length||rows.some(r=>r.length!==columns.length||r.some(s=>s.length>180)))return null;
 const controls=[];
 const linked=e=>!!t.id&&e.getAttribute('aria-controls')===t.id;
 const accessible=e=>visible(e)&&!e.form&&!e.onclick&&!e.closest('form,[contenteditable],[role=dialog]')&&
    !e.hasAttribute('download')&&(!e.hasAttribute('href')||e.getAttribute('href')==='#');
 const buttons=[...document.querySelectorAll('button[aria-controls],a[aria-controls]')].filter(e=>linked(e)&&accessible(e));
 const controlsFor=label=>buttons.filter(e=>(e.getAttribute('aria-label')||'').trim().toLowerCase()===label);
 const nextControls=controlsFor('next'), previousControls=controlsFor('previous');
 const active=buttons.filter(e=>e.getAttribute('aria-current')==='page'&&/^\d{1,4}$/.test(text(e)));
 const disabled=e=>!!e&&(e.disabled||e.getAttribute('aria-disabled')==='true');
 const described=(t.getAttribute('aria-describedby')||'').split(/\s+/).map(id=>document.getElementById(id))
   .filter(e=>e&&visible(e)&&e.matches('[role=status],[aria-live]'));
 // Only use an explicitly associated, unfiltered range. A filtered or unrecognised summary is unresolved.
 const reported=described.length===1?/^Showing ([\d,]+) to ([\d,]+) of ([\d,]+) (?:entries|rows|results|items)$/i.exec(text(described[0])):null;
 const digits=s=>/^\d+$|^\d{1,3}(?:,\d{3})+$/.test(s)?Number(s.replace(/,/g,'')):null;
 const range=reported?reported.slice(1).map(digits):null;
 const page=active.length===1?Number(text(active[0])):null;
 const pager=nextControls.length===1&&previousControls.length===1&&page?
   {page,next:!disabled(nextControls[0]),previous:!disabled(previousControls[0])}:null;
 const rowElements=[...t.rows].filter(r=>visible(r)&&r.querySelector('td'));
 const attrs=['data-row-key','data-id','id'];
 const keyAttr=attrs.find(a=>rowElements.every(r=>r.hasAttribute(a)&&r.getAttribute(a).trim()));
 const keys=keyAttr?rowElements.map(r=>r.getAttribute(keyAttr)):null;
 const keysSource=keyAttr||null;
 const orders=headers.map((h,i)=>({i,dir:h.getAttribute('aria-sort')})).filter(({i,dir})=>{
   const h=headers[i];
   return ['ascending','descending'].includes(dir) && h.tabIndex>=0 && !h.onclick &&
     !h.closest('form,[contenteditable]') && !h.querySelector('a,button,input');
 });
 const sorted=headers.map((h,i)=>[i,h.getAttribute('aria-sort')])
   .filter(([,d])=>['ascending','descending'].includes(d));
 const sortControls=headers.flatMap((h,i)=>{
   const matches=[...h.querySelectorAll('[role=button][aria-label]')].filter(e=>visible(e)&&
     accessible(e)&&e.tabIndex>=0&&e.getAttribute('aria-disabled')!=='true'&&
     /:\s*activate to (?:reverse )?sort(?: (?:ascending|descending))?$/i.test(e.getAttribute('aria-label')));
   return matches.length===1&&h.querySelectorAll('[role=button][aria-label]').length===1?[i]:[];
 });
 const localPage=[...document.querySelectorAll('button[aria-controls],a[aria-controls]')].filter(e=>
   linked(e)&&visible(e)&&!e.form&&!e.onclick&&!e.closest('form,[contenteditable]')&&
   !e.disabled&&e.getAttribute('aria-disabled')!=='true'&&/^[234]$/.test(text(e))&&
   (!e.hasAttribute('href')||e.getAttribute('href')==='#'));
 for(const e of document.querySelectorAll('input,select')){
   if((!e.id||tables.length>1) && !linked(e))continue;
   if(!visible(e)||e.disabled||e.onclick||e.oninput||e.onchange||e.multiple||
      (e.id&&(!/^[a-z][\w-]{0,60}$/i.test(e.id)||document.querySelectorAll('#'+e.id).length!==1)))continue;
   if(!e.id&&!/^[a-z][\w-]{0,60}$/i.test(t.id))continue;
   const selector=e.id?'#'+e.id:e.localName+'[aria-controls="'+t.id+'"]';
   if(document.querySelectorAll(selector).length!==1)continue;
   const label=[e.labels?.[0]?.innerText,e.placeholder,e.ariaLabel,e.name,e.id].filter(Boolean).join(' ').slice(0,120);
   if(e.matches('select')&&!e.form&&e.options.length<=80){
     controls.push({kind:'select',id:e.id,selector,linked:linked(e),label,initial:e.value,options:[...e.options].filter(o=>!o.disabled).map(o=>[o.value,text(o)])});
     continue;
   }
   if(e.type==='search'&&linked(e)&&!e.form&&!e.readOnly){
     controls.push({kind:'local_search',selector,label,initial:e.value});
     continue;
   }
   const f=e.form;
   if(!e.id||!f || f.method!=='get'|| f.target|| f.onsubmit||f.action!==location.href||
      f.elements.length!==2||e.readOnly||!['search','text'].includes(e.type)||
      !/^(q|query|search|term)$/i.test(e.name)||!/search/i.test(label))continue;
   const b=[...f.elements].find(x=>x!==e);
   if(!b || !visible(b)||!b.matches(':is(button,input)[type=submit]:enabled')||b.name||b.onclick||
      [...b.attributes].some(a=>a.name.startsWith('form'))||!/^search$/i.test((b.innerText||b.value||'').trim())) continue;
   controls.push({kind:'search',id:e.id,label,name:e.name,button:b.localName,initial:e.value});
 }
 const pages=[...document.querySelectorAll('a[href]')].filter(a=>visible(a)&&!a.onclick&&!a.target&&
   !a.closest('form,[contenteditable],[role=dialog]')&&!a.hasAttribute('download')&&a.origin===location.origin&&
   a.pathname===location.pathname&&!a.hash&&/^\?(page|page_num|p)=2$/.test(a.search)&&text(a)==='2');
 const local={};
 // Infer a candidate binding only within a small shared result container.
 // The execution adapter rechecks the binding and disallows network access during the operation.
 if(tables.length===1){
   const norm=s=>(s||'').trim().toLowerCase().replace(/\s+/g,' ');
   const localControl=e=>visible(e)&&!e.form&&!e.closest('form,[role=dialog],[contenteditable]')&&
     ![...e.attributes].some(a=>a.name.startsWith('on')||a.name.startsWith('form'));
   const locator=e=>{
     for(const attr of ['id','data-testid','placeholder']){
       const v=e.getAttribute(attr);
       if(!v||! /^[A-Za-z0-9 _.-]{1,100}$/.test(v))continue;
       const s=e.localName+'['+attr+'="'+v+'"]';
       if(document.querySelectorAll(s).length===1)return s;
     }
     return null;
   };
   for(let root=t.parentElement,depth=0;root&&depth<3&&!root.matches('body,html,header,nav,footer');root=root.parentElement,depth++){
     if(root.querySelectorAll('table').length!==1||root.closest('form,[role=dialog],[contenteditable]'))break;
     const buttons=[...root.querySelectorAll('button')].filter(b=>localControl(b)&&
       !b.closest('table')&&!b.form&&(!b.hasAttribute('type')||b.type==='button'));
     const button=pattern=>{
       const matches=buttons.filter(b=>pattern.test(norm(b.getAttribute('aria-label')||text(b))));
       if(matches.length!==1)return null;
       const e=matches[0], label=norm(e.getAttribute('aria-label')||text(e));
       return {selector:locator(e),label,identity:[label,e.id,e.name,e.getAttribute('data-testid')].join(' ')};
     };
     const fields=[...root.querySelectorAll('input:is([type=text],[type=search],:not([type]))')].filter(e=>
       localControl(e)&&!e.closest('table')&&!e.readOnly&&!e.disabled);
     if(fields.length===1&&!local.filter){
       const e=fields[0], label=norm(e.getAttribute('aria-label')||e.labels?.[0]?.innerText||e.placeholder);
       const header=label.replace(/^(?:filter|search)(?: by| for)? /,'');
       const eligible=columns.map((h,i)=>[norm(h),i]).filter(([h])=>h.length>=3&&(h===header||header.endsWith(' '+h)));
       const apply=button(/^(filter|apply filters?|search)$/), reset=button(/^(reset|reset filters?|clear filters?)$/);
       if(header!==label&&eligible.length===1&&apply?.selector&&reset?.selector&&locator(e)){
         local.filter={field:locator(e),label,column:eligible[0][1],initial:e.value,apply,reset};
       }
     }
     for(const [kind,pattern] of [['expand',/^(show|load) more(?: (?:items|results|records|products|rows))?$/],['next',/^next(?: page)?$/]]){
       const found=button(pattern);
       if(found?.selector&&!local[kind])local[kind]=found;
     }
   }
 }
 return {columns,rows,controls,orders,tableId,pager,range,keys,keysSource,sortControls,orderedBy:sorted.length===1?sorted[0]:null,local,
   localPage:localPage.filter(e=>text(e)==='2').length===1&&/^[a-z][\w-]{0,60}$/i.test(t.id)?t.id:null,
   pageLabels:localPage.map(text),next:tables.length===1&&pages.length===1?pages[0].getAttribute('href'):null};
}"""

def valid_table_sample(sample):
    """Recognize the bounded observation format used by the table planner."""
    if not isinstance(sample, dict):
        return False
    columns, rows, controls = (sample.get(key) for key in ("columns", "rows", "controls"))
    if (not isinstance(columns, list) or not 1 <= len(columns) <= 24
            or not all(isinstance(name, str) and name.strip() for name in columns)
            or not isinstance(rows, list) or not 1 <= len(rows) <= 500
            or any(not isinstance(row, list) or len(row) != len(columns)
                   or not all(isinstance(cell, str) for cell in row) for row in rows)
            or not isinstance(controls, list)):
        return False
    for key in ("tableId", "localPage"):
        value = sample.get(key)
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][\w-]{0,60}", value)):
            return False
    ref = sample.get("next")
    if ref is not None and (not isinstance(ref, str) or not re.fullmatch(r"[\w:/?.=-]+", ref)):
        return False
    for control in controls:
        if (not isinstance(control, dict)
                or control.get("kind") not in ("select", "search", "local_search")
                or not isinstance(control.get("label"), str)
                or not isinstance(control.get("initial"), str)):
            return False
        selector = control.get("selector")
        identifier = control.get("id", "")
        if not identifier and isinstance(selector, str) and re.fullmatch(r"#[A-Za-z][\w-]{0,60}", selector):
            identifier = selector[1:]
        if (not isinstance(identifier, str) or (identifier and not re.fullmatch(r"[A-Za-z][\w-]{0,60}", identifier))
                or (not identifier and not selector)
                or (selector is not None and selector not in (
                    "#" + identifier, f'input[aria-controls="{sample.get("tableId")}"]',
                    f'select[aria-controls="{sample.get("tableId")}"]'))):
            return False
        if control["kind"] == "select" and (
                not isinstance(control.get("options"), list)
                or any(not isinstance(option, list) or len(option) != 2
                       or not all(isinstance(value, str) for value in option) for option in control["options"])):
            return False
        if control["kind"] == "search" and (
                control.get("button") not in ("button", "input")
                or control.get("name") not in ("q", "query", "search", "term")):
            return False
    for key in ("orders", "sortControls", "pageLabels"):
        if not isinstance(sample.get(key, []), list):
            return False
    return (
        all(isinstance(o, dict) and type(o.get("i")) is int and 0 <= o["i"] < len(columns)
            and o.get("dir") in ("ascending", "descending") for o in sample.get("orders", []))
        and all(type(i) is int and 0 <= i < len(columns) for i in sample.get("sortControls", []))
        and all(isinstance(label, str) for label in sample.get("pageLabels", []))
        and (sample.get("range") is None or isinstance(sample["range"], list) and len(sample["range"]) == 3)
    )


# A product-card-grid recognizer, for shops that render a listing as a repeating
# group of <div>/<li>/<article> cards (name + price + a stable key) instead of a
# <table>. Most real e-commerce sites are card grids, so TABLE_SAMPLE alone sees
# no collection and no relation fires. GRID_SAMPLE returns the same
# {columns, rows, keys, keysSource, reported} shape the collection pipeline already
# consumes, so the existing relation oracles (subset on a filter, contains on a
# search, equal_across on listing-vs-detail, rule on a cart total) work unchanged.
#
# It is read-only and defensive: it ignores cards that hold a form/table/input, it
# derives the name from leaf text nodes minus any boilerplate that repeats across
# cards (captions, "Add to cart"), it reads the price with a currency pattern, and
# it dedupes the double-rendered cards many themes emit (a visible card plus a
# hover overlay) by a stable key (data-product-id / data-id / data-sku, else a
# /product|item|detail/ link path). It never clicks or mutates. Validated live on
# automationexercise.com/products (34 cards -> 34 clean rows, 34 unique keys).
GRID_SAMPLE = r"""() => {
  const vis = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const text = e => norm(e.innerText);
  const PRICE = /(?:Rs\.?|₹|\$|€|£|USD|INR)\s?\d[\d.,]*/i;
  const JUNK = /^(add to cart|buy now|view product|wishlist|sale|new|added!|in stock|out of stock|\+|-)$/i;
  let priced = [...document.querySelectorAll('div,li,article,section')].filter(e => vis(e) &&
     PRICE.test(text(e)) && text(e).length <= 240 && !e.querySelector('table,form,input,textarea,select'));
  priced = priced.filter(e => !priced.some(o => o !== e && o.contains(e)));   // innermost card only
  const byParent = new Map();
  for (const e of priced) { const p = e.parentElement; if (!p) continue; (byParent.get(p) || byParent.set(p, []).get(p)).push(e); }
  let cards = null, n = 0;
  for (const [, arr] of byParent) if (arr.length > n) { n = arr.length; cards = arr; }
  if (!cards || cards.length < 4) return null;
  const keyOf = c => {
    const did = [...c.querySelectorAll('[data-product-id],[data-id],[data-sku]')]
      .map(e => e.getAttribute('data-product-id') || e.getAttribute('data-id') || e.getAttribute('data-sku')).find(Boolean);
    const link = [...c.querySelectorAll('a[href]')].map(a => a.getAttribute('href')).find(h => h && /\/(product|item|detail|sku)/i.test(h));
    return did || link || null;
  };
  // Boilerplate = leaf texts that repeat across many cards (captions, button labels). Product names are unique.
  const freq = new Map();
  for (const c of cards)
    for (const t of new Set([...c.querySelectorAll('p,span,a,h3,h4,h5,div')].filter(e => e.children.length === 0).map(text).filter(Boolean)))
      freq.set(t, (freq.get(t) || 0) + 1);
  const boiler = new Set([...freq].filter(([, f]) => f >= Math.max(3, cards.length * 0.3)).map(([t]) => t));
  const nameOf = c => {
    const cand = [...c.querySelectorAll('p,h1,h2,h3,h4,h5,a')].filter(e => e.children.length === 0).map(text)
      .filter(t => t && !PRICE.test(t) && t.length >= 2 && t.length <= 100 && !JUNK.test(t) && !boiler.has(t));
    return cand.sort((a, b) => b.length - a.length)[0] || '';
  };
  const seen = new Set(), rows = [], keys = []; let keyed = true;
  for (const c of cards) {
    const key = keyOf(c);
    if (key && seen.has(key)) continue;
    if (key) seen.add(key);
    const pm = text(c).match(PRICE);
    const name = nameOf(c);
    if (!name) return null;
    if (!key) keyed = false;
    rows.push([name, pm ? norm(pm[0]) : '']);
    keys.push(key || ('#' + rows.length));
  }
  if (rows.length < 4) return null;
  const m = (document.body.innerText || '').match(/(\d[\d,]*)\s+(?:products|items|results)\b/i);
  return { columns: ['name', 'price'], rows, keys, keysSource: keyed ? 'card' : 'name',
           reported: m ? Number(m[1].replace(/,/g, '')) : null };
}"""


def valid_grid_sample(sample):
    """A product-card-grid sample is usable only when it has >=4 rows, each a
    [name, price] pair of bounded strings, a key per row, and either stable
    per-card keys or none (never a mix). Mirrors valid_table_sample's strictness
    so a malformed observation is treated as unresolved, never as a pass."""
    if not isinstance(sample, dict):
        return False
    columns, rows, keys = sample.get("columns"), sample.get("rows"), sample.get("keys")
    if columns != ["name", "price"]:
        return False
    if not isinstance(rows, list) or not isinstance(keys, list) or len(rows) < 4 or len(rows) != len(keys):
        return False
    if any(not isinstance(r, list) or len(r) != 2
           or not all(isinstance(cell, str) and 0 <= len(cell) <= 180 for cell in r) for r in rows):
        return False
    if any(not r[0] for r in rows):   # every row needs a name
        return False
    if any(not isinstance(k, str) or not k or len(k) > 300 for k in keys):
        return False
    if len(set(keys)) != len(keys):   # keys must identify rows uniquely
        return False
    if sample.get("keysSource") not in ("card", "name"):
        return False
    reported = sample.get("reported")
    if reported is not None and (not isinstance(reported, int) or reported < 0):
        return False
    return True


# Read-only companion to GRID_SAMPLE: the collection controls on a card-grid page.
# Returns the visible, same-origin "collection" links (category / brand / collection /
# department) with a short label, and whether the listing is paginated. The grid composer
# uses these to emit a "filtering to a collection yields a subset of the catalogue" check,
# but only when the listing is NOT paginated - a paginated entry page is a partial view, so
# the subset invariant would not hold. It never returns product, cart or account links, and
# it never clicks anything. Validated live on automationexercise.com/products.
GRID_CONTROLS = r"""() => {
  const vis = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none';
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const COLLECTION = /\/(categor|collection|brand|department|shop|product-categor|c\/)/i;
  const PRODUCT = /\/(product[_-]?details?|item|sku|p\/)\//i;
  const sameOrigin = h => h && (h.startsWith('/') || h.startsWith(location.origin));
  const seen = new Set(); const categories = [];
  for (const a of document.querySelectorAll('a[href]')) {
    if (!vis(a)) continue;
    const href = a.getAttribute('href'); const label = norm(a.innerText);
    if (!sameOrigin(href) || PRODUCT.test(href) || !COLLECTION.test(href)) continue;
    if (href.includes('"') || label.length < 2 || label.length > 40) continue;
    if (seen.has(href)) continue; seen.add(href);
    categories.push({ label: label.replace(/^\(\d+\)\s*/, ''), href });
  }
  const pager = !!document.querySelector('.pagination, [aria-label*="pag" i], a[href*="page="], a[rel="next"], .pager');
  return { categories: categories.slice(0, 8), hasPager: pager };
}"""


# Find one product's detail link on a listing, anchored to a name+price we already read from
# the grid, so the href is tied to the right product by content rather than by fragile structure.
GRID_DETAIL_PROBE = r"""(args) => {
  const [wantName, wantPrice] = args;
  const vis = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none';
  const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const PRODUCT = /product[_-]?details?|\/(product|item|detail|sku|dp)\//i;
  const wn = norm(wantName), wp = norm(wantPrice);
  if (!wn || !wp) return null;
  for (const a of document.querySelectorAll('a[href]')) {
    if (!vis(a)) continue;
    const href = a.getAttribute('href') || '';
    if (!PRODUCT.test(href) || href.includes('"')) continue;
    let u; try { u = new URL(href, location.href); } catch (e) { continue; }
    if (u.origin !== location.origin) continue;
    // Climb a few ancestors: the product's name and price often sit in sibling sub-blocks of the
    // same card as the detail link, so the link's immediate container may hold neither.
    let node = a.parentElement;
    for (let i = 0; i < 6 && node; i++, node = node.parentElement) {
      const text = norm(node.innerText);
      if (text.includes(wn) && text.includes(wp)) return u.pathname + (u.search || '');
    }
  }
  return null;
}"""


# Read one product detail page's own name and price, independent of the listing. Heuristic but
# general: the block holding the add-to-cart / buy control, its heading as the name, and the first
# currency-formatted own-text as the price. Returns null when either cannot be read cleanly.
DETAIL_PRODUCT = r"""() => {
  const vis = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none';
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const CURRENCY = /(?:rs\.?|₹|\$|€|£|usd|inr)\s*\d[\d.,]*|\d[\d.,]*\s*(?:rs\.?|₹|\$|€|£)/i;
  const act = [...document.querySelectorAll('button, a, input[type=submit], input[type=button]')]
    .find(e => vis(e) && /\b(add to (cart|bag|basket|trolley)|buy now)\b/i.test(norm(e.innerText || e.value)));
  if (!act) return null;
  let block = act;
  for (let i = 0; i < 6 && block.parentElement; i++) { block = block.parentElement; if (block.querySelector('h1, h2, h3')) break; }
  if (!block) return null;
  const heading = [...block.querySelectorAll('h1, h2, h3')].find(h => vis(h) && norm(h.innerText) && !CURRENCY.test(norm(h.innerText)));
  const name = heading && norm(heading.innerText);
  let price = null;
  for (const el of block.querySelectorAll('span, p, h1, h2, h3, div, ins, b, strong')) {
    if (!vis(el)) continue;
    const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
    if (own && CURRENCY.test(own)) { price = norm(own); break; }
  }
  if (!name || !price) return null;
  return { name, price };
}"""


# Find a product-search box and its submit control on a listing. Returns stable id-based CSS
# selectors (so the composed flow re-finds the same controls at execution) or null.
GRID_SEARCH = r"""() => {
  const vis = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none';
  const SEARCHY = /search|find|query|keyword/i;
  const sel = e => {
    if (!e.id) return null;
    const tag = e.tagName === 'INPUT' ? 'input' : e.tagName.toLowerCase();
    return tag + '#' + (window.CSS && CSS.escape ? CSS.escape(e.id) : e.id);
  };
  const inputs = [...document.querySelectorAll('input[type=text], input[type=search], input:not([type])')];
  const field = inputs.find(i => vis(i) && SEARCHY.test((i.id || '') + (i.name || '') + (i.placeholder || '')));
  if (!field) return null;
  const scope = field.closest('form') || field.parentElement && field.parentElement.parentElement || document;
  const submit = [...scope.querySelectorAll('button, input[type=submit], input[type=button], a')]
    .find(b => vis(b) && (b.type === 'submit' || SEARCHY.test((b.id || '') + (b.name || '') + (b.innerText || b.value || ''))));
  const f = sel(field), s = submit && sel(submit);
  if (!f || !s) return null;  // Need stable id selectors for both controls.
  return { field: f, submit: s };
}"""


# On a search-results page, decide whether the searched term appears among the result products.
# Reads product-name nodes (detail-link cards and product-name elements), not the whole page, so a
# query echoed in a heading or the search box does not count. Returns {any, hit}: any is whether any
# product name was readable at all (false -> inconclusive), hit whether one contains the term.
SEARCH_RESULT_HIT = r"""(term) => {
  const t = (term || '').replace(/\s+/g, ' ').trim().toLowerCase();
  if (!t) return null;
  const vis = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none';
  const PRODUCT = /product[_-]?details?|\/(product|item|detail|sku|dp)\//i;
  const nodes = new Set();
  for (const a of document.querySelectorAll('a[href]')) {
    const h = a.getAttribute('href') || '';
    if (PRODUCT.test(h)) nodes.add(a.closest('article, li, div') || a);
  }
  for (const e of document.querySelectorAll('[class*="product" i] p, [class*="product" i] h2, [class*="product" i] h3, [class*="product" i] h4, .productinfo p, .product-name'))
    nodes.add(e);
  let any = false, hit = false;
  for (const n of nodes) {
    if (!vis(n)) continue;
    const txt = (n.innerText || '').replace(/\s+/g, ' ').trim().toLowerCase();
    if (!txt || txt.length > 300) continue;
    any = true;
    if (txt.includes(t)) { hit = true; break; }
  }
  return { any, hit };
}"""


# Find category/brand links that declare a product count in a "(N)" badge, so a check can confirm
# the badge matches reality. Returns [{href, count}] for internal, collection-shaped links.
GRID_CATEGORY_COUNTS = r"""() => {
  const vis = e => e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none';
  const COLLECTION = /\/(categor|collection|brand|department|shop|product-categor|c\/)/i;
  const out = []; const seen = new Set();
  for (const a of document.querySelectorAll('a[href]')) {
    if (!vis(a)) continue;
    const href = a.getAttribute('href') || '';
    if (!href.startsWith('/') || href.includes('"') || !COLLECTION.test(href)) continue;
    const m = (a.innerText || '').match(/\((\d{1,6})\)/);
    if (!m) continue;
    if (seen.has(href)) continue; seen.add(href);
    out.push({ href, count: parseInt(m[1], 10) });
  }
  return out.slice(0, 12);
}"""


# Count distinct internal product-detail links on a page and report whether it paginates.
# Used to confirm a category/brand badge count against what the page actually shows.
PRODUCT_COUNT = r"""() => {
  const PRODUCT = /product[_-]?details?|\/(product|item|detail|sku|dp)\//i;
  const hrefs = new Set();
  for (const a of document.querySelectorAll('a[href]')) {
    const h = a.getAttribute('href') || '';
    if (!PRODUCT.test(h)) continue;
    try { const u = new URL(h, location.href); if (u.origin === location.origin) hrefs.add(u.pathname); } catch (e) {}
  }
  const pager = !!document.querySelector('.pagination, [aria-label*="pag" i], a[href*="page="], a[rel="next"], .pager');
  return { count: hrefs.size, pager };
}"""


# On a no-match search results page, report the product count and whether the search box is still
# present. A present search box means the page rendered normally (not a crash), so a count that is
# below the catalogue size proves the query was actually applied.
EMPTY_SEARCH_STATE = r"""() => {
  const PRODUCT = /product[_-]?details?|\/(product|item|detail|sku|dp)\//i;
  const hrefs = new Set();
  for (const a of document.querySelectorAll('a[href]')) {
    const h = a.getAttribute('href') || '';
    if (!PRODUCT.test(h)) continue;
    try { const u = new URL(h, location.href); if (u.origin === location.origin) hrefs.add(u.pathname); } catch (e) {}
  }
  const vis = e => e && e.getClientRects().length;
  const box = [...document.querySelectorAll('input[type=text], input[type=search], input:not([type])')]
    .some(i => vis(i) && /search|find|query|keyword/i.test((i.id || '') + (i.name || '') + (i.placeholder || '')));
  return { count: hrefs.size, hasSearchBox: box };
}"""


def observed_tables(page, model=None):
    """Return usable samples and record exclusions without losing other candidates."""
    from playwright.sync_api import Error

    unresolved = []
    samples = []
    try:
        ids = page.locator("table:visible").evaluate_all("ts=>ts.map(t=>t.id)")
    except Error:
        ids = []
        unresolved.append({"reason": "table_enumeration_unavailable"})
    for index, key in enumerate(ids, 1):
        if len(ids) > 1 and (not re.fullmatch(r"[A-Za-z][\w-]{0,60}", key) or ids.count(key) != 1):
            unresolved.append({"table": index, "reason": "ambiguous_table_binding"})
            continue
        try:
            sample = page.evaluate(TABLE_SAMPLE, key if len(ids) > 1 else None)
        except Error:
            unresolved.append({"table": index, "reason": "table_observation_unavailable"})
            continue
        if valid_table_sample(sample):
            samples.append(sample)
        else:
            unresolved.append({"table": index, "reason": "table_sample_missing" if sample is None else "table_sample_malformed"})
    if model is not None and unresolved:
        model["unresolved_table_observations"] = unresolved
        model.setdefault("unknown", []).append("Some visible tables could not be observed and remain unverified")
        model["incomplete"] = True
    return samples


def table_cases(sample, url, *, planner=None, data=None):
    """Compile reviewed relationships from the control, schema and available witnesses."""
    import time
    from urllib.parse import urlencode, urljoin
    from .qa_contracts import public_route_path
    from .web_state import digest

    path = urlsplit(url).path
    if (
        not valid_table_sample(sample)
        or len(sample["rows"]) < 2
        or urlsplit(url).query
        or not public_route_path(path)
        or not safe_detail(url, url + "?page=2")
    ):
        return []
    columns, rows = sample["columns"], sample["rows"]
    table = ("table#" + sample["tableId"] if sample.get("tableId") else "table") + ":visible"
    row_selector = table + " > :is(tbody,thead,tfoot) > tr:visible:has(> td)"
    flows = []

    def op(action, selector, value=None):
        return dict(action=action, locator=dict(strategy="css", value=selector), value=value)

    def emit(basis, title, steps):
        identity = digest([columns, basis, steps])
        flows.append(dict(id="rows_" + identity, title=title, basis=basis, steps=steps, approved=True))

    def heading(i):
        return op("assert_text", f"{table} th:nth-child({i + 1})", columns[i])

    def outcome(rule):
        return op("assert_rows", table, rule)

    def destination(route):
        return op("assert_url", "html", route)

    count = op("assert_count", row_selector, str(len(rows)))
    if sample.get("next"):
        ref = sample["next"]
        route = urlsplit(urljoin(url, ref))
        if (
            origin(urljoin(url, ref)) == origin(url)
            and route.path == path
            and re.fullmatch(r"(page|page_num|p)=2", route.query)
            and re.fullmatch(r"[\w:/?.=-]+", ref)
        ):
            link = f'a[href="{ref}"]:text-is("2")'
            emit(
                "Reviewed table pagination",
                "Verify that the next result page returns a distinct nonempty batch",
                [count, op("tap", link), destination(path + "?" + route.query), outcome("disjoint")],
            )
    if sample.get("localPage") and not sample.get("next"):
        button = f':is(button,a)[aria-controls="{sample["localPage"]}"]:text-is("2")'
        emit(
            "Reviewed table pagination",
            "Verify a different nonempty batch after paging",
            [count, op("tap", button), outcome("disjoint")],
        )
    for item in sample.get("orders", []):
        i = item["i"]
        direction = "descending" if item["dir"] == "ascending" else "ascending"
        if (
            not protected(columns[i])
            and len({row[i] for row in rows}) > 1
            and all(re.fullmatch(r"[+-]?\d+(?:\.\d+)?", row[i]) for row in rows)
        ):
            emit(
                "Reviewed table order",
                "Reverse numeric order without adding or losing rows",
                [heading(i), count, op("tap", heading(i)["locator"]["value"]), outcome(direction + ":" + str(i))],
            )
    for control in sample["controls"]:
        selector = control.get("selector") or "#" + control["id"]
        label = control["label"]
        if control["kind"] in ("search", "local_search"):
            if control["initial"] or protected(label):
                continue
            choices = []
            for i, header in enumerate(columns):
                term = rows[0][i]
                if (
                    re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{2,48}", term)
                    and not protected(term)
                    and len({r[i] for r in rows}) > 1
                    and not protected(header)
                ):
                    choices.append(i)
            if not choices:
                continue
            # Only metadata goes to the model. A chosen index cannot supply text or code.
            if planner and data is not None and not data.get("table_reasoning"):
                from .llm import choose_navigation

                budget = data.setdefault(
                    "table_reasoning", dict(calls=0, max_calls=1, prompt_eval_count=0, eval_count=0, cost_usd=0)
                )
                try:
                    choice = choose_navigation(
                        planner,
                        "Which result column is searched by "
                        + label[:80]
                        + "? Select the best supported field or abstain.",
                        [columns[i] for i in choices],
                        [],
                        budget,
                        time.monotonic() + 60,
                    )
                except Exception as exc:
                    budget.update(status="unavailable", error=type(exc).__name__)
                    continue
                if choice < 0:
                    budget.update(status="abstained")
                    continue
                budget.update(status="selected", column=choices[choice])
                choices = [choices[choice]]
            for i in choices:
                header = columns[i]
                tokens = lambda s: {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", s.lower())}
                if (
                    control["kind"] != "local_search"
                    and not tokens(label).intersection(tokens(header))
                    and header.lower() not in ("name", "title")
                ):
                    continue
                term = rows[0][i]
                if control["kind"] == "local_search":
                    emit(
                        "Reviewed table search",
                        "Filter the linked table by a displayed value",
                        [
                            heading(i),
                            count,
                            op("assert_value", selector, ""),
                            op("fill", selector, term),
                            heading(i),
                            outcome("matches:" + str(i)),
                        ],
                    )
                    break
                submit = f"form:has({selector}) {control['button']}[type=submit]"
                emit(
                    "Reviewed table search",
                    "Search for a displayed value and verify filtered result membership",
                    [
                        heading(i),
                        count,
                        op("assert_value", selector, ""),
                        op("fill", selector, term),
                        op("assert_valid", selector, "true"),
                        dict(op("tap", submit), purpose="test_form"),
                        destination(path + "?" + urlencode({control["name"]: term})),
                        heading(i),
                        outcome("matches:" + str(i)),
                    ],
                )
            continue
        if protected(label):
            continue
        for value, text in control["options"]:
            if value == control["initial"] or not re.fullmatch(r"[\w .-]{1,50}", value) or protected(value):
                continue
            select = op("select", selector, value)
            if (
                control.get("linked")
                and value.isdecimal()
                and control["initial"] == str(len(rows))
                and len(rows) < int(value) <= 100
            ):
                emit(
                    "Reviewed table size",
                    "Increase the linked table page size without losing rows",
                    [count, select, outcome("expanded")],
                )
                break
            if re.fullmatch(r"per_page|page_size|pagesize|limit", control.get("id", ""), re.I):
                if (
                    sample.get("next")
                    and value.isdecimal()
                    and text == value
                    and str(len(rows)) == control["initial"]
                    and len(rows) < int(value) <= 100
                ):
                    emit(
                        "Reviewed table size",
                        "Increase page size and verify retained rows and the new result bound",
                        [
                            count,
                            select,
                            destination(path + "?" + urlencode({control["id"]: value})),
                            outcome("expanded"),
                        ],
                    )
                    break
            for i, header in enumerate(columns):
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 ]{1,40}", header):
                    continue
                if header.lower() not in label.lower().replace("_", " "):
                    continue
                if text in {r[i] for r in rows} and any(r[i] != text for r in rows):
                    emit(
                        "Reviewed table filter",
                        "Filter by a displayed value and check every matching row",
                        [heading(i), count, select, heading(i), outcome("matches:" + str(i))],
                    )
                    break
    # Explicit arithmetic column conventions. Never learn a divisor from displayed values.
    for i, h in enumerate(columns):
        if h.replace(" ", "") not in ("+/-", "±"):
            continue
        pairs = [
            (a, b)
            for a, x in enumerate(columns)
            for b, y in enumerate(columns)
            if re.search(r"\bfor\b", x, re.I)
            and re.search(r"\bagainst\b", y, re.I)
            and re.split(r"\bfor\b", x.lower())[0].strip() == re.split(r"\bagainst\b", y.lower())[0].strip()
        ]
        if len(pairs) != 1:
            continue
        a, b = pairs[0]
        if any(not re.fullmatch(r"[+-]?\d+", r[j]) for r in rows for j in (a, b, i)):
            continue
        emit(
            "Reviewed table difference",
            "Reconcile every displayed signed difference against the two operands",
            [heading(a), heading(b), heading(i), outcome(f"difference:{a}:{b}:{i}")],
        )
    if data is not None:
        data.setdefault("table_bindings", []).append(
            dict(
                schema=digest(columns),
                rows=len(rows),
                controls=len(sample["controls"]),
                contracts=[f["id"] for f in flows],
                status="pending_review" if flows else "no_supported_relation",
            )
        )
    return flows


def autonomous_plan(url, *, exploration_budget=0, exploration_depth=4, page_budget=2, prior=None,
                    verified_scope=None, planner=None, target=None, section=None, current_page_only=False):
    from playwright.sync_api import sync_playwright, Error as BrowserError, TimeoutError as BrowserTimeout
    from .web_state import AccessRestricted, ApplicationModel, ready

    flows, details = [], []
    model = None
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = public_context(browser, url).new_page()
            model = ApplicationModel(page, url)
            model.data.update(trace_candidates=True, entry_path=urlsplit(url).path or "/")
            ready(page, url)
            model.sample("entry")
            page.locator("a[href],input,[aria-controls],button,select").first.wait_for(state="attached", timeout=10000)
            candidates = ready_candidates(page, model.data)
            if not any(candidates.values()):
                from .web_state import explore_scroll
                explore_scroll(page, model, limit=1)
                candidates = page.evaluate(CANDIDATES)
            model.sample("controls")
            if prior is not None:
                candidates["records"] = []
                candidates["filters"] = []
                candidates["radios"] = []
                flows = relationship_flows(candidates, model.data, prior=prior)
            else:
                flows = property_flows(candidates["fields"])
                flows.extend(relationship_flows(candidates, model.data, expand_options=True)
                             if verified_scope is not None else relationship_flows(candidates, model.data))
            if prior is None and not target:
                from .web_workflows import compose_facet_order
                flows.extend(compose_facet_order(flows))
                model.data["composition_entry"] = model.previous
                for sample in observed_tables(page, model.data):
                    if current_page_only:
                        sample = dict(sample, next=None, controls=[
                            control for control in sample["controls"] if control["kind"] != "search"])
                    bindings = model.data.setdefault("table_bindings", [])
                    count = len(bindings)
                    atomic = table_cases(sample, page.url, planner=planner, data=model.data)
                    flows.extend(atomic)
                    from .web_operations import local_bindings
                    from .web_workflows import compose_table
                    operations = local_bindings(sample, atomic)
                    composed = compose_table(sample, operations, model.data)
                    flows.extend(composed)
                    if len(bindings) == count:
                        bindings.append(dict(rows=len(sample["rows"]), controls=len(sample["controls"])))
                    local = sample.get("local") or {}
                    bindings[-1].update(
                        operations=sorted(operations), contracts=[f["id"] for f in atomic + composed],
                        status="pending_review" if atomic or composed else "no_supported_relation",
                        local_decisions={
                            "filter_reset": "typed_binding" if "local_filter" in operations else
                            "no_eligible_discriminating_rows_or_controls" if local.get("filter") else
                            "no_unique_collection_control_and_column",
                            "expand": "typed_binding" if "local_expand" in operations else
                            "unsafe_or_replaced_control" if local.get("expand") else "no_unique_collection_control",
                            "next": "next_button_lacks_independent_page_progress_witness" if local.get("next") else
                            "no_unlinked_next_control",
                        },
                    )
                if not model.data.get("table_bindings"):
                    # No <table> collection was found. Try the product-card grid most shops
                    # use, and emit its subset workflows. Additive: this never runs when a
                    # table bound, so the table path is unaffected.
                    try:
                        grid_controls = page.evaluate(GRID_CONTROLS)
                        grid_sample = page.evaluate(GRID_SAMPLE, None)
                    except BrowserError:
                        grid_controls, grid_sample = None, None
                    if valid_grid_sample(grid_sample):
                        from .web_grid_workflows import compose_grid
                        grid_flows = compose_grid(grid_sample, grid_controls, model.data)
                        flows.extend(grid_flows)
                        # Read-only listing-vs-detail price check for the first product whose
                        # detail link can be tied to its listing name+price by content.
                        detail_flows = []
                        first_name = grid_sample["rows"][0][0]
                        first_price = grid_sample["rows"][0][1]
                        try:
                            detail_href = page.evaluate(GRID_DETAIL_PROBE, [first_name, first_price])
                        except BrowserError:
                            detail_href = None
                        if detail_href:
                            from .web_detail_workflows import compose_detail
                            detail = compose_detail(first_name, first_price, detail_href, model.data)
                            if detail:
                                detail_flows.append(detail)
                                flows.append(detail)
                        # Read-only search-finds-item check: search for the first product's name and
                        # confirm the results are real products that include that item.
                        search_flows = []
                        try:
                            search_ui = page.evaluate(GRID_SEARCH)
                        except BrowserError:
                            search_ui = None
                        if search_ui:
                            from .web_search_workflows import compose_search
                            search = compose_search(search_ui.get("field"), search_ui.get("submit"),
                                                    first_name, model.data)
                            if search:
                                search_flows.append(search)
                                flows.append(search)
                            # Read-only no-match-search check: a nonsense query must not return the
                            # whole catalogue. Uses the catalogue size observed on the listing.
                            from .web_empty_search_workflows import compose_empty_search
                            empty = compose_empty_search(search_ui.get("field"), search_ui.get("submit"),
                                                         len(grid_sample["rows"]), model.data)
                            if empty:
                                search_flows.append(empty)
                                flows.append(empty)
                        # Read-only category/brand count check: confirm a declared "(N)" badge
                        # matches the number of products the category actually lists.
                        count_flows = []
                        try:
                            category_counts = page.evaluate(GRID_CATEGORY_COUNTS)
                        except BrowserError:
                            category_counts = []
                        for entry in (category_counts or []):
                            from .web_category_workflows import compose_category_count
                            count_flow = compose_category_count(entry.get("href"), entry.get("count"), model.data)
                            if count_flow:
                                count_flows.append(count_flow)
                                flows.append(count_flow)
                                break  # One count check is enough evidence for the badge property.
                        model.data.setdefault("grid_bindings", []).append(dict(
                            rows=len(grid_sample["rows"]),
                            contracts=[f["id"] for f in grid_flows + detail_flows + search_flows + count_flows],
                            status="pending_review" if grid_flows or detail_flows or search_flows or count_flows else "no_supported_relation",
                        ))
            initial_state = model.previous
            entry_document = page.url
            root_records = [] if current_page_only else record_edges(page, url, candidates)
            root_links = public_navigation_edges(page, url, root_records) if (
                not current_page_only and (exploration_budget or planner or target) and prior is None) else []
            if not current_page_only and not target and prior is None and (pager := linked_page_flow(page, root_records)):
                flows.append(pager)
            if not current_page_only and not target and prior is None and (retrieval := search_submission(page, root_records)):
                flows.append(retrieval)
            elif not current_page_only and not target and prior is None:
                retrieval = catalog_retrieval(page, model.data)
                if retrieval:
                    flows.append(retrieval)
            if not current_page_only and not target and prior is None and (cart := private_cart_flow(page, candidates)):
                flows.append(cart)
            if target:
                root_records = [edge for edge in root_records if not edge[2].get("unit_unknown")]
                flows = []
            if exploration_budget and not target:
                from .web_state import explore_states
                def contains(panel, selectors):
                    return page.evaluate("""([panel,selectors])=>{
                        const roots=document.querySelectorAll(panel);
                        if(roots.length!==1) return false;
                        return selectors.every(q=>{
                            const matches=document.querySelectorAll(q);
                            return matches.length===1&&roots[0].contains(matches[0]);
                        });
                    }""", [panel, selectors])

                def discover_more(replay):
                    current = page.evaluate(CANDIDATES)
                    plan_dependent_properties(current, candidates, replay if prior is None else None,
                                              model.data, model.previous, flows, contains)
                explore_states(model, exploration_budget, exploration_depth, observe=discover_more)
            if target and not section and not any(e[1] == target for e in root_records):
                # Wait only for the requested public title, never substitute a different item.
                try:
                    page.get_by_text(target, exact=True).first.wait_for(state="visible", timeout=5000)
                    model.sample("focused target")
                    initial_state = model.previous
                    root_records = record_edges(page, url, page.evaluate(CANDIDATES))
                except BrowserTimeout:
                    model.data["unknown"].append("Requested record did not become visible")
            ambiguous = not target and any(hit.get("unit_unknown") for _, _, hit in root_records)
            seek = planner if ambiguous or not flows or (not target and all(
                proof_scope(f) == "control_property" for f in flows)) else None
            if not current_page_only and seek and prior is None and model.previous != initial_state:
                # DOM hydration and scroll can replace or reorder the original links.
                if page.url != entry_document:
                    raise AccessRestricted("Cannot rebind changed entry document")
                model.sample("refresh navigation candidates")
                initial_state = model.previous
                root_records = record_edges(page, url, page.evaluate(CANDIDATES))
                root_links = public_navigation_edges(page, url, root_records)
            if current_page_only:
                model.data["navigation_walk"] = {"termination": "single_page_scope", "attempts": 0}
            elif (exploration_budget or planner or target) and prior is None:
                details = walk_public_graph(page, model, url, initial_state, root_records, root_links,
                                            page_budget, exploration_depth, max(0, MAX_AUTONOMOUS_PROPOSALS - len(flows)),
                                            expand_options=verified_scope is not None,
                                            planner=seek, target=target,
                                            section=section, verified_scope=verified_scope)
            else:
                details = walk_records(page, model, url, initial_state, root_records, page_budget, exploration_depth,
                                       max(0, MAX_AUTONOMOUS_PROPOSALS - len(flows)))
        except (BrowserError, AccessRestricted, ConnectionError) as exc:
            # Keep complete candidates. Never manufacture a case from the failed operation.
            if model is None:
                from types import SimpleNamespace
                model = SimpleNamespace(data={"states": {}, "transitions": [], "network": [], "unknown": [],
                                              "workflows": [], "pages": [], "features": {}, "inaccessible_frames": []})
            model.data.update(incomplete=True, termination="discovery_error")
            model.data["discovery_error"] = {
                "reason": ("access_restricted" if isinstance(exc, AccessRestricted) else
                           "readiness_timeout" if isinstance(exc, BrowserTimeout) else "document_unavailable"),
                "status": "blocked" if isinstance(exc, AccessRestricted) else "inconclusive",
                "type": type(exc).__name__
            }
            model.data["unknown"].append("Discovery stopped before candidate readiness was established")
        finally:
            cleanup = close_guarded_browser(browser)
    data = model.data
    if cleanup:
        data["browser_cleanup"] = cleanup
    review = [dict(id=f["id"], steps=[f["title"], "Expected from " + (f.get("basis") or "captured collection relations")] + [
        describe_step(s)
        for s in f["steps"]]) for f in flows]
    for detail in details:
        for flow in detail["contract"]["flows"]:
            flow.setdefault("basis", "Approved cross-page consistency")
            if flow["basis"] is None:
                flow["basis"] = "Approved cross-page consistency"
        flows.extend(detail["contract"]["flows"])
        review.extend(detail["review"])
    proposals = flows
    flows, review = schedule_autonomous_cases(flows, review, data, verified_scope)
    account_candidates(data, proposals, flows)
    if flows and all(proof_scope(flow) == "control_property" for flow in flows):
        data.update(verification="control_properties_only", incomplete=True)
    data["unknown"] = list(dict.fromkeys(data["unknown"]))
    data["scenarios"] = [scenario_info(f) for f in flows]
    if not flows:
        if prior is None and verified_scope is None:
            data.update(verification="failed_no_executable_contracts", incomplete=True)
        return dict(model=data, review=[], contract=None)
    contract = parse_contract(dict(test_environment=True, advanced_web=True, flows=flows,
                                   approved_web_ids=[f["id"] for f in flows]))
    return dict(model=data, contract=contract.model_dump(exclude_none=True), review=review)


CONTROL_PROPERTY_BASES = frozenset({"Declared document destination", "Approved option retention", "Independent checkbox states",
                                    "Reviewed price sort direction", "Declared field constraints",
                                    "Declared control relationship"})


def proof_scope(flow):
    return "control_property" if flow.get("basis") in CONTROL_PROPERTY_BASES else "candidate_functional_property"


def account_candidates(data, proposals, selected):
    """Join observed identities to real planner receipts and typed contract IDs."""
    from .web_state import digest
    scheduled = {f["id"] for f in selected}
    by_route, by_key = {}, {}
    for flow in proposals:
        document = digest(data.get("entry_path", "/"))
        for step in flow["steps"]:
            if step["action"] == "assert_url":
                route = step["value"]
                by_route.setdefault((document, digest(route)), set()).add(flow["id"])
                document = digest(urlsplit(route).path)
            locator = step.get("locator") or {}
            if step["action"] in ("select", "fill", "check", "tap", "uncheck", "reset_collection"):
                selector = locator.get("value", "")
                keys = re.findall(r"#([A-Za-z][\w-]*)", selector)
                keys += re.findall(r'\[(?:id|data-testid|placeholder)="([\w .-]{1,80})"\]', selector)
                for key in keys:
                    by_key.setdefault((document, digest(key)), set()).add(flow["id"])
    reasoning = data.get("reasoning") or {}
    entries = data.get("candidate_trace", {})
    for name in data.get("features", {}):
        row = entries.setdefault(name, dict(condition="no_observation_metadata"))
        ids = set()
        document = row.get("document")
        if row["condition"] not in {"hidden", "disabled", "unsafe_anchor", "outside_origin", "risk_guard"}:
            matches = by_route.get((document, row.get("route")), set())
            if matches and row["condition"] == "requires_typed_query_binding" and not row.get("numbered"):
                row["condition"] = "not_numbered_pager_target"
            else:
                ids.update(matches)
            ids.update(by_key.get((document, row.get("key")), ()))
        row["proposals"] = sorted(ids)
        row["scheduled"] = sorted(ids & scheduled)
        row["stage"] = ("scheduled" if row["scheduled"] else "proposed" if ids else "not_generated")
        row["reasoning"] = "not_offered"
        for receipt in reasoning.get("steps", []):
            if receipt.get("before") in data["features"][name].get("states", []) and row.get("address") in receipt.get("options", []):
                row["reasoning"] = "offered"
                if receipt.get("target") == row["address"]:
                    row["reasoning"] = receipt.get("result", "selected")
                    break
        if ids:
            row["decision"] = "review_required" if row["scheduled"] else "prior_or_batch_limit"
        elif row["condition"] == "not_bound_by_record_or_link_extractor" and row.get("address") in data.get("frontier_decisions", {}):
            row["decision"] = data["frontier_decisions"][row["address"]]
        else:
            row["decision"] = row["condition"]
        if ids and row["condition"] == "outside_navigation_subtree":
            row["eligibility"] = "validated_record_edge"
        elif ids:
            row["eligibility"] = "typed_binding"
        else:
            row["eligibility"] = "unresolved"
    data["candidate_trace"] = entries
    if reasoning and not reasoning.get("calls"):
        reasoning["no_call_reason"] = ("no_eligible_frontier" if not data.get("navigation_walk", {}).get("attempts")
                                       else "no_ranked_choice_dispatched")


def schedule_autonomous_cases(flows, review, data, verified_scope=None):
    """Separate the observed proposal inventory from an individually approved batch."""
    from .approved_web import catalog_gap, flow_signature
    from .qa_contracts import Flow

    # A caller may re-submit the already selected batch. Preserve the original
    # denominator only for identical execution semantics and evidence.
    def batch_key(items):
        digest = hashlib.sha256()
        for item in items:
            digest.update(item["id"].encode() + b"\0")
            digest.update(flow_signature(Flow.model_validate(item)).encode() + b"\0")
        digest.update(b"scope" if verified_scope is not None else b"initial")
        for signature in sorted(verified_scope or ()):
            digest.update(signature.encode() + b"\0")
        return digest.hexdigest()


    coverage = catalog_gap(flows, verified_scope if verified_scope is not None else set())
    remaining = set(coverage["missing"])
    from .web_workflows import operation_coverage
    candidates = data.get("workflow_candidates", [])
    _, membership = operation_coverage(candidates, flows, remaining, set())
    previously_executed = {group for identifier, group in membership.items() if identifier not in remaining}

    pending = [flow for flow in flows if flow["id"] in remaining]
    # Prioritize relationships with observable application outcomes over
    # option selection/readback, while retaining the latter for explicit review.
    # Give each independently testable outcome a slot before repeated entities.
    from collections import Counter
    import json
    history = Counter(json.loads(sig).get("basis") for sig in verified_scope or ())
    counts = Counter()
    def priority(flow):
        basis = flow.get("basis")
        group = membership.get(flow["id"], basis)
        repeat = counts[group]
        counts[group] += 1
        return (proof_scope(flow) == "control_property", repeat, flow["id"] not in membership,
                group in previously_executed, bool(history[basis]))
    pending.sort(key=priority)
    selected = pending[:MAX_APPROVED_BATCH]
    key = batch_key(selected)
    if len(selected) == len(flows) and data.get("batch", {}).get("selection_digest") == key:
        by_id = {item["id"]: item for item in review}
        return selected, [by_id[f["id"]] for f in selected]
    basis_counts = Counter(flow.get("basis") for flow in pending)
    data["outcome_inventory"] = {
        basis or "unspecified": dict(pending=basis_counts[basis], prior_receipts=history[basis])
        for basis in dict.fromkeys([*basis_counts, *sorted(history, key=str)])}
    if candidates:
        data["operation_coverage"], _ = operation_coverage(
            candidates, flows, remaining, {flow["id"] for flow in selected})
    data["batch"] = dict(selection_digest=key, proposed=len(flows), previously_verified=coverage["verified"],
                         scheduled=len(selected), deferred=len(pending)-len(selected),
                         deferred_ids=[f["id"] for f in pending[MAX_APPROVED_BATCH:]])
    # Proposal coverage is not discovered-functionality coverage. Until there is an
    # independently evidenced feature-to-outcome binding, keep the observed inventory open.
    interactive = {key: row for key, row in data.get("features", {}).items()
                   if row.get("action") not in (None, "inspect")}
    data["feature_coverage"] = {
        "observed_interactive": len(interactive),
        "business_outcomes_bound": 0,
        "unresolved_interactive": len(interactive),
        "blocked": sum(row.get("status") == "Blocked" for row in interactive.values()),
        "status": "unresolved" if interactive or data.get("discovery_error") else "unknown",
        "basis": "Observed feature identities; no independent feature-to-outcome binding",
    }
    if verified_scope is not None:
        coverage.update(discovery_gaps=len(data.get("record_gaps", [])) + sum(
                            not row.get("case_ids") for row in data.get("dependent_candidates", {}).values())
                            + len(interactive) + bool(data.get("discovery_error")),
                        complete_site_claim=False, scheduled=len(selected),
                        deferred=len(pending)-len(selected))
        data["closure"] = coverage
        if not selected and coverage["discovery_gaps"]:
            data["incomplete"] = True
            if not verified_scope and not flows and not data.get("discovery_error"):
                data["verification"] = "failed_no_executable_contracts"
            else:
                # A previous receipt is still valid for its exact signature.
                # Empty follow-up scheduling does not close the site.
                data["verification"] = "unresolved_coverage"
            if not flows:
                walk = data.get("navigation_walk", {})
                data["generation_diagnostic"] = dict(
                    reason=("discovery_error" if data.get("discovery_error") else
                            "no_eligible_frontier" if walk.get("attempts") == 0 else
                            "no_grounded_property"),
                    attempted=walk.get("attempts"), prior_receipts=len(verified_scope),
                    model_calls=data.get("reasoning", {}).get("calls", 0),
                    automatic_replay=False)
    by_id = {item["id"]: item for item in review}
    return selected, [by_id[flow["id"]] for flow in selected if flow["id"] in by_id]


def ready_candidates(page, model, *, controls_s=4, collection_s=14):
    """Wait for semantic candidates rather than a heading in the page shell.

    Sort controls may render long before a read-only data request completes.
    A navigation heading is not evidence that sortable prices exist. Keep the
    observation bounded and record when the collection never became eligible.
    """
    import time

    start = time.monotonic()
    attempts = 0
    while True:
        candidates = page.evaluate(CANDIDATES)
        attempts += 1
        collection_pending = bool(candidates.get("sorts")) and not (
            candidates.get("records") or candidates.get("catalogs")
            or all(sort.get("items") for sort in candidates["sorts"])
        )
        pending = collection_pending or not any(candidates.values())
        limit = collection_s if collection_pending else controls_s
        elapsed = time.monotonic() - start
        if not pending or elapsed >= limit:
            model["candidate_readiness"] = {"attempts": attempts, "elapsed_s": round(elapsed, 3),
                "status": "collection_unavailable" if collection_pending else "no_candidates" if pending else "ready"}
            if collection_pending:
                model.setdefault("unknown", []).append("Sortable result collection not observed within readiness budget")
            return candidates
        page.wait_for_timeout(min(250, max(1, int((limit - elapsed) * 1000))))


def covering_rows(domains, covered=()):
    """Greedy set cover over small, prefiltered, finite partitions."""
    from itertools import combinations, product
    if not domains or len(domains) > 4 or any(not d or len(d) > 3 for d in domains):
        raise ValueError("Expected one to four small partitions")
    choices = {row: set(combinations(enumerate(row), min(2, len(domains)))) for row in product(*domains)}
    uncovered = set().union(*choices.values())
    for row in covered:
        if tuple(row) not in choices:
            raise ValueError("Observed domains changed. Start a fresh review.")
        uncovered -= choices[tuple(row)]
    while uncovered:
        row = max(choices, key=lambda candidate: len(choices[candidate] & uncovered))
        uncovered -= choices.pop(row)
        yield row


def describe_step(step):
    selector = step["locator"]["value"]
    label = "linked search field" if selector.startswith("input[type=search]") else selector.lstrip("#")
    if step["locator"].get("item_path"):
        label += " within " + step["locator"]["item_path"]
    if "tbody" in selector:
        label = "nonmatching rows" if ":not(:has-text" in selector else "result rows"
    value = step.get("value")
    if step.get("reference"):
        value = "captured " + step["reference"]
    if step.get("relation"):
        value = step["relation"] + " (" + ", ".join(step["operands"]) + ")"
    return " ".join([step["action"].replace("_", " "), label, '""' if value == "" else value or ""]).strip()


def scenario_info(flow):
    steps = flow["steps"]
    first = next((i for i, step in enumerate(steps) if not step["action"].startswith("assert_")), 0)
    inputs = []
    decision_rows = []
    for step in steps:
        if step["action"] in ("fill", "select", "check", "tap"):
            inputs.append(dict(control=step["locator"]["value"], value=step["value"]
                               if step.get("value") is not None else step.get("reference") or step["action"]))
        if step["action"] == "assert_valid" and inputs:
            decision_rows.append(dict(inputs[-1], valid=step["value"] == "true",
                                      partition="valid" if step["value"] == "true" else "invalid"))
    if flow.get("basis") == "Reviewed GET retrieval":
        decision_rows.append(dict(source="declared form action and parameter", expected=steps[-2]["value"]))
        decision_rows.append(dict(source="known-item retrieval requires review", expected=steps[-1]["value"]))
    # Bind dependencies and oracles to actual typed steps rather than UI labels.
    captures = {}
    outcomes = []
    for i, step in enumerate(steps, 1):
        action, value = step["action"], step.get("value") or ""
        if action.startswith("capture_") or action == "snapshot_collection":
            captures[value] = i
        if action in ("cart_update", "cart_add", "uncheck"):
            inputs.append(dict(control=step["locator"]["value"], value=value or action))
        if action.startswith("assert_") and i > first and action not in ("assert_visible", "assert_url"):
            dependencies = ([captures[k] for k in re.findall(r"[A-Za-z_]\w*", value) if k in captures]
                            if action in ("assert_same", "assert_number") else [])
            if action == "assert_relation":
                value = step["relation"]
                dependencies = [captures[k] for k in step["operands"]]
            outcomes.append(dict(assertion_id=f"{flow['id']}:{i}", operation=action,
                                 expected=value, capture_steps=dependencies))
    return dict(id=flow["id"], property=flow["title"], source="inferred", basis=flow.get("basis"),
                outcome_checks=outcomes,
                proof_scope=proof_scope(flow),
                decision_rows=decision_rows,
                preconditions=["Authorized public test page", "Unique visible enabled target"] +
                              [describe_step(s) for s in steps[:first]],
                test_data=inputs,
                actions=[describe_step(s) for s in steps if not s["action"].startswith("assert_")],
                assertions=[describe_step(s) for s in steps[first:] if s["action"].startswith("assert_")],
                approval_required=True)


def relationship_flows(candidates, model, *, prior=None, expand_options=False):
    """Generate only from structural associations. Review precedes any execution."""
    flows = []

    def step(action, selector, value=None):
        return dict(action=action, locator=dict(strategy="css", value=selector), value=value)

    def emit(basis, title, steps):
        key = hashlib.sha256(repr(steps).encode()).hexdigest()[:14]
        flows.append(dict(id="relation_" + key, basis=basis, title=title, steps=steps, approved=True))

    if prior is None:
        for text_id, date_name in candidates.get("pairs", []):
            if protected(text_id+" "+date_name) or not all(
                    re.fullmatch(r"[a-zA-Z][\w-]{0,60}", k) for k in (text_id, date_name)):
                continue
            text = f"#{text_id}"
            date = f'form:has({text}) input[type=date][name="{date_name}"]'
            inputs = f'form:has({text}) :is({text},input[type=date][name="{date_name}"])'
            checks = [step("assert_count", inputs, "2"), step("fill", text, ""), step("assert_value", text, ""),
                      step("assert_value", date, ""), step("assert_count", inputs+":invalid", "2")]
            # Traverse all four required/empty combinations, changing one factor per edge.
            for field, value, invalid in ((text,"A",1), (date,"2000-02-29",0), (text,"",1), (date,"",2)):
                checks.extend([step("fill", field, value), step("assert_value", field, value),
                               step("assert_valid", field, "true" if value else "false"),
                               step("assert_count", inputs+":invalid", str(invalid))])
            emit("Declared field constraints", f"Verify required text and date combinations for {text_id} and {date_name}", checks)
        for catalog in candidates.get("catalogs", []):
            titles, first = catalog["titles"], catalog["first"]
            if pager := catalog.get("pager"):
                current = pager + " li.active button"
                controls = pager + " li button[type=button]"
                emit("Reviewed page transition", "Advance the catalog and restore the first item on return", [
                    step("assert_text", current, "1"), step("assert_visible", first, "true"),
                    step("tap", controls + ':text-is("2")'), step("assert_text", current, "2"),
                    step("assert_count", first, "0"), step("assert_visible", f":nth-match({titles}, 1)", "true"),
                    step("tap", controls + ':text-is("1")'), step("assert_text", current, "1"),
                    step("assert_visible", first, "true")])
            if field := catalog.get("search"):
                term = catalog["term"]
                emit("Reviewed exact name search", f'Find the known item "{term}" and check displayed titles for relevance', [
                    step("assert_visible", first, "true"), step("assert_value", field, ""),
                    step("fill", field, term),
                    dict(step("tap", f"form:has({field}) button[type=submit]"), purpose="test_form"),
                    step("assert_count", titles + f':not(:has-text("{term}"))', "0"),
                    step("assert_visible", first, "true"), step("assert_text", first + " " + titles.split()[-1], term)])
        for link in candidates.get("memberships", []):
            field, body = link["field"], link["body"]
            rows = body + " > li:visible"
            match = f'[{link["attribute"]}="{link["value"]}"]'
            positive = f":nth-match({rows}{match}, 1)"
            other = rows + f":not({match})"
            emit("Approved filter and restoration property", "Filter linked items by declared metadata and restore the list", [
                step("assert_checked", field, "false"), step("assert_visible", positive, "true"),
                step("assert_visible", f":nth-match({other}, 1)", "true"), step("capture_text", body, "original"),
                step("check", field), step("assert_checked", field, "true"), step("assert_count", other, "0"),
                step("assert_visible", positive, "true"), step("uncheck", field),
                step("assert_checked", field, "false"), step("assert_same", body, "original")])
        for nav in candidates.get("pages", []):
            root, n = nav["root"], nav["n"]
            current = root + " [aria-current=page]"
            button = root + f' button[type=button]:text-is("{n+1}")'
            emit("Declared control relationship", "Move the current page marker to the requested adjacent page", [
                step("assert_text", current, str(n)), step("assert_enabled", button, "true"),
                step("tap", button), step("assert_text", current, str(n+1))])
        for qty, price, total in candidates.get("lines", []):
            emit("Reviewed line arithmetic", "Check undiscounted line subtotal against quantity times unit price", [
                step("assert_visible", qty, "true"), step("capture_number", qty, "quantity"),
                step("capture_number", price, "unit"), step("assert_number", total, "quantity * unit")])
        for sort in candidates.get("sorts", []):
            field = sort["selector"]
            low, high = sort["values"]
            steps = [step("assert_enabled", field, "true")]
            if sort["items"]:
                # Check the control AND the business result, including restoration.
                for value, direction in ((low, "ascending"), (high, "descending"), (low, "ascending")):
                    steps.extend([step("select", field, value), step("assert_value", field, value),
                                  step("assert_order", sort["items"] + ":visible", direction)])
                emit("Declared numeric ordering", "Visible prices follow both sort directions and restore ascending order", steps)
            else:
                for value in (low, high, low):
                    steps.extend([step("select", field, value), step("assert_value", field, value)])
                emit("Reviewed price sort direction", "Price sort control retains ascending, descending and restored selection", steps)
                model.setdefault("unknown", []).append("Price order unverified: missing unambiguous repeated price cells")
        for left, right in candidates.get("facets", []):
            group = re.search(r'name="([\w-]+)"', left).group(1)
            emit("Independent checkbox states", f"Check sibling {group} filters independently and restore both", [
                step("assert_checked", left, "false"), step("assert_checked", right, "false"),
                step("check", left), step("assert_checked", left, "true"),
                step("check", right), step("assert_checked", left, "true"), step("assert_checked", right, "true"),
                step("uncheck", left), step("assert_checked", right, "true"),
                step("uncheck", right), step("assert_checked", left, "false"), step("assert_checked", right, "false")])
            if candidates.get("catalogs") and group in ("category_id", "brand_id"):
                titles = candidates["catalogs"][0]["titles"]
                emit("Reviewed item membership", f"Verify all visible items match the selected {group} and restore the mixed list", [
                    step("assert_checked", left, "false"), step("assert_membership", titles, "mixed"),
                    step("check", left), step("assert_checked", left, "true"),
                    step("assert_membership", titles, "matching"), step("uncheck", left),
                    step("assert_checked", left, "false"), step("assert_membership", titles, "restored")])
                continue
            gap = "Filter membership requires independently attributable result metadata"
            if gap not in model.setdefault("unknown", []):
                model["unknown"].append(gap)

    for table in candidates["filters"][:1]:
        term = table["term"]
        field = f'input[type=search][aria-controls="{table["id"]}"]'
        body = "#" + table["id"] + ("" if table.get("isList") else " tbody")
        rows = body + (" > li:visible" if table.get("isList") else " tr:visible")
        matching = rows + f':has-text("{term}")'
        other = rows + f':not(:has-text("{term}"))'
        # At least one witness must survive, and a known nonmatch must disappear.
        emit("Approved filter and restoration property",
             f'Filter the linked collection by "{term}", exclude unrelated rows, then restore the original view', [
                 step("assert_value", field, ""),
                 step("assert_visible", f":nth-match({matching}, 1)", "true"),
                 step("assert_visible", f":nth-match({other}, 1)", "true"),
                 step("capture_text", body, "original"),
                 step("fill", field, term),
                 step("assert_value", field, term),
                 step("assert_count", other, "0"),
                 step("assert_visible", f":nth-match({matching}, 1)", "true"),
                 step("fill", field, ""),
                 step("assert_value", field, ""),
                 step("assert_same", body, "original")])

    groups = {}
    for radio in candidates["radios"]:
        groups.setdefault((radio["form"], radio["group"]), []).append(radio)
    for (_, group), members in groups.items():
        checked = [r for r in members if r["checked"]]
        if len(checked) != 1 or len(members) < 2:
            continue
        a = "#" + checked[0]["id"]
        b = "#" + next(r["id"] for r in members if not r["checked"])
        emit("Native radio group exclusion", f"{group} — change the active option and restore it", [
            step("assert_checked", a, "true"), step("assert_checked", b, "false"),
            step("check", b), step("assert_checked", a, "false"), step("assert_checked", b, "true"),
            step("check", a), step("assert_checked", a, "true"), step("assert_checked", b, "false")])
        break

    choices = candidates["choices"][:4]
    if choices:
        factors = [c["id"] for c in choices]
        domains = [list(c["values"]) for c in choices]
        covered = []
        if prior is not None:
            for field, domain in zip(choices, domains):
                if field["middle"] not in domain:
                    domain.append(field["middle"])
            if prior["factors"] != factors:
                raise ValueError("Controls changed since the approved run")
            covered = prior["rows"]
        rows = list(covering_rows(domains, covered))
        model["combinations"] = dict(factors=factors, domains=domains, rows=rows,
            available_sizes=[c.get("size", len(c["values"])) for c in choices],
            partition="first, last and middle" if prior else "first and last eligible option")
        if prior is not None:
            model["closure"] = measure_pairs(model["combinations"], covered)
            model["closure"]["baseline"] = prior
        def emit_rows(rows, *, expanded=False):
            for index, row in enumerate(rows, 1):
                steps = [step("assert_enabled", "#" + c["id"], "true") for c in choices]
                for action in ("select", "assert_value"):
                    steps.extend(step(action, "#" + c["id"], value) for c, value in zip(choices, row))
                label = "expanded " if expanded else ""
                emit("Approved option retention",
                     f"Retain each selected option after changing the other controls ({label}{index}/{len(rows)})", steps)
        emit_rows(rows)
        if expand_options and prior is None:
            # Keep the first/last cases byte-for-byte stable across reviews.
            # Add a second set of representatives for middle-value pairs, without
            # counting merely planned rows as verified receipts.
            expanded = [list(domain) for domain in domains]
            for field, domain in zip(choices, expanded):
                if field["middle"] not in domain:
                    domain.append(field["middle"])
            additional = list(covering_rows(expanded, rows))
            emit_rows(additional, expanded=True)
            model["combinations"].update(domains=expanded, rows=rows + additional,
                partition="first, last and middle")
    return flows


def measure_pairs(target, rows):
    from itertools import combinations, product
    domains = target["domains"]
    strength = min(len(domains), 2)
    def pairs(row):
        return set(combinations(enumerate(row), strength))
    goals = set().union(*(pairs(row) for row in product(*domains)))
    seen = set()
    for row in rows:
        if len(row) != len(domains) or any(value not in domain for value, domain in zip(row, domains)):
            raise ValueError("Evidence outside approved partitions")
        seen.update(pairs(row))
    return dict(total=len(goals), verified=len(seen), remaining=len(goals - seen),
                missing=sorted(goals - seen))


# Shared discovery and live-dispatch predicate. Never return a field's contents.
GET_SEARCH = r"""(button, expected)=>{
 const f=button.form, target=f && new URL(f.action);
 if(!f || f.method!=='get'||f.target||f.onsubmit||!f.hasAttribute('action')||
    target.origin!==location.origin||target.search||target.hash||target.username||target.password||
    !/^\/(?:[a-z0-9_-]+\/)*(search|find|results?)\/?$/i.test(target.pathname)||
    !button.matches('button[type=submit]:enabled')||button.name||button.onclick||
    [...button.attributes].some(a=>a.name.startsWith("form"))||
    !/^search$/i.test((button.ariaLabel||button.innerText).trim())||
    !button.getClientRects().length||f.elements.length!==2) return null;
 const input=[...f.elements].find(n=>n!==button);
 if(!input || !input.matches('input:enabled')||!['search','text'].includes(input.type)||
    input.readOnly||input.value!==expected||!input.getClientRects().length||
    !/^(q|query|search|term)$/i.test(input.name)||!/^[a-z][a-z0-9_-]{0,60}$/i.test(input.id)||
    document.querySelectorAll('#'+input.id).length!==1||input.onchange||input.oninput||
    !/search/i.test([input.type,input.ariaLabel,input.placeholder].join(' '))) return null;
 const data=[...new FormData(f)];
 if(data.length!==1||data[0][0]!==input.name||data[0][1]!==expected) return null;
 return {id:input.id, name:input.name, path:target.pathname};
}"""


def search_submission(page, records):
    """Offer a reviewable retrieval property for a public item and a declared single-field GET."""
    from urllib.parse import urlencode
    from .qa_contracts import public_route_path
    if not records:
        return None
    forms = page.locator("form[method=get] button[type=submit]:visible").evaluate_all(
        "buttons=>buttons.map(button=>(" + GET_SEARCH + ")(button, ''))")
    eligible = [f for f in forms if f and public_route_path(f["path"]) and safe_detail(page.url, origin(page.url)+f["path"])]
    if len(eligible) != 1:
        return None
    form = eligible[0]
    field = "#" + form["id"]
    submit = f'form:has({field}) button[type=submit]'
    for _, name, hit in records:
        path = urlsplit(hit["url"]).path
        if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{2,64}", name) or protected(name)
                or not re.fullmatch(r"/[\w/.-]{1,250}", path)):
            continue
        result = f':is(h1,h2,h3,h4,h5,h6) a[href="{path}"]'
        if page.locator(result).count() != 1:
            # Image and title links may share an href. Keep both the exact public
            # destination and the visible identity, never a positional match.
            if hit["truncated"] or not safe_detail(page.url, hit["url"]):
                continue
            if not re.fullmatch(r"https?://[\w.-]+(?::\d+)?/[\w/.-]+", hit["url"]):
                continue
            result = f':is(a[href="{path}"],a[href="{hit["url"]}"]):text-is("{name}")'
            if page.locator(result).count() != 1:
                continue
        op = "assert_title" if hit["truncated"] else "assert_text"
        expected = form["path"] + "?" + urlencode({form["name"]:name})
        def step(action, selector, value=None):
            return dict(action=action, locator=dict(strategy="css", value=selector), value=value)
        steps = [step(op, result, name), step("assert_value", field, ""),
                 step("fill", field, name), step("assert_valid", field, "true"),
                 dict(step("tap", submit), purpose="test_form"),
                 step("assert_url", "html", expected), step(op, result, name)]
        return dict(id="retrieve_"+hashlib.sha256(repr(steps).encode()).hexdigest()[:14],
                    title=f'Submit the declared search and verify retrieval of "{name}" by identity',
                    basis="Reviewed GET retrieval", steps=steps, approved=True)


CATALOG_SEARCH = r"""expected=>{
 const visible=e=>e.getClientRects().length&&getComputedStyle(e).visibility==='visible';
 const eligible=e=>visible(e)&&!e.form&&!e.closest('form,nav,footer,header,[role=dialog],[contenteditable]')&&
   /^[a-z][a-z0-9_-]{0,60}$/i.test(e.id)&&document.querySelectorAll('#'+e.id).length===1&&
   ![...e.attributes].some(a=>/^(on|form)/.test(a.name));
 const searches=[];
 for(const field of document.querySelectorAll('input:is([type=search],[type=text]):enabled[name][id]')){
   const label=[field.type,field.ariaLabel,field.labels?.[0]?.innerText,field.placeholder].join(' ');
   if(!eligible(field)||!(/^(search|q|query|term)$/.test(field.name))||!(/\bsearch\b/i.test(label))||
      field.readOnly||field.value!==expected) continue;
   const root=field.parentElement;
   if(root.querySelectorAll('input:not([type=hidden]),textarea,select').length!==1)continue;
   const buttons=[...root.querySelectorAll('button[type=button]:enabled[id]')].filter(b=>
       eligible(b)&&!b.name&&/\bsearch\b/i.test([b.ariaLabel,b.innerText,b.id].join(' ').replace(/[_-]/g,' ')));
   if(buttons.length===1)searches.push({field:'#'+field.id,button:'#'+buttons[0].id,key:field.name});
 }
 return searches;
}"""


def catalog_records(page, exact=None):
    """Reuse the discovered record shape, keeping action labels out of the name witness."""
    from .agents.discovery import ITEM_LIST_FN

    return page.evaluate("(exact)=>{" + ITEM_LIST_FN + "return qaItemList(false,[],exact);}", exact) or {}


def catalog_retrieval(page, data):
    """Propose an isolated exact GET, contingent on the live request and entity witnesses."""
    from urllib.parse import quote
    from .qa_contracts import catalog_destination, public_route_path

    trace = {"property": "known_entity_retrieval", "status": "unresolved"}
    data.setdefault("functional_bindings", []).append(trace)
    document = urlsplit(page.url)
    bindings = page.evaluate(CATALOG_SEARCH, "")
    if document.query or document.fragment or len(bindings) != 1:
        trace["reason"] = "No unique, empty read-only search candidate on the entry document"
        return None
    control = bindings[0]
    catalog = catalog_records(page)
    selector = catalog.get("cardSelector")
    if not selector:
        trace["reason"] = "No reusable record collection independently distinguishes names from action labels"
        return None
    for entity in catalog.get("entities", ()):
        name, address = entity["name"], entity["href"]
        path = urlsplit(address).path
        route = (document.path or "/") + "?" + control["key"] + "=" + quote(name, safe="")
        if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{2,64}", name) or protected(name)
                or not public_route_path(path) or not safe_detail(page.url, address)
                or not catalog_destination(route, name)):
            continue
        def step(action, selector, value=None, **kwargs):
            return dict(action=action, locator=dict(strategy="css", value=selector, **kwargs), value=value)

        record = step("assert_record", selector, name, item_path=path)
        steps = [record, step("assert_value", control["field"], ""),
                 step("fill", control["field"], name), step("assert_valid", control["field"], "true"),
                 dict(step("tap", control["button"]), purpose="test_form"),
                 step("assert_url", "html", route), record]
        cid = "retrieve_" + hashlib.sha256(repr(steps).encode()).hexdigest()[:14]
        trace.update(status="pending_review", contracts=[cid])
        return dict(id=cid, title=f'Find the known record "{name}" and verify its identity and name',
                    basis="Reviewed catalog retrieval", steps=steps, approved=True)
    trace["reason"] = "No record with a safe stable destination and an unambiguous display name"


def bind_component(page, selector):
    """Retain an observed tag across re-renders without persisting a DOM index."""
    tags = page.locator(selector).evaluate_all("""nodes=>nodes.filter(n=>n.getClientRects().length &&
        getComputedStyle(n).visibility==='visible').map(n=>n.localName)""")
    if len(tags) == 1:
        return dict(strategy="css", value=selector, component_tag=tags[0])


def private_cart_flow(page, candidates):
    """Discover distinct single-unit anonymous basket additions on an opted-in test store."""
    from .safety import private_cart_target
    if not private_cart_target(page.url):
        return None
    view = page.evaluate(r"""()=>[...document.querySelectorAll('button[type=button],a[href]')]
        .filter(e=>e.getClientRects().length&&/^view (basket|cart)$/i.test(e.innerText.trim()))
        .map(e=>[e.localName,e.innerText.trim()])""")
    if len(view) != 1:
        return None
    navigation = bind_component(page, f':is(a,button):text-is("{view[0][1]}")')
    if not navigation:
        return None
    items = {}
    def step(action, selector, value=None, path=None):
        loc = dict(strategy="css", value=selector)
        if path:
            loc["item_path"] = path
        return dict(action=action, locator=loc, value=value)
    for action, name in candidates["records"]:
        if protected(name) or len(name) > 70:
            continue
        hits = page.evaluate(RECORD, [name, action])
        if len(hits) != 1:
            continue
        source = hits[0]
        path = urlsplit(source["url"]).path
        if not re.fullmatch(r"/[\w/.-]+", path):
            continue
        target = page.locator(source["name"]).evaluate(r"""e=>{
           const forms=e.closest('article,li,tr')?.querySelectorAll('form[method=post]')||[];
           const f=forms[0], button=f?.querySelector('button[type=submit]');
           if(forms.length===1&&button&&/^add to (basket|cart)$/i.test(button.innerText.trim())&&
              f.elements.quantity?.value==='1'&&new URL(f.action).origin===location.origin)
             return f.getAttribute('action');
        }""")
        if not target or not re.fullmatch(r"/(?:[\w-]+/)*(?:basket|cart)/add/[\w-]+/?", target):
            continue
        if target not in [item[0] for item in items.values()]:
            items[path] = (target, source, name)
        if len(items) == 2:
            break
    if not items:
        return None
    steps = []
    for key, (target, source, name) in zip("ab", items.values()):
        steps.extend([step("assert_title" if source["truncated"] else "assert_text", source["name"], name),
                      step("capture_title" if source["truncated"] else "capture_text", source["name"], "item_"+key),
                      step("capture_number", source["amount"], "unit_"+key)])
    for target, _, _ in items.values():
        steps.append(step("cart_add", f'form[action="{target}"] button[type=submit]', target))
    if len(items) == 1:
        steps.append(steps[-1].copy())
    steps.append(dict(action="tap", locator=navigation))
    qty = 'form[method=post] input[name$="quantity"]'
    total = 'tr:has(th:text-is("Basket total")) th:last-child'
    def title(path):
        return f'form[method=post] :is(h2,h3,h4) a[href="{path}"]'
    def check_line(path, key, count):
        steps.extend([step("assert_same", title(path), "item_"+key),
                      step("assert_value", qty, str(count), path),
                      step("assert_number", 'form[method=post] p:has(span:text-is("Price:"))', "unit_"+key, path),
                      step("assert_number", 'form[method=post] p:has(span:text-is("Total:"))', f"unit_{key} * {count}", path)])
    a = next(iter(items))
    check_line(a, "a", 1 if len(items)==2 else 2)
    objective = "Verify two units and line subtotal"
    if len(items) == 2:
        _, b = items
        objective = "Verify two products, update quantity, compare combined amounts, remove each and verify empty basket"
        check_line(b, "b", 1)
        steps.extend([step("assert_count", qty, "2"), step("assert_number", total, "unit_a + unit_b"),
                      step("cart_update", qty, "2", a)])
        check_line(a, "a", 2)
        steps.extend([step("assert_number", total, "unit_a * 2 + unit_b"),
                      step("cart_update", qty, "0", a), step("assert_count", title(a), "0"),
                      step("assert_count", qty, "1")])
        check_line(b, "b", 1)
        steps.extend([step("assert_number", total, "unit_b"), step("cart_update", qty, "0", b),
                      step("assert_count", title(b), "0"), step("assert_count", qty, "0"),
                      step("assert_visible", 'p:text-matches("(basket|cart) is empty", "i")', "true")])
    return dict(id="local_cart", title=objective, basis="Approved disposable basket", approved=True, steps=steps)


def linked_page_flow(page, records):
    """Require declared adjacent pages and a new entity, not merely a URL change."""
    from .qa_contracts import public_route_path
    parts = urlsplit(page.url)
    if parts.query or parts.fragment or not public_route_path(parts.path) or len(records) < 2:
        return None
    root = ':is(ul,ol,nav,[role=navigation]):has(> li[aria-current=page])'
    active = root + ' > li[aria-current=page]'
    destination = parts.path + "?page=2"
    link = root + f' > li > a[href="{destination}"]:text-is("2")'
    if page.locator(active).count() == 0:
        root = ':is(nav,[role=navigation],.pagination,.paging):has(> a:not([href]))'
        active = root + ' > a:not([href])'
        link = root + f' > :is(a[href="{destination}"],a[href="{parts.scheme}://{parts.netloc}{destination}"]):text-is("2")'
    if page.locator(active).count() != 1 or page.locator(active).inner_text().strip() != "1":
        return None
    if page.locator(link).count() != 1 or not page.locator(link).is_visible():
        return None
    # Only compare a complete, homogeneous collection of declared item names.
    items = 'a[itemprop="name"][href]'
    if not page.locator(items).count():
        items = ':is(h1,h2,h3,h4,h5,h6) > a[href]'
    refs = page.locator(items).evaluate_all("nodes=>nodes.map(a=>a.getAttribute('href'))")
    if (len(refs) != len(records) or len(set(refs)) != len(refs)
            or not all(public_route_path(urlsplit(ref).path) and re.fullmatch(r"(?:https?://[a-zA-Z0-9.:-]+)?/[a-zA-Z0-9_./-]+", ref) for ref in refs)
            or {urlsplit(ref).path for ref in refs} != {urlsplit(hit["url"]).path for _, _, hit in records}):
        return None
    if len({ref.rsplit("/", 1)[0] for ref in refs}) != 1:
        return None
    prefix = refs[0].rsplit("/", 1)[0] + "/"
    novel = items + f'[href^="{prefix}"]:not(' + ",".join(f'[href="{ref}"]' for ref in sorted(refs)) + "):visible"
    if len(novel) > 480:
        return None
    def step(action, selector, value=None):
        return dict(action=action, locator=dict(strategy="css", value=selector), value=value)
    return dict(id="page_" + hashlib.sha256(destination.encode()).hexdigest()[:14],
                title="Verify the next numbered page introduces a new catalog item",
                basis="Reviewed page transition", approved=True, steps=[
                    step("assert_text", active, "1"), step("assert_count", items, str(len(refs))),
                    step("assert_count", novel, "0"), step("tap", link),
                    step("assert_url", "html", destination), step("assert_text", active, "2"),
                    step("assert_count", ":nth-match(" + novel + ", 1)", "1")])


def record_edges(page, url, candidates):
    edges = {}
    for action, name in candidates["records"]:
        if protected(action) or protected(name) or any(c in action+name for c in '\"\r\n'):
            continue
        hits = page.evaluate(RECORD, [name, action, True])
        if len(hits) == 1 and safe_detail(url, hits[0]["url"]):
            from .qa_contracts import public_route_path
            if not public_route_path(urlsplit(hits[0]["url"]).path):
                continue
            if re.fullmatch(r"\d+\.\d{2}", hits[0]["display"]):
                hits[0]["unit_unknown"] = True
            edges.setdefault(hits[0]["url"], (action, name, hits[0]))
    return list(edges.values())


def record_prefix(steps):
    # The two record templates differ by the price capture before navigation.
    tap = 3 if len(steps) == 7 else 2
    return [steps[0], steps[tap], steps[tap + 1]]


def walk_records(page, model, url, initial_state, edges, pages, depth, capacity):
    """Traverse distinct read-only record links in breadth-first order.

    Prioritize shallower paths so a large detail hierarchy cannot consume the
    budget before other entry-page records. Retain each original replay path.
    """
    from collections import deque

    from playwright.sync_api import Error as BrowserError

    from .web_state import AccessRestricted

    frontier = deque((initial_state, edge, [], []) for edge in edges)
    visited, results = {url, page.url}, []
    attempts = 0
    gaps = model.data.setdefault("record_gaps", [])
    while frontier:
        before, (action, name, hit), prefix, path = frontier.popleft()
        destination = hit["url"]
        if destination in visited:
            continue
        visited.add(destination)
        if attempts >= pages - 1 or len(path) >= depth or len(results) >= capacity or len(prefix)+7 > 40:
            reason = "page_budget" if attempts >= pages - 1 else "path_or_contract_budget"
            gaps.append(dict(path=urlsplit(destination).path, reason=reason, status="Not tested"))
            continue
        attempts += 1
        model.previous = before
        verb = f'Open "{name}"' if action == name else f'Open "{action}" for "{name}"'
        title = verb + " then verify the same name and price"
        try:
            result = record_plan(page, model, url, title, action, name, source=hit)
        except AccessRestricted:
            model.data.update(incomplete=True, discovery_error=dict(status="blocked", reason="destination_restricted"))
            gaps.append(dict(path=urlsplit(destination).path, reason="access_restricted", status="Blocked"))
            break
        except (ValueError, BrowserError, ConnectionError):
            gaps.append(dict(path=urlsplit(destination).path, reason="record_unresolved", status="Inconclusive"))
            model.data["unknown"].append("Unresolved record comparison")
            continue
        flow = result["contract"]["flows"][0]
        steps = flow["steps"]
        flow["id"] = "record_" + hashlib.sha256(destination.encode()).hexdigest()[:14]
        result["contract"]["approved_web_ids"] = [flow["id"]]
        result["review"][0]["id"] = flow["id"]
        flow["steps"] = prefix + steps
        review = result["review"][0]
        review["steps"] = path + review["steps"]
        results.append(result)
        if result.get("identity_available") and len(results)<capacity:
            from .web_workflows import compose_record_identity
            bound = compose_record_identity(flow)
            if bound:
                results.append(bound)
        if pages <= 2:
            continue
        # Prefix has only the source check, navigation and URL check. Captures belong to the last edge.
        route = prefix + record_prefix(steps)
        more = record_edges(page, destination, page.evaluate(CANDIDATES))
        for edge in more:
            frontier.append((model.previous, edge, route, path + [f'Follow "{name}" to {urlsplit(destination).path}']))
    model.data["record_walk"] = dict(attempts=attempts, resolved=len(results), pages=pages,
                                     termination="budget" if any(g["status"]=="Not tested" for g in gaps) else "exhausted")
    return results


def route_value(address):
    from .qa_contracts import public_destination
    parts = urlsplit(address)
    route = parts.path + ("?" + parts.query if parts.query else "")
    return route if public_destination(route) else None


def public_navigation_edges(page, entry, records):
    """Return explicit, unique, visible read-only links within the entry subtree."""
    from .qa_contracts import origin

    base = urlsplit(entry)
    root = base.path.rstrip("/") or "/"
    record_urls = {edge[2]["url"] for edge in records}
    links = page.evaluate(r"""() => {
      // A hidden responsive copy does not compete for the live binding.
      // The runtime independently rechecks visible uniqueness before dispatch.
      const nodes=[...document.querySelectorAll('a[href]')].filter(a=>{
        const box=a.getBoundingClientRect();
        return box.width>0 && box.height>0 && getComputedStyle(a).visibility==='visible';
      });
      const counts=new Map();
      for(const a of nodes) counts.set(a.getAttribute('href'),(counts.get(a.getAttribute('href'))||0)+1);
      return nodes.filter(a=>!a.closest('form,[contenteditable],[role=dialog]') && !a.hasAttribute('download') &&
        !a.hasAttribute('onclick') && (!a.target||a.target==='_self') &&
        counts.get(a.getAttribute('href'))===1 && a.origin===location.origin)
        .slice(0,500).map(a=>({href:a.getAttribute('href'),url:a.href, nav:!!a.closest('nav,[role=navigation]'),
          text:(a.innerText+' '+(a.getAttribute('aria-label')||'')).slice(0,160)}));
    }""")
    edges = {}
    for link in links:
        raw, address = link["href"], link["url"]
        if (not re.fullmatch(r"[a-zA-Z0-9_./:?&=-]{1,240}", raw) or ".." in raw
                or address in record_urls or address == page.url):
            continue
        target = urlsplit(address)
        if (target.fragment or origin(address) != origin(entry)
                or not route_value(address)
                or not (root == "/" or target.path == root or target.path.startswith(root + "/"))
                or protected(link["text"])
                or not safe_detail(entry, address)):
            continue
        edges.setdefault(address, dict(url=address, label=link["text"], selector=f'a[href="{raw}"]', nav=link["nav"]))
    return sorted(edges.values(), key=lambda edge: not edge["nav"])


def walk_public_graph(page, model, entry, initial_state, records, links, pages, depth, capacity, *, expand_options=False, planner=None, target=None, section=None, verified_scope=None):
    """Explore public navigation and priced record links with one shared traversal budget.

    Reaching a document is observation, not proof. Generate a destination property
    only when an existing independent oracle applies, and replay its exact
    observed anchor path before evaluating the property.
    """
    from collections import deque
    from playwright.sync_api import Error as BrowserError
    from .web_state import AccessRestricted, ready

    def candidates_for(records, links, before, prefix, path):
        # Prefer navigation structure at each depth, then concrete record edges.
        ordered = ([("link", x) for x in links if x["nav"]] +
                   [("record", x) for x in records] +
                   [("link", x) for x in links if not x["nav"]])
        return [(kind, item, before, prefix, path) for kind, item in ordered]

    def address(edge):
        return (edge[1][2] if edge[0] == "record" else edge[1])["url"]

    import time
    from .config import settings
    started = time.monotonic()
    deadline = started + settings.navigation_budget_s
    goal = "Find a listing and compare a record identity and price, or verify a declared form constraint"
    if target:
        goal = "Compare the listing and detail name and price for " + target
    if planner:
        model.data["reasoning"] = dict(status="active", calls=0, max_calls=min(3, pages-1),
            actions=0, max_actions=pages-1, seconds=settings.navigation_budget_s, cost_usd=0, max_cost_usd=0,
            prompt_eval_count=0, eval_count=0, steps=[])
    queue = deque(candidates_for(records, links, initial_state, [], []))
    if target:
        # Never visit an unrelated record. Only a user-named section may precede it.
        if section:
            queue = deque(e for e in queue if e[0] == "link" and
                          normalize(e[1]["label"]) == normalize(section))
        else:
            queue = deque(e for e in queue if e[0] == "record" and e[1][1] == target)
        if len(queue) != 1:
            model.data["unknown"].append("Focused target missing or ambiguous")
            queue.clear()
    from .approved_web import prior_navigation_paths
    prior_paths = prior_navigation_paths(verified_scope) if not target else set()
    import json
    seek_outcome = False
    if prior_paths:
        # After a verified identity comparison, other rows alone do not widen property coverage.
        if any(json.loads(signature).get("basis") == "Approved cross-page consistency"
               for signature in verified_scope):
            seek_outcome = True
            if planner:
                model.data["reasoning"]["seek_new_property"] = True
            goal = ("Choose a section likely to support a distinct workflow: filter membership, "
                    "search retrieval, paging to new items or calculated totals. Avoid more detail comparisons.")
    def frontier_priority(edge):
        # A visited category can still unlock untested workflows beneath it.
        return (seek_outcome and edge[0] == "record", route_value(address(edge)) in prior_paths)
    if prior_paths:
        queue = deque(sorted(queue, key=frontier_priority))
        model.data["prior_navigation"] = dict(historical_paths=len(prior_paths),
            deferred=sum(route_value(address(edge)) in prior_paths for edge in queue))
    scheduled = {address(edge) for edge in queue}
    seen = {entry, page.url}
    results = []
    gaps = model.data.setdefault("record_gaps", [])
    attempts = records_resolved = routes_resolved = route_cases = 0
    from .web_state import digest
    decisions = model.data.setdefault("frontier_decisions", {})
    while queue:
        receipt = None
        if target and results:
            break
        if planner and capacity and (not results or (model.data["reasoning"].get("seek_new_property")
                and not route_cases)) and attempts < pages - 1 and time.monotonic() < deadline:
            receipt = prioritize_link(page, queue, seen, model, planner, goal, deadline, depth, target, prior_paths)
            if receipt and receipt[0] == "retry":
                _, stale, source_url = receipt
                seen.add(address(stale))
                if page.url != source_url:
                    raise AccessRestricted("Document changed during reasoning")
                # Discard obsolete siblings and rebuild only the affected branch.
                queue = deque(e for e in queue if e[2] != stale[2])
                fresh = record_edges(page, entry, page.evaluate(CANDIDATES))
                links = public_navigation_edges(page, entry, fresh)
                revised = candidates_for(fresh, links, model.previous, stale[3], stale[4])
                queue.extendleft(reversed([e for e in revised if address(e) not in seen]))
                continue
            if receipt:
                receipt, adapter = receipt
        kind, item, before, prefix, path = queue.popleft()
        if target and ((kind == "record" and item[1] != target) or (kind == "link" and path)):
            continue
        destination = item[2]["url"] if kind == "record" else item["url"]
        if destination in seen:
            continue
        seen.add(destination)
        decisions[digest(destination)] = "time_budget"
        if planner and time.monotonic() >= deadline:
            model.data["reasoning"]["status"] = "time_budget"
            gaps.append(dict(path=urlsplit(destination).path, reason="time_budget", status="Not tested"))
            continue
        decisions[digest(destination)] = "page_or_path_budget"
        if attempts >= pages - 1 or len(path) >= depth or len(results) >= capacity or len(prefix) + 3 > 40:
            gaps.append(dict(path=urlsplit(destination).path, reason="page_or_path_budget", status="Not tested"))
            continue
        attempts += 1
        model.previous = before
        if planner:
            model.data["reasoning"]["actions"] = attempts
        decisions[digest(destination)] = "no_eligible_independent_property"
        stage = "record_binding" if kind == "record" else "navigation"
        try:
            if kind == "record":
                action, name, hit = item
                if len(prefix) + 7 > 40:
                    gaps.append(dict(path=urlsplit(destination).path, reason="contract_step_budget", status="Not tested"))
                    continue
                if target and hit.get("unit_unknown"):
                    raise ValueError("Focused price comparison requires a declared unit")
                title = f'Open "{action}" for "{name}" then verify the same name and price'
                result = record_plan(page, model, entry, title, action, name, source=hit,
                                     **({"deadline": deadline} if planner else {}))
                if receipt:
                    receipt.update(after=model.previous, result="observed")
                flow = result["contract"]["flows"][0]
                steps = flow["steps"]
                flow["id"] = "record_" + hashlib.sha256(destination.encode()).hexdigest()[:14]
                result["contract"]["approved_web_ids"] = [flow["id"]]
                if receipt:
                    receipt.update(contract_id=flow["id"])
                result["review"][0]["id"] = flow["id"]
                result["review"][0]["steps"] = path + result["review"][0]["steps"]
                flow["steps"] = prefix + steps
                if not target and result.get("identity_available"):
                    from .web_workflows import compose_record_identity
                    bound = compose_record_identity(flow)
                    if bound:
                        results.append(bound)
                results.append(result)
                records_resolved += 1
                route = prefix + record_prefix(steps)
            else:
                selector = item["selector"]
                route = prefix + [
                    dict(action="assert_visible", locator=dict(strategy="css", value=selector), value="true"),
                    dict(action="tap", locator=dict(strategy="css", value=selector)),
                    dict(action="assert_url", locator=dict(strategy="css", value="html"), value=route_value(destination)),
                ]
                if receipt:
                    receipt["result"] = "dispatch"
                    adapter.observe_public_destination(destination, deadline)
                elif planner:
                    ready(page, destination, deadline=deadline)
                else:
                    ready(page, destination)
                if page.url != destination:
                    raise ValueError("Review redirected destination separately")
                model.sample("public route")
                if receipt:
                    receipt.update(after=model.previous, result="observed")
                routes_resolved += 1
                if urlsplit(destination).query:
                    # A standalone link contract only. Do not infer business semantics
                    # from an HTTP success or chain an unvalidated query into other cases.
                    if not prefix and not target:
                        fid = "route_" + hashlib.sha256(destination.encode()).hexdigest()[:14]
                        title = "Verify the declared public GET destination " + route_value(destination)
                        flow = dict(id=fid, title=title[:180], approved=True, steps=route,
                                    basis="Declared document destination")
                        results.append(dict(contract=dict(flows=[flow]), review=[dict(id=fid,
                            steps=[title, "Require an exact non-redirected top-level 2xx response"])]))
                        route_cases += 1
                    gaps.append(dict(path=route_value(destination), reason="destination_business_rules_unknown",
                                     status="Requirements needed"))
                    continue
            stage = "destination_properties"
            if planner:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("observation budget")
                current = ready_candidates(page, model.data, controls_s=min(4, remaining),
                                           collection_s=min(14, remaining))
            else:
                current = ready_candidates(page, model.data)
            model.sample("route candidates")
            local_model = {}
            related = (relationship_flows(current, local_model, expand_options=True)
                       if expand_options else relationship_flows(current, local_model))
            local = [] if target else property_flows(current["fields"]) + related
            more_records = record_edges(page, entry, current)
            if not target and (pager := linked_page_flow(page, more_records)):
                local.append(pager)
            for note in local_model.get("unknown", []):
                model.data["unknown"].append(note)
            eligible = 0
            for flow in local:
                if len(results) >= capacity or len(route) + len(flow["steps"]) > 40:
                    gaps.append(dict(path=urlsplit(destination).path, reason="contract_step_budget", status="Not tested"))
                    continue
                flow["id"] = "route_" + hashlib.sha256((destination + "|" + flow["id"]).encode()).hexdigest()[:14]
                flow["title"] = (urlsplit(destination).path + " — " + flow["title"])[:180]
                flow["steps"] = route + flow["steps"]
                # One unsupported destination property must not invalidate all approved cases.
                from .qa_contracts import Flow, membership_control
                if flow["basis"] == "Reviewed item membership" and membership_control(
                        Flow.model_validate(flow).steps) is None:
                    gaps.append(dict(path=urlsplit(destination).path, reason="requires_reviewed_filter_path",
                                     status="Not tested"))
                    continue
                results.append(dict(contract=dict(flows=[flow]), review=[dict(id=flow["id"],
                    steps=[flow["title"], "Expected from " + flow["basis"]] +
                          [describe_step(step) for step in flow["steps"]])]))
                route_cases += 1
                eligible += 1
            if kind == "link" and not eligible:
                gaps.append(dict(path=urlsplit(destination).path, reason="no_eligible_independent_property", status="Not tested"))
            more_links = public_navigation_edges(page, entry, more_records)
            if target:
                more_links = []
                more_records = [e for e in more_records if e[1] == target]
                if len(more_records) != 1:
                    model.data["unknown"].append("Focused record missing or ambiguous")
                    more_records = []
            children = candidates_for(more_records, more_links, model.previous, route,
                                      path + [f"Follow {urlsplit(destination).path}"])
            # Give a barren entry branch one chance to reach a new child before
            # spending every page on siblings. Preserve shorter queued paths.
            if kind == "link" and not path and not eligible and len(path) + 1 < depth:
                novel = [e for e in children if address(e) not in scheduled and address(e) not in seen
                         and route_value(address(e)) not in prior_paths]
                if novel:
                    child = next((e for e in novel if e[0] == "record"), novel[0])
                    children.remove(child)
                    queue.appendleft(child)
                    scheduled.add(address(child))
            scheduled.update(map(address, children))
            queue.extend(children)
            if prior_paths and children:
                # Stable partition at every expansion. Keep old paths as
                # fallback dependencies, never treat them as proof.
                queue = deque(sorted(queue, key=frontier_priority))
        except AccessRestricted:
            model.data.update(incomplete=True, discovery_error=dict(status="blocked", reason="destination_restricted"))
            gaps.append(dict(path=urlsplit(destination).path, reason="access_restricted", status="Blocked"))
            break
        except (ValueError, BrowserError, ConnectionError, TimeoutError) as exc:
            decisions[digest(destination)] = stage + ":" + type(exc).__name__
            if receipt:
                receipt.update(result="inconclusive", error_type=type(exc).__name__)
            gaps.append(dict(path=urlsplit(destination).path, reason="route_or_property_unresolved",
                             stage=stage, error_type=type(exc).__name__, status="Inconclusive"))
    model.data["record_walk"] = dict(attempts=attempts, resolved=records_resolved, pages=pages,
        termination="budget" if any(g["reason"] in ("page_or_path_budget", "contract_step_budget") for g in gaps) else "exhausted")
    if planner:
        model.data["reasoning"]["elapsed_s"] = round(time.monotonic() - started, 3)
    if planner and model.data["reasoning"]["status"] == "active":
        model.data["reasoning"]["status"] = "proposed" if results else "unresolved"
    model.data["navigation_walk"] = dict(attempts=attempts, routes_resolved=routes_resolved,
        route_cases=route_cases, record_cases=records_resolved, page_budget=pages)
    return results
