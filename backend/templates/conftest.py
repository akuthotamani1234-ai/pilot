"""Shared fixtures for the AI-generated tests (copied into every run's generated_tests/ folder).

Fixtures available to every generated test:
  page            -> the Playwright page (sync API); one shared window, cleaned before every test
  console_errors  -> list that collects browser console errors for that page
On failure, a screenshot and a Playwright trace are saved and every result is written to results.jsonl.

SANDBOX - the generated code is untrusted, so while a test runs:
  * it can't start programs, open network connections or write files outside this run's folder (Python audit hook)
  * the browser only opens the approved website; private-network and cloud-metadata addresses are always blocked
  * a fixed clock, a network fault, or a named dependency fault from this run's qx_*.json applies in the browser;
    payment, delete, and logout stay blocked
  * requests sent from the test itself (page.request) may only READ (GET / HEAD), with every redirect checked
  * each test has a time limit (QA_TEST_TIMEOUT_S)
  * the test password is never shown on screen, in results or in traces
A test that passes without running a single check (assert / expect) is reported as INCONCLUSIVE, not passed.
"""
import ctypes
import ipaddress
import json
import os
import re
import sys
import threading
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import quote, quote_plus, urljoin, urlparse

import playwright.sync_api as _pw
import pytest
from playwright._impl._sync_base import SyncBase
from playwright.sync_api import APIRequestContext, Locator, Page, sync_playwright

RESULTS_FILE = Path(os.environ.get("QA_RESULTS_FILE", "results.jsonl"))
if os.environ.get("PYTEST_XDIST_WORKER"):  # tests run in parallel: each worker writes its own file (merged later)
    RESULTS_FILE = RESULTS_FILE.with_name(f"{RESULTS_FILE.stem}.{os.environ['PYTEST_XDIST_WORKER']}{RESULTS_FILE.suffix}")
SHOT_DIR = Path(os.environ.get("QA_SCREENSHOT_DIR", "failure_screenshots"))
TRACE_DIR = Path(os.environ.get("QA_TRACE_DIR", "traces"))
RECORD_TRACES = os.environ.get("QA_TRACES", "true").lower() != "false"
HEADLESS = os.environ.get("HEADLESS", "true").lower() != "false"
SLOW_MO_MS = int(os.environ.get("SLOW_MO_MS", "0"))
NAV_TIMEOUT_MS = int(os.environ.get("QA_NAV_TIMEOUT_MS", "30000"))  # time a page may take to open
TEST_TIMEOUT_S = float(os.environ.get("QA_TEST_TIMEOUT_S", "180"))


def _is_link(path) -> bool:
    """A symbolic link or a Windows directory junction (this file runs on its own, without the backend: the same rule
    as backend/safety.py is_link - `is_symlink()` alone is False for a junction)."""
    path = Path(path)
    return path.is_symlink() or path.is_junction()


class _LinkRefused(OSError):
    """A result file became a link between the check and the open (S3): it is not written."""


def _open_no_follow(path, mode: str = "a"):
    """Open a result file for writing without ever following a link (S3, the same rule as backend/safety.py
    open_no_follow): O_NOFOLLOW where the system has it, and on every system the opened handle must still be the plain
    file the path names, with no link or junction on the way. 'w' empties the file only after these checks."""
    import errno
    import stat
    path = Path(path)
    flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if mode.startswith("a") else 0) \
        | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags, 0o666)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise _LinkRefused(f"refused: {path.name} is a link") from exc
        raise
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or _output_is_linked(path) \
                or not os.path.samestat(opened, os.stat(path, follow_symlinks=False)):
            raise _LinkRefused(f"refused: {path.name} is a link or not a plain file")
        if mode.startswith("w"):
            os.ftruncate(fd, 0)
    except BaseException:
        os.close(fd)
        raise
    return os.fdopen(fd, mode) if "b" in mode else os.fdopen(fd, mode, encoding="utf-8")


def _output_is_linked(path: Path) -> bool:
    """A result file, or a folder on the way to it, that is a link is another run's file."""
    path = Path(path)
    if _is_link(path):
        return True
    return any(_is_link(parent) for parent in path.parents)


_raw_run = Path(os.environ.get("QA_RUN_DIR") or Path(__file__).resolve().parent.parent)
RUN_DIR = _raw_run if _output_is_linked(_raw_run) else _raw_run.resolve()
ALLOWED_HOSTS = [h.strip().lower() for h in os.environ.get("QA_ALLOWED_HOSTS", "").split(",") if h.strip()]
TARGET_LOCAL = os.environ.get("QA_TARGET_LOCAL") == "1"
VIDEO_DIR = os.environ.get("QA_VIDEO_DIR", "")  # set: a video of every browser window is saved there (RECORD_VIDEO)
# the website's address: `expect(page).to_have_url('/product/7')` (an address as its links write it) means this website
# (practicesoftwaretesting.com, Nov 3, 2026: compared with '/product/7' itself, the right page failed)
BASE_URL = os.environ.get("QA_BASE_URL", "")
# watching: the browser scaled so its whole window fits the screen, at its top left (discovery.fit_window_args)
WINDOW_ARGS = [a for a in json.loads(os.environ.get("QA_WINDOW_ARGS") or "[]")
               if re.fullmatch(r"--(start-maximized|window-position=\d+,\d+|window-size=\d+,\d+)", a)]
# W1/W2: the browser and screen size of this run (backend/browsers.py resolves TEST_BROWSER / TEST_VIEWPORT). Unknown
# engines are refused at launch - never silently replaced by Chromium.
BROWSER = json.loads(os.environ.get("QA_BROWSER") or "{}") or {"name": "chromium", "engine": "chromium", "channel": ""}
VIEWPORT = json.loads(os.environ.get("QA_VIEWPORT") or "{}") or {"name": "desktop", "width": 1366, "height": 900,
                                                                 "mobile": False}
CAPTION_MS = 0  # pacing happens once per user action, outside presentation-only captions
ACTION_DELAY_MS = 0 if HEADLESS else max(0, min(SLOW_MO_MS, 3000))
EVENT_SESSION = uuid.uuid4().hex[:12]
EVENT_FILE = RUN_DIR / f"events.{EVENT_SESSION}.{os.environ.get('PYTEST_XDIST_WORKER', 'main')}.jsonl"
_EVENT_SEQUENCE = 0
if not _output_is_linked(SHOT_DIR):
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
REDACTED = "[REDACTED]"


def _secrets() -> list[str]:
    out = []
    for pw in [os.environ.get("TEST_PASSWORD", ""), *(a[1] for a in _pool_accounts())]:
        out += [pw, quote_plus(pw), quote(pw, safe=""), json.dumps(pw)[1:-1]]
    return [s for s in dict.fromkeys(out) if len(s) >= 4]


def _pool_accounts() -> list:
    """TEST_POOL_ACCOUNTS (P3): equivalent test accounts for parallel workers - user:password, comma-separated. Read
    from the environment only (never written to a file of the run)."""
    out = []
    for part in (os.environ.get("TEST_POOL_ACCOUNTS") or "").split(","):
        user, sep, pw = part.strip().partition(":")
        if sep and user.strip() and pw and (user.strip(), pw) not in out:
            out.append((user.strip(), pw))
    return out[:16]


def _redact(text):
    if not isinstance(text, str):
        return text
    for s in _secrets():
        text = text.replace(s, REDACTED)
    return text


# ------------------------------------------------------------------ sandbox: where the browser and the test may go

METADATA = {"169.254.169.254", "169.254.170.2", "100.100.100.200", "fd00:ec2::254", "metadata.google.internal",
            "metadata.goog", "metadata"}


def _private(host: str) -> bool:
    h = (host or "").lower().strip("[]")
    if h == "localhost" or h.endswith(".localhost") or h.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified


def _approved(host: str) -> bool:
    h = (host or "").lower()
    return not ALLOWED_HOSTS or any(h == a or (a.startswith("*.") and h.endswith(a[1:])) for a in ALLOWED_HOSTS)


def _blocked(url: str, navigation: bool = False) -> str | None:
    """Why the sandbox stops a request to this address (None = allowed)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https", "ws", "wss"):
        return None
    h = (p.hostname or "").lower()
    if h in METADATA:
        return "cloud metadata address"
    if _private(h) and not TARGET_LOCAL and not _approved(h):
        return "private network / this PC"
    if navigation and not _approved(h):
        return f"outside the approved website ({h})"
    return None


AD_RX = re.compile(os.environ.get("QA_AD_RX") or r"(?!x)x", re.I)  # ad / tracker networks (backend/safety.py)


def _find_repo_root() -> Path | None:
    """The copied conftest lives in the run folder; the helper stays in this repository."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "backend" / "browser_controls.py").is_file():
            return parent
    return None


def _no_clock(_controls: dict | None = None) -> str:
    return ""


def _no_block(_url: str, _controls: dict | None = None, **kwargs) -> bool:
    return False


def _load_browser_controls():
    """Read this run's controls. If the helper cannot be imported, the browser stays as it was."""
    root = _find_repo_root()
    if root is not None and str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        from backend.browser_controls import clock_script, load_controls, request_blocked, stub_response
    except ImportError:
        return {}, _no_clock, _no_block, lambda *_a, **_k: None
    loaded = load_controls(RUN_DIR)
    # A production process must not grow a clock or a fault from a stale staging file.
    if os.environ.get("QA_ENVIRONMENT", "").strip().lower() in {"production", "prod", "live"}:
        loaded = dict(loaded, stub_api=False, fixed_clock=False, network_fault=False, injected=False, service="")
    return loaded, clock_script, request_blocked, stub_response


_BROWSER_CONTROLS, _clock_script, _request_blocked, _stub_response = _load_browser_controls()
_CLOCK_SCRIPT = _clock_script(_BROWSER_CONTROLS)


def _route_fault(url: str, navigation: bool) -> str:
    """'safety' for payment, delete, and logout; 'fault' for a network or dependency failure; '' to leave it."""
    base = dict(_BROWSER_CONTROLS)
    base["start_url"] = BASE_URL
    base["navigation"] = navigation
    # Faults off: what is still blocked is payment, delete, or logout, and that must not become an allow.
    kwargs = {}
    if (getattr(Locator, "_qa_logout", False) and time.monotonic() < getattr(Locator, "_qa_logout_until", 0)
            and urlparse(url)[:2] == urlparse(BASE_URL)[:2]):
        kwargs["allow_logout"] = True
    if _request_blocked(url, dict(base, network_fault=False, injected=False, service=""), **kwargs):
        return "safety"
    if _request_blocked(url, base, **kwargs):
        return "fault"
    return ""


def _abort_controlled(route, url: str, navigation: bool) -> bool:
    """Stop a request the controls refuse. True when this handler has finished the route."""
    reason = _route_fault(url, navigation)
    if not reason:
        return False
    if reason == "fault":
        body = _stub_response(url, dict(_BROWSER_CONTROLS, start_url=BASE_URL, navigation=navigation))
        if body:
            try:
                route.fulfill(status=body["status"], content_type=body["content_type"], body=body["body"])
            except Exception:
                pass
            return True
    try:
        route.abort("blockedbyclient" if reason == "safety" else "failed")
    except Exception:
        pass  # the page was closed meanwhile
    return True


def _guard(context) -> None:
    """Browser side: abort blocked requests, and main-page navigations that leave the approved website. Ads and
    trackers are stopped too (never the website under test; pages full of ads never go quiet). A network fault or
    an injected dependency fails the matching call. Payment, delete, and logout stay refused."""
    def handle(route):
        req = route.request
        try:
            top = req.is_navigation_request() and req.frame.parent_frame is None
        except Exception:
            top = False
        try:
            host = (urlparse(req.url).hostname or "").lower()
            if (AD_RX.search(host) and not (ALLOWED_HOSTS and _approved(host))) or _blocked(req.url, navigation=top):
                route.abort("blockedbyclient")
            elif not _abort_controlled(route, req.url, top):
                route.continue_()
        except Exception:
            pass  # the page was closed meanwhile
    context.route("**/*", handle)


# requests sent by the test code itself (page.request.get ...): read-only, every redirect hop checked
_real_get = APIRequestContext.get
_real_head = APIRequestContext.head


def _checked(real):
    def call(self, url, **kwargs):
        hops, current = 0, url
        checker = globals().get("_payment_target")
        while True:
            # A direct read of checkout is refused. A redirect into checkout is not followed.
            if checker and checker(str(current or "")):
                pytest.skip("Blocked: checkout or payment is recorded and not opened again")
            why = _blocked(current)
            if why:
                raise PermissionError(f"blocked by the test sandbox: {current} ({why})")
            r = real(self, current, **dict(kwargs, max_redirects=0))
            location = r.headers.get("location")
            if r.status in (301, 302, 303, 307, 308) and location and hops < 5:
                nxt = urljoin(current, location)
                if checker and checker(nxt):
                    return r
                current, hops = nxt, hops + 1
                continue
            return r
    return call


def _read_only(*args, **kwargs):
    raise PermissionError("blocked by the test sandbox: generated tests may only read (GET / HEAD), "
                          "never send data with page.request")


if not getattr(APIRequestContext, "_qa_guarded", False):
    APIRequestContext._qa_guarded = True
    APIRequestContext.get, APIRequestContext.head = _checked(_real_get), _checked(_real_head)
    for _name in ("post", "put", "patch", "delete", "fetch"):
        setattr(APIRequestContext, _name, _read_only)


# Python side: while a test (or a test file being imported) runs, no programs, no network, no files outside the run
_SANDBOX = {"thread": None}
_PROCESS_EVENTS = ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.startfile",
                   "os.fork", "os.forkpty", "os.kill", "os.killpg", "_winapi.CreateProcess", "ctypes.dlopen",
                   "ctypes.dlsym", "ctypes.call_function", "ctypes.cdata", "_thread.start_new_thread", "os.chdir",
                   "os.chmod", "webbrowser.open", "winreg.OpenKey", "winreg.CreateKey", "winreg.SetValue")
# (environment changes are allowed: pytest itself sets PYTEST_CURRENT_TEST, and this process has no secrets to leak)
_NET_EVENTS = ("socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
               "socket.sendto", "socket.sendmsg", "http.client.connect")
_FILE_EVENTS = ("os.remove", "os.rename", "os.replace", "os.rmdir", "os.mkdir", "shutil.rmtree", "shutil.move",
                "shutil.copyfile", "os.truncate", "os.symlink", "os.link",
                "_winapi.CreateJunction")  # (Windows: a junction needs no privilege - the same rule as a link)
SENSITIVE = re.compile(r"(^|[\\/])(\.env|accounts|\.private|auth\.json|id_rsa|\.ssh|\.aws|\.git-credentials)([\\/]|$)",
                       re.I)


def _inside_run(path) -> bool:
    try:
        return Path(os.fsdecode(path)).resolve().is_relative_to(RUN_DIR)
    except (TypeError, ValueError, OSError):
        return False


def _link_escapes(path) -> bool:
    """True when a path in this run resolves outside it: a link, or .. ."""
    text = os.fsdecode(path)
    raw = Path(text)
    if not raw.is_absolute():
        raw = Path.cwd() / raw
    try:
        inside = Path(os.path.normpath(raw)).is_relative_to(RUN_DIR)
    except (TypeError, ValueError, OSError):
        inside = False
    if not inside and ".." not in Path(text).parts:
        return False
    return not _inside_run(path)


def _audit(event, args):
    if _SANDBOX["thread"] is None or threading.get_ident() != _SANDBOX["thread"]:
        return
    if event in _PROCESS_EVENTS or event in _NET_EVENTS:
        raise PermissionError(f"blocked by the test sandbox: {event}")
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        path, mode, flags = (list(args) + [None, None])[:3]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT))
        if SENSITIVE.search(os.fsdecode(path)) or (writing and not _inside_run(path)) or _link_escapes(path):
            raise PermissionError(f"blocked by the test sandbox: open {os.fsdecode(path)!r}")
    # (shutil.copyfile / shutil.rmtree report the Path objects they were given, not strings: checked the same way)
    if event in _FILE_EVENTS and args and not all(_inside_run(a) for a in args[:2]
                                                  if isinstance(a, (str, bytes, os.PathLike))):
        raise PermissionError(f"blocked by the test sandbox: {event}")


if not getattr(sys, "_qa_sandbox", False):
    sys._qa_sandbox = True
    sys.addaudithook(_audit)


class TestTimeout(BaseException):
    """The test took longer than QA_TEST_TIMEOUT_S and was stopped. (A BaseException, like Ctrl+C: the test's own
    `except Exception:` - e.g. "the page never goes idle, carry on" - can't swallow it and run on without a limit.)"""


# A test past its time limit is stopped at its NEXT BROWSER ACTION, raised right there in the test's own code. (A
# signal sent from another thread lands wherever the thread is - while the browser works, inside Playwright's event
# loop, where it is lost: the test then ran on for ever and the browser window looked stuck.)
_OVERTIME: dict = {}    # thread -> its test is past the time limit
_IN_BROWSER: dict = {}  # thread -> browser actions running right now (nested)


def _limited(real):
    def _sync(self, coro):
        me = threading.get_ident()
        if _OVERTIME.get(me):
            coro.close()
            raise TestTimeout(f"the test took longer than {TEST_TIMEOUT_S:g} s and was stopped")
        _IN_BROWSER[me] = _IN_BROWSER.get(me, 0) + 1
        try:
            return real(self, coro)
        finally:
            _IN_BROWSER[me] -= 1
    return _sync


if not getattr(SyncBase, "_qa_limited", False):
    SyncBase._qa_limited = True  # patch only once
    SyncBase._sync = _limited(SyncBase._sync)


# which test this browser is running now, and since when: the chat shows "running for 2:35 (stops at 3:00)", so a
# long test never looks like a stuck run
RUNNING_FILE = RESULTS_FILE.parent / f"running.{RESULTS_FILE.stem}.{os.environ.get('PYTEST_XDIST_WORKER', 'main')}.json"


