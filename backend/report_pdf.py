"""report.pdf from a run's report.html (W12): Chromium's own print to PDF, in a fresh headless browser.

Only the report's own folder is read: every request that is not a file inside the run folder is refused (the report
is self-contained; a link to a website is never followed), JavaScript of the page still runs so its sections render.
Chromium only - Firefox and WebKit have no print-to-PDF in Playwright. A linked (symlinked) run folder or report is
left alone, like every other file a run writes.
"""
from __future__ import annotations

from pathlib import Path

from .safety import is_link


def export(run_dir: Path, *, timeout_ms: int = 60000) -> dict:
    """{'ok': True, 'path': ..., 'bytes': n, 'refused_requests': n} or {'ok': False, 'why': ...}."""
    from .finalization import path_unless_linked
    run_dir = Path(run_dir)
    report = run_dir / "report.html"
    if is_link(run_dir) or is_link(report) or not report.is_file():
        return {"ok": False, "why": "no report.html in this run (or it is a link)"}
    out = path_unless_linked(run_dir, "report.pdf")
    if out is None:
        return {"ok": False, "why": "report.pdf is a link: left untouched"}
    root = run_dir.resolve()
    refused = []

    def gate(route):
        url = route.request.url
        if url.startswith("file://"):
            try:
                from urllib.parse import urlparse
                from urllib.request import url2pathname
                # (url2pathname: '/C:/Users/...' is C:\Users\... on Windows - Path('/C:/...') was not the run folder,
                # so the report page itself was refused there)
                target = Path(url2pathname(urlparse(url).path)).resolve()
                if target == root or root in target.parents:
                    return route.continue_()
            except (OSError, ValueError):
                pass
        if url.startswith(("data:", "about:", "blob:")):
            return route.continue_()
        refused.append(url[:200])
        return route.abort()

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context(java_script_enabled=True, offline=True)
                context.route("**/*", gate)
                page = context.new_page()
                page.goto(report.resolve().as_uri(), wait_until="load", timeout=timeout_ms)
                page.emulate_media(media="print")
                page.pdf(path=str(out), format="A4", print_background=True,
                         margin={"top": "12mm", "bottom": "12mm", "left": "10mm", "right": "10mm"})
            finally:
                browser.close()
    except Exception as error:  # (the run is finished: a missing browser only means no PDF)
        return {"ok": False, "why": f"{type(error).__name__}: {str(error).splitlines()[0][:160] if str(error) else ''}"}
    return {"ok": True, "path": str(out), "bytes": out.stat().st_size, "refused_requests": len(refused)}
