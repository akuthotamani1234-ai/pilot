"""Network resilience checks of opened pages (W5): offline, slow network, an interrupted request, and recovery.

Each check opens the page in a FRESH browser context (the crawler's own session is never disturbed) and compares it
with the same page on a normal network:

  offline        the page is open, the network goes away for a moment: the page must not go blank or throw
                 uncaught errors; back online, a reload must show the page again (recovery)
  slow           every response is delayed (NETWORK_SLOW_MS): the page must still show its content (no blank page,
                 no content lost because a script gave up too early)
  interrupted    the page's first own data request (fetch / XHR) is aborted: the page must not go blank or throw;
                 a reload without the fault must show the page again (recovery)

C11: back online, the page is first looked at WITHOUT a reload - a page still saying it is offline after the network
came back is a finding (it does not notice the network returned). NETWORK_DEVICE (a Playwright device profile, e.g.
'Pixel 7') runs every check with that phone's screen, pixel ratio, user agent and touch: a SIMULATION of Android
Chrome in Playwright's Chromium, labelled so - never a real Android Chrome or a real device.

Only GET page loads and the page's own scripts run - nothing is clicked, typed or submitted. Delays and aborts are
made inside the test browser (Playwright routing), so the website itself is never loaded harder. Never on production
(the run's environment decides), only when NETWORK_CHECKS=true.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

OFFLINE_SAID = re.compile(r"\b(you are offline|you're offline|no (internet|network) connection|connection lost|"
                          r"not connected to the internet|check your (internet|connection|network))\b", re.I)


def verification(device: str = "") -> str:
    """How this run's network results were obtained - a simulation in Playwright's browser, never a device."""
    if device:
        return (f"simulated: Playwright Chromium with the '{device}' device profile (screen, pixel ratio, user agent, "
                "touch) - not a real Android Chrome or device")
    return "simulated: Playwright Chromium on this computer (desktop)"

_STATE_JS = """() => ({text: (document.body && document.body.innerText || '').trim().slice(0, 4000),
                     title: document.title})"""


def _state(page) -> dict:
    try:
        return page.evaluate(_STATE_JS)
    except Exception:
        return {"text": "", "title": ""}


def _lost(before: dict, after: dict) -> bool:
    """The page lost (most of) its content: blank, or under half of the text it showed on a normal network."""
    b, a = len(before.get("text") or ""), len(after.get("text") or "")
    return b > 0 and (a == 0 or a < b * 0.5)


def _open(context, url: str, timeout_ms: int, errors: list[str]):
    page = context.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)[:200]))
    page.goto(url, wait_until="load", timeout=timeout_ms)
    page.wait_for_timeout(400)
    return page


def check_page(browser, url: str, *, slow_ms: int = 1500, timeout_ms: int = 30000,
               device: dict | None = None) -> dict:
    """The three checks of one page. {"url", "baseline", "checks": [...], "findings": [...]} - never raises.
    device: Playwright device descriptor options for every context (C11, NETWORK_DEVICE)."""
    out: dict = {"url": url, "checks": [], "findings": []}
    options = dict(device or {})
    options.pop("default_browser_type", None)

    def finding(check: str, rule: str, detail: str, evidence: dict) -> None:
        out["findings"].append({"check": check, "rule": rule, "url": url, "detail": detail, "evidence": evidence})

    # the page on a normal network: what the others are compared with
    try:
        ctx = browser.new_context(**options)
        base_errors: list[str] = []
        page = _open(ctx, url, timeout_ms, base_errors)
        base = _state(page)
        ctx.close()
    except Exception as e:
        return dict(out, unavailable=f"the page could not be opened normally: {str(e)[:160]}")
    out["baseline"] = {"text_chars": len(base["text"]), "uncaught_errors": len(base_errors)}

    # offline for a moment, then back online + reload
    errors: list[str] = []
    ctx = browser.new_context(**options)
    try:
        page = _open(ctx, url, timeout_ms, errors)
        before_errors = len(errors)
        ctx.set_offline(True)
        page.wait_for_timeout(1200)  # (a page that polls its server notices now)
        offline = _state(page)
        new_errors = errors[before_errors:]
        ctx.set_offline(False)
        page.wait_for_timeout(2500)  # (C11: back online, WITHOUT a reload - does the page notice by itself?)
        in_place = _state(page)
        page.reload(wait_until="load", timeout=timeout_ms)
        page.wait_for_timeout(400)
        recovered = _state(page)
        stale = OFFLINE_SAID.search(in_place.get("text") or "")
        out["checks"].append({"check": "offline", "text_chars_offline": len(offline["text"]),
                              "uncaught_errors_offline": len(new_errors), "recovered": not _lost(base, recovered),
                              "said_offline": bool(OFFLINE_SAID.search(offline.get("text") or "")),
                              "recovered_without_reload": not stale and not _lost(base, in_place)})
        if stale:
            finding("offline", "stale-offline-message", "back online, the page still said it was offline (it did not "
                    "notice the network came back without a reload)", {"says": stale.group(0)})
        if _lost(base, offline):
            finding("offline", "content-lost-offline", "the page went blank (or lost most of its content) when the "
                    "network went away", {"before_chars": len(base["text"]), "offline_chars": len(offline["text"])})
        if new_errors:
            finding("offline", "uncaught-error-offline", "the page threw uncaught errors when the network went away",
                    {"errors": new_errors[:3]})
        if _lost(base, recovered):
            finding("offline", "no-recovery", "back online, a reload did not show the page again",
                    {"after_chars": len(recovered["text"])})
    except Exception as e:
        out["checks"].append({"check": "offline", "unavailable": str(e)[:160]})
    finally:
        ctx.close()

    # slow network: every response of this page delayed
    errors = []
    ctx = browser.new_context(**options)
    try:
        def delay(route):
            # the page itself and its data requests (pictures and fonts stay fast: the handler runs one at a time)
            if route.request.resource_type in ("document", "fetch", "xhr"):
                time.sleep(slow_ms / 1000)
            try:
                route.continue_()
            except Exception:
                pass
        ctx.route("**/*", delay)
        t0 = time.time()
        page = _open(ctx, url, max(timeout_ms, slow_ms * 20), errors)
        page.wait_for_timeout(min(slow_ms * 2, 4000))  # (data loaded by scripts after the page arrives)
        slow = _state(page)
        took = int((time.time() - t0) * 1000)
        out["checks"].append({"check": "slow", "delay_ms_per_response": slow_ms, "load_ms": took,
                              "text_chars": len(slow["text"]), "uncaught_errors": len(errors)})
        if _lost(base, slow):
            finding("slow", "content-lost-slow-network", f"with {slow_ms} ms per response the page showed far less "
                    "(a script gave up waiting?)", {"normal_chars": len(base["text"]), "slow_chars": len(slow["text"]),
                                                    "load_ms": took})
        if len(errors) > len(base_errors):
            finding("slow", "uncaught-error-slow-network", "the page threw uncaught errors on a slow network",
                    {"errors": errors[:3]})
    except Exception as e:
        out["checks"].append({"check": "slow", "unavailable": str(e)[:160]})
    finally:
        ctx.close()

    # the page's first own data request (fetch / XHR) aborted, then a reload without the fault
    errors = []
    ctx = browser.new_context(**options)
    aborted: list[str] = []
    try:
        def abort_first(route):
            req = route.request
            if not aborted and req.resource_type in ("fetch", "xhr"):
                aborted.append(req.url[:200])
                route.abort("connectionreset")
                return
            route.continue_()
        ctx.route("**/*", abort_first)
        page = _open(ctx, url, timeout_ms, errors)
        page.wait_for_timeout(800)
        broken = _state(page)
        ctx.unroute("**/*")
        page.reload(wait_until="load", timeout=timeout_ms)
        page.wait_for_timeout(600)
        recovered = _state(page)
        if not aborted:
            out["checks"].append({"check": "interrupted", "skipped": "the page made no data request (fetch / XHR)"})
        else:
            out["checks"].append({"check": "interrupted", "aborted": aborted[0], "text_chars": len(broken["text"]),
                                  "uncaught_errors": len(errors), "recovered": not _lost(base, recovered)})
            if not (broken["text"] or "").strip():
                finding("interrupted", "blank-after-failed-request", "one failed data request left the page blank",
                        {"aborted": aborted[0]})
            if len(errors) > len(base_errors):
                finding("interrupted", "uncaught-error-failed-request", "a failed data request caused uncaught errors"
                        " (no error handling?)", {"aborted": aborted[0], "errors": errors[:3]})
            if _lost(base, recovered):
                finding("interrupted", "no-recovery", "a reload without the fault did not show the page again",
                        {"after_chars": len(recovered["text"])})
    except Exception as e:
        out["checks"].append({"check": "interrupted", "unavailable": str(e)[:160]})
    finally:
        ctx.close()
    return out


def allowed(environment: str) -> tuple[bool, str]:
    from .data_lifecycle import production_environment
    if production_environment(environment):
        return False, "network checks are never run on production"
    return True, ""


def run(browser, urls: list[str], run_dir: str | Path, *, environment: str, slow_ms: int = 1500,
        device: str = "", descriptor: dict | None = None) -> dict:
    """The checks of the given pages; network.json. Refused (and said so) on production."""
    ok, why = allowed(environment)
    result: dict = {"pages": [], "findings": [], "environment": environment, "verification": verification(device)}
    if device:
        result["device"] = device
    if not ok:
        result["skipped"] = why
    else:
        for url in urls:
            page = check_page(browser, url, slow_ms=slow_ms, device=descriptor)
            result["pages"].append(page)
            result["findings"] += page["findings"]
    from .finalization import write_text_unless_linked
    write_text_unless_linked(Path(run_dir), "network.json", json.dumps(result, indent=2))
    return result