def _running(item=None) -> None:
    """Which test this browser runs now, since when, and its steps so far (the chat shows them ticking)."""
    if _output_is_linked(RUNNING_FILE):
        return
    try:
        with _open_no_follow(RUNNING_FILE, "w") as f:
            f.write(json.dumps({"file": Path(str(item.fspath)).name, "test": item.name,
                                "since": getattr(item, "_qa_t0", time.time()), "limit_s": TEST_TIMEOUT_S,
                                "steps": getattr(item, "_qa_steps", [])[-MAX_STEPS:]} if item else {}))
    except OSError:
        pass


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    """Run the test body inside the sandbox, with a time limit."""
    me, done, lock = threading.get_ident(), threading.Event(), threading.Lock()
    item._qa_checks, item._qa_steps, item._qa_t0, item._qa_checked = 0, [], time.time(), []
    _CURRENT["item"] = item
    _running(item)

    def watchdog():
        if done.wait(TEST_TIMEOUT_S):
            return
        _OVERTIME[me] = True  # its next browser action raises TestTimeout
        if done.wait(5):
            return
        while True:  # no browser action for a while (a loop in plain Python): raise it inside the test's thread -
            with lock:  # only while it is not inside a browser action, again every 5 s until the test has stopped
                if done.is_set():
                    return
                if not _IN_BROWSER.get(me):
                    ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(me), ctypes.py_object(TestTimeout))
            if done.wait(5):
                return
    threading.Thread(target=watchdog, daemon=True).start()  # (started before the sandbox is switched on)
    _SANDBOX["thread"] = me
    try:
        yield
    finally:
        _SANDBOX["thread"] = None
        with lock:
            done.set()
            _OVERTIME.pop(me, None)  # (the clean-up after the test may use the browser again)
        _running(None)


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    """Importing a generated test file runs its top-level code: in the sandbox too."""
    if isinstance(collector, pytest.Module):
        _SANDBOX["thread"] = threading.get_ident()
        try:
            yield
        finally:
            _SANDBOX["thread"] = None
    else:
        yield


# ------------------------------------------------------------------ "passed" needs at least one real check

_CURRENT: dict = {"item": None}


def _qa_record_check(text) -> None:
    """A check that PASSED, with the text it compared (for the required-result guard below)."""
    item = _CURRENT["item"]
    if item is not None and text:
        item._qa_checked = getattr(item, "_qa_checked", []) + [str(text)[:2000]]


def _assertion_evidence(item, line, comparison):
    page = getattr(item, "_qa_page", None)
    parsed = urlparse(page.url) if page and not page.is_closed() else None
    url = parsed._replace(query="", fragment="").geturl() if parsed else ""
    evidence = item.__dict__.setdefault("_qa_assertion_evidence", [])
    if len(evidence) < 250:
        evidence.append({"line": line, "comparison": _redact(str(comparison))[:180], "url": _redact(url),
                         "action_count": len(getattr(item, "_qa_steps", []))})


def _observed_read(method):
    """Record where generated code read its inputs. Never retain the field value."""
    def read(locator, *args, **kwargs):
        value = method(locator, *args, **kwargs)
        item = _CURRENT["item"]
        if item is not None and getattr(item, "_qa_jira_actions", False):
            caller = sys._getframe(1)
            if Path(caller.f_code.co_filename) == Path(str(item.path)):
                receipts = item.__dict__.setdefault("_qa_dom_reads", [])
                if len(receipts) < 500:
                    url = urlparse(locator.page.url)._replace(query="", fragment="").geturl()
                    receipts.append({"line": caller.f_lineno, "method": method.__name__,
                                     "url": _redact(url), "selector": _redact(str(getattr(locator._impl_obj, "_selector", "")))[:240]})
        return value
    return read


class _RecordingAssertions:
    """expect(x): each assertion method that returns without failing records the values it compared."""

    def __init__(self, real):
        self._real = real

    def __getattr__(self, name):
        attr = getattr(self._real, name)
        if not callable(attr) or name.startswith("_"):
            return attr

        def call(*args, **kwargs):
            caller = sys._getframe(1)
            try:
                out = attr(*args, **kwargs)
            except AssertionError:
                item = _CURRENT["item"]
                if item is not None and Path(caller.f_code.co_filename) == Path(str(item.path)):
                    item.__dict__.setdefault("_qa_failed_assertion_lines", []).append(caller.f_lineno)
                raise
            item = _CURRENT["item"]
            if item is not None and Path(caller.f_code.co_filename) == Path(str(item.path)):
                _assertion_evidence(item, caller.f_lineno, name + " " + str(args))
            for v in list(args) + list(kwargs.values()):
                for one in (v if isinstance(v, (list, tuple)) else [v]):
                    _qa_record_check(getattr(one, "pattern", one) if not isinstance(one, (int, float)) else "")
            return out
        return call


class _CountingExpect:
    """Playwright's expect(...), counting every check (expect.set_options etc. still work)."""

    def __init__(self, real):
        self._real = real

    def __call__(self, *args, **kwargs):
        if _CURRENT["item"] is not None:
            _CURRENT["item"]._qa_checks = getattr(_CURRENT["item"], "_qa_checks", 0) + 1
        return _RecordingAssertions(self._real(*args, **kwargs))

    def __getattr__(self, name):
        return getattr(self._real, name)


if not getattr(_pw, "_qa_counting", False):  # (test files import expect AFTER this file: they get this one)
    _pw._qa_counting = True
    _pw.expect = _CountingExpect(_pw.expect)

# A website whose addresses are '#/' routes (AngularJS): its home page IS 'https://site.com/#/' - a test expecting
# 'https://site.com/' saw the right page and failed (advantageonlineshopping.com, Nov 3, 2026: 4 AI journeys). Only an
# EMPTY route ('#', '#/') is the same page; '#/product/3' stays another page.
EMPTY_ROUTE = re.compile(r"/?#/?$")


def _empty_route_matches(assertions, want) -> bool:
    try:
        page = assertions._impl_obj._actual_page
        url, base = page.url, page.context._base_url or ""
    except Exception:
        return False
    if not EMPTY_ROUTE.search(url):
        return False
    here = EMPTY_ROUTE.sub("/", url)
    if isinstance(want, re.Pattern):
        return bool(want.search(here) or want.search(here.rstrip("/")))
    return isinstance(want, str) and urljoin(base or here, want).rstrip("/") == here.rstrip("/")


def _same_page_url(real):
    def to_have_url(self, url_or_reg_exp, *args, **kwargs):
        try:
            return real(self, url_or_reg_exp, *args, **kwargs)
        except AssertionError:
            if not _empty_route_matches(self, url_or_reg_exp):
                raise
    return to_have_url


if not getattr(_pw.PageAssertions, "_qa_routes", False):
    _pw.PageAssertions._qa_routes = True
    _pw.PageAssertions.to_have_url = _same_page_url(_pw.PageAssertions.to_have_url)


def pytest_assertion_pass(item, lineno, orig, expl):
    item._qa_checks = getattr(item, "_qa_checks", 0) + 1
    current, checked = globals().get("_CURRENT"), globals().get("_qa_record_check")  # (tests may copy this hook alone)
    if current is not None and checked is not None and current["item"] is item:
        checked(f"{orig}\n{expl}")
        if "_assertion_evidence" in globals() and Path(str(item.path)).name == "test_flows_ai.py":
            _assertion_evidence(item, lineno, orig)
    _step(f"Check: {re.sub(r'\s+', ' ', orig)[:90]}", True)


# ------------------------------------------------------------------ the steps of the running test, live
# Every browser action of a test is a step in plain words ("Open /catalog", "Click 'Add to cart'", "Type 'Tomato' into
# 'Search'"), and so is every check that passed and every `_step_ok()` line - with ✓ / ✗ and the time. They are written
# to running.*.json while the test runs (the chat shows them ticking) and kept with the result (results.jsonl).
MAX_STEPS = 60
STEP_NAME_JS = """e => {
  const labels = e.labels ? [...e.labels] : [];
  const l = labels.find(l => l.parentElement === e.parentElement) || labels[0];
  const adjacent = e.previousElementSibling?.tagName === 'LABEL' ? e.previousElementSibling.innerText : '';
  const t = (adjacent || l?.innerText || e.innerText || e.getAttribute('aria-label') || e.getAttribute('placeholder')
  || e.getAttribute('title') || e.getAttribute('name') || '').trim().split('\\n')[0];
  const r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
  const point = window === window.top && r.width && r.height && x >= 0 && y >= 0 &&
    x <= innerWidth && y <= innerHeight ? [Math.round(x * 100 / innerWidth), Math.round(y * 100 / innerHeight)] : null;
  return {name: t ? t.slice(0, 50) : e.tagName.toLowerCase(), point}; }"""


def _step(text: str, ok=None) -> None:
    item = _CURRENT["item"]
    if item is None:
        return
    steps = item.__dict__.setdefault("_qa_steps", [])
    _event(text, "failed" if ok is False else "completed" if ok else "info")
    if len(steps) >= MAX_STEPS:
        del steps[0]  # the durable event file retains the complete history
    steps.append({"text": _redact(text)[:140], "ok": ok, "t": round(time.time() - getattr(item, "_qa_t0", time.time()), 1)})
    _running(item)


pytest.qa_step = _step  # (a journey's own verified steps - `_step_ok()` in the generated tests - tick live too)


def _event(text, status, **details):
    global _EVENT_SEQUENCE
    if _output_is_linked(EVENT_FILE):
        return
    item = _CURRENT["item"]
    if item is None:
        return
    _EVENT_SEQUENCE += 1
    page = getattr(item, '_qa_page', None)
    value = {"id": f"{EVENT_SESSION}:{_EVENT_SEQUENCE}", "timestamp": time.time(),
             "worker": os.environ.get("PYTEST_XDIST_WORKER", "main"), "test": item.name,
             "url": _redact(page.url) if page is not None and not page.is_closed() else "",
             "nodeid": item.nodeid, "status": status, "text": _redact(text)[:500],
             "elapsed": round(time.time() - getattr(item, "_qa_t0", time.time()), 2), **details}
    try:
        with _open_no_follow(EVENT_FILE) as stream:
            stream.write(_redact(json.dumps(value)) + "\n")
    except OSError as exc:
        print(f"[qa-note] Live event could not be saved: {type(exc).__name__}")


LIVE_DIR = RUN_DIR / "live"
LIVE_FRAMES = os.environ.get("QA_LIVE_FRAMES", "true").lower() != "false"
_LIVE = {"t": 0.0, "n": 0}
_LIVE_NAME = re.sub(r"[^a-z0-9-]", "", os.environ.get("PYTEST_XDIST_WORKER", "main").lower()) or "main"


def _live_frame(page, force=False):
    """The dashboard's live screen: this worker's visible page as a small JPEG, taken right before the action
    (so the cursor drawn at the event's point sits on the element acted on). Only the newest one is kept."""
    if not LIVE_FRAMES or page is None:
        return None
    now = time.time()
    if not force and now - _LIVE["t"] < 0.35:
        return None
    _LIVE["t"] = now
    try:
        if page.is_closed() or _output_is_linked(LIVE_DIR):
            return None
        LIVE_DIR.mkdir(exist_ok=True)
        data = page.screenshot(type="jpeg", quality=50, timeout=2000, animations="disabled", caret="initial")
        tmp = LIVE_DIR / f".{_LIVE_NAME}.{uuid.uuid4().hex[:8]}.tmp"
        with _open_no_follow(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, LIVE_DIR / f"{_LIVE_NAME}.jpg")
    except Exception:
        return None
    _LIVE["n"] += 1
    return _LIVE["n"]


def _pace(page):
    if ACTION_DELAY_MS:
        page.wait_for_timeout(ACTION_DELAY_MS)


def _action_target(loc):
    try:
        return loc.first.evaluate(STEP_NAME_JS, timeout=1000)
    except Exception:
        name = re.sub(r"^.*?(text=|has-text\()", "", str(getattr(loc, "_selector", "")))[:50] or "an element"
        return {"name": name, "point": None}


def _named(loc) -> str:
    return _action_target(loc)["name"]


ACTION_WORDS = {"click": "Click", "dblclick": "Double-click", "tap": "Tap", "check": "Tick", "uncheck": "Untick",
                "hover": "Point at", "fill": "Type", "type": "Type", "press": "Press", "select_option": "Choose",
                "set_input_files": "Upload into"}


def _stepped(method, verb):
    def wrapper(self, *args, **kwargs):
        if _CURRENT["item"] is None:
            return method(self, *args, **kwargs)
        target = _action_target(self)
        name = target["name"]
        what = (f"{verb} '{_shown_value(self, args[0])[:40]}' into '{name}'" if verb == "Type" and args else
                f"Press {args[0]} in '{name}'" if verb == "Press" and args else
                f"Choose '{str(args[0])[:40]}' in '{name}'" if verb == "Choose" and args else f"{verb} '{name}'")
        frame = _live_frame(self.page, force=bool(target["point"])) if target["point"] else None
        _event(what, "running", selector=_redact(str(getattr(self, "_selector", "")))[:300], point=target["point"],
               frame=frame)
        try:
            _pace(self.page)
            out = method(self, *args, **kwargs)
        except Exception:
            _step(what, False)
            raise
        _step(what, True)
        return out
    return wrapper


def _goto_stepped(method):
    def wrapper(self, url, *args, **kwargs):
        if _CURRENT["item"] is None:
            return method(self, url, *args, **kwargs)
        shown = urlparse(str(url)).path or "/"
        _event(f"Open {shown}", "running")
        try:
            _pace(self)
            out = method(self, url, *args, **kwargs)
        except Exception:
            _step(f"Open {shown}", False)
            raise
        if not str(url).startswith("about:"):
            _step(f"Open {shown}", True)
            _live_frame(self)
        return out
    return wrapper


# ------------------------------------------------------------------ opening pages
# page.goto() waits for "load" by default: EVERY picture, map, video and chat widget. Busy sites (and 4 browsers
# testing at once) often need more than the 10 s action timeout for that, which made tests fail although the page
# was fine. Like the crawler: wait for the page's own content, with enough time, then give the rest a moment.

# A cookie / consent banner over the page is closed with the LEAST consent it offers (reject / only necessary, then
# close / got it / OK, accept only when it is the only choice) - never another popup. (the same script as
# backend/observe.py CLOSE_CONSENT_JS)
CLOSE_CONSENT_JS = r"""() => {
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
                     return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const onTop = e => { for (let a = e; a && a !== document.body; a = a.parentElement) {
    if (['fixed', 'sticky'].includes(getComputedStyle(a).position) || a.matches('dialog, [role=dialog], [role=alertdialog]'))
      return true; } return false; };
  const banners = [...document.querySelectorAll('div, section, aside, footer, form, dialog, [role=dialog], [role=alertdialog], [role=region]')]
    .filter(e => vis(e) && /cookie|consent|gdpr/i.test((e.innerText || '').slice(0, 800)) && (e.innerText || '').length < 1500 && onTop(e))
    .sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
  if (!banners.length) return '';
  const name = b => (b.innerText || b.value || b.getAttribute('aria-label') || b.getAttribute('title') || '').trim();
  const buttons = [...banners[0].querySelectorAll('button, [role=button], a, input[type=button], input[type=submit]')].filter(vis);
  for (const rx of [/^(reject|decline|deny|refuse)\b|necessary only|only necessary|essential only|only essential/i,
                    /^(close|dismiss|×|✕|x|no,? thanks|not now|got it|ok|okay|understood)$/i,
                    /^(i )?(accept|agree|allow)\b/i]) {
    const b = buttons.find(x => rx.test(name(x)));
    if (b) { b.click(); return name(b) || 'close'; }
  }
  return '';
}"""


SHOWS_JS = "() => !!document.body && document.body.innerText.trim().length > 0"

# ------------------------------------------------------------------ the website stops answering
# advantageonlineshopping.com, Nov 3, 2026: the website went down in the middle of the tests (for everyone) - every
# later test waited for it and FAILED: 138 'failures', and the retries would have waited for all of them again. A page
# the website does not answer AT ALL says nothing about the page: that test is NOT RUN. After DOWN_AFTER pages in a row
# did not open, the website is asked again at most every DOWN_PROBE_S: while it is still down the next tests are not
# run at all (no waiting); when it answers again, they run again.
UNREACHABLE = re.compile(r"net::ERR_(CONNECTION_(TIMED_OUT|REFUSED|RESET|CLOSED|FAILED|ABORTED)|TIMED_OUT|"
                         r"NAME_NOT_RESOLVED|ADDRESS_UNREACHABLE|INTERNET_DISCONNECTED|NETWORK_CHANGED|EMPTY_RESPONSE|"
                         r"SOCKET_NOT_CONNECTED)")
DOWN_AFTER, DOWN_PROBE_S = 3, 30
_DOWN = {"row": 0, "since": "", "why": "", "probed": 0.0, "up": True}
NOT_RUN_DOWN = "Not run: the website did not answer ({why}) - it was down or unreachable from this computer since {since}"


def _the_website(url) -> bool:
    host = urlparse(str(url)).hostname
    return not host or not ALLOWED_HOSTS or _approved(host.lower())  # (a relative address is this website)


def _did_not_open(url, e: Exception) -> None:
    """A page of the website did not open: counted. It did not answer at all: the running test is NOT RUN."""
    if not _the_website(url):
        return
    _DOWN["row"] += 1
    hit = UNREACHABLE.search(str(e))
    if hit:
        _DOWN["since"], _DOWN["why"] = _DOWN["since"] or time.strftime("%H:%M"), hit.group(0)
        if _CURRENT["item"] is not None:
            pytest.skip(NOT_RUN_DOWN.format(why=hit.group(0), since=_DOWN["since"]))


def _website_answers(context) -> bool:
    """After DOWN_AFTER pages in a row did not open: does the website answer at all? (asked at most every
    DOWN_PROBE_S - meanwhile the last answer counts)"""
    if _DOWN["row"] < DOWN_AFTER or not BASE_URL:
        return True
    if time.monotonic() - _DOWN["probed"] >= DOWN_PROBE_S:
        _DOWN["probed"] = time.monotonic()
        try:
            context.request.get(BASE_URL, timeout=10000, fail_on_status_code=False)
            _DOWN.update(row=0, since="", up=True)
        except Exception as e:
            hit = UNREACHABLE.search(str(e))
            _DOWN["up"] = False
            _DOWN["since"] = _DOWN["since"] or time.strftime("%H:%M")
            _DOWN["why"] = hit.group(0) if hit else (_DOWN["why"] or "no answer in 10 s")
    return _DOWN["up"]


