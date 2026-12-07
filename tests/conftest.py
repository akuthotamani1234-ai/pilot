"""The tester's own tests must not depend on your .env (no AI calls, no visible browser, no slow motion,
no real test account). These values are set before backend.config reads .env, so they win."""
import os

# The owner's .env is not read at all (backend/config.py _load_dotenv): its credentials, service addresses, caps and
# sampling never reach these tests or the processes they start - the same as on a machine without a .env. The values
# below still win over the shell's own environment.
os.environ["QPILOT_IGNORE_DOTENV"] = "1"
os.environ.update({
    "LLM_PROVIDER": "none", "LLM_MODEL": "", "HEADLESS": "true", "SLOW_MO_MS": "0", "MAX_PAGES": "0", "MAX_DEPTH": "0",
    "AUTO_REGISTER": "false", "TEST_USERNAME": "", "TEST_PASSWORD": "", "TEST_WORKERS": "1", "ALLOWED_HOSTS": "",
    "EXCLUDE_PATHS": "", "LOGIN_URL": "",
    # the installation's hard caps at their code defaults (backend/config.py): an owner's lower caps in .env changed
    # what the execution-profile tests read ("up to 500 pages" instead of the 2000 they request)
    "HARD_PAGE_CAP": "5000", "LLM_BUDGET_USD": "2",
    # (and an owner's product sampling: SWARM_SAMPLE=3 made discovery visit 3 of the demo store's products)
    "SWARM_SAMPLE": "0", "LOGIN_USER_SELECTOR": "", "LOGIN_PASSWORD_SELECTOR": "",
    "LOGIN_SUBMIT_SELECTOR": "", "LOGIN_SUCCESS_TEXT": "", "LOGIN_SUCCESS_URL": "", "QA_REQUIREMENTS": "",
    "CRAWL_SCOPE": "auto", "MAX_HEAL_ROUNDS": "2", "VISION": "auto", "VISION_MAX_FAILURES": "60",
    # live screens are for watching a run; they change worker timing that crawl tests count on (test_live_swarm.py)
    "QA_LIVE_FRAMES": "false",
    # crawl tests count requests in a fixed order; the parallel control learners have their own tests
    "EXPLORE_WORKERS": "0",
    # the applications' feature inventories (backend/inventory.py) of test runs never land in the repository
    "QPILOT_INVENTORY_DIR": os.path.join(__import__("tempfile").gettempdir(), "qpilot-test-inventory"),
})


# ---------------------------------------------------------------- the generated tests' conftest, loaded in-process
# backend/templates/conftest.py is made for a generated-test run: loading it patches Playwright's classes for the
# whole process (Page.goto refuses checkout and payment pages, Locator clicks are guarded, page.request only reads...)
# and adds pytest.qa_step. A test of this repo that loads it must leave the next tests an unpatched Playwright,
# or they skip ("Blocked: checkout or payment ...") or behave differently depending on which worker ran what before.

import importlib.util
from pathlib import Path

import pytest

_TEMPLATE_CONFTEST = Path(__file__).resolve().parent.parent / "backend" / "templates" / "conftest.py"


def _patchable():
    """The Playwright classes the template conftest patches."""
    from playwright._impl._sync_base import SyncBase
    from playwright.sync_api import APIRequestContext, Locator, Page
    return (Page, Locator, APIRequestContext, SyncBase)


def _snapshot() -> dict:
    snap = {cls: dict(vars(cls)) for cls in _patchable()}
    snap[pytest] = {"qa_step": vars(pytest).get("qa_step", _MISSING)}
    return snap


_MISSING = object()


def _restore(snap: dict) -> None:
    for owner, before in snap.items():
        if owner is pytest:
            if before["qa_step"] is _MISSING:
                vars(pytest).pop("qa_step", None)
            else:
                pytest.qa_step = before["qa_step"]
            continue
        now = dict(vars(owner))
        for name in now.keys() - before.keys():
            delattr(owner, name)
        for name, value in before.items():
            if now.get(name, _MISSING) is not value:
                setattr(owner, name, value)


