"""Automated accessibility checks of an opened page (W3): axe-core rules plus Qpilot's own keyboard / focus checks.

  axe        axe-core 4.14.1 (vendor/axe-core, MPL-2.0, pinned). Its SHA-256 is checked before every injection: a
             changed file is never run, the check is reported unavailable instead.
  keyboard   Tab through the page: controls that can't be reached by keyboard, focus that is not visible, focus that
             is stuck (a keyboard trap), click handlers on elements a keyboard can't use.

Every finding has a rule id, a severity (axe's impact: critical / serious / moderate / minor), the affected elements
(selector + a short, redacted HTML excerpt) and the evidence. These are AUTOMATED checks: they find a subset of
accessibility problems. Passing them is not WCAG conformance - that needs a manual review (screen readers, content,
cognitive criteria). Every report says so.
"""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

VENDOR = Path(__file__).resolve().parent / "vendor" / "axe-core"
AXE_VERSION = "4.14.1"
AXE_SHA256 = "29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c"
WCAG_TAGS = ("wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa")
IMPACT_ORDER = {"critical": 0, "serious": 1, "moderate": 2, "minor": 3}
NOT_COMPLIANCE = ("Automated checks (axe-core rules and keyboard/focus checks) find only part of the accessibility "
                  "problems. No finding is not WCAG conformance - a manual review is still needed.")
_SECRETS = re.compile(r"(value|data-token|data-secret|password)=(\"[^\"]*\"|'[^']*')", re.I)


class AxeUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=1)
def axe_source() -> str:
    """The pinned axe-core script - only when its SHA-256 is the pinned one."""
    try:
        data = (VENDOR / "axe.min.js").read_bytes()
    except OSError as e:
        raise AxeUnavailable(f"axe-core is missing ({e})") from e
    digest = hashlib.sha256(data).hexdigest()
    if digest != AXE_SHA256:
        raise AxeUnavailable(f"axe-core file changed (sha256 {digest[:12]}... is not the pinned {AXE_SHA256[:12]}...)")
    return data.decode("utf-8")


def _excerpt(html: str) -> str:
    return _SECRETS.sub(r'\1="…"', str(html or ""))[:240]


def run_axe(page, tags=WCAG_TAGS) -> dict:
    """axe-core on the page as it is now: {"violations": [...], "incomplete": n, "passes": n} or {"unavailable": why}."""
    try:
        src = axe_source()
    except AxeUnavailable as e:
        return {"unavailable": str(e)}
    try:
        if not page.evaluate("() => !!window.axe"):
            page.evaluate(src + "\n;undefined")  # (evaluate is not blocked by the page's Content-Security-Policy)
        raw = page.evaluate("""(tags) => axe.run(document, {runOnly: {type: 'tag', values: tags},
                                  resultTypes: ['violations', 'incomplete']})
                               .then(r => ({violations: r.violations, incomplete: r.incomplete.length,
                                            passes: r.passes.length, version: axe.version}))""", list(tags))
    except Exception as e:  # (page navigated away, closed, or the script could not run)
        return {"unavailable": f"axe-core could not run on this page: {str(e)[:160]}"}
    violations = []
    for v in raw.get("violations") or []:
        nodes = [{"target": " ".join(map(str, n.get("target") or [])), "html": _excerpt(n.get("html")),
                  "why": str(n.get("failureSummary") or "")[:300]} for n in (v.get("nodes") or [])[:10]]
        violations.append({"rule": v.get("id"), "source": "axe-core", "impact": v.get("impact") or "minor",
                           "help": v.get("help"), "help_url": v.get("helpUrl"),
                           "wcag": [t for t in v.get("tags") or [] if t.startswith("wcag")],
                           "count": len(v.get("nodes") or []), "elements": nodes})
    violations.sort(key=lambda f: IMPACT_ORDER.get(f["impact"], 9))
    return {"violations": violations, "incomplete": raw.get("incomplete", 0), "passes": raw.get("passes", 0),
            "engine": f"axe-core {raw.get('version') or AXE_VERSION}"}