def _patched_goto(real):
    def goto(self, url, **kwargs):
        try:
            return _open(self, url, kwargs)
        except _pw.Error as e:
            # The browser cancelled the load while the website was still moving. Once more,
            # as the crawl does. A second cancellation is a page that did not open.
            if not re.search(r"net::ERR_ABORTED|NS_BINDING_ABORTED|interrupted by another navigation", str(e)):
                _did_not_open(url, e)
                raise
            try:
                return _open(self, url, kwargs)
            except _pw.Error as again:
                _did_not_open(url, again)
                raise

    def _open(self, url, kwargs):
        # Checkout is recorded by the crawl. A later test must not open it again.
        # Cart routes stay open. The check lives in this file, so a helper that only
        # calls page.goto still stops.
        def _meta_refresh_target(probe, current):
            headers = getattr(probe, "headers", None) or {}
            header = headers.get("refresh") or headers.get("Refresh") or ""
            if header:
                import re as _re
                from urllib.parse import urljoin as _join
                delay = _re.match(r"\s*(\d+)", str(header))
                if not (delay and int(delay.group(1)) > 1):
                    target = _re.search(r"""url\s*=\s*['"]?([^'";>\s]+)""", str(header), _re.I)
                    if target:
                        return _join(current, target.group(1).strip())
            text = getattr(probe, "text", None)
            try:
                raw = text() if callable(text) else (text or "")
            except Exception:
                return ""
            raw = raw[:8000].decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)[:8000]
            if "refresh" not in raw.lower():
                return ""
            import re as _re
            from urllib.parse import urljoin as _join
            for attrs in _re.findall(r"<meta\b([^>]*)>", raw, _re.I):
                if not _re.search(r"""http-equiv\s*=\s*['"]?\s*refresh\b""", attrs, _re.I):
                    continue
                found = _re.search(r"""content\s*=\s*(?:(['"])(.*?)\1|([^\s>]+))""", attrs, _re.I)
                if not found:
                    continue
                value = found.group(2) if found.group(2) is not None else (found.group(3) or "")
                delay = _re.match(r"\s*(\d+)", value)
                if delay and int(delay.group(1)) > 1:
                    continue
                target = _re.search(r"""url\s*=\s*['"]?([^'";>\s]+)""", value, _re.I)
                if target:
                    return _join(current, target.group(1).strip())
            return ""

        checker = globals().get("_payment_target")
        if checker and checker(str(url or "")):
            pytest.skip("Blocked: checkout or payment is recorded and not opened again")
        # A cart address stays open. A redirect from it into checkout is not loaded.
        request = getattr(getattr(self, "request", None), "get", None)
        if checker and request is not None:
            from urllib.parse import urljoin as _join
            current = str(url or "")
            for _hop in range(5):
                try:
                    probe = request(current, max_redirects=0, timeout=10000)
                except Exception:
                    break
                if getattr(probe, "status", None) not in (301, 302, 303, 307, 308):
                    nxt = _meta_refresh_target(probe, current)
                    if not nxt or nxt == current:
                        break
                    if checker(nxt):
                        pytest.skip("Blocked: checkout or payment is recorded and not opened again")
                    current = nxt
                    continue
                headers = getattr(probe, "headers", None) or {}
                location = headers.get("location") or headers.get("Location") or ""
                if not location:
                    break
                nxt = _join(current, location)
                if checker(nxt):
                    pytest.skip("Blocked: checkout or payment is recorded and not opened again")
                current = nxt
            else:
                pytest.skip("Blocked: checkout or payment is recorded and not opened again")
        kwargs.setdefault("wait_until", "domcontentloaded")
        kwargs.setdefault("timeout", NAV_TIMEOUT_MS)
        if kwargs["wait_until"] != "domcontentloaded" or not kwargs["timeout"]:
            response = real(self, url, **kwargs)
        else:  # the server's answer first, then the page's own content
            t0 = time.monotonic()
            response = real(self, url, **dict(kwargs, wait_until="commit"))
            try:
                self.wait_for_load_state("domcontentloaded",
                                         timeout=max(1000, kwargs["timeout"] - (time.monotonic() - t0) * 1000))
            except _pw.TimeoutError:
                # the page shows, but a file the busy server never sends keeps it 'loading': a person uses it as it
                # is - only a page with nothing on it did not open (the crawler does the same)
                try:
                    shows = self.evaluate(SHOWS_JS)
                except Exception:
                    shows = False
                if not shows:
                    raise
        if _the_website(url) and not str(url).startswith("about:"):
            _DOWN.update(row=0, since="", up=True)  # (it answers)
        try:
            self.wait_for_load_state("load", timeout=5000)
        except Exception:
            pass  # pictures / maps still loading: the page itself is there
        try:
            if self.evaluate(CLOSE_CONSENT_JS):
                self.wait_for_timeout(400)
        except Exception:
            pass  # (the page moved on meanwhile)
        return response
    return goto


if not getattr(Page, "_qa_goto", False):
    Page._qa_goto = True  # patch only once (pytest may import this file more than once)
    Page.goto = _patched_goto(Page.goto)


# ------------------------------------------------------------------ live captions
# When the browser is visible, show WHAT the test is doing: a red bar at the top of the page
# ("Typing 'not-an-email' into #email") and a red outline around the element being used.
# A password is never shown: typing into a password box (or typing the test password) shows dots.
# The bar's words are CSS content (::after), never text of the page: a test that compares the page's text before and
# after an action must not see the caption change (a practice shop, watched: 'Pressing Enter' changed the
# text, so the search looked done and its button was never clicked - a false 'search still shows 34 items').

CAPTION_JS = """(el, msg) => {
  el.scrollIntoView({block: 'center'});
  el.style.outline = '3px solid #c62828';
  el.style.outlineOffset = '2px';
  let bar = document.getElementById('__qa_caption');
  if (!bar) {
    bar = document.createElement('div'); bar.id = '__qa_caption'; bar.setAttribute('aria-hidden', 'true');
    document.body.appendChild(bar);
    const css = document.createElement('style');
    css.textContent = '#__qa_caption::after { content: attr(data-qa-caption); }';
    (document.head || document.documentElement).appendChild(css);
  }
  bar.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;background:#c62828;color:#fff;' +
                      'font:bold 16px system-ui,sans-serif;padding:8px 12px;text-align:center;pointer-events:none';
  bar.setAttribute('data-qa-caption', msg);
}"""
# The running test's name is kept on the Locator class, so it is shared even if pytest
# imports this conftest more than once.
Locator._qa_test_name = ""


def _describe(loc) -> str:
    name = _named(loc)
    if name:
        return name
    m = re.search(r"selector='(.*)'", str(loc))
    return m.group(1) if m else "element"


def _shown_value(loc, value) -> str:
    """What the caption may show of a typed value: dots for a password."""
    value = str(value)
    if value and value in _secrets():
        return "••••••"
    try:
        if loc.first.get_attribute("type", timeout=500) == "password":
            return "••••••"
    except Exception:
        pass
    return value


def _caption(loc, text: str) -> None:
    """Show the red bar + outline, then pause so a person can read it."""
    try:
        loc.first.evaluate(CAPTION_JS, f"{Locator._qa_test_name}  |  {text}", timeout=3000)
        loc.page.wait_for_timeout(CAPTION_MS)  # long enough to read, bounded so big websites still finish
    except Exception:
        pass  # caption is only a visual aid - never let it break a test


def _with_caption(method, describe):
    def wrapper(self, *args, **kwargs):
        _caption(self, describe(self, *args))
        return method(self, *args, **kwargs)
    return wrapper


if not HEADLESS and not getattr(Locator, "_qa_captions", False):
    Locator._qa_captions = True   # patch only once
    for name, describe in {
        "fill":          lambda l, value="", *a: f"Typing '{_shown_value(l, value)}' into {_describe(l)}",
        "type":          lambda l, value="", *a: f"Typing '{_shown_value(l, value)}' into {_describe(l)}",
        "press":         lambda l, key="", *a: f"Pressing {key} in {_describe(l)}",
        "click":         lambda l, *a: f"Clicking {_describe(l)}",
        "check":         lambda l, *a: f"Ticking {_describe(l)}",
        "uncheck":       lambda l, *a: f"Unticking {_describe(l)}",
        "select_option": lambda l, value=None, *a: f"Choosing {value} in {_describe(l)}",
    }.items():
        setattr(Locator, name, _with_caption(getattr(Locator, name), describe))

        # page.fill("#email", "x") style calls -> show the caption on page.locator("#email")
        def _page_wrapper(method, describe=describe):
            def wrapper(self, selector, *args, **kwargs):
                loc = self.locator(selector)
                _caption(loc, describe(loc, *args))
                return method(self, selector, *args, **kwargs)
            return wrapper
        if name != "type":
            setattr(Page, name, _page_wrapper(getattr(Page, name)))


# No generated test may click a protected action: it could pay, order, delete, send or log out. The same rule as the
# explorer (backend/actions.py, passed in by the executor): what the control SAYS decides first ("Search" with
# id="search-submit" only searches). Always allowed: the login button of a login form. A built-in test may mark ONE
# planned click as approved (an empty form sent to check it is refused, on a test environment; removing the cart line
# it added itself) - code the AI wrote can't: in its files the guard is strict.
AI_FILES = {"test_flows_ai.py"}
ORDER_FILES = {"test_order_journey.py"}  # the engine's own checkout / order journey (backend/order_journey.py)
PROTECTED_RX = re.compile(os.environ.get("QA_PROTECTED_RX") or
                          r"delete|remove|\btrash|log ?out|sign ?out|\bpay\b(?![\s_-]*grades?\b)|payment|\bbuy\b|"
                          r"purchase|check ?out|place (your )?order", re.I)
TEST_ACCOUNT_RX = re.compile(os.environ.get("QA_TEST_ACCOUNT_RX") or r"add to (cart|basket|bag|trolley)|wish ?list", re.I)
SAFE_TEXT_RX = re.compile(os.environ.get("QA_SAFE_TEXT_RX") or r"^\s*(search|log ?in|sign ?in)\s*$", re.I)
UNSAFE_LINK_RX = re.compile(os.environ.get("QA_UNSAFE_LINK_RX") or
                            r"logout|log-out|signout|sign-out|delete|remove|unsubscribe|deactivate|cancel-account", re.I)
# Same pay-grade exclusion as backend/actions.py - admin "Pay Grades" nav is not a payment submit.
MONEY_RX = re.compile(r"check ?out|\bbuy\b|place (your )?order|\bpay\b(?![\s_-]*grades?\b)", re.I)
# words that only SEND something when a button / form does it - a link with them only opens a page ('View post')
WRITE_RX = re.compile(os.environ.get("QA_WRITE_RX") or
                      r"\bsend\b|\bpost\b|publish|\bshare\b|\binvite\b|\bsave\b|submit|\bupdate\b|\bsubscribe\b", re.I)
# [shown text, aria-label, title, link address, its icon] - a button without words is judged by its icon ('bi-trash')
CONTROL_TEXT_JS = """(e, strict) => { if (!strict && e.getAttribute('data-qa-approved')) return null;
  const f = e.closest('form'), said = (e.innerText || e.value || '').trim();
  if (f && f.querySelectorAll('input[type=password]').length === 1 && !/regist|sign ?up|create|join/i.test(said)) return null;
  const box = /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName) && !/^(button|submit|reset|image)$/i.test(e.type || '');
  const i = said ? null : e.querySelector('i, svg, img, [class*=icon]');
  const icon = i ? [i.getAttribute('class'), i.getAttribute('data-icon'), i.getAttribute('aria-label'),
                    i.getAttribute('alt')].filter(Boolean).join(' ').replace(/[-_]+/g, ' ') : '';
  const action = e.getAttribute('formaction') || (f ? (f.getAttribute('action') || '') : '');
  const clicked = (e.getAttribute('onclick') || '').slice(0, 240);
  return [box ? '' : said, e.getAttribute('aria-label') || '', e.getAttribute('title') || '', e.getAttribute('href') || '',
          icon, e.tagName.toLowerCase(), e.getAttribute('role') || '', f ? 'in_form' : '', action, clicked].map(s => s.trim().slice(0, 180)); }"""


# The checkout of a shop, for the tests written from the owner's / Jira test cases (AI_FILES): "form" (the default) =
# the cart -> checkout pages and their forms may be used, but the step that places the order or pays is never clicked;
# "demo" = a demo shop the owner confirmed for this run (staging + test payments): the demo order may be finished too.
# Payment providers / payment pages, deleting and logging out stay protected in every mode; built-in tests unchanged.
CHECKOUT_FLOW = (os.environ.get("QA_CHECKOUT_FLOW") or "form").lower()
# "sandbox": as "demo", and the declared provider's sandbox pages may be opened (QA_SANDBOX_HOSTS); a payment page of
# any other host (a live provider) stays protected
SANDBOX_HOSTS = {h for h in (os.environ.get("QA_SANDBOX_HOSTS") or "").split(",") if h}
CHECKOUT_WORDS = re.compile(r"(?:proceed to |go to |continue to )?check[\s-]?out", re.I)
# the button that places the order / pays (on a checkout page: 'Finish', 'Place order', 'Confirm order', 'Pay now')
ORDER_SUBMIT = re.compile(r"^\s*(?:finish|complete|confirm|submit|place|pay|buy)\b(?:\s+(?:my |the |your )?"
                          r"(?:order|purchase|payment|now|checkout))?\s*[.!]?\s*$|place (?:my |the |your )?order|"
                          r"complete (?:the )?(?:order|purchase)|confirm (?:the )?(?:order|purchase|payment)|"
                          r"\bpay\b|\bbuy now\b", re.I)


def _checkout_open() -> str:
    """'' = checkout is protected here; 'form' / 'demo' / 'sandbox' = this test may use the checkout (CHECKOUT_FLOW):
    the owner's / Jira tests (AI_FILES) and the engine's own order journey (ORDER_FILES)."""
    return CHECKOUT_FLOW if CHECKOUT_FLOW in ("form", "demo", "sandbox") and (
        getattr(Locator, "_qa_strict", False) or getattr(Locator, "_qa_checkout", False)) else ""


# The orders THIS test placed (the order journey registers the number its confirmation showed). Only for one of them,
# and only when this run may place test orders (demo / sandbox), 'Cancel order' / 'Request return' may be pressed -
# every other cancel / return / delete stays protected.
OWN_ORDER_CTL = re.compile(r"\s*(cancel( this| my| the)? order|request (a )?return|return (this |my |the )?(items?|order)|"
                           r"start (a )?return)\s*", re.I)


def _qa_own_order(order_id: str) -> None:
    current = globals().get("_CURRENT")
    item = current.get("item") if current else None
    if item is not None and order_id:
        item.__dict__.setdefault("_qa_own_orders", set()).add(str(order_id))


pytest.qa_own_order = _qa_own_order


def _qa_evidence_shot(page, label: str) -> None:
    """C4: a screenshot a generated test keeps as the evidence of a step ('before' / 'after' a drag): saved in this
    run's screenshot folder (never through a link), named after the test, and listed in its result ('[qa-evidence]')."""
    try:
        if _output_is_linked(SHOT_DIR):
            return
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        test = (os.environ.get("PYTEST_CURRENT_TEST") or "test").split(" ")[0].split("::")[-1]
        path = SHOT_DIR / (re.sub(r"[^\w.-]+", "_", test)[:80] + "_" + re.sub(r"\W+", "_", str(label))[:20] + ".png")
        if _is_link(path):
            return
        page.screenshot(path=str(path))
        print(f"[qa-evidence] {label}: {path.name}")
    except Exception as e:
        print(f"[qa-note] the {label} screenshot could not be saved ({type(e).__name__})")


pytest.qa_evidence_shot = _qa_evidence_shot


def _qa_order_settings() -> dict:
    """What the order journey may do in this run (it reads no environment itself): the checkout mode, the declared
    sandbox's official test cards (only in demo / sandbox mode), the owner's test coupon and declared tax rule."""
    paying = CHECKOUT_FLOW in ("demo", "sandbox")
    try:
        kinds = json.loads(os.environ.get("QA_SANDBOX_CARD_KINDS") or "{}") if paying else {}
    except ValueError:
        kinds = {}
    try:  # (R8: the owner's declared promotion rules - a dict, else nothing; never guessed)
        promo = json.loads(os.environ.get("QA_PROMO_RULES") or "{}")
    except ValueError:
        promo = {}
    try:  # (C6-C9: the shop's declared rules - return restocking, maximum quantity, comparison limit, COD limits)
        shop = json.loads(os.environ.get("QA_SHOP_RULES") or "{}")
    except ValueError:
        shop = {}
    user = os.environ.get("TEST_USERNAME") or ""
    return {"mode": CHECKOUT_FLOW, "cards": sorted(SANDBOX_CARDS) if paying else [], "card_kinds": kinds,
            "coupon": os.environ.get("QA_TEST_COUPON") or "", "tax_rate": os.environ.get("QA_TAX_RATE") or "",
            "tax_on_shipping": os.environ.get("QA_TAX_ON_SHIPPING") == "1", "user": user if "@" in user else "",
            # (replays the placed order once: only where test orders may be placed)
            "duplicate_submit": paying and os.environ.get("QA_DUPLICATE_SUBMIT") == "1",
            # (W8: one more test order for a partial return and an exchange - only where test orders may be placed)
            "after_sales": paying and os.environ.get("QA_AFTER_SALES") == "1",
            # (R4 / R5: a test order for the stock after an order / a cash-on-delivery order - only where allowed)
            "stock_order": paying and os.environ.get("QA_STOCK_ORDER") == "1",
            "cod_orders": paying and os.environ.get("QA_COD_ORDERS") == "1",
            "promo_rules": promo if isinstance(promo, dict) else {},
            "shop_rules": shop if isinstance(shop, dict) else {}}