def _changes(snap: dict) -> list[str]:
    out = []
    for owner, before in snap.items():
        if owner is pytest:
            if vars(pytest).get("qa_step", _MISSING) is not before["qa_step"]:
                out.append("pytest.qa_step")
            continue
        now = vars(owner)
        out += [f"{owner.__name__}.{n}" for n in sorted(set(now) ^ set(before))]
        out += [f"{owner.__name__}.{n}" for n in sorted(set(now) & set(before)) if now[n] is not before[n]]
    return out


# ---------------------------------------------------------------- symbolic links on Windows
# Several hundred tests plant a symbolic link to prove it is refused. Windows lets an account create one only with
# Developer Mode on or in an administrator shell; otherwise os.symlink fails with WinError 1314 and the test errors in
# its own setup. A link to a FOLDER is then planted as a directory junction (no privilege needed; the checks must
# refuse it as well, so the test still proves the refusal); a test that needs a link to a FILE is skipped with that
# reason (never passed). Nothing changes on Linux / macOS, or on Windows when links are allowed.
# (tests/test_windows_links.py checks junctions directly.)
ERROR_PRIVILEGE_NOT_HELD = 1314
SYMLINK_SKIP = ("environment restriction: Windows refused to create a symbolic link (WinError 1314 - Developer Mode is "
                "off and this is not an administrator shell), so this link-refusal check could not be set up here")


def symlink_refused(error: OSError) -> bool:
    return getattr(error, "winerror", None) == ERROR_PRIVILEGE_NOT_HELD


def _directory_target(src, dst, *_args, **_kwargs) -> str | None:
    """The absolute folder a refused link points to, when it is a folder (a relative target is relative to the
    link's folder)."""
    target = os.path.join(os.path.dirname(os.fspath(dst)), os.fspath(src))
    return os.path.abspath(target) if os.path.isdir(target) else None


def skip_when_symlink_refused(real, junction=None):
    """os.symlink for the tests when Windows refuses a link for lack of privilege: a link to a FOLDER is planted as a
    directory junction instead (no privilege needed - and every link check must refuse a junction too, so the test
    still proves the refusal); a link to a file has no unprivileged equivalent: that test is skipped with the reason."""
    def symlink(src, dst, *args, **kwargs):
        try:
            return real(src, dst, *args, **kwargs)
        except OSError as error:
            if not symlink_refused(error):
                raise
            folder = _directory_target(src, dst, *args, **kwargs)
            if folder and junction is not None:
                return junction(folder, os.path.abspath(os.fspath(dst)))
            pytest.skip(SYMLINK_SKIP)
    return symlink


def _symlinks_allowed() -> bool:
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.symlink(tmp, os.path.join(tmp, "probe"), target_is_directory=True)
        except OSError as error:
            return not symlink_refused(error)
    return True


def pytest_report_header(config):
    if os.name == "nt":
        return ("symbolic links: " + ("can be created" if _symlinks_allowed() else
                                      "NOT allowed for this account (WinError 1314) - folder links are planted as "
                                      "directory junctions, tests that need a FILE link are skipped"))


@pytest.fixture(autouse=True)
def _symlink_capability(monkeypatch):
    if os.name == "nt":  # (Path.symlink_to calls os.symlink)
        import _winapi
        monkeypatch.setattr(os, "symlink", skip_when_symlink_refused(os.symlink, _winapi.CreateJunction))


@pytest.fixture
def template_conftest():
    """Load backend/templates/conftest.py as a module; Playwright and pytest are restored after the test."""
    snap = _snapshot()
    loaded = []

    def load(name: str = "qa_template_conftest"):
        spec = importlib.util.spec_from_file_location(name, _TEMPLATE_CONFTEST)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        loaded.append(module)
        return module
    yield load
    _restore(snap)


@pytest.fixture(autouse=True)
def _playwright_left_unpatched(request):
    """Every test leaves Playwright's classes as it found them (catches the next in-process load of the template)."""
    snap = _snapshot()
    yield
    changed = _changes(snap)
    if changed:
        _restore(snap)  # (the next tests still get a clean Playwright)
        pytest.fail(f"{request.node.nodeid} left Playwright patched: {', '.join(changed[:8])}. Load "
                    "backend/templates/conftest.py through the template_conftest fixture.", pytrace=False)


