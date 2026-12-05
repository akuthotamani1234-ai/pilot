"""Network resilience checks of opened pages (W5): offline, slow network, an interrupted request, and recovery.

Each check opens the page in a FRESH browser context (the crawler's own session is never disturbed) and compares it
with the same page on a normal network:

  offline        the page is open, the network goes away for a moment: the page must not go blank or throw
                 uncaught errors; back online, a reload must show the page again (recovery)
  slow           every response is delayed (NETWORK_SLOW_MS): the page must still show its content (no blank page,
                 no content lost because a script gave up too early)
  interrupted    the page's first own data request (fetch / XHR) is aborted: the page must not go blank or throw;
                 a reload without the fault must show the page again (recovery)

Only GET page loads and the page's own scripts run - nothing is clicked, typed or submitted. Delays and aborts are
made inside the test browser (Playwright routing), so the website itself is never loaded harder. Never on production
(the run's environment decides), only when NETWORK_CHECKS=true.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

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


def check_page(browser, url: str, *, slow_ms: int = 1500, timeout_ms: int = 30000) -> dict:
    """The three checks of one page. {"url", "baseline", "checks": [...], "findings": [...]} - never raises."""
    out: dict = {"url": url, "checks": [], "findings": []}

    def finding(check: str, rule: str, detail: str, evidence: dict) -> None:
        out["findings"].append({"check": check, "rule": rule, "url": url, "detail": detail, "evidence": evidence})

    # the page on a normal network: what the others are compared with
    try:
        ctx = browser.new_context()
        base_errors: list[str] = []
        page = _open(ctx, url, timeout_ms, base_errors)
        base = _state(page)
        ctx.close()
    except Exception as e:
        return dict(out, unavailable=f"the page could not be opened normally: {str(e)[:160]}")
    out["baseline"] = {"text_chars": len(base["text"]), "uncaught_errors": len(base_errors)}

    # offline for a moment, then back online + reload
    errors: list[str] = []
    ctx = browser.new_context()
    try:
        page = _open(ctx, url, timeout_ms, errors)
        before_errors = len(errors)
        ctx.set_offline(True)
        page.wait_for_timeout(1200)  # (a page that polls its server notices now)
        offline = _state(page)
        new_errors = errors[before_errors:]
        ctx.set_offline(False)
        page.reload(wait_until="load", timeout=timeout_ms)
        page.wait_for_timeout(400)
        recovered = _state(page)
        out["checks"].append({"check": "offline", "text_chars_offline": len(offline["text"]),
                              "uncaught_errors_offline": len(new_errors), "recovered": not _lost(base, recovered)})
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
    ctx = browser.new_context()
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
    ctx = browser.new_context()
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


def run(browser, urls: list[str], run_dir: str | Path, *, environment: str, slow_ms: int = 1500) -> dict:
    """The checks of the given pages; network.json. Refused (and said so) on production."""
    ok, why = allowed(environment)
    result: dict = {"pages": [], "findings": [], "environment": environment}
    if not ok:
        result["skipped"] = why
    else:
        for url in urls:
            page = check_page(browser, url, slow_ms=slow_ms)
            result["pages"].append(page)
            result["findings"] += page["findings"]
    from .finalization import write_text_unless_linked
    write_text_unless_linked(Path(run_dir), "network.json", json.dumps(result, indent=2))
    return result