pytest.qa_order_settings = _qa_order_settings


def _qa_fresh_signed_in(page):
    """A NEW browser window (no cookies, no storage) signed in as the test account with the crawler's login form: what
    the account saved must be kept by the website, not only by this browser. None when no login is recorded or the
    sign-in did not work. The caller closes it (fresh.context.close())."""
    if not LOGIN:
        return None
    opts = {k: v for k, v in _context_options("guest").items() if not k.startswith("record_video")}
    ctx = page.context.browser.new_context(**opts)
    ctx.set_default_timeout(10000)
    _guard(ctx)
    ctx.add_init_script(DIALOG_JS)
    tab = ctx.new_page()
    if not _sign_in_again(ctx, isolated_page=tab):
        ctx.close()
        return None
    return tab


pytest.qa_fresh_signed_in = _qa_fresh_signed_in


def _qa_fresh_visitor(page):
    """A NEW browser window (no cookies, no storage) that never signed in - its own cart. The caller closes it."""
    opts = {k: v for k, v in _context_options("guest").items() if not k.startswith("record_video")}
    ctx = page.context.browser.new_context(**opts)
    ctx.set_default_timeout(10000)
    _guard(ctx)
    ctx.add_init_script(DIALOG_JS)
    return ctx.new_page()


def _qa_sign_in(tab) -> bool:
    """Sign the test account in, in THIS tab's browser (its cookies - e.g. a visitor's cart - are kept)."""
    return bool(LOGIN) and _sign_in_again(tab.context, isolated_page=tab)


pytest.qa_fresh_visitor = _qa_fresh_visitor
pytest.qa_sign_in = _qa_sign_in


def _qa_cut_next_post(page) -> dict:
    """(W8, only on a run that allowed duplicate-order checks where test orders may be placed) The NEXT POST of this
    page is cut before it leaves the browser - a simulated time-out: nothing reaches the website. Returns a dict that
    gets 'url' once a request was cut; call its 'stop' when done. Generated tests cannot route requests themselves."""
    cut: dict = {"stop": lambda: None}
    if not _qa_order_settings().get("duplicate_submit"):
        return cut

    def handler(route):
        if "url" not in cut and route.request.method == "POST":
            cut["url"] = route.request.url
            route.abort("timedout")
        else:
            route.fallback()
    page.route("**/*", handler)
    cut["stop"] = lambda: page.unroute("**/*", handler)
    return cut


def _qa_replay_order(page, api: dict):
    """(W8, the same authorization) Send the order request the page's script sent - the same address, type and body,
    with this browser's cookies - once more, from the page, to the SAME website only. Returns the HTTP status, or None
    (not allowed)."""
    from urllib.parse import urlparse as _up
    if not _qa_order_settings().get("duplicate_submit") or not api or not api.get("url"):
        return None
    if (_up(api["url"]).hostname or "") != (_up(page.url).hostname or "-"):
        return None
    # (sent BY THE PAGE, like its own script sent it: through the browser's write guard, never around it -
    # page.request stays read-only for generated tests)
    return page.evaluate("""a => fetch(a.url, {method: 'POST', headers: {'Content-Type': a.type}, body: a.body,
                                                credentials: 'same-origin'}).then(r => r.status)""",
                         {"url": api["url"], "type": api.get("type") or "application/json", "body": api.get("body") or ""})


pytest.qa_cut_next_post = _qa_cut_next_post
pytest.qa_replay_order = _qa_replay_order


def _own_order_action(loc, names: list, landed: str) -> bool:
    if _checkout_open() not in ("demo", "sandbox") or not OWN_ORDER_CTL.fullmatch(names[0] or ""):
        return False
    current = globals().get("_CURRENT")
    item = current.get("item") if current else None
    own = getattr(item, "_qa_own_orders", set()) if item is not None else set()
    if not own:
        return False
    try:
        shown = loc.page.locator("body").inner_text(timeout=3000)
    except Exception:
        return False
    # the page is THAT order's page: its address or its own text names one of this test's orders
    return any(o in (landed or "") or re.search(r"(?<![\w-])" + re.escape(o) + r"(?![\w-])", shown) for o in own)


# The page as it is now: its controls (how a person and a locator name them) and its short visible texts (badges,
# totals, messages) - the evidence of a failure on a page exploring did not see. Data only; nothing is clicked.
LIVE_PAGE_JS = """() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const at = (e, a) => (e.getAttribute(a) || '').slice(0, 80);
  const label = (e) => { const id = e.id && document.querySelector('label[for="' + CSS.escape(e.id) + '"]');
    return ((id && id.innerText) || at(e, 'aria-label') || '').trim().slice(0, 80); };
  const controls = [...document.querySelectorAll('button, a, [role=button], [role=link], input, select, textarea')]
    .filter(vis).slice(0, 80).map((e) => ({ tag: e.tagName.toLowerCase(), type: at(e, 'type'),
      text: (e.innerText || e.value || '').trim().slice(0, 60), role: at(e, 'role'), id: e.id.slice(0, 80),
      data_test: at(e, 'data-test') || at(e, 'data-testid') || at(e, 'data-qa'), name: at(e, 'name'),
      placeholder: at(e, 'placeholder'), label: label(e), cls: (e.className && e.className.baseVal === undefined
        ? String(e.className) : '').slice(0, 80) }));
  const texts = [];
  for (const e of document.querySelectorAll('body *')) {
    if (texts.length >= 80) break;
    if (e.children.length || !vis(e)) continue;
    const t = (e.innerText || '').trim();
    if (t && t.length <= 80) texts.push({ text: t, tag: e.tagName.toLowerCase(), cls: String(e.className || '').slice(0, 60),
      data_test: at(e, 'data-test') || at(e, 'data-testid'), id: e.id.slice(0, 60) });
  }
  return { url: location.href, title: document.title.slice(0, 120),
    headings: [...document.querySelectorAll('h1,h2,h3,[role=heading]')].filter(vis).map((h) => h.innerText.trim().slice(0, 80)).slice(0, 10),
    controls, texts };
}"""


CART_PAGE = re.compile(r"(?:^|[/=#.-])(?:cart|basket|bag|trolley)(?:\b|[./?#-])", re.I)


def _cart_line_remove(loc, names: list, landed: str) -> bool:
    """A bare 'Remove' on the cart page or on a page with 'Add to cart' buttons, in an owner's / Jira test (a shop's
    'Remove' next to the item it put in the cart). Anywhere else 'Remove' stays protected."""
    if not globals().get("_checkout_open", lambda: "")() or not re.fullmatch(r"\s*remove\s*", names[0] or "", re.I):
        return False
    if CART_PAGE.search(landed or ""):
        return True
    try:
        return loc.page.get_by_role("button", name=re.compile(r"add to (cart|basket|bag|trolley)", re.I)).count() > 0
    except Exception:
        return False


WISHLIST_PAGE = re.compile(r"wish[ _-]?list|favou?rites|saved[ _-]?items|compar(e|ison)", re.I)  # (+ R6 comparison)


def _wishlist_line_remove(loc, names: list, landed: str) -> bool:
    """A bare 'Remove' (or 'Remove from wishlist / comparison') on the wishlist or comparison page, in the order-journey
    file: the journey takes out the item it saved itself (as reversible as saving it). Anywhere else 'Remove' stays
    protected."""
    if not getattr(Locator, "_qa_checkout", False) or not re.fullmatch(
            r"\s*remove(\s+from\s+(my\s+|the\s+)?(wish ?list|favou?rites|compar(e|ison)))?\s*", names[0] or "", re.I):
        return False
    try:
        title = loc.page.title()
    except Exception:
        title = ""
    return bool(WISHLIST_PAGE.search(urlparse(landed or "").path) or WISHLIST_PAGE.search(title or ""))


def _payment_target_any(raw: str) -> bool:
    """A checkout / payment page, whatever the mode (for the order-submit rule on a checkout page)."""
    return bool(re.search(r"(?:^|/|[=#])(?:check-?outs?|payments?|place-?orders?|order|cart)\b", raw or "", re.I))


def _pay_bits() -> str:
    return r"payments?|place-?orders?|buy-now|paypal" + ("" if _checkout_open() else r"|check-?outs?")


def _payment_target(raw: str) -> bool:
    """True when this address is checkout or payment, including a page the browser already opened.

    A cart route (index.php?rt=checkout/cart) stays open. The checkout step
    (index.php?rt=checkout/checkout or checkout/confirm) does not.
    """
    from urllib.parse import unquote
    pay_bits = globals().get("_pay_bits", lambda: r"check-?outs?|payments?|place-?orders?|buy-now|paypal")()
    text = raw or ""
    if globals().get("_checkout_open", lambda: "")() == "sandbox":
        # the declared sandbox: the application's own checkout / payment pages and that provider's sandbox pages
        # open; a payment provider's LIVE page (any other provider host) stays protected
        host = (urlparse(text).hostname or "").lower() if "://" in text else ""
        return bool(host) and host not in globals().get("SANDBOX_HOSTS", set()) and bool(re.search(
            r"(^|\.)(paypal\.com|stripe\.com|braintreegateway\.com|adyen\.com|razorpay\.com|checkout\.com|"
            r"squareup\.com|klarna\.com|payu\w*\.\w+|paytm\.com|mollie\.com|worldpay\.com|authorize\.net)$",
            host))
    path = text.split("?", 1)[0].split("#", 1)[0].replace("%2E", ".").replace("%2e", ".").replace("_", "-")
    if re.search(r"(?:^|//|@)(?:[\w.-]+\.)?paypal\.com(?:[:/]|$)", text, re.I) or re.search(
        r"(?:^|/)(?:" + pay_bits + r")(?:\.[a-z0-9]+)?(?:/|$)",
        path, re.I):
        return True
    query = text.split("?", 1)[1].split("#", 1)[0] if "?" in text else ""
    for piece in query.split("&"):
        if "=" not in piece:
            continue
        key, value = piece.split("=", 1)
        if not re.fullmatch(r"rt|route|r|controller|ctrl|action|act|task|cmd|do|page|step|view|screen", key, re.I):
            continue
        bits = [bit for bit in re.split(r"[/.]", unquote(value).replace("_", "-")) if bit]
        if not bits or not any(re.fullmatch(pay_bits, bit, re.I)
                               for bit in bits):
            continue
        cart = bool(re.fullmatch(r"cart|basket|bag|trolley", bits[-1], re.I)) and any(
            re.fullmatch(r"check-?outs?", bit, re.I) for bit in bits[:-1])
        if not cart:
            return True
    if "#" in text:
        route = unquote(text.split("#", 1)[1])
        if route.startswith("!/"):
            route = route[1:]
        if route.startswith("/"):
            bits = [bit for bit in re.split(r"[/.]", route.split("?", 1)[0].replace("_", "-")) if bit]
            if bits and any(re.fullmatch(pay_bits, bit, re.I)
                            for bit in bits):
                cart = bool(re.fullmatch(r"cart|basket|bag|trolley", bits[-1], re.I)) and any(
                    re.fullmatch(r"check-?outs?", bit, re.I) for bit in bits[:-1])
                if not cart:
                    return True
    return False


def _risky(names: list) -> bool:
    # ('Checkout' / 'Proceed to checkout' opens the checkout form: allowed for the owner's tests - CHECKOUT_FLOW)
    if globals().get("_checkout_open", lambda: "")():
        names = [n if i in (3, 8, 9) else CHECKOUT_WORDS.sub(" ", n or "") for i, n in enumerate(names)]
    shown = names[0]
    other = " ".join(names[1:8])
    both = f"{shown} {other}"
    href = names[3] if len(names) > 3 else ""
    # A payment address is blocked even when the label does not say pay.
    # Cart routes (index.php?rt=checkout/cart) and product names stay open.
    if _payment_target(href):
        return True
    action = names[8] if len(names) > 8 else ""
    if _payment_target(action):
        return True
    # A javascript: link or button can hide the checkout address in quotes.
    for blob in (href, action, names[9] if len(names) > 9 else ""):
        for quoted in re.findall(r"""['"]([^'"]+)['"]""", blob or ""):
            if _payment_target(quoted):
                return True
    reference = re.compile(os.environ.get('QA_REFERENCE_NAV_RX') or r'(?!)', re.I)
    if len(names) >= 8 and reference.fullmatch(shown) and names[5] == 'a' and not names[7] and (
            names[6] == 'menuitem' or bool(href and href != '#')) and not re.search(
                r'javascript:|/(?:pay|checkout|purchase|transfer|confirm|delete|logout)(?:/|$)|'
                r'[?&](?:action|do|cmd)=(?:pay|buy|delete|transfer|confirm)', href, re.I):
        return False
    if TEST_ACCOUNT_RX.search(both) and not MONEY_RX.search(both):
        return False
    link = bool(shown and href and not href.startswith("#") and not href.lower().startswith("javascript"))
    if PROTECTED_RX.search(WRITE_RX.sub(" ", shown) if link else shown):  # (pay / delete / log out: even a link)
        return True
    if SAFE_TEXT_RX.search(shown):
        return False
    if link:
        # a link that SAYS where it goes ('Cart' -> index.php?rt=checkout/cart) only opens that page: only an address
        # that changes data (delete, remove, log out ...) makes it protected - the crawler's rule for links
        return bool(UNSAFE_LINK_RX.search(href))
    return bool(PROTECTED_RX.search(other))  # no telling text: its label / address decides


def _redirects_to_payment(loc, names: list) -> bool:
    """True when this control's address redirects into checkout. The document is not loaded."""
    checker = globals().get("_payment_target")
    page = getattr(loc, "page", None)
    request = getattr(getattr(page, "request", None), "get", None)
    if not checker or request is None:
        return False
    from urllib.parse import urljoin as _join

    base = getattr(page, "url", "") or ""
    for raw in ((names[3] if len(names) > 3 else ""), (names[8] if len(names) > 8 else "")):
        current = (raw or "").strip()
        if not current or current.startswith("#") or current.lower().startswith("javascript:"):
            continue
        if base:
            current = _join(base, current)
        if checker(current):
            return True
        for _hop in range(5):
            try:
                probe = request(current, max_redirects=0, timeout=10000)
            except Exception:
                break
            if getattr(probe, "status", None) not in (301, 302, 303, 307, 308):
                break
            headers = getattr(probe, "headers", None) or {}
            location = headers.get("location") or headers.get("Location") or ""
            if not location:
                return True
            nxt = _join(current, location)
            if checker(nxt):
                return True
            current = nxt
        else:
            return True
    return False


def _refuse_protected(loc) -> None:
    """A click on a protected control is not done - the test step is Blocked instead."""
    if not getattr(Locator, "_qa_guard", False):
        return
    try:
        landed = loc.page.url or ""
    except Exception:
        landed = ""
    if _payment_target(landed):
        pytest.skip("Blocked: this page is checkout or payment - its controls are never clicked")
    try:  # [visible text, aria-label, title, link address] - None = allowed (login button / an approved click)
        names = loc.first.evaluate(CONTROL_TEXT_JS, bool(getattr(Locator, "_qa_strict", False)), timeout=3000)
    except Exception:
        return  # not found (yet): the real call reports that
    if names and globals().get("_checkout_open", lambda: "")() == "form" and _payment_target_any(landed) and ORDER_SUBMIT.search(names[0] or ""):
        pytest.skip(f"Blocked: '{names[0][:60]}' places the order or pays - the checkout is tested up to this step; "
                    "it is finished only on a demo shop you confirm for the run (no real payment)")
    if names and globals().get("_cart_line_remove", lambda *_: False)(loc, names, landed):
        return  # (taking an item out of the test's own cart: as reversible as adding it)
    if names and globals().get("_wishlist_line_remove", lambda *_: False)(loc, names, landed):
        return  # (taking the item this journey saved out of the wishlist again)
    if names and globals().get("_own_order_action", lambda *_: False)(loc, names, landed):
        return  # (cancelling / returning the test order this test placed itself, on a demo / sandbox run)
    if names and getattr(Locator, "_qa_logout", False):
        label = next((n for n in names[:3] if n), "")
        urls = [urlparse(urljoin(landed, u)) for u in (names[3], names[8]) if u]
        # Restrict the exception to the exact action on the original target. All other guards still apply.
        if (re.fullmatch(r"(?:log|sign)[ -]?out", label.strip(), re.I)
                and urlparse(landed).netloc == urlparse(BASE_URL).netloc
                and all(u.netloc == urlparse(BASE_URL).netloc and u.scheme in ("http", "https") for u in urls)
                and not re.search(r"delete|remove|pay|purchase|transfer|password", " ".join(names[3:]), re.I)):
            Locator._qa_logout_until = time.monotonic() + 5
            return
    if names and _risky(names):
        label = next((n for n in names if n), "control").splitlines()[0][:60]
        pytest.skip(f"Blocked: '{label}' is a protected action (it could pay, order, delete, send or log out) - "
                    "never clicked without ALLOW_ACTIONS naming the class "
                    "(and TEST_PAYMENT=1 for pay, staging only)")
    # A label can stay ordinary while the address redirects into checkout.
    # That document is not opened.
    if names and _redirects_to_payment(loc, names):
        pytest.skip("Blocked: checkout or payment is recorded and not opened again")


def _acts(key_arg, args, kwargs) -> bool:
    """A click always acts; press('Enter') / dispatch_event('click') act like one, other keys and events don't."""
    key = (args[0] if args else kwargs.get("key") or kwargs.get("type")) or ""
    return not key_arg or key in ("Enter", "Space", " ", "click")


# Enter in a text box sends its form like a click on the form's own button (the browser's implicit submission): the
# classic shop's newsletter box sent 'POST account/subscriber' although its Subscribe button is protected. That button
# is marked here so the guard can judge it like a click.
IMPLICIT_SUBMIT_JS = """e => { const box = /^(INPUT|TEXTAREA)$/.test(e.tagName) && !/^(button|submit|reset|image|checkbox|radio)$/i.test(e.type || '');
  const f = box && e.tagName === 'INPUT' ? e.form : null;
  if (!f) return false;
  const b = [...f.elements].find(x => /^(submit|image)$/i.test(x.type || '') || (x.tagName === 'BUTTON' && !x.getAttribute('type')));
  if (!b) return false;
  document.querySelectorAll('[data-qa-implicit]').forEach(x => x.removeAttribute('data-qa-implicit'));
  b.setAttribute('data-qa-implicit', '1');
  return true; }"""