# ---------------------------------------------------------------- the execution preflight (backend/execution_preflight)
# Starting a Jira execution now checks the AI and opens the website once in a real browser. Tests that start an
# execution with a replaced run launcher get a ready stub instead - no network, no AI. Tests of the preflight itself
# are marked real_preflight.

@pytest.fixture(autouse=True)
def _execution_preflight_stub(request, monkeypatch):
    import backend.execution_preflight as pre
    monkeypatch.setattr(pre, "probe_provider", lambda ai, key: ai)
    if request.node.get_closest_marker("real_preflight"):
        return
    monkeypatch.setattr(pre, "ai_status", lambda requested="", model="", api_key="": {
        "requested": requested, "configured": "stub", "privacy_mode": "local", "model": model, "provider": requested,
        "ready": True, "reason": "", "recovery": ""})
    monkeypatch.setattr(pre, "browser_probe", lambda url, timeout_s=25: {
        "ok": True, "browser": True, "login_form": False, "title": "", "final_url": url, "error": ""})


# ---------------------------------------------------------------- one test's background run never blocks the next
# backend.server keeps the runs in process-wide registries (jobs, rechecks). Under pytest-xdist one worker runs many
# tests in a row; a run a previous test started in the background (still "running" when that test ended) made the next
# test see "A test is already running" or a scheduled test wait. Each test starts with no running entries from
# earlier tests (they are parked and put back after it; finished entries stay). The registries are emptied IN PLACE:
# other modules hold these very dicts (replacing them made /api/mcp/jobs read a stale registry).

@pytest.fixture(autouse=True)
def _isolated_run_registry():
    # (in place: other modules keep a reference to these very dicts - mcp_api.register_mcp_api(app, jobs, ...))
    import sys
    server = sys.modules.get("backend.server")
    if server is None:
        yield
        return
    parked = {}
    for name, running in (("jobs", lambda v: v.get("status") == "running"), ("rechecks", lambda v: v.get("running"))):
        registry = getattr(server, name)
        parked[name] = {k: registry.pop(k) for k in [k for k, v in list(registry.items())
                                                     if isinstance(v, dict) and running(v)]}
    yield
    for name, entries in parked.items():  # (an earlier test's background run gets its entry back)
        registry = getattr(server, name)
        for k, v in entries.items():
            registry.setdefault(k, v)

pytest_plugins = ("tests.atlassian_fixtures",)


# The evidence analysis history (backend/evidence.py History) rotates planners through an application's evidence
# across RUNS. Each test is its own application history: one test's analysed evidence never reorders another's.
@pytest.fixture(autouse=True)
def _isolated_evidence_history(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("QPILOT_EVIDENCE_HISTORY_DIR", str(tmp_path_factory.mktemp("evidence-history")))


# The cross-process AI coordinator (backend/llm/coordination.py) keeps reservations in a shared SQLite file: each test
# gets its own, so one test's requests never hold another's slots or budget.
@pytest.fixture(autouse=True)
def _isolated_ai_coordination(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("QPILOT_AI_COORD_DB", str(tmp_path_factory.mktemp("ai-coord") / "coord.sqlite"))


# The requirements database (backend/atlassian/store.DEFAULT_DB = runs/.requirements.sqlite) holds the user's own
# Jira / Confluence workspace (approvals and the audit log sit beside it). A test that opens them without a path (e.g. a run's Jira defect PROPOSAL,
# integrations.create_jira_issues) gets its own file - never the real one.
@pytest.fixture(autouse=True)
def _isolated_requirements_db(monkeypatch, tmp_path_factory):
    import backend.approvals as approvals
    import backend.atlassian.store as store
    import backend.audit_store as audit_store
    folder = tmp_path_factory.mktemp("requirements-db")
    monkeypatch.setattr(store, "DEFAULT_DB", folder / "requirements.sqlite")
    monkeypatch.setattr(approvals, "DEFAULT_DB", folder / "approvals.sqlite")  # (a proposal's approval record)
    monkeypatch.setattr(audit_store, "DEFAULT_DB", folder / "audit.sqlite")  # (and its audit events)