# one Tab step: what has focus now, and whether a focus indicator is visible (outline / box-shadow / border change)
_FOCUS_JS = r"""() => {
  const el = document.activeElement;
  // focus left the page (Firefox keeps activeElement on the last control when focus moves to the browser itself)
  if (!document.hasFocus() || !el || el === document.body || el === document.documentElement) return null;
  const path = (e) => { const p = []; while (e && e.nodeType === 1 && p.length < 5) {
      let s = e.tagName.toLowerCase(); if (e.id) { p.unshift(s + '#' + CSS.escape(e.id)); break; }
      const sib = e.parentNode ? Array.from(e.parentNode.children).filter(c => c.tagName === e.tagName) : [];
      if (sib.length > 1) s += ':nth-of-type(' + (sib.indexOf(e) + 1) + ')'; p.unshift(s); e = e.parentElement; }
    return p.join(' > '); };
  const st = getComputedStyle(el);
  const ring = (st.outlineStyle !== 'none' && parseFloat(st.outlineWidth) > 0) || (st.boxShadow && st.boxShadow !== 'none');
  return {target: path(el), html: el.outerHTML.slice(0, 240), ring,
          border: st.borderColor + '|' + st.borderWidth + '|' + st.backgroundColor + '|' + st.textDecorationLine};
}"""
_UNFOCUSED_JS = r"""(target) => { const el = document.querySelector(target); if (!el) return null;
  const st = getComputedStyle(el); return st.borderColor + '|' + st.borderWidth + '|' + st.backgroundColor + '|' + st.textDecorationLine; }"""
# what a keyboard user should reach: visible, enabled, natively focusable or tabindex >= 0
_FOCUSABLE_JS = r"""() => {
  const path = (e) => { const p = []; while (e && e.nodeType === 1 && p.length < 5) {
      let s = e.tagName.toLowerCase(); if (e.id) { p.unshift(s + '#' + CSS.escape(e.id)); break; }
      const sib = e.parentNode ? Array.from(e.parentNode.children).filter(c => c.tagName === e.tagName) : [];
      if (sib.length > 1) s += ':nth-of-type(' + (sib.indexOf(e) + 1) + ')'; p.unshift(s); e = e.parentElement; }
    return p.join(' > '); };
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
                       return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  // native controls count even with tabindex=-1 (a visible link taken out of the Tab order is the defect); other
  // elements only when they ask for focus (tabindex >= 0)
  const native = 'a[href], button, input:not([type=hidden]), select, textarea';
  const want = Array.from(document.querySelectorAll(native + ', [tabindex]'))
    .filter(e => vis(e) && !e.disabled && (e.matches(native) || e.tabIndex >= 0) && !e.closest('[inert], [aria-hidden=true]'))
    .map(e => ({target: path(e), html: e.outerHTML.slice(0, 240), tabbable: e.tabIndex >= 0}));
  // a click handler on something a keyboard can't reach (div / span with onclick and no tabindex / role)
  const clickOnly = Array.from(document.querySelectorAll('[onclick]'))
    .filter(e => vis(e) && e.tabIndex < 0 && !['A', 'BUTTON', 'INPUT', 'SELECT', 'TEXTAREA', 'LABEL'].includes(e.tagName))
    .map(e => ({target: path(e), html: e.outerHTML.slice(0, 240)}));
  return {want, clickOnly};
}"""


def keyboard_checks(page, max_tabs: int = 60) -> dict:
    """Tab through the page from the top. Nothing is clicked or typed (only Tab), so no form is sent."""
    findings: list[dict] = []
    try:
        targets = page.evaluate(_FOCUSABLE_JS)
        page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); window.scrollTo(0, 0); }")
        seen: list[str] = []
        stuck, last, wrapped = 0, None, False
        no_ring: dict[str, dict] = {}
        for _ in range(max_tabs):
            page.keyboard.press("Tab")
            page.wait_for_timeout(40)  # (a script that moves focus back does it right after the blur)
            cur = page.evaluate(_FOCUS_JS)
            if cur is None:  # (focus left the document: the tab order went round)
                if seen:
                    wrapped = True
                    break
                continue
            t = cur["target"]
            if t == last:
                stuck += 1
                tabbable = [w["target"] for w in targets["want"] if w.get("tabbable")]
                if stuck >= 2 and tabbable and t == tabbable[-1]:
                    wrapped = True  # (the last control: a browser without its own window frame keeps focus there)
                    break
                if stuck >= 3:
                    findings.append({"rule": "keyboard-trap", "source": "qpilot-keyboard", "impact": "critical",
                                     "help": "Keyboard focus is stuck: Tab does not move focus away from this element",
                                     "wcag": ["wcag2a", "wcag212"], "count": 1,
                                     "elements": [{"target": t, "html": _excerpt(cur["html"]),
                                                   "why": f"Tab pressed {stuck + 1} times, focus stayed here"}]})
                    break
                continue
            stuck = 0
            if t in seen:  # (back at an element already visited: the cycle is complete)
                wrapped = True
                break
            seen.append(t)
            last = t
            if not cur["ring"]:
                before = page.evaluate(_UNFOCUSED_JS, t)
                page.evaluate("() => document.activeElement && document.activeElement.blur()")
                after = page.evaluate(_UNFOCUSED_JS, t)
                try:
                    page.focus(t)  # (back where it was: the next Tab goes on from here)
                except Exception:
                    pass
                if before == after:
                    no_ring[t] = {"target": t, "html": _excerpt(cur["html"]),
                                  "why": "no outline, shadow, border, background or underline change on focus"}
        if no_ring:
            findings.append({"rule": "focus-not-visible", "source": "qpilot-keyboard", "impact": "serious",
                             "help": "A focused control shows no visible focus indicator",
                             "wcag": ["wcag2aa", "wcag247"], "count": len(no_ring), "elements": list(no_ring.values())[:10]})
        reached = set(seen)
        if wrapped:  # (only a complete tab cycle proves something was never reached)
            missing = [w for w in targets["want"] if w["target"] not in reached]
            if missing:
                findings.append({"rule": "keyboard-unreachable", "source": "qpilot-keyboard", "impact": "serious",
                                 "help": "A visible control can't be reached with the Tab key",
                                 "wcag": ["wcag2a", "wcag211"], "count": len(missing),
                                 "elements": [dict(m, html=_excerpt(m["html"]), why="not in the Tab order")
                                              for m in missing[:10]]})
        if targets["clickOnly"]:
            findings.append({"rule": "click-handler-not-keyboard", "source": "qpilot-keyboard", "impact": "serious",
                             "help": "An element reacts to clicks but can't be focused or used with a keyboard",
                             "wcag": ["wcag2a", "wcag211"], "count": len(targets["clickOnly"]),
                             "elements": [dict(m, html=_excerpt(m["html"]), why="onclick without tabindex/role")
                                          for m in targets["clickOnly"][:10]]})
        return {"findings": findings, "tab_stops": len(seen), "cycle_complete": wrapped}
    except Exception as e:
        return {"unavailable": f"keyboard checks could not run: {str(e)[:160]}", "findings": findings}