def _refuse_implicit_submit(loc) -> None:
    """Enter in a text box: judge the form's own submit button as if it were clicked."""
    if not getattr(Locator, "_qa_guard", False):
        return
    try:
        if not loc.first.evaluate(IMPLICIT_SUBMIT_JS, timeout=3000):
            return
    except Exception:
        return
    _refuse_protected(loc.page.locator('[data-qa-implicit="1"]'))


def _enter(args, kwargs) -> bool:
    key = (args[0] if args else kwargs.get("key")) or ""
    return isinstance(key, str) and key.split("+")[-1] == "Enter"


def _guarded(method, key_arg=False):
    def wrapper(self, *args, **kwargs):
        if _acts(key_arg, args, kwargs):
            _refuse_protected(self)
            if key_arg and _enter(args, kwargs):
                _refuse_implicit_submit(self)
        return method(self, *args, **kwargs)
    return wrapper


def _page_guarded(method, key_arg=False):
    def wrapper(self, selector, *args, **kwargs):
        if _acts(key_arg, args, kwargs):
            _refuse_protected(self.locator(selector))
            if key_arg and _enter(args, kwargs):
                _refuse_implicit_submit(self.locator(selector))
        return method(self, selector, *args, **kwargs)
    return wrapper


# The website rebuilt its data while it was tested (demo shops do this every few minutes): an item page the crawler
# saved (/product/01M5...) is gone. The test then opens a CURRENT item of the same kind from its list and goes on.
ITEM_LISTS = json.loads(os.environ.get("QA_ITEM_LISTS") or "{}")
_REPLACED = {}  # saved item address -> the current item used instead (found once, then reused)


def _settle_quietly(page, ms):
    try:
        page.wait_for_load_state("networkidle", timeout=ms)
    except Exception:
        pass  # some sites never go fully idle


def _goto_current_item(real_goto):
    def goto(self, url, *args, **kwargs):
        path = urlparse(str(url)).path
        rx = next((r for r in ITEM_LISTS if re.match(r, path)), None)
        if not rx:
            return real_goto(self, url, *args, **kwargs)
        if str(url) in _REPLACED:
            return real_goto(self, _REPLACED[str(url)], *args, **kwargs)
        item = path.rstrip("/").rsplit("/", 1)[-1]
        gone = []  # the page itself, or the data it loads for this item, answered "not found"
        watch = lambda r: gone.append(r.url) if r.status in (404, 410) and item in r.url else None  # noqa: E731
        Page.on(self, "response", watch)
        try:
            resp = real_goto(self, url, *args, **kwargs)
            _settle_quietly(self, 5000)
        finally:
            self.remove_listener("response", watch)
        if not gone:
            return resp
        real_goto(self, ITEM_LISTS[rx])
        _settle_quietly(self, 8000)
        hrefs = self.eval_on_selector_all("a[href]", "links => links.map(a => a.href)")
        fresh = next((h for h in hrefs if re.match(rx, urlparse(h).path) and item not in h), None)
        if not fresh:
            return resp
        print(f"[data changed] {url} no longer exists - testing the same kind of page: {fresh}")
        _REPLACED[str(url)] = fresh
        return real_goto(self, fresh, *args, **kwargs)
    return goto


if ITEM_LISTS and not getattr(Page, "_qa_items", False):
    Page._qa_items = True  # patch only once
    Page.goto = _goto_current_item(Page.goto)


if not getattr(Locator, "_qa_guarded", False):
    Locator._qa_guarded = True  # patch only once
    for _n in ("click", "dblclick", "tap", "check", "set_checked"):
        setattr(Locator, _n, _guarded(getattr(Locator, _n)))
        setattr(Page, _n, _page_guarded(getattr(Page, _n)))
    for _n in ("press", "dispatch_event"):  # Enter / Space on a button, or a click event sent by code
        setattr(Locator, _n, _guarded(getattr(Locator, _n), key_arg=True))
        setattr(Page, _n, _page_guarded(getattr(Page, _n), key_arg=True))

# A card-like number may be typed only when this run pays in a declared payment sandbox AND the number is one of that
# sandbox's official test numbers (backend/payment_sandbox.py) - a real card can never be typed by a test.
SANDBOX_CARDS = {c for c in (os.environ.get("QA_SANDBOX_CARDS") or "").split(",") if c}
# the payment providers' PUBLISHED test numbers (backend/payment_sandbox.py) - typing one checks a form's validation and
# cannot pay: paying itself stays protected unless a sandbox is declared
PUBLIC_TEST_CARDS = {"4111111111111111", "4242424242424242", "4000000000000002", "4000000000009995",
                     "4000002500003155", "4000111111111115", "5555555555554444"}
CARD_LIKE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _refuse_card(value) -> None:
    """A number that passes the card checksum (as every real card does) may be typed only when it is a published test
    number or one of the declared sandbox's - never real payment details."""
    for m in CARD_LIKE.finditer(str(value or "")):
        digits = re.sub(r"\D", "", m.group(0))
        if _luhn(digits) and digits not in SANDBOX_CARDS | PUBLIC_TEST_CARDS:
            pytest.skip("Blocked: this looks like a real card number - a test types only the payment providers' "
                        "official test numbers (in a declared payment sandbox), never real payment details")


def _typing_guarded(method, page_level=False):
    def wrapper(self, *args, **kwargs):
        value = (args[1] if page_level and len(args) > 1 else args[0] if args and not page_level else
                 kwargs.get("value") or kwargs.get("text") or "")
        _refuse_card(value)
        return method(self, *args, **kwargs)
    return wrapper


if not getattr(Locator, "_qa_card_guarded", False):
    Locator._qa_card_guarded = True  # patch only once
    for _n in ("fill", "type", "press_sequentially"):
        if hasattr(Locator, _n):
            setattr(Locator, _n, _typing_guarded(getattr(Locator, _n)))
        if hasattr(Page, _n):
            setattr(Page, _n, _typing_guarded(getattr(Page, _n), page_level=True))

def _jira_page_action(method, name):
    """Use the same instrumented locator for selector-form Page actions in Jira tests."""
    def act(page, selector, *args, **kwargs):
        item = _CURRENT["item"]
        if item is None or not getattr(item, "_qa_jira_actions", False):
            return method(page, selector, *args, **kwargs)
        locator = page.locator(selector)
        if not kwargs.pop("strict", False):
            locator = locator.first
        return getattr(locator, name)(*args, **kwargs)
    return act


if not getattr(Locator, "_qa_stepped", False):  # (around the guard: a refused click is Blocked, never a step)
    Locator._qa_stepped = True  # patch only once
    for _n, _verb in ACTION_WORDS.items():
        setattr(Locator, _n, _stepped(getattr(Locator, _n), _verb))
    for _n in ("inner_text", "all_inner_texts", "text_content", "all_text_contents", "get_attribute", "input_value", "count", "evaluate", "evaluate_all"):
        setattr(Locator, _n, _observed_read(getattr(Locator, _n)))
    for _n in ("click", "dblclick", "tap", "fill", "press", "check", "uncheck", "select_option"):
        setattr(Page, _n, _jira_page_action(getattr(Page, _n), _n))
    Page.goto = _goto_stepped(Page.goto)


class _Browser:
    """The run's browser - started again when it went away (its window was closed by hand, or Chrome stopped), so the
    remaining tests of this browser still run instead of all failing on a closed window."""

    def __init__(self, pw):
        self.pw, self.b = pw, None

    def _now(self):
        if self.b is None or not self.b.is_connected():
            engine = BROWSER.get("engine") or "chromium"
            if engine not in ("chromium", "firefox", "webkit"):
                raise RuntimeError(f"Unknown browser engine {engine!r} in QA_BROWSER")
            opts = {"headless": HEADLESS, "slow_mo": 0, **_proxy_settings()}
            if engine == "chromium":  # (window arguments are Chromium's)
                opts["args"] = [] if HEADLESS else WINDOW_ARGS
            if BROWSER.get("channel"):
                opts["channel"] = BROWSER["channel"]
            self.b = getattr(self.pw, engine).launch(**opts)
            _write_browser_json(self.b)
        return self.b

    def new_context(self, **opts):
        return self._now().new_context(**opts)

    def close(self):
        try:
            if self.b is not None:
                self.b.close()
        except Exception:
            pass  # (it was closed already)

    def __getattr__(self, name):
        return getattr(self._now(), name)


def _write_browser_json(b) -> None:
    """What this run REALLY launched - the report shows it (and a cross-browser comparison trusts only this)."""
    path = RUN_DIR / "browser.json"
    if _output_is_linked(path) or path.exists():
        return
    try:
        ua = ""
        ctx = b.new_context()
        try:
            ua = ctx.new_page().evaluate("navigator.userAgent")
        finally:
            ctx.close()
        mobile = bool(VIEWPORT.get("mobile"))
        with _open_no_follow(path, "w") as f:
            f.write(json.dumps({
            "name": BROWSER.get("name"), "engine": b.browser_type.name, "channel": BROWSER.get("channel") or "",
            "version": b.version, "user_agent": ua, "viewport": VIEWPORT,
            "mobile_emulation": mobile and b.browser_type.name != "firefox", "touch": mobile,
            "headless": HEADLESS}, indent=2))
    except Exception:
        pass  # (the report then says the browser is unknown)


def _proxy_settings() -> dict:
    """The machine's proxy (HTTPS_PROXY / HTTP_PROXY) for the test browser - also for page.request: Playwright's own
    request client ignores the environment, so behind a proxy every link check failed 'getaddrinfo ENOTFOUND'
    (30 per run of an HR web app in a proxied cloud machine). Local addresses from NO_PROXY stay direct. No proxy: {}."""
    raw = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or os.environ.get("HTTP_PROXY") \
        or os.environ.get("http_proxy") or ""
    if not raw:
        return {}
    u = urlparse(raw if "://" in raw else "http://" + raw)
    if not u.hostname:
        return {}
    proxy = {"server": f"{u.scheme or 'http'}://{u.hostname}{f':{u.port}' if u.port else ''}"}
    if u.username:
        proxy.update(username=u.username, password=u.password or "")
    keep = []
    for item in (os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "").split(","):
        item = item.strip()
        if item and "/" not in item and item != "::":  # (Playwright takes host names and addresses, not ranges)
            keep.append("." + item[2:] if item.startswith("*.") else item)
    for local in ("localhost", "127.0.0.1"):
        if local not in keep:
            keep.append(local)
    proxy["bypass"] = ",".join(keep)
    return {"proxy": proxy}


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as pw:
        b = _Browser(pw)
        yield b
        b.close()


AUTH_STATE = os.environ.get("QA_AUTH_STATE", "")  # saved login of the test account (made by the crawler)
ROLE_STATES = json.loads(os.environ.get("QA_ROLE_STATES") or "{}")  # role -> its saved login (several user roles)

# The website ended the test account's session (it logged everyone out, the session timed out, a test sent a form that
# ends it): every later test only saw the login page, and the login page was reported as the website's failure
# (an HR web app: 343 of 347 failures). Like the crawler: sign in again and open the page again. A login another browser
# of this run made is used first (some websites allow one session per account); each browser signs in itself at most
# 3 times. Still logged out: the test is inconclusive - it says nothing about the page.
LOGIN = json.loads(os.environ.get("QA_LOGIN_FORM") or "{}")  # {"page", "at", "user", "password", "submit"}
LOGIN_PATHS = {urlparse(LOGIN.get("at") or LOGIN.get("page") or "").path.rstrip("/")} if LOGIN else set()
LOGGED_OUT = ("Inconclusive: logged out - the website ended the test account's session (its login page came back), "
              "so this test says nothing about the page")
_SESSION = {"loaded": 0.0, "relogins": 0}  # when this browser took the saved login; how often it signed in again


def _visible(page, selector) -> bool:
    try:
        return bool(selector) and page.locator(selector).first.is_visible()
    except Exception:
        return False


def _logged_out(page, asked=None) -> bool:
    """The login form is back: on the login page's address, or the page asked for went to one with the login form."""
    if not LOGIN or not _visible(page, LOGIN["password"]):
        return False
    here = urlparse(page.url).path.rstrip("/")
    if asked is None:
        return here in LOGIN_PATHS
    wanted = urlparse(str(asked)).path.rstrip("/")
    if wanted in LOGIN_PATHS:
        return False  # (the test opened the login page itself)
    return here in LOGIN_PATHS or (here != wanted and _visible(page, LOGIN["user"]))


def _adopt_saved_login(context) -> bool:
    """Another browser of this run signed in again since this one took the saved login: use its cookies."""
    if not AUTH_STATE:
        return False
    sandbox, _SANDBOX["thread"] = _SANDBOX["thread"], None  # (the saved login is closed to test code, not to this file)
    try:
        saved = Path(AUTH_STATE)
        if _output_is_linked(saved):
            return False
        if saved.stat().st_mtime <= _SESSION["loaded"]:
            return False
        _SESSION["loaded"] = saved.stat().st_mtime
        context.add_cookies(json.loads(saved.read_text(encoding="utf-8")).get("cookies") or [])
        return True
    except Exception:
        return False
    finally:
        _SANDBOX["thread"] = sandbox


def _save_login(context) -> None:
    """The new login, for the other browsers of this run (and the re-run of the failed tests)."""
    if not AUTH_STATE:
        return
    sandbox, _SANDBOX["thread"] = _SANDBOX["thread"], None
    try:
        saved = Path(AUTH_STATE)
        if _output_is_linked(saved):
            return
        tmp = saved.with_name(f"auth.{os.getpid()}.tmp")
        if _output_is_linked(tmp):
            return
        context.storage_state(path=str(tmp))
        if _output_is_linked(tmp) or _output_is_linked(saved):
            return
        os.replace(tmp, AUTH_STATE)
        _SESSION["loaded"] = Path(AUTH_STATE).stat().st_mtime
    except Exception:
        pass
    finally:
        _SANDBOX["thread"] = sandbox


def _sign_in_again(context, *, isolated_page=None) -> bool:
    """Signs the test account in again with the crawler's login form, in a tab of its own (the test's tab keeps its
    listeners and its write guard). Its typing and clicks are no steps of the test."""
    user, password = os.environ.get("TEST_USERNAME", ""), os.environ.get("TEST_PASSWORD", "")
    if not (LOGIN and user and password) or (isolated_page is None and _SESSION["relogins"] >= 3):
        return False
    if isolated_page is None:
        _SESSION["relogins"] += 1
    item, _CURRENT["item"] = _CURRENT["item"], None
    guard, Locator._qa_guard = getattr(Locator, "_qa_guard", False), False  # (its own login button, never another)
    tab = None
    try:
        tab = isolated_page if isolated_page is not None else context.new_page()
        tab.goto(LOGIN["page"])
        tab.locator(LOGIN["user"]).first.fill(user, timeout=8000)
        tab.locator(LOGIN["password"]).first.fill(password, timeout=5000)
        if _visible(tab, LOGIN.get("submit")):
            tab.locator(LOGIN["submit"]).first.click(timeout=5000)
        else:
            tab.locator(LOGIN["password"]).first.press("Enter")
        tab.locator(LOGIN["password"]).first.wait_for(state="hidden", timeout=15000)
        _settle_quietly(tab, 5000)
    except Exception:
        return False
    finally:
        Locator._qa_guard, _CURRENT["item"] = guard, item
        try:
            if tab is not None and isolated_page is None:
                tab.close()
        except Exception:
            pass
    if isolated_page is None:
        _save_login(context)
    return True


def _goto_logged_in(real_goto):
    def goto(self, url, *args, **kwargs):
        resp = real_goto(self, url, *args, **kwargs)
        item = _CURRENT["item"]
        if item is None or not str(getattr(item, "_qa_kind", "")).startswith(("user", "pool:")) or not _logged_out(self, url):
            return resp
        for again in (_adopt_saved_login, _sign_in_again):
            if again(self.context):
                resp = real_goto(self, url, *args, **kwargs)
                if not _logged_out(self, url):
                    _step("Signed in again: the website had ended the test account's session", True)
                    return resp
        item._qa_logged_out = True
        pytest.skip(LOGGED_OUT + "; signing in again did not work")
    return goto


if LOGIN and not getattr(Page, "_qa_relogin", False):
    Page._qa_relogin = True  # patch only once (outermost: after the steps, the item lists and the page waits)
    Page.goto = _goto_logged_in(Page.goto)

STATUS_HTML = """<html><body style="margin:0;height:100vh;display:grid;place-items:center;background:#0f172a;
  font-family:system-ui,sans-serif;color:#e2e8f0"><div style="text-align:center;max-width:80vw">
  <div style="font-size:15px;letter-spacing:.12em;text-transform:uppercase;color:#94a3b8">Qpilot &middot; {title}</div>
  <div style="font-size:26px;font-weight:700;margin-top:14px;word-break:break-all">{text}</div>
  <div style="font-size:14px;color:#94a3b8;margin-top:10px">{note}</div></div></body></html>"""


def _status(page, title: str, text: str, note: str = "") -> None:
    """When you watch the tests in Chrome: show what is happening right now, instead of an empty white window
    (between tests, and while links are checked in the background). Does nothing when the browser is hidden."""
    if HEADLESS:
        return
    import html
    try:
        page.set_content(STATUS_HTML.format(title=html.escape(title), text=html.escape(text), note=html.escape(note)))
    except Exception:
        pass  # only a visual aid - never let it break a test


RAISE_FLAGS = 0x0001 | 0x0002 | 0x0010  # SetWindowPos: keep its size and place, never take the keyboard
FIT_FLAGS = 0x0010 | 0x0040  # SetWindowPos: resize/move, show, never take the keyboard


