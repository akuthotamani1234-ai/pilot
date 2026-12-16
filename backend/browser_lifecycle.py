"""Drain guarded browser routes before closing their pages or connections."""
import logging

log = logging.getLogger(__name__)


def close_guarded_context(context):
    """Never remove network guards from a context that may still be online."""
    diagnostics = []

    def attempt(stage, operation):
        try:
            operation()
            return True
        except Exception as exc:
            diagnostics.append({"stage": stage, "exception": type(exc).__name__})
            log.warning("Browser cleanup %s: %s", stage, type(exc).__name__)
            return False

    try:
        if attempt("offline", lambda: context.set_offline(True)):
            attempt("route_drain", lambda: context.unroute_all(behavior="wait"))
    finally:
        attempt("context_close", context.close)
    return diagnostics


def close_guarded_browser(browser):
    diagnostics = []
    try:
        for context in list(browser.contexts):
            diagnostics.extend(close_guarded_context(context))
    finally:
        browser.close()
    return diagnostics