def audit_page(page, *, keyboard: bool = True) -> dict:
    """axe-core + keyboard checks of one page. Never raises."""
    axe = run_axe(page)
    kb = keyboard_checks(page) if keyboard else {"unavailable": "keyboard checks were not run on this page"}
    if keyboard:
        try:  # (the page as it was: nothing focused, at the top)
            page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); window.scrollTo(0, 0); }")
        except Exception:
            pass
    findings = list(axe.get("violations") or []) + list(kb.get("findings") or [])
    findings.sort(key=lambda f: IMPACT_ORDER.get(f.get("impact"), 9))
    out = {"findings": findings, "engine": axe.get("engine"), "incomplete": axe.get("incomplete", 0),
           "passes": axe.get("passes", 0), "tab_stops": kb.get("tab_stops"), "cycle_complete": kb.get("cycle_complete")}
    unavailable = [x["unavailable"] for x in (axe, kb) if x.get("unavailable")]
    if unavailable:
        out["unavailable"] = unavailable
    return out


def summarize(pages: list[dict]) -> dict:
    """The run's accessibility summary over the pages' 'a11y' audits (accessibility.json)."""
    by_rule: dict[str, dict] = {}
    audited, unavailable = 0, []
    for p in pages or []:
        a = p.get("a11y")
        if not isinstance(a, dict):
            continue
        audited += 1
        unavailable += [f"{p.get('url')}: {u}" for u in a.get("unavailable") or []]
        for f in a.get("findings") or []:
            row = by_rule.setdefault(f["rule"], {k: f.get(k) for k in ("rule", "source", "impact", "help", "help_url",
                                                                          "wcag")} | {"pages": [], "count": 0,
                                                                                      "examples": []})
            row["pages"].append(p.get("url"))
            row["count"] += int(f.get("count") or 1)
            row["examples"] += [dict(e, page=p.get("url")) for e in (f.get("elements") or [])[:2]]
    rules = sorted(by_rule.values(), key=lambda r: (IMPACT_ORDER.get(r["impact"], 9), -r["count"]))
    for r in rules:
        r["examples"] = r["examples"][:5]
    counts = {k: sum(1 for r in rules if r["impact"] == k) for k in IMPACT_ORDER}
    return {"pages_audited": audited, "rules_failed": len(rules), "by_impact": counts, "findings": rules,
            "engine": f"axe-core {AXE_VERSION} + qpilot keyboard checks", "unavailable": unavailable[:20],
            "scope": "automated", "statement": NOT_COMPLIANCE}


def write(run_dir: str | Path, pages: list[dict]) -> dict | None:
    from .finalization import write_text_unless_linked
    s = summarize(pages)
    if not s["pages_audited"]:
        return None
    write_text_unless_linked(Path(run_dir), "accessibility.json", json.dumps(s, indent=2))
    return s