def _to_front(page) -> None:
    """Visible Chrome on Windows: a window opened by a program running in the background opens BEHIND the open windows
    (Nov 3, 2026: "nothing was showing"). Raised above them once, without taking the keyboard. Found by a unique title
    the page gets for a moment. (The same as _to_front in backend/agents/discovery.py.)"""
    if HEADLESS or os.name != "nt":
        return
    import uuid
    from ctypes import wintypes
    mark = f"agentic-qa-{uuid.uuid4().hex[:10]}"
    try:
        old = page.evaluate("t => { const o = document.title; document.title = t; return o; }", mark)
    except Exception:
        return
    try:
        user32, found = ctypes.WinDLL("user32"), []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if mark in buf.value:
                    found.append(hwnd)
            return True
        for _ in range(15):  # (the window's title follows the page's within a moment)
            user32.EnumWindows(each, 0)
            if found:
                break
            time.sleep(0.1)
        if found:
            if user32.IsIconic(found[0]):
                user32.ShowWindow(found[0], 4)  # minimized -> shown again, without taking the keyboard
            work = wintypes.RECT()
            user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)  # usable desktop, excluding taskbar
            w, h = work.right - work.left, work.bottom - work.top
            user32.SetWindowPos(found[0], -1, work.left, work.top, w, h, FIT_FLAGS)
            user32.SetWindowPos(found[0], -2, work.left, work.top, w, h, FIT_FLAGS)
    except Exception:
        pass  # (only how it looks)
    finally:
        try:
            page.evaluate("t => { document.title = t; }", old)
        except Exception:
            pass


@pytest.fixture
def qa_status(page):
    """qa_status(title, text, note='') -> shows a status screen in the visible browser window."""
    return lambda title, text, note="": _status(page, title, text, note)


def pytest_configure(config):
    config.addinivalue_line("markers", "guest: runs as a visitor who is NOT logged in (login / register pages)")
    config.addinivalue_line("markers", "xdist_group(name): tests that change the same data (the cart) - one after "
                                       "another, in one browser")


# The end-to-end journeys run FIRST, the link checks LAST (pytest would run the files alphabetically,
# which put the many link checks first). Same order as RUN_ORDER in backend/excel.py.
RUN_ORDER = (("test_journeys", 0), ("test_checks", 1), ("test_flows", 1), ("test_forms", 1), ("test_site", 2),
             ("_data", 3), ("test_all_links", 4), ("test_cleanup", 9))


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    _pool_groups(items)  # (P3: before xdist reads the group names)

    def rank(item):
        name = Path(str(item.fspath)).name
        return next((r for key, r in RUN_ORDER if key in name), 2)
    # visible Chrome: ONE window - the visitor tests of a group together, then the logged-in ones (each switch
    # closes one window and opens the other). Stable: the tests of one kind keep their order.
    items.sort(key=(lambda i: (rank(i), not i.get_closest_marker("guest"))) if not HEADLESS else rank)
    if DEPS.get("requires"):  # prerequisites first (topological level); the clean-up tests stay last
        for item in items:
            _DEP_NODES.update({case: _DEP_NODES.get(case, []) + [item.nodeid] for case in _cases_of(item)})
        level = DEPS.get("levels") or {}
        items.sort(key=lambda i: (rank(i) >= 9, max((level.get(c, 0) for c in _cases_of(i)), default=0)))


# Prerequisites between test cases (P4, backend/dependencies.py writes dependencies.json into the run folder): a
# test whose DECLARED prerequisite case FAILED in this run is not run - it is skipped as "Blocked by prerequisite
# ...", so a broken first step is reported once, as its own failure, not again for every test built on it. A
# prerequisite still running on another worker is waited for (bounded: QA_DEPENDENCY_WAIT_S, then the test runs on its
# own - every test still does its own prerequisite steps, so it never depends on another test's browser state).
DEPS_FILE = RESULTS_FILE.parent / "dependencies.json"
DEP_WAIT_S = float(os.environ.get("QA_DEPENDENCY_WAIT_S") or 120)
_DEP_NODES: dict = {}  # case -> the nodeids of this session that implement it


def _load_deps() -> dict:
    if _is_link(DEPS_FILE) or not DEPS_FILE.is_file():
        return {}
    try:
        data = json.loads(DEPS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


DEPS = _load_deps()


def _cases_of(item) -> list:
    file, name = Path(str(item.fspath)).name, item.name.split("[")[0]
    return [case for case, t in (DEPS.get("tests") or {}).items() if file in (t.get("files") or [])
            and any(name == n or (n.endswith("*") and name.startswith(n[:-1])) for n in t.get("tests") or [])]


def _outcomes_so_far() -> dict:
    """nodeid -> (outcome, error) of every test recorded in this run folder so far (all workers, an earlier attempt
    of a resumed run, the main session before a retry)."""
    seen = {}
    folder = RESULTS_FILE.parent
    saved = folder / "results.json"
    if not _output_is_linked(saved) and saved.is_file():
        try:
            for r in json.loads(saved.read_text(encoding="utf-8")):
                seen[r.get("nodeid")] = (r.get("outcome"), r.get("error") or "")
        except (OSError, ValueError, AttributeError):
            pass
    for f in sorted(folder.glob("*.jsonl")):
        if _is_link(f) or not f.name.startswith(("results", "rerun", "recheck")):
            continue
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    seen[r.get("nodeid")] = (r.get("outcome"), r.get("error") or "")
        except (OSError, ValueError):
            pass
    return seen


def _prerequisite_state(case: str, done: dict) -> str:
    """'failed' / 'blocked' / 'ok' / 'pending' (not recorded yet) for one prerequisite case."""
    nodes = _DEP_NODES.get(case) or [n for n in done if n and any(
        n.rpartition("::")[2].split("[")[0] == t or (t.endswith("*") and n.rpartition("::")[2].startswith(t[:-1]))
        for t in ((DEPS.get("tests") or {}).get(case) or {}).get("tests") or [])]
    got = [done.get(n) for n in nodes]
    if any(g and g[0] in ("failed", "error") for g in got):
        return "failed"
    if any(g and g[0] == "skipped" and str(g[1]).startswith("Blocked") for g in got):
        return "blocked"
    return "pending" if any(g is None for g in got) else "ok"


SHARED_FILE = RESULTS_FILE.parent / f"shared.{os.environ.get('PYTEST_XDIST_WORKER', 'main')}.jsonl"


def _qa_share(key: str, value) -> None:
    """Cross-test data (P4): a prerequisite test hands a value it created (an order number, a record's id) to the
    tests that depend on it. Kept in this run's folder only; secrets are redacted like every result."""
    item = _CURRENT["item"]
    if item is None or _output_is_linked(SHARED_FILE) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", str(key)):
        return
    entry = {"cases": _cases_of(item), "test": item.nodeid, "key": str(key), "value": value if isinstance(value, (bool, int, float)) else _redact(str(value)[:500])}
    try:
        with _open_no_follow(SHARED_FILE) as f:
            f.write(json.dumps(entry) + "\n")
    except _LinkRefused:
        return


def _qa_shared(key: str, default=None):
    """The newest value a PREREQUISITE of the running test shared under `key` (never another test's), else default."""
    item = _CURRENT["item"]
    requires = DEPS.get("requires") or {}
    mine = {r for c in (_cases_of(item) if item is not None else []) for r in requires.get(c, [])}
    found = default
    for f in sorted(RESULTS_FILE.parent.glob("shared.*.jsonl")):
        if _is_link(f):
            continue
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                e = json.loads(line) if line.strip() else {}
                if e.get("key") == key and mine.intersection(e.get("cases") or []):
                    found = e.get("value")
        except (OSError, ValueError):
            pass
    return found


pytest.qa_share = _qa_share
pytest.qa_shared = _qa_shared


# Isolated accounts for parallel workers (P3). With TEST_POOL_ACCOUNTS (equivalent test accounts) and a website with a
# login, the tests that change the cart or orders - the "cart" group, one after another with one account - are split
# by file into one group per account ("cart-account-<k>"): each group runs on one worker with its OWN account, in its
# own browser window and saved login (cookies, session, cart and orders are that account's), so up to N groups run at
# the same time. A lease table in the run folder (account_leases.sqlite: account number, worker, expiry - never a
# name or password) makes sure no two workers ever use one account at once: a busy account is waited for (the work is
# serialized); a lease of a crashed worker (process gone) or past its expiry is taken over and written down. Without
# pool accounts nothing changes: one "cart" group with the test account.
POOL_DB = RESULTS_FILE.parent / "account_leases.sqlite"
POOL_WAIT_S = float(os.environ.get("QA_POOL_WAIT_S") or 300)
_POOL = {"held": set()}


def _pool_active() -> list:
    return _pool_accounts() if (LOGIN and AUTH_STATE) else []


def _pool_groups(items) -> None:
    pool = _pool_active()
    if not pool:
        return
    cart = [i for i in items if any((m.args[0] if m.args else m.kwargs.get("name")) == "cart"
                                    for m in i.iter_markers("xdist_group"))]
    files = sorted({Path(str(i.fspath)).name for i in cart})
    for item in cart:
        k = files.index(Path(str(item.fspath)).name) % len(pool)
        item.add_marker(pytest.mark.xdist_group(f"cart-account-{k}"))
        item._qa_pool = k


def _pool_state(k: int) -> Path:
    return Path(AUTH_STATE).with_name(f"auth.pool-{k}.json")


def _pool_db():
    import sqlite3
    db = sqlite3.connect(str(POOL_DB), timeout=30, isolation_level=None)
    db.execute("CREATE TABLE IF NOT EXISTS leases (account INTEGER PRIMARY KEY, holder TEXT, pid INTEGER, expires REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS history (t REAL, account INTEGER, holder TEXT, action TEXT, test TEXT)")
    return db


def _pid_alive(pid) -> bool:
    """Whether a worker process still runs. Windows: asked through the process's exit code - signal 0 (os.kill) there
    does not probe, it TERMINATES the process (and a finished worker's pid read as alive, so its lease was never
    taken over)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return True
    if os.name == "nt":
        import _winapi
        try:
            handle = _winapi.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        except OSError as error:
            return getattr(error, "winerror", None) == 5  # (access denied: it exists; invalid parameter: gone)
        try:
            return _winapi.GetExitCodeProcess(handle) == 259  # STILL_ACTIVE
        finally:
            _winapi.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True
    return True


def _pool_me() -> str:
    return f"{os.environ.get('PYTEST_XDIST_WORKER', 'main')}:{os.getpid()}"


def _pool_lease(k: int, test: str) -> bool:
    """Take account k for this worker (waits while another live worker holds it; False after QA_POOL_WAIT_S)."""
    if _output_is_linked(POOL_DB):
        return False
    me, waited, deadline = _pool_me(), False, time.monotonic() + POOL_WAIT_S
    while True:
        db = _pool_db()
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT holder, pid, expires FROM leases WHERE account = ?", (k,)).fetchone()
            other = row is not None and row[0] != me
            if not other or row[2] < time.time() or not _pid_alive(row[1]):
                action = "recovered" if other else "leased"  # (a crashed worker's or an expired lease: taken over)
                db.execute("INSERT OR REPLACE INTO leases VALUES (?, ?, ?, ?)",
                           (k, me, os.getpid(), time.time() + TEST_TIMEOUT_S + 120))
                db.execute("INSERT INTO history VALUES (?, ?, ?, ?, ?)",
                           (time.time(), k, me, action + (" after waiting" if waited else ""), test[:200]))
                db.execute("COMMIT")
                _POOL["held"].add(k)
                return True
            db.execute("COMMIT")
        finally:
            db.close()
        if time.monotonic() > deadline:
            return False
        waited = True
        time.sleep(0.5)


def _pool_release(k: int, test: str = "") -> None:
    if _output_is_linked(POOL_DB):
        return
    db = _pool_db()
    try:
        db.execute("DELETE FROM leases WHERE account = ? AND holder = ?", (k, _pool_me()))
        db.execute("INSERT INTO history VALUES (?, ?, ?, ?, ?)", (time.time(), k, _pool_me(), "released", test[:200]))
    finally:
        db.close()
    _POOL["held"].discard(k)


def pytest_sessionfinish(session, exitstatus):
    for k in list(_POOL["held"]):  # (a lease is never left behind by a worker that ends normally)
        try:
            _pool_release(k, "end of the worker's session")
        except Exception:
            pass


class _AsAccount:
    """While a pool test runs, the test account IS pool account k: qa_login, a sign-in again and the saved login use
    it (restored afterwards; the password stays in this process's memory)."""

    def __init__(self, k: int):
        self.k = k

    def __enter__(self):
        global AUTH_STATE
        self.saved = (os.environ.get("TEST_USERNAME"), os.environ.get("TEST_PASSWORD"), AUTH_STATE)
        user, pw = _pool_active()[self.k]
        os.environ["TEST_USERNAME"], os.environ["TEST_PASSWORD"] = user, pw
        AUTH_STATE = str(_pool_state(self.k))
        return self

    def __exit__(self, *a):
        global AUTH_STATE
        user, pw, AUTH_STATE = self.saved
        for key, v in (("TEST_USERNAME", user), ("TEST_PASSWORD", pw)):
            if v is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = v


@pytest.fixture(autouse=True)
def _qa_prerequisites(request):
    """Blocked by prerequisite: see DEPS above (a no-op when the run has no dependencies.json). Only DECLARED
    prerequisites ('gating') skip; an inferred one (the login journey) only orders the tests."""
    requires = DEPS.get("gating") or {}
    mine = [c for c in _cases_of(request.node) if requires.get(c)]
    if not mine:
        yield
        return
    wanted = list(dict.fromkeys(r for c in mine for r in requires[c]))
    deadline = time.monotonic() + DEP_WAIT_S
    while True:
        done = _outcomes_so_far()
        states = {r: _prerequisite_state(r, done) for r in wanted}
        bad = [r for r, s in states.items() if s in ("failed", "blocked")]
        if bad:
            request.node._qa_blocked = True
            title = ((DEPS.get("tests") or {}).get(bad[0]) or {}).get("title") or ""
            pytest.skip(f"Blocked by prerequisite {bad[0]}" + (f" ({title})" if title else "")
                        + f": it {'failed' if states[bad[0]] == 'failed' else 'was itself blocked'} in this run - "
                        "this test was not run, so the prerequisite's "
                        "failure is not reported again as a failure of what this test checks")
        if "pending" not in states.values() or time.monotonic() > deadline:
            break
        time.sleep(0.5)
    yield


# The browser's own message boxes (alert / confirm / prompt) are how many websites answer ("Product added."): written
# down on every page so the tests can read them (window.__qaDialogs); the box itself still opens and Playwright closes
# it (a confirm is answered "Cancel" - never accepted). 'Print' is written down instead of opening the print dialog.
# (the same script as backend/observe.py DIALOG_INIT_JS)
DIALOG_JS = r"""(() => {
  if (window.__qaDialogs) return;
  const said = window.__qaDialogs = [];
  for (const kind of ['alert', 'confirm', 'prompt']) {
    const real = window[kind];
    if (typeof real !== 'function') continue;
    window[kind] = function (msg) {
      try { said.push(kind + ': ' + String(msg === undefined ? '' : msg).trim().slice(0, 200)); } catch (e) {}
      return real.apply(this, arguments);
    };
  }
  window.print = function () { try { said.push('print: the print dialog opened'); } catch (e) {} };
})();"""


# Interaction latency (lab, INP-style): the browser's own Event Timing entries of the clicks and key presses a test makes.
# The observer reports each slow-enough event (>= 16 ms, the API's minimum) through a binding, so the events of every page
# a test visits are kept. A browser without the 'event' entry type (WebKit) is reported as not measured, never as fast.
INP_JS = r"""(() => {
  if (window.__qaInpOn) return;
  window.__qaInpOn = true;
  try {
    const types = (window.PerformanceObserver && PerformanceObserver.supportedEntryTypes) || [];
    if (!types.includes('event')) return;
    const KINDS = new Set(['pointerdown', 'pointerup', 'click', 'keydown', 'keyup', 'mousedown', 'mouseup']);
    const doc = Math.random().toString(36).slice(2, 10);  // (this document: interactions and entries are matched per page)
    const path = () => String(location.pathname).slice(0, 120);
    const send = (entries) => {
      for (const e of entries) {
        const id = e.interactionId || 0;
        if (!(id > 0 || (e.interactionId === undefined && KINDS.has(e.name)))) continue;
        try { window.__qaInp(e.name, Math.round(e.duration), id, path(), doc); } catch (x) {}
      }
    };
    const obs = new PerformanceObserver((list) => send(list.getEntries()));
    obs.observe({type: 'event', durationThreshold: 16, buffered: true});
    // every real click / key press this page received: with no entry for it, it was faster than 16 ms - but only once
    // the browser has had the time to report it (see __qaInpFlush)
    const made = (e) => {
      if (e.isTrusted === false || (e.type === 'keydown' && e.repeat)) return;
      try { window.__qaInpMade(path(), doc); } catch (x) {}
    };
    addEventListener('pointerdown', made, true);
    addEventListener('keydown', made, true);
    // leaving the page: what the browser has already reported is collected before the page goes
    addEventListener('pagehide', () => { try { send(obs.takeRecords()); } catch (x) {} }, true);
    // the end of a test: the browser reports an interaction only after the next painted frame, so wait for frames
    // and collect what it reported, until two rounds bring nothing new (bounded: maxMs)
    window.__qaInpFlush = async (maxMs) => {
      const t0 = performance.now();
      const frame = () => new Promise((r) => {
        let done = false;
        requestAnimationFrame(() => { done = true; r(); });
        setTimeout(() => { if (!done) r(); }, 100);
      });
      let rounds = 0, quiet = 0;
      while (performance.now() - t0 < maxMs) {
        await frame(); await frame();
        await new Promise((r) => setTimeout(r, 0));
        const got = obs.takeRecords();
        send(got);
        rounds += 1;
        quiet = got.length ? 0 : quiet + 1;
        if (rounds >= 3 && quiet >= 2) return {done: true, doc, rounds};
      }
      return {done: false, doc, rounds};
    };
  } catch (x) {}
})();"""
_INP: dict = {"events": [], "made": {}}
INP_FLUSH_MS = 1500  # (the most one test waits for the browser to report its last interactions)


def _inp_reset() -> None:
    _INP["events"], _INP["made"] = [], {}


def _inp_add(_source, name, duration, interaction_id, path, doc="") -> None:
    if len(_INP["events"]) < 500:
        _INP["events"].append({"name": str(name)[:20], "ms": float(duration or 0), "id": int(interaction_id or 0),
                               "path": str(path)[:120], "doc": str(doc)[:12]})


def _inp_made(_source, path, doc="") -> None:
    """A real click / key press reached a page of this test (counted per page)."""
    made = _INP.setdefault("made", {})
    if len(made) < 200 or str(doc) in made:
        made[str(doc)[:12]] = made.get(str(doc)[:12], 0) + 1


def _interaction_summary(p) -> dict | None:
    """The test's worst interaction (an interaction's latency is its longest event), or a reason why there is no
    number. Lab only (the test's own synthetic input), never real-user INP.

      measured False   'unsupported'     the browser exposes no Event Timing
                       'no_interaction'  the test made no click / key press
                       'not_collected'   it made some, but the browser's report of them could not be collected
      measured True    worst_ms          the slowest interaction (16 ms or more)
                       fast              every interaction faster than 16 ms - only claimed when every page the test
                                         clicked on was waited for (complete), never from a missing report
                       complete False    some interactions were on a page the test left before the browser reported
                                         them: what was seen is a lower bound ('unconfirmed')"""
    try:
        supported = bool(p.evaluate("() => ((window.PerformanceObserver && PerformanceObserver.supportedEntryTypes)"
                                    " || []).includes('event')"))
    except Exception:
        supported = None
    if supported is False:
        return {"measured": False, "reason": "unsupported", "why": "this browser does not expose Event Timing"}
    flush = None
    if supported:
        try:
            flush = p.evaluate("ms => window.__qaInpFlush ? window.__qaInpFlush(ms) : null", INP_FLUSH_MS)
        except Exception:
            flush = None
    made = dict(_INP.get("made") or {})
    total = sum(made.values())
    seen_docs = {e.get("doc") for e in _INP["events"]}
    current = (flush or {}).get("doc") if (flush or {}).get("done") else None
    unconfirmed = sum(n for d, n in made.items() if d != current and d not in seen_docs)
    worst: dict = {}
    for e in _INP["events"]:
        key = e["id"] or f"{e['name']}@{len(worst)}"
        if key not in worst or e["ms"] > worst[key]["ms"]:
            worst[key] = e
    if worst:
        top = max(worst.values(), key=lambda e: e["ms"])
        out = {"measured": True, "interactions": len(worst), "interactions_made": total, "worst_ms": top["ms"],
               "worst_event": top["name"], "worst_page": top["path"], "complete": not unconfirmed}
        if unconfirmed:
            out["unconfirmed"] = unconfirmed
        return out
    if not total:
        if supported is None:
            return {"measured": False, "reason": "not_collected", "why": "the page could not be read"}
        return {"measured": False, "reason": "no_interaction", "why": "the test made no click or key press"}
    if unconfirmed:
        return {"measured": False, "reason": "not_collected", "interactions_made": total, "unconfirmed": unconfirmed,
                "why": f"{unconfirmed} interaction(s) were on a page the test left (or could not wait for) before "
                       "the browser reported their timing"}
    return {"measured": True, "interactions": 0, "interactions_made": total, "fast": True, "complete": True}


def _login_file(path: str) -> str:
    """A real saved login. A link is not this run's cookies."""
    saved = Path(path or "")
    if not path or _output_is_linked(saved) or not saved.is_file():
        return ""
    return str(saved)


def _context_options(kind: str) -> dict:
    """Browser options for one kind of window. A linked login is not loaded."""
    opts = {"viewport": {"width": VIEWPORT["width"], "height": VIEWPORT["height"]}, "ignore_https_errors": True,
            "accept_downloads": True}
    if VIEWPORT.get("mobile"):  # (Firefox has no mobile emulation: the size and touch only)
        opts["has_touch"] = True
        if (BROWSER.get("engine") or "chromium") != "firefox":
            opts["is_mobile"] = True
    if BASE_URL:
        opts["base_url"] = BASE_URL
    state = ""
    if kind == "user":
        state = _login_file(AUTH_STATE)
    elif kind.startswith("role:"):  # (another user role: its own saved login - never its password)
        state = _login_file(str(ROLE_STATES.get(kind[5:], "") or ""))
    elif kind.startswith("pool:"):  # (P3: a pool account's own saved login, made by its first sign-in)
        state = _login_file(str(_pool_state(int(kind[5:]))))
    if state:
        opts["storage_state"] = state
        if kind == "user":
            _SESSION["loaded"] = Path(state).stat().st_mtime
    if VIDEO_DIR and not _output_is_linked(Path(VIDEO_DIR)):
        # the video is complete when the window closes at the end of the run
        opts.update(record_video_dir=VIDEO_DIR, record_video_size={"width": VIEWPORT["width"], "height": VIEWPORT["height"]})
    return opts


@pytest.fixture(scope="session")
def _shared(browser):
    """ONE browser window per session for the whole test run (it doesn't open/close for every test):
    'guest' = a visitor, 'user' = logged in with the test account (only when the website has a login)."""
    shared = {}

    def make(kind):
        # (downloads are accepted so a download link can be checked: the browser keeps them in its own temporary
        # folder, deleted with the window - a test never saves a file anywhere)
        opts = _context_options(kind)
        context = browser.new_context(**opts)
        context.set_default_timeout(10000)
        context.set_default_navigation_timeout(NAV_TIMEOUT_MS)
        _guard(context)
        context.add_init_script(DIALOG_JS)
        try:
            context.expose_binding("__qaInp", _inp_add)
            context.expose_binding("__qaInpMade", _inp_made)
            context.add_init_script(INP_JS)
        except Exception:  # (interaction latency is then not measured; the tests run as before)
            pass
        if _CLOCK_SCRIPT:  # freezes Date at one instant; the snippet itself does not use the network
            context.add_init_script(_CLOCK_SCRIPT)
        if RECORD_TRACES:
            try:
                context.tracing.start(screenshots=True, snapshots=True)
            except Exception:
                pass
        if kind.startswith("pool:") and not opts.get("storage_state"):
            tab = context.new_page()
            ok = _sign_in_again(context, isolated_page=tab)  # (as the pool account: see _AsAccount)
            if ok and not _output_is_linked(_pool_state(int(kind[5:]))):
                context.storage_state(path=str(_pool_state(int(kind[5:]))))
            tab.close()
            if not ok:
                context.close()
                pytest.skip(f"Blocked: pool account {int(kind[5:]) + 1} (TEST_POOL_ACCOUNTS) could not sign in with the "
                            "recorded login form - the tests of its group were not run")
        shared[kind] = {"context": context, "page": context.new_page()}
        _to_front(shared[kind]["page"])  # (visible Chrome: its new window in front of the other programs)
        return shared[kind]

    def only(kind):
        """Visible Chrome: the run shows ONE window (Nov 3, 2026: several at once were hard to follow) - the other
        kinds' windows close; their logins stay saved and a later test of that kind opens its window again."""
        if HEADLESS:
            return
        for other in [k for k in shared if k != kind and (k in ("guest", "user") or k.startswith(("role:", "pool:")))]:
            try:
                shared.pop(other)["context"].close()
            except Exception:
                pass  # (its window was closed already)

    shared["make"], shared["only"] = make, only
    yield shared
    for kind in [k for k in shared if k == "guest" or k == "user" or k.startswith(("role:", "pool:"))]:
        try:
            shared[kind]["context"].close()
        except Exception:
            pass  # (its window was closed earlier)


def _name(item) -> str:
    return re.sub(r"[^a-zA-Z0-9_]+", "_", item.nodeid)[-100:]


def _redact_zip(path: Path) -> None:
    """A trace records what was typed and sent (also the test password): replace it with [REDACTED]."""
    path = Path(path)
    if _output_is_linked(path):
        return
    secrets = [s.encode("utf-8") for s in _secrets()]
    if not secrets or not path.exists():
        return
    tmp = path.with_suffix(".tmp")
    if _output_is_linked(tmp):
        return
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            for s in secrets:
                data = data.replace(s, REDACTED.encode())
            dst.writestr(info, data)
    tmp.replace(path)


STORAGE_RESET_PATH = "/__qa_storage_reset__"


def _login_storage(kind: str) -> dict:
    """{origin: [{name, value}]} - the web storage the saved login had ({} for a guest window)."""
    path = _login_file(AUTH_STATE) if kind == "user" or kind.startswith("pool:") else ""
    if not path:
        return {}
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(o.get("origin", "")).rstrip("/"): [i for i in o.get("localStorage") or [] if isinstance(i, dict)]
            for o in state.get("origins") or [] if o.get("origin")}


def _reset_web_storage(page, kind: str) -> None:
    """Every test starts from the same web storage: what the saved login had (a guest: nothing). A website that keeps
    state in localStorage / sessionStorage (a shopping cart, a wizard step, a filter) otherwise hands it from one test
    to the next in the shared window: the next test's 'Add to cart' button was already 'Remove'. A tiny blank page of
    the website's own origin is answered by the test browser itself (the website is not contacted), its storage is
    reset, and the test starts from about:blank as before. Cookies are handled as before (the login is kept)."""
    keep = _login_storage(kind)
    base = urlparse(BASE_URL) if BASE_URL else None
    origins = set(keep) | ({f"{base.scheme}://{base.netloc}"} if base and base.scheme and base.netloc else set())

    def blank(route):
        route.fulfill(status=200, content_type="text/html", body="<!doctype html><title>reset</title>")
    for origin in sorted(o for o in origins if o.startswith(("http://", "https://"))):
        url = origin + STORAGE_RESET_PATH
        try:
            page.route(url, blank)
            # (a page-side navigation: the guarded page.goto would first probe the address on the website itself)
            page.evaluate("(u) => { location.href = u; }", url)
            page.wait_for_url(url, timeout=5000)
            page.evaluate("(items) => { localStorage.clear(); sessionStorage.clear();"
                          " for (const i of items) localStorage.setItem(i.name, i.value); }",
                          [{"name": str(i.get("name")), "value": str(i.get("value"))} for i in keep.get(origin, [])])
        except Exception:
            pass
        finally:
            try:
                page.unroute(url, blank)
            except Exception:
                pass


@pytest.fixture
def page(_shared, request):
    """The shared tab, cleaned before each test so every test still starts fresh.
    Logged in with the test account when the website has a login, except for tests marked 'guest'."""
    kind = "user" if _login_file(AUTH_STATE) and not request.node.get_closest_marker("guest") \
        else "guest"
    logout = (Path(str(request.node.fspath)).name == "test_flows_ai.py"
              and request.node.name in json.loads(os.environ.get("QA_LOGOUT_TESTS", "[]")))
    if logout:
        kind = "guest"  # a new login, never the shared server session
    jira_case = (Path(str(request.node.fspath)).name in AI_FILES and request.node.name in
                 json.loads(os.environ.get("QA_JIRA_BROWSER_TESTS", "[]")))
    if logout or jira_case:
        # Approved cases each start from the original storage snapshot, including cookies and IndexedDB.
        old = _shared.pop(kind, None)
        if old:
            old["context"].close()
    pool_k = getattr(request.node, "_qa_pool", None)
    if pool_k is not None and kind == "user" and pool_k < len(_pool_active()):  # (P3: this group's own account)
        if not _pool_lease(pool_k, request.node.nodeid):
            pytest.skip(f"Not run: pool account {pool_k + 1} stayed in use by another worker for {POOL_WAIT_S:g} s "
                        "(QA_POOL_WAIT_S) - an account is never used by two workers at once")
        account = _AsAccount(pool_k).__enter__()

        def _give_back(node=request.node.nodeid):
            account.__exit__()
            _pool_release(pool_k, node)
        request.addfinalizer(_give_back)
        kind = f"pool:{pool_k}"
    Locator._qa_logout_until = 0
    Locator._qa_logout = logout
    _shared["only"](kind)
    tab = _shared.get(kind) or _shared["make"](kind)
    try:
        if tab["page"].is_closed():
            tab["page"] = tab["context"].new_page()
    except Exception:  # (its window / browser was closed by hand, or Chrome stopped): a new one, the login kept
        tab = _shared["make"](kind)
    context = tab["context"]
    p = tab["page"]
    if not _website_answers(context):  # the website stopped answering: this test is not run (no waiting for it)
        request.node._qa_down = True
        _status(p, "Website not answering", request.node.name, f"down since {_DOWN['since']} - this test is not run")
        pytest.skip(NOT_RUN_DOWN.format(why=_DOWN["why"], since=_DOWN["since"]))
    if kind == "guest":
        context.clear_cookies()  # (the logged-in session keeps its login cookies)
    reset = globals().get("_reset_web_storage")  # (tests may copy this fixture alone)
    if reset:
        current = globals().get("_CURRENT")
        if current is not None:  # (this set-up - the storage reset - is no step / event of the previous test)
            current["item"] = None
        reset(p, kind)
    p.goto("about:blank")
    _inp_reset()  # (this test's interactions only)
    _status(p, "Next test", request.node.name)  # (visible browser: say what comes, instead of an empty window)
    request.node._qa_page = p
    request.node._qa_kind = kind
    Locator._qa_test_name = request.node.name
    Locator._qa_guard = True  # protected clicks are refused in every generated test ...
    Locator._qa_strict = Path(str(request.node.fspath)).name in AI_FILES  # ... and AI code can't approve any
    Locator._qa_checkout = Path(str(request.node.fspath)).name in ORDER_FILES  # (the order journey: CHECKOUT_FLOW)
    request.node._qa_jira_actions = jira_case
    if BASE_URL and request.node._qa_jira_actions:
        p.goto(BASE_URL, wait_until="domcontentloaded")
    if logout and "qa_login" not in request.fixturenames:
        # A logout-only script expects an authenticated starting page. Use the
        # observed login form here without adopting or publishing a shared cookie.
        if not _sign_in_again(context, isolated_page=p):
            pytest.skip("Inconclusive: could not establish the approved isolated login prerequisite")
    tracing = False
    if RECORD_TRACES:
        try:
            context.tracing.start_chunk(title=request.node.name)
            tracing = True
        except Exception:
            pass

    cov = _cov_start(p) if JS_COVERAGE else None  # (how much of the website's JavaScript this test runs)

    # remember every listener this test adds (page.on(...)) so it can be removed afterwards
    added, real_on = [], p.on
    def tracked_on(event, handler):
        added.append((event, handler))
        return real_on(event, handler)
    p.on = tracked_on

    yield p
    Locator._qa_logout = False

    if cov is not None:
        _cov_save(cov)
    del p.on
    if tracing:  # keep the trace only when the test failed (it shows every step, with snapshots)
        try:
            if getattr(request.node, "_qa_trace", None) and not _output_is_linked(Path(request.node._qa_trace)):
                context.tracing.stop_chunk(path=request.node._qa_trace)
                _redact_zip(Path(request.node._qa_trace))
            else:
                context.tracing.stop_chunk()
        except Exception:
            pass
    if kind == "guest":  # a visitor test may have logged in (login journey): forget it, so the next visitor
        try:             # test is not logged in (cookies are cleared before each test; apps also keep logins here)
            if p.url.startswith("http"):
                p.evaluate("() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} }")
        except Exception:
            pass
    for event, handler in added:
        try:
            p.remove_listener(event, handler)
        except Exception:
            pass
    for extra in context.pages:  # close popups / new tabs the test opened
        if extra is not p:
            extra.close()


# ---- JavaScript coverage (Chromium): the covered byte ranges of every script a test ran (backend/jscov.py merges)
JS_COVERAGE = os.environ.get("QA_JS_COVERAGE") == "1" and (BROWSER.get("engine") or "chromium") == "chromium"  # (CDP)


def _cov_start(page):
    try:
        cdp = page.context.new_cdp_session(page)
        cdp.send("Profiler.enable")
        cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})
        return cdp
    except Exception:
        return None


def _cov_save(cdp) -> None:
    try:
        res = cdp.send("Profiler.takePreciseCoverage").get("result") or []
        cdp.send("Profiler.stopPreciseCoverage")
        cdp.detach()
    except Exception:
        return
    out = {}
    for script in res:
        url = script.get("url") or ""
        spans = sorted(((r["startOffset"], r["endOffset"], r["count"]) for f in script.get("functions") or []
                        for r in f.get("ranges") or []), key=lambda r: (r[0], -(r[1] - r[0])))
        if not url.startswith("http") or not spans:
            continue
        length = max(e for _s, e, _c in spans)
        marks = bytearray(length)
        for s, e, c in spans:
            marks[s:e] = (b"\x01" if c > 0 else b"\x00") * (e - s)
        covered, pos = [], 0
        while True:
            s = marks.find(1, pos)
            if s < 0:
                break
            e = marks.find(0, s)
            e = length if e < 0 else e
            covered.append([s, e])
            pos = e
        out[url] = {"length": length, "covered": covered}
    if out:
        d = RUN_DIR / "jscov"
        worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
        if not worker or worker in {".", ".."} or "/" in worker or "\\" in worker:
            return
        dest = d / f"tests_{worker}.jsonl"
        if _output_is_linked(d) or _output_is_linked(dest):
            return
        d.mkdir(exist_ok=True)
        if _output_is_linked(d) or _output_is_linked(dest):
            return
        try:
            with _open_no_follow(dest) as f:
                f.write(json.dumps(out) + "\n")
        except _LinkRefused:
            return


@pytest.fixture
def as_role(_shared):
    """as_role('viewer') -> a fresh tab signed in as that role (its saved login). Skipped when the role could not sign
    in while exploring."""
    def open_as(role: str):
        if role not in ROLE_STATES or not _login_file(str(ROLE_STATES[role])):
            pytest.skip(f"the role '{role}' has no saved login (it could not sign in while exploring)")
        tab = _shared.get(f"role:{role}") or _shared["make"](f"role:{role}")
        if tab["page"].is_closed():
            tab["page"] = tab["context"].new_page()
        tab["page"].goto("about:blank")
        return tab["page"]
    return open_as


# ---- forms that send data (Steps 4 + 5)
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
# analytics / tracking beacons: dropped silently (they are no answer of the form)
ANALYTICS = re.compile(r"google-analytics|googletagmanager|analytics|doubleclick|facebook\.com/tr|hotjar|segment\.io|"
                       r"mixpanel|clarity\.ms|sentry|newrelic|/collect\b|/beacon\b|/track\b|/log\b", re.I)


@pytest.fixture
def write_guard(page):
    """The page may NOT send data (production / test): every POST / PUT / PATCH / DELETE it tries is stopped and written
    down as {method, path, size}. A form test then knows: a wrong value sent NOTHING (refused), valid values WOULD
    have been sent (accepted) - without anything reaching the website."""
    tried = []

    def handle(route):
        req = route.request
        try:
            top = req.is_navigation_request() and req.frame.parent_frame is None
        except Exception:
            top = False
        if req.method in WRITE_METHODS:
            if not ANALYTICS.search(req.url):
                tried.append({"method": req.method, "path": urlparse(req.url).path,
                              "size": len(req.post_data_buffer or b"")})
            try:
                route.abort("blockedbyclient")
            except Exception:
                pass
            return
        if _abort_controlled(route, req.url, top):
            return
        try:
            route.fallback()
        except Exception:
            pass
    page.route("**/*", handle)
    yield tried
    try:
        page.unroute("**/*", handle)
    except Exception:
        pass


_TAGS = {"n": 0}


def _worker_account_tag() -> str:
    """The synthetic account this browser's worker was given. Empty when the suite has not prepared one.

    Same choice as data_lifecycle.account_tag_for_worker: gw0 is worker 1, and a cleaned record is left unused.
    """
    path = RUN_DIR / "qx_lifecycle.json"
    if _output_is_linked(path):
        return ""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    prepared = payload.get("prepared") if isinstance(payload, dict) else None
    if not isinstance(prepared, list):
        return ""
    digits = re.sub(r"\D", "", os.environ.get("PYTEST_XDIST_WORKER", ""))
    worker = int(digits) + 1 if digits else 1
    for pack in prepared:
        if not isinstance(pack, list):
            continue
        account = next((row for row in pack if isinstance(row, dict) and row.get("kind") == "account"), None)
        if not account or account.get("state") != "ready" or int(account.get("worker") or 0) != worker:
            continue
        return str(account.get("tag") or "")
    return ""


@pytest.fixture
def qa_tag():
    """new_tag() -> 'qa-<run>-<n>': test data a staging run creates carries it, so it can be found and cleaned up.

    When this worker has a ready lifecycle record, the tag starts with that record so the form data is the worker's own.
    """
    run = re.sub(r"\D", "", os.environ.get("QA_RUN_ID", ""))[-6:] or "run"
    worker = re.sub(r"\D", "", os.environ.get("PYTEST_XDIST_WORKER", "")) or "0"
    owned = _worker_account_tag()

    def new_tag():
        _TAGS["n"] += 1
        if owned:
            return f"{owned}-{_TAGS['n']}"
        return f"qa-{run}-{worker}{_TAGS['n']}"
    return new_tag


@pytest.fixture
def track_created():
    """record(what, tag, where, status) - everything a staging test created (runs/<run>/created.jsonl): the report
    says what was cleaned up, and what is left for manual cleanup."""
    def record(what: str, tag: str, where: str, status: str = "created"):
        path = RUN_DIR / "created.jsonl"
        if _output_is_linked(path):
            return
        line = json.dumps({"what": what, "tag": tag, "where": where, "status": status, "time": time.time()})
        try:
            with _open_no_follow(path) as f:
                f.write(line + "\n")
        except _LinkRefused:
            return
    return record


@pytest.fixture
def created_so_far():
    """Everything the run created so far (for the cleanup at the end)."""
    f = RUN_DIR / "created.jsonl"
    if _output_is_linked(f) or not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


@pytest.fixture
def qa_login():
    """(user name, password) of the TEST account from .env (TEST_USERNAME / TEST_PASSWORD).
    Read when the test runs, so the password is never written into a test file."""
    user, password = os.environ.get("TEST_USERNAME", ""), os.environ.get("TEST_PASSWORD", "")
    if not (user and password):
        pytest.skip("no test account: set TEST_USERNAME and TEST_PASSWORD in .env")
    return user, password


def _why(error: str) -> str:
    """Playwright's long error log -> the reason in plain words (shown in the report)."""
    m = re.search(r"(<[a-z]+[^>]{0,80}>)[^\n]{0,20}intercepts pointer events", error)
    if "intercepts pointer events" in error:
        return ("it is covered by another part of the page" + (f" ({m.group(1)} is on top of it)" if m else "")
                + ", so a person can't click it there")
    if "element is not visible" in error:
        return "it is not visible on the page"
    if "outside of the viewport" in error:
        return "it is outside the visible part of the page"
    if "not enabled" in error:
        return "it is disabled"
    if "Page.goto" in error and "Timeout" in error:
        return "the page took too long to open"
    if "resolved to 0 elements" in error or ("waiting for locator" in error and "Timeout" in error):
        return "it was not found on the page"
    return ""


@pytest.fixture
def run_steps(page, console_errors, request):
    """Runs a large end-to-end test case step by step. Every step runs, even after one fails, and the
    test fails at the end with the list of the steps that failed (so one problem doesn't hide the others)."""
    import inspect

    def run(steps):
        failed, skipped = [], []
        for n, (title, step) in enumerate(steps, start=1):
            args = {"page": page, "console_errors": console_errors}
            try:
                if "qa_login" in inspect.signature(step).parameters:
                    args["qa_login"] = request.getfixturevalue("qa_login")
                step(**{k: v for k, v in args.items() if k in inspect.signature(step).parameters})
            except pytest.skip.Exception as e:
                skipped.append(f"step {n} '{title}': {e}")
            except TestTimeout:
                raise
            except Exception as e:
                msg = str(e).strip().splitlines()[0][:300] if str(e).strip() else type(e).__name__
                why = _why(str(e))
                # keep the element's address in the message (self-healing needs it to repair the step)
                loc = re.search(r"waiting for (locator\((['\"]).+?\2\))", str(e))
                failed.append(f"step {n} '{title}' failed: {type(e).__name__}: {msg}" + (f" - {why}" if why else "")
                              + (f" [{loc.group(1)}]" if loc and loc.group(1) not in msg else ""))
        if failed:
            raise AssertionError(f"{len(failed)} of {len(steps)} steps failed:\n" + "\n".join(failed))
        if skipped and len(skipped) == len(steps):
            pytest.skip("; ".join(skipped))
    return run


# A visitor's page asks the server "who is logged in?" and gets 401: normal for a visitor, not the website's error
VISITOR_401 = re.compile(r"Failed to load resource.*status of 401|\bunauthori[sz]ed\b", re.I)


def _foreign_load_error(m) -> bool:
    """'Failed to load resource' for ANOTHER website's file (a tracker, an ad): no JavaScript error of this website."""
    if not m.text.startswith("Failed to load resource"):
        return False
    try:
        host = urlparse((m.location or {}).get("url") or "").hostname or ""
    except Exception:
        return False
    return bool(host) and bool(ALLOWED_HOSTS) and not _approved(host)


# A style / font / picture asked for over http:// on an https:// page: the browser blocks it (or loads it over https).
# Worth fixing - the crawler reports it once for the site - but it is no JavaScript error and breaks nothing a visitor
# does, so it is a WARNING here, never a failed test (a practice shop: Google Fonts over http failed every
# journey and 13 checks). An insecure SCRIPT or data request stays an error: that can break the page.
PASSIVE_MIXED = re.compile(r"Mixed Content:.*\binsecure (stylesheet|font|image|video|audio|favicon|element)\b", re.I)
# the website complains that a tracker did not load - the sandbox stopped it (AD_RX): ours, a warning
# (practicesoftwaretesting.com: "Failed to load Google Analytics script" failed 2 journeys; backend/safety.py)
TRACKER_SAID = re.compile(os.environ.get("QA_TRACKER_SAID_RX") or r"(?!x)x", re.I)


def _ours(text: str) -> bool:
    return bool(PASSIVE_MIXED.search(text) or TRACKER_SAID.search(text))


def _is_error(m, guest: bool) -> bool:
    return (m.type == "error" and "ERR_BLOCKED_BY_CLIENT" not in m.text and not _foreign_load_error(m)
            and not _ours(m.text) and not (guest and VISITOR_401.search(m.text)))


def _last_step() -> str:
    item = _CURRENT["item"]
    steps = getattr(item, "_qa_steps", None) if item is not None else None
    return f" (after: {steps[-1]['text']})" if steps else ""


@pytest.fixture
def console_errors(page, request):
    """The website's errors while the test runs: console errors, uncaught exceptions and its own server's HTTP 5xx
    answers - each with the step that caused it. Console WARNINGS are written down with the result, never failed."""
    errors = []  # (a request the sandbox blocked is not the website's error)
    guest = getattr(request.node, "_qa_kind", "") == "guest"
    warnings = request.node.__dict__.setdefault("_qa_warnings", [])
    page.on("console", lambda m: errors.append(m.text + _last_step()) if _is_error(m, guest) else
            warnings.append(m.text[:200]) if (m.type == "warning" or _ours(m.text))
            and len(warnings) < 20 else None)
    page.on("pageerror", lambda e: (warnings.append(f"JS exception: {e}"[:200]) if len(warnings) < 20 else None)
            if TRACKER_SAID.search(str(e)) else errors.append(f"JS exception: {e}{_last_step()}"))

    def server_error(resp):
        try:
            host = (urlparse(resp.url).hostname or "").lower()
            if resp.status >= 500 and ALLOWED_HOSTS and _approved(host):  # (never another website's tracker)
                errors.append(f"HTTP {resp.status} from the website's server: {resp.request.method} "
                              f"{urlparse(resp.url).path}{_last_step()}")
        except Exception:
            pass
    page.on("response", server_error)
    return errors


# screenshots of another browser / size than the default say so in their name (two runs' pictures never look alike)
_SHOT_TAG = "" if (BROWSER.get("name"), VIEWPORT.get("name")) == ("chromium", "desktop") else \
    "_" + re.sub(r"[^a-z0-9]+", "-", f"{BROWSER.get('name')}-{VIEWPORT.get('name')}".lower())


def _record(entry):
    if _output_is_linked(RESULTS_FILE):
        return
    entry = {k: _redact(v) for k, v in entry.items()}  # (the test password never reaches the results)
    try:
        with _open_no_follow(RESULTS_FILE) as f:
            f.write(json.dumps(entry) + "\n")
    except _LinkRefused:
        return


def _required_results(item) -> list[str]:
    """The expected results an owner's / Jira test case quotes: the generator writes them next to the test as
    QA_EXPECTS_<test name> = [...] (a module constant, so a rewrite of the test function keeps them)."""
    module = getattr(item, "module", None)
    wanted = getattr(module, f"QA_EXPECTS_{getattr(item, 'originalname', None) or item.name}", None) if module else None
    return [str(q) for q in wanted if str(q).strip()] if isinstance(wanted, (list, tuple)) else []


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    # record the test-body result, or a setup/teardown error (and a test not run because the website was down)
    down = rep.when == "setup" and rep.skipped and (getattr(item, "_qa_down", False) or
                                                   getattr(item, "_qa_blocked", False))
    if rep.when == "call" or (rep.when in ("setup", "teardown") and rep.failed) or down:
        entry = {
            "nodeid": item.nodeid,
            "file": Path(str(item.fspath)).name,
            "test": item.name,
            "browser": BROWSER.get("name"), "viewport": VIEWPORT.get("name"),
            "outcome": rep.outcome if rep.when == "call" or down else "error",
            "duration_s": round(rep.duration, 2),
            "pytest_outcome": rep.outcome,
            "passed_assertions": getattr(item, "_qa_assertion_evidence", []),
            "dom_reads": getattr(item, "_qa_dom_reads", []),
            "failed_expect_lines": getattr(item, "_qa_failed_assertion_lines", []),
            "checks": getattr(item, "_qa_checks", 0),
            "error": None,
            "error_type": None,
            "screenshot": None,
            "trace": None,
            "url": None,
        }
        out = (rep.capstdout or "").splitlines() if rep.when == "call" else []
        said = lambda tag: [ln[len(f"[qa-{tag}] "):] for ln in out if ln.startswith(f"[qa-{tag}] ")]  # noqa: E731
        if rep.when == "call" and rep.passed and not entry["checks"]:
            # nothing was checked: a pass would prove nothing
            entry["outcome"] = "inconclusive"
            entry["error"] = "The test ran without failing, but it did not check anything (no assert / expect ran)."
        need = globals().get("_required_results")  # (tests may copy this hook alone)
        required = need(item) if need and rep.when == "call" and rep.passed else []
        missing = [q for q in required if not any(q.casefold() in c.casefold()
                                                  for c in getattr(item, "_qa_checked", []))]
        if missing:  # the result the test case quotes was never checked (e.g. its check sat in a branch not taken)
            entry["outcome"] = "inconclusive"
            entry["error"] = ("The test ran without failing, but the expected result its test case quotes was never "
                              "checked: " + "; ".join(repr(q) for q in missing)[:400])
        if rep.passed and said("inconclusive"):  # the test could not establish the expected result: `_inconclusive()`
            entry["outcome"] = "inconclusive"
            entry["error"] = "Inconclusive: " + "; ".join(dict.fromkeys(said("inconclusive")))[:500]
        # steps this website did not allow (e.g. no quantity control in the cart): `_note()` printed them
        notes = said("note")
        if notes:
            entry["note"] = "; ".join(dict.fromkeys(notes))[:400]
        if said("evidence"):  # screenshots a test kept as the evidence of a step ('before: test_x_before.png')
            entry["evidence"] = said("evidence")[:12]
        if said("step"):  # the steps of a journey that were verified, in order (`_step_ok()`)
            verified = said("step")
            entry["steps"] = verified[:MAX_STEPS]
            if len(verified) > MAX_STEPS:  # (said, never cut silently)
                entry["steps_left_out"] = len(verified) - MAX_STEPS
        p_inp = getattr(item, "_qa_page", None) if rep.when == "call" else None
        if p_inp is not None and "_interaction_summary" in globals():
            try:
                inter = None if p_inp.is_closed() else _interaction_summary(p_inp)
            except Exception:
                inter = None
            if inter:
                entry["interaction"] = inter
        if getattr(item, "_qa_warnings", None):  # (the browser's console warnings: listed, never a failure)
            entry["warnings"] = list(dict.fromkeys(item._qa_warnings))[:10]
        live = list(getattr(item, "_qa_steps", []))  # every step it did, in order - the failing one marked
        if live:
            if rep.failed and not any(s.get("ok") is False for s in live):
                reason = (call.excinfo.exconly().splitlines()[0] if call.excinfo is not None else "failed")[:120]
                live.append({"text": f"Check failed: {reason}", "ok": False, "t": live[-1].get("t")})
            entry["live_steps"] = live
        if rep.skipped and isinstance(rep.longrepr, tuple):  # why it was skipped (e.g. "Blocked: ...")
            entry["error"] = str(rep.longrepr[2]).removeprefix("Skipped: ")[:500]
        if rep.skipped and (getattr(item, "_qa_logged_out", False) or
                            str(entry.get("error") or "").startswith("Inconclusive:")):
            entry["outcome"] = "inconclusive"
        if rep.failed:  # the start (which check, "element(s) not found") AND the end (call log, page snapshot)
            text = str(rep.longreprtext)
            entry["error"] = text if len(text) <= 2500 else text[:1200] + "\n[...]\n" + text[-1300:]
            if call.excinfo is not None:
                entry["error_type"] = call.excinfo.typename
            p = getattr(item, "_qa_page", None)
            if p is not None and not p.is_closed():
                path = SHOT_DIR / f"{_name(item)}{_SHOT_TAG}_{int(time.time())}.png"
                try:
                    entry["url"] = p.url
                    if not _output_is_linked(SHOT_DIR) and not _is_link(path):
                        p.screenshot(path=str(path), full_page=True)
                        entry["screenshot"] = str(path)
                except Exception:
                    pass
                # what the page REALLY showed when the AI-written test failed (a page exploring may never have
                # reached: a filled cart, a checkout step) - the evidence self-healing rewrites the test from
                if entry["file"] in AI_FILES:
                    try:
                        entry["live_page"] = p.evaluate(LIVE_PAGE_JS)
                    except Exception:
                        pass
                # the session ended DURING the test: the login page is no failure of the page this test is about
                if rep.when == "call" and str(getattr(item, "_qa_kind", "")).startswith(("user", "pool:")) and _logged_out(p):
                    entry["outcome"] = "inconclusive"
                    entry["error"] = LOGGED_OUT + "\n" + entry["error"]
            if RECORD_TRACES and rep.when == "call" and not _output_is_linked(TRACE_DIR):
                TRACE_DIR.mkdir(parents=True, exist_ok=True)
                item._qa_trace = str(TRACE_DIR / f"{_name(item)}.zip")
                entry["trace"] = item._qa_trace
        if entry["outcome"] == "inconclusive" and not entry.get("screenshot"):
            p = getattr(item, "_qa_page", None)
            if p is not None and not p.is_closed():
                try:
                    path = SHOT_DIR / f"{_name(item)}{_SHOT_TAG}_{int(time.time())}.png"
                    if not _output_is_linked(SHOT_DIR) and not _is_link(path):
                        p.screenshot(path=str(path), full_page=True)
                        entry.update(screenshot=str(path), url=p.url)
                except Exception:
                    pass  # the unavailable screenshot is not a passing check
        _event(entry.get("error") or "Test finished", entry["outcome"], checks=entry["checks"])
        _record(entry)
    if rep.when == "call":
        _CURRENT["item"] = None


def pytest_collectreport(report):
    # a generated file that can't even be imported
    if report.failed:
        _record({"nodeid": report.nodeid, "file": Path(report.nodeid).name, "test": "(collection)",
                 "outcome": "error", "duration_s": 0, "error": str(report.longreprtext)[-2500:],
                 "error_type": "CollectionError", "screenshot": None, "url": None, "checks": 0, "trace": None})
