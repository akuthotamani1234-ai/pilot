"""Studio API for Requirements Intelligence (Jira Cloud + Confluence Cloud), under /api/requirements.

Every route: who is asking and in which tenant comes from dashboard_auth.authorize (never from the request), the
role must allow the action (rbac), and every read and write of the store is filtered by that tenant.

  run.read       look: connections, projects, types, spaces, preview, items, versions, analyses, coverage, history
  run.write      do: test a connection, validate JQL, import, analyse
  tenant.manage  change connections and their tokens (admin)
  review.write   accept / reject a suggestion (a named, signed-in reviewer; recorded as such)
  audit.read     the requirements audit trail

Studio login off (localhost, one person): everything runs in the 'local' tenant as 'local-user'.

Tokens: PUT .../token stores one (write-only); no answer, log, error or audit entry ever contains it. Atlassian is
only READ (backend/atlassian/client.py refuses anything else). Importing never runs tests: test generation and runs
come with later phases, and /capabilities says which actions exist today.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import execution_preflight
from .atlassian import analysis as an, bridge, confluence, credentials, jira, store, sync, workflow
from .atlassian.client import AtlassianError, Client
from .atlassian.models import (
    DEFAULT_TOKEN_REF,
    ISSUE_KEY,
    PAGE_ID,
    Classification,
    Connection,
    ImportFilter,
    Product,
    SourceKind,
    safe_error,
)
from .safety import redact

ACTION_PREFIX = "requirements."
PREFLIGHT_PROBE = None  # (tests replace the real browser probe; None = open the page in the run's Chromium)
CLIENT_BASE_URL = ""  # tests only: a local mock site on 127.0.0.1 (client.Client refuses anything else)
MAX_JOBS = 200

# Which workspace actions exist in this build. Later phases switch theirs on; the Studio shows the rest as coming.
CAPABILITIES = {
    "import_requirements": True, "analyze_requirements": True, "review_suggestions": True,
    "generate_test_cases": True, "run_selected_tests": True, "run_impacted_tests": True,
    "run_all_approved_tests": True, "traceability": True, "defects": True, "writeback_proposals": True,
    "jira_write_back": False,  # (True only when the server owner sets QPILOT_JIRA_WRITEBACK=1; see capabilities())
}
COMING = {"jira_write_back": "off: the server owner must allow it (QPILOT_JIRA_WRITEBACK=1), a workspace admin "
                             "switches it on with a separate write token, and a named person approves every write"}


# ---------------------------------------------------------------- who is asking

def _context(authorization: str | None, x_qa_token: str | None, action: str) -> dict:
    from .dashboard_auth import auth_mode, authorize, reviewer_identity
    mode = auth_mode()
    if mode == "none":
        return {"tenant": credentials.LOCAL_TENANT, "actor": "local-user", "reviewer": "local-user", "mode": mode}
    verdict = authorize(authorization, x_qa_token=x_qa_token, action=action)
    if not verdict.get("ok"):
        raise HTTPException(403 if verdict.get("role") else 401, verdict.get("reason") or "unauthorized")
    if mode in ("principal", "oidc"):
        tenant = str(verdict.get("tenant_id") or "").strip()
        if not tenant:
            raise HTTPException(403, "principal has no tenant")
        who = str(verdict.get("principal_id") or "")
        return {"tenant": tenant, "actor": who, "reviewer": reviewer_identity(verdict), "mode": mode}
    # (a shared bearer / webhook token: the owner's single-tenant automation, not a person)
    return {"tenant": credentials.LOCAL_TENANT, "actor": f"{mode}-token", "reviewer": None, "mode": mode}


def _can_review(authorization: str | None, x_qa_token: str | None, ctx: dict) -> bool:
    """A named person whose role may decide reviews (what the review route itself will require)."""
    if not ctx["reviewer"]:
        return False
    if ctx["mode"] == "none":
        return True
    from .dashboard_auth import authorize
    return bool(authorize(authorization, x_qa_token=x_qa_token, action="review.write").get("ok"))


def _audit(ctx: dict, action: str, allowed: bool, **detail) -> None:
    try:
        import json

        from . import audit_store
        audit_store.record_audit(actor=ctx["actor"], action=ACTION_PREFIX + action, allowed=allowed,
                                 tenant_id=ctx["tenant"], detail=redact(json.dumps(detail, default=str))[:1000])
    except Exception:
        pass


def _db():
    return store.connect()


def _connection(db, ctx: dict, connection_id: str, product: Product | None = None) -> Connection:
    try:
        conn = store.get_connection(db, ctx["tenant"], connection_id)
    except ValueError as error:
        raise HTTPException(409, safe_error(error)) from None
    if conn is None:
        raise HTTPException(404, "No such connection in your workspace.")
    if product is not None and conn.product != product:
        raise HTTPException(400, f"This is a {conn.product.value} connection.")
    return conn


def _client(ctx: dict, conn: Connection, *, token: str | None = None) -> Client:
    if token is None:
        resolver = credentials.resolver(ctx["tenant"], site=conn.site_url)
    else:
        def resolver(name: str) -> str:
            return token if name == conn.token_ref else ""
    return Client(conn, secret=resolver, base_url=CLIENT_BASE_URL,
                  max_retries=3,
                  max_wait=30.0)


def _atlassian_error(error: Exception) -> HTTPException:
    """A meaningful, secret-free answer for an Atlassian failure."""
    if isinstance(error, AtlassianError):
        status = {"auth_missing": 412, "auth_expired": 401, "forbidden": 403, "not_found": 404, "bad_request": 400,
                  "rate_limited": 429}.get(error.kind, 502)
        hint = {"auth_missing": "Add the API token for this connection.",
                "auth_expired": "The token was refused: replace it (Atlassian tokens expire or can be revoked).",
                "forbidden": "The account has no permission for this.",
                "rate_limited": "Atlassian is limiting requests: try again in a minute.",
                "network": "Atlassian could not be reached: check the network and try again."}.get(error.kind, "")
        return HTTPException(status if status != 401 else 424, {"kind": error.kind, "message": safe_error(error),
                                                                "hint": hint})
    return HTTPException(400, {"kind": "invalid", "message": safe_error(error), "hint": ""})


def _public(conn: Connection, tenant: str) -> dict:
    data = conn.model_dump(mode="json")
    data["credential"] = credentials.status(tenant, conn.token_ref, site=conn.site_url)
    return data


def _token(ctx: dict, conn: Connection) -> str:
    return credentials.resolver(ctx["tenant"], site=conn.site_url)(conn.token_ref) or ""


def _conn_state(db, ctx: dict, conn: Connection) -> dict:
    """Where this connection stands - from the last REAL call to Atlassian (connection_status.py), never from a saved
    token alone."""
    from .atlassian import connection_status
    return connection_status.state(_statedb(db), ctx["tenant"], conn, _token(ctx, conn))


def _statedb(db):
    from .atlassian import connection_status
    connection_status.connect_schema(db)
    return db


def _check(db, ctx: dict, conn: Connection) -> dict:
    """Ask Atlassian now (Jira: who am I + projects; Confluence: spaces), record the outcome, return the detail.
    Raises the HTTPException the UI shows when it fails."""
    from .atlassian import connection_status
    token = _token(ctx, conn)
    client = _client(ctx, conn, token=token)
    try:
        if conn.product == Product.jira:
            who = jira.myself(client)
            detail = {"account": who["display_name"] or who["account_id"], "active": who["active"],
                      "projects": len(jira.projects(client))}
        else:
            detail = {"spaces": len(confluence.spaces(client))}
    except (AtlassianError, ValueError) as error:
        kind = getattr(error, "kind", "invalid")
        connection_status.record(_statedb(db), ctx["tenant"], conn, token, False, kind, safe_error(error))
        raise _atlassian_error(error) from None
    connection_status.record(_statedb(db), ctx["tenant"], conn, token, True)
    return detail


# ---------------------------------------------------------------- import jobs (background, cancellable)

class Jobs:
    def __init__(self):
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(self, ctx: dict, connection_id: str, mode: str, work, *, projects=()) -> dict:
        with self._lock:
            busy = [j for j in self._jobs.values() if j["tenant"] == ctx["tenant"] and j["status"] == "running"
                    and j["connection_id"] == connection_id]
            if busy:
                raise HTTPException(409, f"An import of this connection is already running ({busy[0]['id']}).")
            if len(self._jobs) >= MAX_JOBS:
                for old in sorted((j for j in self._jobs.values() if j["status"] != "running"),
                                  key=lambda j: j["created"])[: len(self._jobs) - MAX_JOBS + 1]:
                    self._jobs.pop(old["id"], None)
            job = {"id": uuid.uuid4().hex, "tenant": ctx["tenant"], "actor": ctx["actor"],
                   "connection_id": connection_id, "mode": mode, "projects": projects, "status": "running", "progress": {},
                   "result": None, "error": "", "created": time.time(), "cancel": threading.Event()}
            self._jobs[job["id"]] = job

        def run():
            db = _db()
            try:
                job["result"] = work(db, job)
                job["status"] = job["result"].get("status") or "complete"
            except HTTPException as error:
                job.update(status="failed", error=str(error.detail))
            except (AtlassianError, ValueError, LookupError, PermissionError) as error:
                job.update(status="failed", error=safe_error(error))
            except Exception as error:  # (never a stack trace, never a secret)
                job.update(status="failed", error=f"unexpected {type(error).__name__}")
            finally:
                db.close()
        threading.Thread(target=run, daemon=True, name=f"requirements-import-{job['id'][:8]}").start()
        return self.view(job)

    def latest(self, tenant: str, connection_id: str = "", project_key: str = "") -> dict | None:
        """This workspace's newest import (running or ended) - for the workflow's Import stage."""
        with self._lock:
            mine = [j for j in self._jobs.values() if j["tenant"] == tenant
                    and j["mode"] != "space" and (not connection_id or j["connection_id"] == connection_id)
                    and (not project_key or project_key in j.get("projects", ()))]
            return max(mine, key=lambda j: j["created"]) if mine else None

    def get(self, ctx: dict, job_id: str) -> dict:
        job = self._jobs.get(job_id)
        if job is None or job["tenant"] != ctx["tenant"]:
            raise HTTPException(404, "No such import.")
        return job

    @staticmethod
    def view(job: dict) -> dict:
        return {k: v for k, v in job.items() if k not in ("cancel", "tenant")}

    def wait(self, job_id: str, seconds: float = 30.0) -> None:  # (tests)
        end = time.time() + seconds
        while time.time() < end and self._jobs.get(job_id, {}).get("status") == "running":
            time.sleep(0.02)


JOBS = Jobs()


# ---------------------------------------------------------------- request bodies

class ConnectionBody(BaseModel):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    product: Product
    site_url: str = Field(max_length=200)
    email: str = Field(max_length=254)
    token_ref: str = ""
    work_item_types: list[str] = Field(default_factory=lambda: ["Story"])
    classification: Classification = Classification.internal


class DismissBody(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class ProposalBody(BaseModel):
    execution_id: str = Field(default="", max_length=40)
    defect_id: str = Field(default="", max_length=40)


class WritebackSettingsBody(BaseModel):
    enabled: bool = False
    project_key: str = Field(default="", max_length=20)
    issue_type: str = Field(default="Bug", max_length=40)


class TokenBody(BaseModel):
    token: str = Field(min_length=1, max_length=4000)


class JqlBody(BaseModel):
    project: str = Field(pattern=r"^[A-Z][A-Z0-9_]{0,19}$")
    jql: str = Field(max_length=2000)


class PreviewBody(BaseModel):
    filters: ImportFilter | None = None
    keys: str = Field(default="", max_length=20000)  # keys and / or work-item links, comma or space separated
    limit: int = Field(default=50, ge=1, le=100)
    next_page_token: str = Field(default="", max_length=4000)


class ImportBody(BaseModel):
    mode: str = Field(pattern=r"^(incremental|full|items|space)$")
    filters: ImportFilter | None = None
    keys: str = Field(default="", max_length=20000)
    include: list[str] = Field(default_factory=list, max_length=3)
    space_key: str = Field(default="", max_length=255)
    confluence_connection: str = Field(default="", max_length=64)  # items: also read the pages the stories link to


class AISelection(BaseModel):
    llm_provider: str = Field(default="", max_length=30)
    llm_model: str = Field(default="", max_length=100)
    llm_budget_usd: float | None = Field(None, gt=0, allow_inf_nan=False)
    privacy_mode: Literal["local", "cloud"] | None = None
    api_key: str = Field(default="", max_length=400, repr=False)


class AnalyzeBody(AISelection):
    instructions: str = Field(default="", max_length=1200)
    ai: str = Field(default="off", pattern=r"^(off|auto)$")


class SuggestionEdit(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    steps: list[str] = Field(default_factory=list, max_length=20)
    expected_outcome: str = Field(default="", max_length=1000)


class ReviewBody(BaseModel):
    answer: str = Field(pattern=r"^(?i:yes|no|accept|accepted|approve|approved|reject|rejected)$")
    edit: SuggestionEdit | None = None  # accept with the reviewer's corrections (kept with the original)


class CaseEdit(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=300)
    preconditions: list[str] | None = Field(default=None, max_length=20)
    steps: list[str] | None = Field(default=None, max_length=30)
    expected: str | None = Field(default=None, max_length=1500)
    assertions: list[str] | None = Field(default=None, max_length=20)


class ExecutionScope(BaseModel):
    test_case_ids: list[str] = Field(default_factory=list)
    requirements: list[str] = Field(default_factory=list)  # Jira keys / conf-<page id>
    all_approved: bool = False
    impacted: bool = False   # test cases changed since they last ran (requirement source versions)
    failed: bool = False     # test cases whose latest result failed or was blocked
    regression: bool = False  # every test case that ran before
    epic: str = Field(default="", max_length=40)  # stories whose parent is this epic
    confluence_page: str = Field(default="", max_length=20)  # requirements specified by this page


class ExecutionTarget(AISelection):
    type: str = Field(default="web", pattern=r"^(web|android|api|ios)$")
    # iOS (backend/ios.py, Appium XCUITest on a Mac): a simulator / device and the app
    ios: dict = Field(default_factory=dict)
    # a REST API (backend/api_testing.py): its OpenAPI / Swagger document (or base address), the methods beyond GET
    # this run may send (operation-specific; DELETE only when named) and a bearer token for this run (never stored)
    api_spec_url: str = Field(default="", max_length=2000)
    api_allow: list[str] = Field(default_factory=list, max_length=4)
    api_token: str = Field(default="", max_length=4000)
    url: str = Field(default="", max_length=2000)  # (a website, or the start page of an Android Chrome run)
    # Android (the existing Appium engine): the installed app of a device / emulator, or Android Chrome
    android_mode: str = Field(default="installed", pattern=r"^(installed|web)$")
    device_id: str = Field(default="", max_length=120)
    package_name: str = Field(default="", max_length=200)
    app_activity: str = Field(default="", max_length=300)
    appium_url: str = Field(default="http://127.0.0.1:4723", max_length=300)
    authorized: bool = False   # "I own this application or have permission to test it"
    environment: str = Field(default="test", pattern=r"^(test|staging)$")
    # "This is a demo / test shop - no real payment": its checkout may be completed by the checkout test cases of a
    # requirement-based run (the engine's existing staging + test-payment permission, for THIS run only)
    demo_checkout: bool = False
    # "The application pays through this provider's sandbox / test mode" (backend/payment_sandbox.py): paying test
    # cases run with the provider's official test instruments only; requirement-based runs only
    payment_provider: str = Field(default="", pattern=r"^(|stripe|braintree|adyen|razorpay|paypal|cod)$")
    payment_sandbox_confirmed: bool = False
    test_username: str = Field(default="", max_length=200)
    test_password: str = Field(default="", max_length=200)  # this run only; never stored, never returned
    max_pages: int = Field(default=0, ge=0, le=5000)
    page_timeout_s: int = Field(default=0, ge=0, le=300)
    show_browser: bool = False
    record_video: bool = False
    thorough: bool = False
    profile: Literal["quick", "standard", "thorough", "large", "custom"] | None = None  # backend/profiles.py
    use_saved_account: bool = True  # the project's saved test account for this same website (never returned)
    save_target: bool = False  # remember this website (and the account typed, if any) for the project
    project_key: str = Field(default="", max_length=20)
    # C2: the Studio's opt-in checks for this target (backend/run_options.py) - tokens among them for this run only
    options: dict = Field(default_factory=dict)

    def public(self) -> dict:
        from .run_options import SECRET_KEYS
        return {k: v for k, v in self.model_dump().items() if k not in ("test_password", "api_key", "api_token",
                                                                         "options")} | {
            "test_password": "[set]" if self.test_password else "", "api_key": "[set]" if self.api_key else "",
            "options": {k: ("[set]" if v else "") if k in SECRET_KEYS else v for k, v in self.options.items()}}


class DraftBody(BaseModel):
    draft_id: str = Field(default="", max_length=20)
    changes: dict = Field(default_factory=dict)


class TargetBody(BaseModel):
    project_key: str = Field(pattern=r"^[A-Z][A-Z0-9_]{0,19}$")
    url: str = Field(min_length=4, max_length=2000)
    environment: str = Field(default="test", pattern=r"^(test|staging)$")
    app_type: str = Field(default="web", pattern=r"^(web|android)$")
    authorized: bool = False
    test_username: str = Field(default="", max_length=200)
    test_password: str = Field(default="", max_length=200)


class UrlBody(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


class DependencyPlanBody(AISelection):
    use_ai: bool = False  # also ask the AI (small batches; only real case ids are kept)


class DependencyBody(BaseModel):
    case_id: str = Field(min_length=3, max_length=80)
    requires_id: str = Field(min_length=3, max_length=80)
    present: bool = True  # False: remove (also hides an inferred edge from later plans)
    reason: str = Field(default="", max_length=300)


class ResumeBody(BaseModel):  # (what is never stored, given again to resume)
    test_username: str | None = Field(default=None, max_length=200)
    test_password: str | None = Field(default=None, max_length=200)
    api_key: str | None = Field(default=None, max_length=400)
    api_token: str | None = Field(default=None, max_length=4000)


class ExecutionBody(BaseModel):
    strategy: str = Field(pattern=r"^(requirements|autonomous|hybrid)$")
    retry_of: str = Field(default="", max_length=40)
    scope: ExecutionScope = Field(default_factory=ExecutionScope)
    target: ExecutionTarget


def _scope_cases(db, tenant: str, scope: ExecutionScope) -> list[str]:
    """The test cases a scope names - only approved / ready ones are returned (stale and blocked ones are reported
    by bridge.plan when they are named explicitly)."""
    bridge.refresh(db, tenant)
    cases = bridge.list_cases(db, tenant)
    runnable = [c for c in cases if c["status"] in ("approved", "ready")]
    chosen: list[str] = list(scope.test_case_ids)
    if scope.requirements:
        chosen += [c["id"] for c in runnable if c["requirement_id"] in scope.requirements]
    if scope.all_approved and not scope.requirements:
        chosen += [c["id"] for c in runnable]
    if scope.failed:
        chosen += [c["id"] for c in runnable if (c.get("latest_result") or {}).get("status") in ("Failed", "Blocked")]
    if scope.regression:
        chosen += [c["id"] for c in runnable if c.get("latest_result")]
    if scope.impacted:  # (changed since they last ran: a newer test-case version than the one executed)
        for c in runnable:
            runs = bridge.case_results(db, tenant, c["id"])
            if runs and all(r.get("case_version", 0) < c["version"] for r in runs):
                chosen.append(c["id"])
    if scope.epic:
        reqs = {r["source"].source_id for r in store.list_sources(db, tenant)
                if r["content"].get("parent") == scope.epic}
        chosen += [c["id"] for c in runnable if c["requirement_id"] in reqs]
    if scope.confluence_page:
        reqs = {a.requirement.id for a in store.list_analyses(db, tenant)
                if any(k.endswith(f":confluence_page:{scope.confluence_page}") for k in a.source_versions)}
        chosen += [c["id"] for c in runnable if c["requirement_id"] in reqs]
    return list(dict.fromkeys(chosen))


def _job_of(ex: dict) -> dict | None:
    """The Studio job running this execution - None when it is gone, or when its number belongs to another Studio
    process (job numbers start again after a restart: an execution must never show or collect a foreign run)."""
    from . import server
    if ex.get("studio_boot") != server.BOOT_ID:
        return None
    return server.jobs.get(int(ex["run_id"])) if str(ex.get("run_id", "")).isdigit() else None


def _settle_execution(db, tenant: str, ex: dict) -> dict:
    """A running execution whose Qpilot run has ended: collect its real results now (idempotent). A batched execution
    collects the batch, then starts the next one - or, after a Studio restart, is left 'interrupted' (resumable)."""
    if ex.get("status") not in ("running", "queued") or not str(ex.get("run_id", "")).isdigit():
        return ex
    if ex.get("batches"):
        return _settle_batch(db, tenant, ex)
    job = _job_of(ex)
    if job is None:  # (the Studio restarted: that run is gone - never shown as running, never another run's job)
        return bridge.collect(db, tenant, ex["id"], Path("/nonexistent"), "interrupted")
    if job.get("status") == "running":
        return ex
    from . import server
    run_dir = server._plain_run_dir(str(job.get("run"))) if job.get("run") else None
    if run_dir is None:
        return bridge.collect(db, tenant, ex["id"], Path("/nonexistent"), job.get("status", "failed"))
    return bridge.collect(db, tenant, ex["id"], run_dir, job.get("status", "done"))


_BATCH_LOCK = threading.Lock()


def _settle_batch(db, tenant: str, ex: dict) -> dict:
    from . import server
    from .atlassian import scheduler
    with _BATCH_LOCK:
        ex = bridge.get_execution(db, tenant, ex["id"]) or ex  # (one settling at a time: re-read under the lock)
        if ex.get("status") not in ("running", "queued"):
            return ex
        job = _job_of(ex)
        current = next((b for b in ex["batches"] if b["status"] == "running"), None)
        if job is None:  # (the Studio restarted: that batch's run is gone - resumable, never silently lost)
            if current:
                complete = {r["test_case_id"] for r in bridge.results(db, tenant, ex["id"])
                            if r["status"] in ("Passed", "Failed", "Flaky", "Requires review")}
                current["attempt_ids"] = [cid for cid in current.get("attempt_ids", current["case_ids"])
                                          if cid not in complete]
                current["status"] = "interrupted" if current["attempt_ids"] else "done"
            ex["status"] = "interrupted"
            bridge.save_execution(db, tenant, ex)
            return _checkpoint(db, tenant, ex, "interrupted")
        if job.get("status") == "running" or current is None:
            return ex
        run_dir = server._plain_run_dir(str(job.get("run"))) if job.get("run") else None
        bridge.collect(db, tenant, ex["id"], run_dir or Path("/nonexistent"), job.get("status", "done"),
                       only=current.get("attempt_ids", current["case_ids"]), final=False)
        ex = bridge.get_execution(db, tenant, ex["id"])
        current = next(b for b in ex["batches"] if b["n"] == current["n"])
        current["status"] = "done" if job.get("status") == "done" else str(job.get("status") or "failed")
        folders = {entry["run_folder"] for batch in ex["batches"]
                   for entry in [batch, *batch.get("attempts", [])] if entry.get("run_folder")}
        current["run_folder"] = run_dir.name if run_dir else ""
        if run_dir:
            folders.add(run_dir.name)
        ex["cost"] = scheduler.cost_of([path for name in folders if (path := server._plain_run_dir(name))])
        attempt = {"run_id": ex["run_id"], "run_folder": current["run_folder"], "status": current["status"],
                   "case_ids": current.get("attempt_ids", current["case_ids"]),
                   "provider_failure": ex.get("provider_failure", "")}
        current.setdefault("attempts", []).append(attempt)
        if ex.get("provider_failure") and job.get("status") not in ("stopped", "cancelled"):
            outcomes = {r["test_case_id"]: r for r in bridge.results(db, tenant, ex["id"])}
            current["attempt_ids"] = [cid for cid in current["case_ids"] if outcomes.get(cid, {}).get("blocked_by_provider")]
            current["status"] = "interrupted" if current["attempt_ids"] else "done"
            attempt["status"] = current["status"]
            ex["status"] = "interrupted"
            bridge.save_execution(db, tenant, ex)
            _PENDING.pop(ex["id"], None)
            # Publish an individual checkpoint for work waiting on the same provider.
            queued = [cid for b in ex["batches"] if b["status"] == "queued" for cid in b["case_ids"]]
            return bridge.collect(db, tenant, ex["id"], Path("/nonexistent"), "interrupted", only=queued,
                                  waiting_on=ex["provider_failure"])
        nxt = scheduler.next_batch(ex)
        launch = _PENDING.get(ex["id"])
        if nxt and launch and job.get("status") not in ("stopped", "cancelled"):
            try:
                new_job = _launch_for(launch, nxt.get("attempt_ids", nxt["case_ids"]))
            except (HTTPException, OSError) as error:
                nxt.update(status="interrupted", reason=safe_error(getattr(error, "detail", str(error)))[:300])
                ex["status"] = "interrupted"
                bridge.save_execution(db, tenant, ex)
                return _checkpoint(db, tenant, ex, "interrupted", nxt["reason"])
            nxt.update(status="running", run_id=str(new_job))
            ex["run_id"], ex["studio_boot"] = str(new_job), server.BOOT_ID
            bridge.save_execution(db, tenant, ex)
            _watch(tenant, ex["id"], new_job)
            return ex
        if nxt:  # (cancelled, or no launch data after a restart: the rest waits for resume / is cancelled)
            for b in ex["batches"]:
                if b["status"] == "queued":
                    b["status"] = "cancelled" if job.get("status") in ("stopped", "cancelled") else "queued"
            ex["status"] = "cancelled" if job.get("status") in ("stopped", "cancelled") else "interrupted"
            bridge.save_execution(db, tenant, ex)
            _PENDING.pop(ex["id"], None)
            if ex["status"] == "cancelled":
                remaining = [cid for b in ex["batches"] if b["status"] == "cancelled" and b is not current
                             for cid in b["case_ids"]]
                return bridge.collect(db, tenant, ex["id"], Path("/nonexistent"), "cancelled", only=remaining)
            return ex
        _PENDING.pop(ex["id"], None)
        bridge.save_execution(db, tenant, ex)
        return bridge.collect(db, tenant, ex["id"], run_dir or Path("/nonexistent"), job.get("status", "done"), only=[], final=True)


def _checkpoint(db, tenant, ex, status, reason=""):
    recorded = {r["test_case_id"] for r in bridge.results(db, tenant, ex["id"])}
    missing = [cid for cid in ex["case_ids"] if cid not in recorded]
    return bridge.collect(db, tenant, ex["id"], Path("/nonexistent"), status, only=missing, worker_error=reason)


def _with_outcome(ex: dict) -> dict:
    return {**ex, **bridge.outcome_of(ex)}


_PENDING: dict[str, dict] = {}  # execution id -> what its next batches need (target with secrets): memory only


def _launch_for(launch: dict, case_ids: list[str]) -> int:
    """Start the existing engine for these test cases (a whole execution, or one batch). Returns the job id."""
    from . import server
    t, strategy = launch["target"], launch["strategy"]
    tests = [] if strategy == "autonomous" else [launch["tests"][c] for c in case_ids]
    if t.type == "api":  # REST API tests (backend/api_testing.py), planned by the AI from the documented API
        return _launch_api(t, tests, case_ids, explore=strategy in ("autonomous", "hybrid"))
    if t.type == "ios":  # iOS (backend/ios.py): Appium XCUITest on a Mac
        return _launch_ios(t, tests, case_ids, strategy=strategy)
    if t.type == "android":  # the existing Android engine runs them first ('yours first'), tagged per case
        try:
            return _launch_android(t, tests, launch["authorization"], launch["x_qa_token"],
                                   only=strategy == "requirements")
        except HTTPException as error:
            raise HTTPException(error.status_code, f"(Android) {error.detail}") from None
    sandbox = t.payment_provider if (t.payment_provider and t.payment_sandbox_confirmed
                                     and strategy == "requirements") else ""
    demo = (t.demo_checkout or bool(sandbox)) and strategy == "requirements"
    req = server.RunRequest(
        source=t.url, authorized=True, environment="staging" if demo else t.environment,
        writes_confirmed=demo, allow_actions="pay" if demo else None, test_payment=demo,
        payment_sandbox=sandbox or None, max_pages=t.max_pages,
        show_browser=t.show_browser, record_video=t.record_video, thorough=t.thorough, privacy_mode=t.privacy_mode,
        profile=t.profile,
        llm_provider=t.llm_provider or None, llm_model=t.llm_model or None, llm_budget_usd=t.llm_budget_usd, api_key=t.api_key or None,
        test_username=t.test_username or None, test_password=t.test_password or None,
        auth_mode="existing" if t.test_username and t.test_password else "auto",
        page_timeout_s=t.page_timeout_s, requirement_tests=tests,
        requirements_only=strategy == "requirements", objective_focus=strategy == "requirements", fresh=False,
        options=getattr(t, "options", None) or None)  # (C2: the opt-in checks, gated again by the web run)
    if strategy == "requirements" and t.authorized and req.environment == "staging":
        req._approved_logout_cases = {c["tc"] for c in tests if c.get("logout_required")}
    req._validated_cases_only = strategy == "requirements" and bool(tests) and all(
        (case.get("automation") or {}).get("design", {}).get("steps")
        and ((case.get("automation") or {}).get("coverage") or {}).get("status") == "complete" for case in tests)
    job = server._launch_run(req, launch["caller"])
    if isinstance(job, JSONResponse):
        raise HTTPException(job.status_code, "not allowed")
    return int(job.get("id"))


def _planner_config(target):
    from .llm import request_config
    from .privacy import PrivacyError, load_policy

    mode = target.privacy_mode or load_policy().mode
    try:
        return request_config(target.llm_provider, target.llm_model, target.api_key, mode, target.llm_budget_usd), mode
    except PrivacyError as error:
        raise HTTPException(403, str(error)) from error


def _spec_versions(spec: dict, base: str, run_dir: Path, say) -> dict | None:
    """R9: this API's document compared with the one its previous run used (kept per API address under
    runs/.api_specs): api_spec_diff.json names each BREAKING change and each addition. The new document is then
    kept for the next run. Nothing is compared on the first run."""
    import hashlib

    from .api_contract import openapi_diff
    keep = run_dir.parent / ".api_specs"
    keep.mkdir(exist_ok=True)
    known = keep / (hashlib.sha256(base.encode()).hexdigest()[:24] + ".json")
    diff = None
    try:
        previous = json.loads(known.read_text(encoding="utf-8")) if known.exists() else None
    except (OSError, ValueError):
        previous = None
    if isinstance(previous, dict):
        diff = openapi_diff(previous, spec)
        (run_dir / "api_spec_diff.json").write_text(json.dumps(diff, indent=1), encoding="utf-8")
        say(f"[api] the document changed since the previous run: {len(diff['breaking'])} breaking change(s), "
            f"{len(diff['added'])} addition(s) (api_spec_diff.json)")
        for b in diff["breaking"][:10]:
            say(f"[api] BREAKING: {b['operation']}: {b['change']}")
    known.write_text(json.dumps(spec), encoding="utf-8")
    return diff


def _launch_api(t, tests: list[dict], case_ids: list[str], explore: bool = False) -> int:
    """Run the REST API tests of these test cases in the background, as a job of the Studio (Live / Reports see it);
    its run folder holds api_results.json (every request and answer, redacted) and test_cases.json.
    explore (autonomous / hybrid): also every documented GET that needs no unknown input (api_testing.smoke_tests:
    status + response schema; read-only)."""
    from . import api_testing, llm, run_options, server
    chosen, problems = run_options.validate("api", getattr(t, "options", None) or {})  # (refused before anything starts)
    if problems:
        raise HTTPException(400, "Advanced checks: " + "; ".join(problems))
    opt_env = run_options.env_for(chosen)
    config, mode = _planner_config(t)
    host = (urlparse(t.api_spec_url or t.url).hostname or "api").replace(":", "_")
    run_id = f"api_{host}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:12]}"
    run_dir = server.RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    with server.lock:
        job_id = max(server.jobs, default=0) + 1
        server.jobs[job_id] = {"id": job_id, "source": t.api_spec_url or t.url, "status": "running", "proc": None,
                               "lines": [], "pages": [], "stages": {}, "current": "API tests", "run": run_id,
                               "started": time.time(), "llm": {"provider": config.llm_provider, "model": config.llm_model},
                               "secrets": [v for v in (t.api_token, t.api_key) if v], "target_type": "api",
                               "workflow": "standard", "privacy_mode": mode, "principal_id": ""}
        job = server.jobs[job_id]
    auth = {"type": "bearer", "token": t.api_token} if t.api_token else None

    def option(name: str) -> str:  # (this run's value first, then the installation's environment)
        return opt_env.get(name) or os.environ.get(name, "")
    job["secrets"] += [opt_env[o["env"]] for o in run_options.OPTIONS if o["kind"] == "secret" and opt_env.get(o["env"])]

    def say(line: str) -> None:
        job["lines"].append(line)

    @llm.request_scope(config, run_dir)
    def work():
        status = "done"
        try:
            spec = api_testing.load_spec(t.api_spec_url) if t.api_spec_url else None
            ops = api_testing.operations(spec) if spec else []
            base = api_testing.base_url(spec, t.api_spec_url) if spec else t.url.rstrip("/")
            say(f"[api] {len(ops)} documented operation(s) at {base}")
            cases = [{"id": x["tc"], "title": x.get("title"), "steps": [x["text"]], "expected": "",
                      "expectations": list(x.get("expectations") or [])} for x in tests]
            planned, why = api_testing.tests_for_cases(
                cases, ops, app=base, run_dir=run_dir, role="token" if auth else "guest") if cases else ([], {})
            say(f"[api] {len(planned)} API test(s) planned for {len(cases)} test case(s)")
            if spec:
                _spec_versions(spec, base, run_dir, say)
            limited_token = option("API_LIMITED_TOKEN")  # (R9: a lower-role account; never shown)
            limited = {"type": "bearer", "token": limited_token} if limited_token and auth else None
            if limited_token:
                job["secrets"].append(limited_token)
            # (C10: an expired token and per-role tokens the user supplied - secrets, never shown or written)
            expired_token = option("API_EXPIRED_TOKEN")
            expired = {"type": "bearer", "token": expired_token} if expired_token and auth else None
            roles, access, cross = {}, {}, []
            try:
                roles = api_testing.parse_role_tokens(option("API_ROLE_TOKENS")) if auth else {}
                access = api_testing.parse_role_access(option("API_ROLE_ACCESS"))
                cross = api_testing.parse_cross_account(option("API_CROSS_ACCOUNT"))
            except ValueError as error:
                say(f"[api] role / cross-account checks not planned: {str(error)[:200]}")
            for secret_value in [expired_token] + [a["token"] for a in roles.values()]:
                if secret_value:
                    job["secrets"].append(secret_value)
            matrix = option("API_AUTH_MATRIX").lower() in ("1", "true", "yes")
            if matrix and auth and not expired_token:
                say("[api] expired-credential check: requires configuration (API_EXPIRED_TOKEN, a token you supply)")
            if explore:
                found = api_testing.explore_tests(ops, allow=set(t.api_allow), authed=bool(auth),
                                                  auth_matrix=matrix, limited=bool(limited),
                                                  expired=bool(expired),
                                                  role_access=access if matrix else {},
                                                  cross_account=cross if matrix else [])
                planned = planned + found
                kinds = {}
                for x in found:
                    kinds[x.kind] = kinds.get(x.kind, 0) + 1
                say(f"[api] {len(found)} autonomous API test(s) from the specification: "
                    + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())))
            from contextlib import nullcontext

            from .webhooks import WebhookReceiver, spec_webhooks
            local = (urlparse(base).hostname or "") in ("127.0.0.1", "localhost", "::1")
            secret = os.environ.get("API_WEBHOOK_SECRET", "")  # (W9: the shared secret of signed webhooks)
            if secret:
                job["secrets"].append(secret)
            # (a webhook receiver on 127.0.0.1 only for an API on this machine: a public API cannot call it back)
            with (WebhookReceiver() if local else nullcontext()) as hook:
                results = api_testing.run(base, planned, auth=auth, allow=set(t.api_allow), ops=ops, webhook=hook,
                                          webhook_secret=secret, payloads=spec_webhooks(spec) if spec else {},
                                          limited_auth=limited, expired_auth=expired, role_auths=roles)
            for r in results:
                say(f"[api] {r['status']}: {r['name']} {(r.get('reason') or '')[:160]}")
            (run_dir / "api_results.json").write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
            from .llm import ask_structured, llm_enabled
            records = api_testing.to_run_cases(results, why, case_ids, {c["id"]: c["expectations"] for c in cases},
                                               ask=ask_structured if llm_enabled() else None) \
                + api_testing.autonomous_records(results)
            (run_dir / "test_cases.json").write_text(json.dumps(records, indent=1), encoding="utf-8")
        except Exception as error:  # (the run itself failed: said, and every case is collected as not run)
            status = "failed"
            say(f"[api] the API run failed: {type(error).__name__}: {str(error)[:300]}")
        finally:
            job["status"] = status
            job["finished"] = time.time()
    threading.Thread(target=work, daemon=True, name=f"api-tests-{job_id}").start()
    return job_id


def _launch_ios(t, tests: list[dict], case_ids: list[str], strategy: str = "requirements") -> int:
    """Run on iOS (Appium XCUITest) as a Studio job with its own run folder. Every strategy first discovers the app
    (ios.explore: screens, WebViews, transitions; nothing risky tapped). requirements: the Jira cases, planned over
    every discovered screen. autonomous: scenarios from discovery (+ AI-designed ones when an AI is ready). hybrid:
    both. Each case's outcome goes to test_cases.json; the device screen is the run's live frame."""
    from . import ios, llm, server
    config, mode = _planner_config(t)
    cfg = ios.validate(t.ios)
    run_id = f"ios_{re.sub(r'[^A-Za-z0-9_.-]', '_', cfg.bundle_id or 'app')}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:12]}"
    run_dir = server.RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    with server.lock:
        job_id = max(server.jobs, default=0) + 1
        job = server.jobs[job_id] = {"id": job_id, "source": cfg.bundle_id or cfg.app_path, "status": "running",
                                     "proc": None, "lines": [], "pages": [], "stages": {}, "current": "iOS discovery",
                                     "run": run_id, "started": time.time(), "secrets": [], "target_type": "ios",
                                     "llm": {"provider": config.llm_provider, "model": config.llm_model}, "workflow": "standard",
                                     "privacy_mode": mode, "principal_id": ""}
    job["stop"] = threading.Event()

    @llm.request_scope(config, run_dir)
    def work():
        status, driver = "done", None
        say = job["lines"].append
        from .config import settings as _settings
        if _settings.ios_network_check or (getattr(t, "options", None) or {}).get("ios_network_check") is True:  # (C11: what an iOS run can do about the network - said, never forced)
            support = ios.network_support(cfg)
            (run_dir / "ios_network.json").write_text(json.dumps(support, indent=1), encoding="utf-8")
            say(f"[ios] network interruption checks: {support['status']} on {support['target']} - "
                f"{support['reason']}")
        try:
            from appium import webdriver
            from appium.options.ios import XCUITestOptions
            driver = webdriver.Remote(cfg.appium_url, options=XCUITestOptions().load_capabilities(
                ios.capabilities(cfg)))
            records = run_ios(driver, run_dir, cfg.bundle_id, tests, strategy, say, job)
            (run_dir / "test_cases.json").write_text(json.dumps(records, indent=1), encoding="utf-8")
        except Exception as error:
            status = "failed"
            say(f"[ios] the iOS run failed: {type(error).__name__}: {str(error)[:300]}")
        finally:
            if driver is not None:
                try:
                    driver.quit()
                except Exception:
                    pass
            job["status"], job["finished"] = status, time.time()
    threading.Thread(target=work, daemon=True, name=f"ios-tests-{job_id}").start()
    return job_id


def run_ios(driver, run_dir: Path, bundle_id: str, tests: list[dict], strategy: str, say, job: dict | None = None,
            ask=None, settle_s: float = 1.0) -> list[dict]:
    """One iOS run on an open Appium session (used by _launch_ios; tests pass a fake driver)."""
    from . import ios
    job = job if job is not None else {}
    job["current"] = "iOS discovery"
    model = ios.explore(driver, run_dir, bundle_id, say=say, settle_s=settle_s,
                        max_screens=12 if strategy != "requirements" else 8)
    say(f"[ios] discovery: {len(model['screens'])} screen(s), {len(model['transitions'])} transition(s), "
        f"{len(model['skipped'])} control(s) not tapped (could change data / not replayable)")
    plans: list = []
    cases = [{"id": x["tc"], "title": x.get("title"), "steps": [x["text"]],
              "expectations": list(x.get("expectations") or [])} for x in tests]
    if cases and strategy in ("requirements", "hybrid"):
        job["current"] = "iOS: planning the Jira test cases"
        plans += ios.plan_cases(cases, model["screens"][0]["controls"], ask=ask, screens=model["screens"],
                                app=bundle_id, run_dir=run_dir)
    if strategy in ("autonomous", "hybrid"):
        job["current"] = "iOS: autonomous scenarios"
        own = ios.autonomous_cases(model)
        ai = ios.ai_scenarios(model, ask=ask, app=bundle_id, run_dir=run_dir)
        say(f"[ios] autonomous: {len(own)} scenario(s) from discovery, {len(ai)} designed by the AI")
        plans += own + ai
    from .llm import ask_structured, llm_enabled
    runner = ios.IosRun(driver, run_dir, bundle_id,  # (the run's selected AI; rules only -> no AI call)
                        ask=ask or (ask_structured if llm_enabled() else None))
    records = []
    for p in plans:
        if (job.get("stop") is not None and job["stop"].is_set()) or job.get("status") == "stopped":
            break
        job["current"] = f"iOS: {p.case}"
        rec = runner.run_case(p)
        if not p.case.startswith("TC-"):
            rec.pop("requirement_test", None)  # (an autonomous scenario: no Jira case of its own)
            rec["origin"] = "autonomous"
        say(f"[ios] {p.case}: {rec.get('execution_status')} {(rec.get('actual_result') or rec.get('skip_reason') or '')[:160]}")
        records.append(rec)
    (run_dir / "ios_contexts.json").write_text(json.dumps(model["context_switches"] + runner.context_switches,
                                                          indent=1), encoding="utf-8")
    return records


def _launch_android(t, tests: list[dict], authorization, x_qa_token, only: bool = False) -> int:
    """Start the EXISTING Android run (server.start_mobile_run) with the Jira test cases as the owner's tests - as a
    STRUCTURED handoff (requirement_tests.android_handoff: every case whole, with its test-case id, requirement,
    criteria and expected results; planned in bounded batches), never a joined text cut at a character limit. Each
    outcome maps back by its [TC-...] tag. only (requirement-based): the app is still discovered (to plan the
    cases), then only the cases run; hybrid / autonomous also run the engine's own checks. Returns the job id."""
    import asyncio
    import inspect

    from . import server
    from .requirement_tests import android_handoff
    kw = {}
    for name, p in inspect.signature(server.start_mobile_run).parameters.items():
        d = p.default
        kw[name] = None if d is inspect.Parameter.empty else getattr(d, "default", d)
    has_account = bool(t.test_username and t.test_password)
    kw.update(app_mode=t.android_mode, device_id=t.device_id, package_name=t.package_name,
              start_url=t.url if t.android_mode == "web" else "", app_activity=t.app_activity,
              appium_url=t.appium_url, authorized=True, requirements="",
              requirement_tests=json.dumps(android_handoff(tests)) if tests else "",
              requirements_only=only and bool(tests),
              interaction_testing=True, allow_rules_fallback=False, apk=None, privacy_mode=t.privacy_mode,
              llm_provider=t.llm_provider or None, llm_model=t.llm_model or None, llm_budget_usd=t.llm_budget_usd, api_key=t.api_key,
              test_username=t.test_username, test_password=t.test_password,
              account_mode="existing" if has_account else "legacy",
              run_options=json.dumps(getattr(t, "options", None) or {}),
              authorization=authorization, x_qa_token=x_qa_token)
    kw = {k: v for k, v in kw.items() if type(v).__name__ not in ("PydanticUndefinedType",)}
    result = asyncio.run(server.start_mobile_run(**kw))
    if isinstance(result, JSONResponse):
        raise HTTPException(result.status_code, "not allowed to start an Android run")
    return int(result["id"])


def _watch(tenant: str, execution_id: str, job_id: int) -> None:
    """Collect the results when the run ends, even if nobody has the page open."""
    def wait():
        from . import server
        while True:
            job = server.jobs.get(job_id)
            if job is None or job.get("status") != "running":
                break
            time.sleep(2)
        db = bridge.connect()
        try:
            ex = bridge.get_execution(db, tenant, execution_id)
            if ex:
                _settle_execution(db, tenant, ex)
        except Exception:
            pass
        finally:
            db.close()
    threading.Thread(target=wait, daemon=True, name=f"requirements-execution-{execution_id}").start()


# ---------------------------------------------------------------- helpers for items

def _root_key(connection_id: str, source_id: str) -> str:
    if ISSUE_KEY.match(source_id):
        return f"{connection_id}:{SourceKind.jira_issue.value}:{source_id}"
    if PAGE_ID.match(source_id):
        return f"{connection_id}:{SourceKind.confluence_page.value}:{source_id}"
    raise HTTPException(400, "Not a work-item key or a page id.")


def _requirement_id(source) -> str:
    return source.source_id if source.kind == SourceKind.jira_issue else f"conf-{source.source_id}"


def _analysis_state(db, tenant: str, req_id: str, source_key: str) -> tuple[str, object]:
    analysis = store.get_analysis(db, tenant, req_id)
    if analysis is None or analysis.requirement.sources[0].key != source_key:
        return "not_analyzed", None
    return ("stale" if an.stale(db, tenant, analysis) else "current"), analysis


def _item_row(db, tenant: str, row: dict, runs: dict) -> dict:
    src, content = row["source"], row["content"]
    req_id = _requirement_id(src)
    state, analysis = _analysis_state(db, tenant, req_id, src.key)
    if analysis is not None:
        criteria = len(analysis.requirement.criteria)
        pending = sum(1 for s in analysis.suggestions if s.review.value == "needs_review")
    else:
        try:
            criteria = len(an.build_requirement(db, tenant, src.key).criteria)
        except (LookupError, ValueError):
            criteria = 0
        pending = 0
    covered = sum(1 for status in analysis.coverage.values() if status.value == "covered") if analysis else None
    review_status = ("pending" if pending else "reviewed") if analysis and analysis.suggestions else ""
    pages = sum(1 for link in store.links_from(db, tenant, src.key) if link["relation"] == "specified_by") \
        if src.kind == SourceKind.jira_issue else 0
    return {"key": src.source_id, "connection_id": src.connection_id, "kind": src.kind.value, "requirement_id": req_id,
            "summary": content.get("summary") or content.get("title") or src.title,
            "type": content.get("type", "page" if src.kind != SourceKind.jira_issue else ""),
            "priority": content.get("priority", ""), "status": content.get("status", ""),
            "labels": content.get("labels", []), "criteria": criteria, "linked_pages": pages,
            "analysis": state, "pending_reviews": pending, "review_status": review_status, "covered": covered,
            "version": src.version, "present": row["present"],
            "updated": src.updated.isoformat(), "last_synced": src.retrieved_at.isoformat(), "url": src.url,
            "space": content.get("space", ""), "parent_id": content.get("parent_id", ""),
            "last_sync": runs.get(src.connection_id, "")}


# ---------------------------------------------------------------- routes

def register_requirements_api(app) -> None:
    auth = {"authorization": Header(default=None), "x_qa_token": Header(default=None, alias="X-QA-Token")}
    A, Q = auth["authorization"], auth["x_qa_token"]

    @app.get("/api/requirements/capabilities")
    def capabilities(authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        from .atlassian import writeback
        from .config import settings
        allowed = writeback.server_allows()
        return {"capabilities": {**CAPABILITIES, "jira_write_back": allowed},
                "analysis_provider": settings.llm_provider, "analysis_model": settings.llm_model,
                "coming": {} if allowed else COMING, "tenant": ctx["tenant"], "actor": ctx["actor"],
                "can_review": _can_review(authorization, x_qa_token, ctx), "read_only_atlassian": not allowed}

    # -- connections
    @app.get("/api/requirements/connections")
    def list_conns(authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _db()
        try:
            try:
                conns = store.list_connections(db, ctx["tenant"])
            except ValueError as error:
                raise HTTPException(409, safe_error(error)) from None
            out = []
            for c in conns:
                item = _public(c, ctx["tenant"])
                item["last_success"] = store.last_success(db, ctx["tenant"], c.id)
                item["status"] = _conn_state(db, ctx, c)
                out.append(item)
            from .atlassian.cli import legacy_write_status
            legacy = legacy_write_status()
            return {"connections": out, "defect_creation_writes_to_jira": legacy["active"],
                    "defect_creation_project": legacy["project"]}
        finally:
            db.close()

    @app.post("/api/requirements/connections")
    def save_conn(body: ConnectionBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "tenant.manage")
        db = _db()
        try:
            old = store.get_connection(db, ctx["tenant"], body.id)
            others = [c for c in store.list_connections(db, ctx["tenant"]) if c.id != body.id]
            moved = bool(old) and (credentials.site_of(old.site_url) != credentials.site_of(body.site_url)
                                   or old.email.strip().lower() != body.email.strip().lower())
            default = DEFAULT_TOKEN_REF[body.product.value]
            # one token slot per site: a second site, or a connection moved to another site / account, gets its own
            # (the shared default, and a token from .env under that name, stay with the site they were set up for)
            own = f"{body.product.value.upper()}_{re.sub(r'[^A-Z0-9]', '_', body.id.upper())}_SITE_TOKEN"
            if body.token_ref:
                ref = body.token_ref
            elif old and not moved:
                ref = old.token_ref
            elif moved or any(c.product == body.product and c.token_ref == default for c in others):
                ref = own
            else:
                ref = default
            try:
                conn = Connection(id=body.id, tenant_id=ctx["tenant"], product=body.product, site_url=body.site_url,
                                  email=body.email, token_ref=ref, work_item_types=body.work_item_types or ["Story"],
                                  classification=body.classification)
            except ValueError as error:
                _audit(ctx, "connection.save", False, connection=body.id, why=safe_error(error)[:200])
                raise HTTPException(400, safe_error(error)) from None
            store.save_connection(db, conn)
        finally:
            db.close()
        cleared = False
        if moved and not any(c.token_ref == old.token_ref for c in others):
            cleared = credentials.delete_token(ctx["tenant"], old.token_ref)  # (its token was for the old site)
        _audit(ctx, "connection.save", True, connection=conn.id, site=conn.site_url, product=conn.product.value,
               site_changed=moved, token_cleared=cleared, secret_name=conn.token_ref)
        out = _public(conn, ctx["tenant"])
        if moved:
            out["notice"] = ("The site or account changed, so the token saved for the old one is no longer used. "
                             "Paste the API token for this site.")
        return out

    @app.delete("/api/requirements/connections/{connection_id}")
    def delete_conn(connection_id: str, forget_token: bool = True, authorization: str | None = A,
                    x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "tenant.manage")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id)
            store.delete_connection(db, ctx["tenant"], connection_id)
        finally:
            db.close()
        if forget_token:
            credentials.delete_token(ctx["tenant"], conn.token_ref)
        _audit(ctx, "connection.delete", True, connection=connection_id, token_forgotten=forget_token)
        return {"deleted": connection_id, "imported_requirements_kept": True}

    @app.put("/api/requirements/connections/{connection_id}/token")
    def put_token(connection_id: str, body: TokenBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "tenant.manage")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id)
        finally:
            db.close()
        try:
            state = credentials.set_token(ctx["tenant"], conn.token_ref, body.token, site=conn.site_url)
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        _audit(ctx, "token.set", True, connection=connection_id, secret_name=conn.token_ref)
        return {"connection_id": connection_id, "credential": state}

    @app.delete("/api/requirements/connections/{connection_id}/token")
    def delete_token(connection_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "tenant.manage")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id)
        finally:
            db.close()
        removed = credentials.delete_token(ctx["tenant"], conn.token_ref)
        _audit(ctx, "token.delete", True, connection=connection_id)
        return {"connection_id": connection_id, "removed": removed,
                "credential": credentials.status(ctx["tenant"], conn.token_ref, site=conn.site_url)}

    @app.post("/api/requirements/connections/{connection_id}/test")
    def test_conn(connection_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id)
        finally:
            db.close()
        db = _db()
        try:
            try:
                detail = _check(db, ctx, conn)
            except HTTPException as error:
                kind = error.detail.get("kind", "invalid") if isinstance(error.detail, dict) else "invalid"
                _audit(ctx, "connection.test", False, connection=connection_id, kind=kind)
                raise
        finally:
            db.close()
        _audit(ctx, "connection.test", True, connection=connection_id)
        return {"ok": True, "read_only": True, "state": "connected", **detail}

    @app.get("/api/requirements/connections/status")
    def connection_states(verify: bool = False, authorization: str | None = A, x_qa_token: str | None = Q):
        """Every connection's real state (connection_status.py), Jira and Confluence separately. verify=true asks
        Atlassian again for every connection that has a token and is unverified or checked more than 10 minutes ago
        (the Studio opening, a refresh) - a saved token alone is never 'connected'."""
        from .atlassian import connection_status
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _db()
        try:
            conns = _safe_list(db, ctx)
            states = []
            for c in conns:
                st = _conn_state(db, ctx, c)
                if verify and st["state"] != "not_configured" and (
                        st["state"] == "unverified" or st["age_s"] is None
                        or st["age_s"] > connection_status.STALE_AFTER_S):
                    try:
                        _check(db, ctx, c)
                    except HTTPException:
                        pass  # (recorded: failed / unreachable with the reason)
                    st = _conn_state(db, ctx, c)
                states.append(st)
        finally:
            db.close()
        return {"connections": states, "jira": connection_status.summary(states, "jira"),
                "confluence": connection_status.summary(states, "confluence")}

    @app.get("/api/requirements/connections/{connection_id}/projects")
    def projects(connection_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id, Product.jira)
        finally:
            db.close()
        from .atlassian import connection_status
        token = _token(ctx, conn)
        try:
            found = jira.projects(_client(ctx, conn, token=token))
        except (AtlassianError, ValueError) as error:
            db = _db()
            try:
                connection_status.record(_statedb(db), ctx["tenant"], conn, token, False,
                                         getattr(error, "kind", "invalid"), safe_error(error))
            finally:
                db.close()
            raise _atlassian_error(error) from None
        db = _db()
        try:
            connection_status.record(_statedb(db), ctx["tenant"], conn, token, True)
        finally:
            db.close()
        return {"projects": found}

    @app.get("/api/requirements/connections/{connection_id}/projects/{project}/types")
    def types(connection_id: str, project: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id, Product.jira)
        finally:
            db.close()
        client = _client(ctx, conn)
        try:
            found = jira.work_item_types(client, project)
            counts = {c["name"]: c["count"] for c in jira.type_counts(client, project, found)}
        except (AtlassianError, ValueError) as error:
            raise _atlassian_error(error) from None
        chosen = {x.lower() for x in conn.work_item_types}
        return {"project": project, "types": [{**t, "count": counts.get(t["name"]),
                                                "selected": t["name"].lower() in chosen} for t in found]}

    @app.get("/api/requirements/connections/{connection_id}/spaces")
    def spaces(connection_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id, Product.confluence)
        finally:
            db.close()
        try:
            return {"spaces": confluence.spaces(_client(ctx, conn))}
        except (AtlassianError, ValueError) as error:
            raise _atlassian_error(error) from None

    @app.post("/api/requirements/connections/{connection_id}/jql/validate")
    def validate(connection_id: str, body: JqlBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id, Product.jira)
        finally:
            db.close()
        try:
            f = ImportFilter(project=body.project, jql=body.jql)
            query = jira.build_jql(f.project, conn.work_item_types, jira.filter_jql(f), order=False)
            errors = jira.validate_jql(_client(ctx, conn), query)
        except (AtlassianError, ValueError) as error:
            if isinstance(error, AtlassianError):
                raise _atlassian_error(error) from None
            return {"valid": False, "errors": [safe_error(error)], "jql": ""}
        return {"valid": not errors, "errors": errors, "jql": query}

    @app.post("/api/requirements/connections/{connection_id}/preview")
    def preview(connection_id: str, body: PreviewBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id, Product.jira)
            client = _client(ctx, conn)
            try:
                keys = jira.parse_issue_refs(body.keys, conn.host) if body.keys.strip() else None
                if body.filters and body.filters.jql:
                    _require_valid(client, conn, body.filters)
                return sync.preview(db, conn, client, tenant_id=ctx["tenant"], filters=body.filters, keys=keys,
                                    limit=body.limit, next_page_token=body.next_page_token, actor=ctx["actor"])
            except (AtlassianError, ValueError) as error:
                raise _atlassian_error(error) from None
        finally:
            db.close()

    # -- imports
    @app.post("/api/requirements/connections/{connection_id}/imports")
    def start_import(connection_id: str, body: ImportBody, authorization: str | None = A,
                     x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        db = _db()
        try:
            conn = _connection(db, ctx, connection_id)
            conf = _connection(db, ctx, body.confluence_connection, Product.confluence) \
                if body.confluence_connection else None
            st = _conn_state(db, ctx, conn)
        finally:
            db.close()
        # an import needs a usable connection: never started (nor shown as running) with no token or with credentials
        # Atlassian already refused - a new token makes it 'unverified' again, and the import itself verifies it
        if st["state"] == "not_configured":
            raise HTTPException(412, {"kind": "auth_missing", "message": "This connection has no API token.",
                                      "hint": "Add the API token in Integrations, then import."})
        if st["state"] == "failed":
            raise HTTPException(424, {"kind": "auth_expired", "message": "Atlassian refused this connection's "
                                      "credentials: " + (st["message"] or "the token was not accepted") + ".",
                                      "hint": "Replace the API token in Integrations (it is checked when saved)."})
        try:
            if body.mode == "space":
                if conn.product != Product.confluence or not body.space_key:
                    raise ValueError("a space import needs a Confluence connection and a space key")
            elif conn.product != Product.jira:
                raise ValueError("work items are imported from a Jira connection")
            keys = jira.parse_issue_refs(body.keys, conn.host) if body.mode == "items" else None
            if body.mode == "items" and not keys:
                raise ValueError("give one or more work-item keys or links")
            if body.mode in ("incremental", "full") and body.filters is None:
                raise ValueError("choose a project")
            if body.filters and body.filters.jql:
                _require_valid(_client(ctx, conn), conn, body.filters)
            include = tuple(body.include)
        except (AtlassianError, ValueError) as error:
            raise _atlassian_error(error) from None

        projects = sync.import_projects(body.mode, body.filters, keys)

        def work(db, job):
            from .atlassian import connection_status
            token = _token(ctx, conn)
            client = _client(ctx, conn, token=token)
            try:
                result = sync.run_import(db, conn, client, tenant_id=ctx["tenant"], mode=body.mode,
                                         filters=body.filters, keys=keys, include=include, space_key=body.space_key,
                                         actor=ctx["actor"], should_stop=job["cancel"].is_set,
                                         progress=lambda r: job.__setitem__("progress", _progress(r)))
            except AtlassianError as error:  # (the import's answer is the connection's real state too)
                connection_status.record(_statedb(db), ctx["tenant"], conn, token, False, error.kind,
                                         safe_error(error))
                raise
            if result.get("status") == "failed":  # (sync.run_import keeps the Atlassian error as "kind: message")
                kind = str(result.get("error") or "").split(":", 1)[0].strip()
                connection_status.record(_statedb(db), ctx["tenant"], conn, token, False,
                                         kind or "server", str(result.get("error") or "")[:300])
            else:
                connection_status.record(_statedb(db), ctx["tenant"], conn, token, True)
            if conf is not None and body.mode == "items":
                conf_client = _client(ctx, conf)
                result["confluence"] = []
                for key in keys:
                    try:
                        result["confluence"].append(sync.link_story(
                            db, conn, client, conf, conf_client, tenant_id=ctx["tenant"], issue_key=key,
                            actor=ctx["actor"]))
                    except (AtlassianError, LookupError, ValueError) as error:
                        result["warnings"].append(f"{key}: linked pages not read ({safe_error(error)[:120]})")
            return result
        job = JOBS.start(ctx, connection_id, body.mode, work, projects=projects)
        _audit(ctx, "import.start", True, connection=connection_id, mode=body.mode, job=job["id"])
        return job

    @app.get("/api/requirements/imports")
    def import_history(connection_id: str = "", limit: int = 50, authorization: str | None = A,
                       x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _db()
        try:
            runs = store.sync_runs(db, ctx["tenant"], connection_id, limit)
        finally:
            db.close()
        running = [Jobs.view(j) for j in JOBS._jobs.values() if j["tenant"] == ctx["tenant"]
                   and j["status"] == "running" and (not connection_id or j["connection_id"] == connection_id)]
        return {"runs": runs, "running": running}

    @app.get("/api/requirements/imports/{job_id}")
    def import_status(job_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        return Jobs.view(JOBS.get(ctx, job_id))

    @app.post("/api/requirements/imports/{job_id}/cancel")
    def cancel_import(job_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        job = JOBS.get(ctx, job_id)
        job["cancel"].set()
        _audit(ctx, "import.cancel", True, job=job_id)
        return {"id": job_id, "cancelling": job["status"] == "running"}

    # -- requirements
    @app.get("/api/requirements/items")
    def items(q: str = "", kind: str = "", type: str = "", status: str = "", priority: str = "",
              analysis: str = "", connection_id: str = "", project: str = "", space: str = "", missing: bool = False,
              sort: str = "key", page: int = 1, size: int = 25, authorization: str | None = A,
              x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        size, page = max(1, min(100, size)), max(1, page)
        db = _db()
        try:
            runs = {c.id: store.last_success(db, ctx["tenant"], c.id) for c in _safe_list(db, ctx)}
            rows = store.list_sources(db, ctx["tenant"], connection_id, include_missing=True)
            if kind:
                rows = [r for r in rows if r["source"].kind.value == kind]
            if project:
                selected_project = project.strip().upper()
                rows = [r for r in rows if store.source_project(r) == selected_project]
            rows = [r for r in rows if missing or r["present"]]
            words = q.strip().lower()
            if words:
                rows = [r for r in rows if words in r["source"].source_id.lower() or words in r["source"].title.lower()
                        or words in str(r["content"].get("description", "")).lower()]
            for field, wanted in (("type", type), ("status", status), ("priority", priority),
                                  ("space", space)):
                if wanted:
                    rows = [r for r in rows if str(r["content"].get(field, "")).lower() == wanted.lower()]
            out = [_item_row(db, ctx["tenant"], r, runs) for r in rows]
        finally:
            db.close()
        if analysis:
            out = [o for o in out if o["analysis"] == analysis]
        keyf = {"key": lambda o: (o["kind"], _natural(o["key"])), "updated": lambda o: o["updated"],
                "criteria": lambda o: o["criteria"], "summary": lambda o: o["summary"].lower(),
                "status": lambda o: o["status"].lower(), "priority": lambda o: o["priority"].lower()}
        reverse = sort.startswith("-")
        out.sort(key=keyf.get(sort.lstrip("-"), keyf["key"]), reverse=reverse)
        start = (page - 1) * size
        return {"items": out[start:start + size], "total": len(out), "page": page, "size": size}

    @app.get("/api/requirements/items/{connection_id}/{source_id}")
    def item(connection_id: str, source_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        key = _root_key(connection_id, source_id)
        db = _db()
        try:
            row = store.get_source(db, ctx["tenant"], key)
            if not row:
                raise HTTPException(404, "Not imported in your workspace.")
            src = row["source"]
            try:
                req = an.build_requirement(db, ctx["tenant"], key)
            except (LookupError, ValueError) as error:
                raise HTTPException(409, safe_error(error)) from None
            state, analysis = _analysis_state(db, ctx["tenant"], req.id, key)
            stale = an.stale(db, ctx["tenant"], analysis) if analysis else []
            linked = []
            for link in store.links_from(db, ctx["tenant"], key) + [
                    {"to_key": x["from_key"], "relation": x["relation"], "found_via": x["found_via"]}
                    for x in store.links_to(db, ctx["tenant"], key)]:
                other = store.get_source(db, ctx["tenant"], link["to_key"])
                linked.append({"key": link["to_key"].split(":")[-1], "kind": link["to_key"].split(":")[1],
                               "connection_id": link["to_key"].split(":")[0], "relation": link["relation"],
                               "found_via": link["found_via"], "title": other["source"].title if other else "",
                               "imported": bool(other), "present": bool(other and other["present"])})
            return {"key": src.source_id, "kind": src.kind.value, "connection_id": connection_id, "url": src.url,
                    "title": src.title, "version": src.version, "present": row["present"],
                    "updated": src.updated.isoformat(), "retrieved_at": src.retrieved_at.isoformat(),
                    "fields": row["content"], "requirement_id": req.id, "requirement_kind": req.kind,
                    "criteria": [_criterion(c) for c in req.criteria],
                    "sources": [{"key": s.key, "kind": s.kind.value, "id": s.source_id, "version": s.version,
                                 "url": s.url, "title": s.title} for s in req.sources],
                    "links": linked, "analysis": state, "stale_reasons": stale,
                    "analysis_summary": an.summary(analysis) if analysis else None}
        finally:
            db.close()

    @app.get("/api/requirements/items/{connection_id}/{source_id}/versions")
    def versions(connection_id: str, source_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        key = _root_key(connection_id, source_id)
        db = _db()
        try:
            hist = store.history(db, ctx["tenant"], key)
        finally:
            db.close()
        if not hist:
            raise HTTPException(404, "Not imported in your workspace.")
        return {"key": source_id, "versions": [
            {"version": v["source"].version, "updated": v["source"].updated.isoformat(),
             "retrieved_at": v["source"].retrieved_at.isoformat(), "content_hash": v["source"].content_hash,
             "title": v["source"].title, "fields": v["content"]} for v in hist]}

    @app.post("/api/requirements/items/{connection_id}/{source_id}/analyze")
    def analyze(connection_id: str, source_id: str, body: AnalyzeBody, authorization: str | None = A,
                x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        key = _root_key(connection_id, source_id)
        db = _db()
        try:
            if not store.get_source(db, ctx["tenant"], key):
                raise HTTPException(404, "Not imported in your workspace.")
            try:
                from .llm import request_scope
                scope = request_scope(_planner_config(body)[0]) if body.ai == "auto" else nullcontext()
                with scope:
                    result = an.analyze(db, ctx["tenant"], key, ai=body.ai, instructions=body.instructions,
                                        actor=ctx["actor"])
            except (LookupError, ValueError) as error:
                raise HTTPException(400, safe_error(error)) from None
            return _analysis_view(db, ctx["tenant"], result)
        finally:
            db.close()

    @app.get("/api/requirements/items/{connection_id}/{source_id}/analysis")
    def get_analysis(connection_id: str, source_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        key = _root_key(connection_id, source_id)
        db = _db()
        try:
            row = store.get_source(db, ctx["tenant"], key)
            if not row:
                raise HTTPException(404, "Not imported in your workspace.")
            _, analysis = _analysis_state(db, ctx["tenant"], _requirement_id(row["source"]), key)
            if analysis is None:
                raise HTTPException(404, "Not analysed yet.")
            return _analysis_view(db, ctx["tenant"], analysis)
        finally:
            db.close()

    @app.post("/api/requirements/items/{connection_id}/{source_id}/suggestions/{suggestion_id}/review")
    def review(connection_id: str, source_id: str, suggestion_id: str, body: ReviewBody,
               authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "review.write")
        if not ctx["reviewer"]:
            raise HTTPException(403, "Suggestions are reviewed by a named, signed-in person; a shared token cannot "
                                     "sign a review.")
        key = _root_key(connection_id, source_id)
        db = _db()
        try:
            row = store.get_source(db, ctx["tenant"], key)
            if not row:
                raise HTTPException(404, "Not imported in your workspace.")
            req_id = _requirement_id(row["source"])
            if _analysis_state(db, ctx["tenant"], req_id, key)[1] is None:
                raise HTTPException(404, "Not analysed yet for this connection.")
            try:
                updated = an.review(db, ctx["tenant"], req_id, suggestion_id, body.answer, ctx["reviewer"],
                                    edit=body.edit.model_dump() if body.edit else None)
            except LookupError as error:
                raise HTTPException(404, safe_error(error)) from None
            except PermissionError as error:
                raise HTTPException(403, safe_error(error)) from None
            except ValueError as error:
                raise HTTPException(400, safe_error(error)) from None
            return {"suggestion": updated.model_dump(mode="json"),
                    "analysis": _analysis_view(db, ctx["tenant"], store.get_analysis(db, ctx["tenant"], req_id))}
        finally:
            db.close()

    @app.get("/api/requirements/reviews")
    def reviews(status: str = "needs_review", q: str = "", authorization: str | None = A,
                x_qa_token: str | None = Q):
        """Every suggestion of the tenant's analysed requirements, with the criteria and source words behind it."""
        ctx = _context(authorization, x_qa_token, "run.read")
        if status not in ("needs_review", "accepted", "rejected", "stale", "all"):
            raise HTTPException(400, "status is needs_review, accepted, rejected, stale or all")
        from . import approvals
        db = _db()
        try:
            out = []
            counts = {"needs_review": 0, "accepted": 0, "rejected": 0}
            for a in store.list_analyses(db, ctx["tenant"]):
                source = a.requirement.sources[0]
                criteria = {c.id: c for c in a.requirement.criteria}
                stale = bool(an.stale(db, ctx["tenant"], a))
                for s in a.suggestions:
                    if s.review.value in counts:
                        counts[s.review.value] += 1
                    if status == "stale" and not stale:
                        continue
                    if status not in ("all", "stale") and s.review.value != status:
                        continue
                    if q and q.lower() not in (s.title + " " + a.requirement.id + " " + a.requirement.title).lower():
                        continue
                    try:
                        row = approvals.get_approval(s.approval_id, tenant_id=ctx["tenant"]) if s.approval_id else {}
                    except (KeyError, PermissionError):
                        row = {}
                    out.append({
                        "suggestion": s.model_dump(mode="json"), "requirement_id": a.requirement.id,
                        "requirement_title": a.requirement.title, "connection_id": source.connection_id,
                        "key": source.source_id, "stale": stale,
                        "criteria": [_criterion(criteria[c]) for c in s.criterion_ids if c in criteria],
                        "decided_by": row.get("decided_by", ""), "decided_at": row.get("decided_at"),
                        "approval_status": row.get("status", "")})
        finally:
            db.close()
        can = _can_review(authorization, x_qa_token, ctx)
        return {"counts": {"pending": counts["needs_review"], "accepted": counts["accepted"], "rejected": counts["rejected"]},
                "reviews": out, "total": len(out), "can_review": can, "reviewer": ctx["reviewer"] if can else None}

    # -- Phase 4: test cases (approved scenarios -> executable tests)
    @app.post("/api/requirements/items/{connection_id}/{source_id}/test-cases")
    def generate_tests(connection_id: str, source_id: str, draft_missing: bool = False, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        key = _root_key(connection_id, source_id)
        db = bridge.connect()
        try:
            row = store.get_source(db, ctx["tenant"], key)
            if not row:
                raise HTTPException(404, "Not imported in your workspace.")
            req_id = _requirement_id(row["source"])
            if draft_missing:
                try:
                    return bridge.draft_missing(db, ctx["tenant"], req_id, row, ctx["actor"])
                except ValueError as error:
                    raise HTTPException(409, safe_error(error)) from None
            if _analysis_state(db, ctx["tenant"], req_id, key)[1] is None:
                raise HTTPException(409, "Analyse it and accept test ideas for this connection first.")
            try:
                out = bridge.generate(db, ctx["tenant"], req_id, actor=ctx["actor"])
            except LookupError as error:
                raise HTTPException(409, safe_error(error) + " - analyse it and accept test ideas first") from None
            except ValueError as error:
                raise HTTPException(409, safe_error(error)) from None
            out["test_cases"] = bridge.list_cases(db, ctx["tenant"], out["requirement"])
            return out
        finally:
            db.close()

    @app.get("/api/requirements/test-cases")
    def test_cases(requirement: str = "", status: str = "", q: str = "", authorization: str | None = A,
                   x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            bridge.refresh(db, ctx["tenant"])
            rows = bridge.list_cases(db, ctx["tenant"], requirement, status)
        finally:
            db.close()
        if q:
            rows = [c for c in rows if q.lower() in (c["id"] + " " + c["title"] + " " + c["requirement_id"]).lower()]
        return {"test_cases": rows, "total": len(rows), "statuses": bridge.STATUSES}

    @app.get("/api/requirements/test-cases/{case_id}")
    def test_case(case_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            c = bridge.get_case(db, ctx["tenant"], case_id)
            if not c:
                raise HTTPException(404, "No such test case in your workspace.")
            return {"test_case": c, "history": bridge.case_history(db, ctx["tenant"], case_id),
                    "results": bridge.case_results(db, ctx["tenant"], case_id)}
        finally:
            db.close()

    @app.put("/api/requirements/test-cases/{case_id}")
    def edit_test_case(case_id: str, body: CaseEdit, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        db = bridge.connect()
        try:
            try:
                c = bridge.edit_case(db, ctx["tenant"], case_id, body.model_dump(), ctx["actor"])
            except LookupError:
                raise HTTPException(404, "No such test case in your workspace.") from None
            except ValueError as error:
                raise HTTPException(409, safe_error(error)) from None
        finally:
            db.close()
        _audit(ctx, "test_case.edit", True, test_case=case_id)
        return {"test_case": c}

    @app.post("/api/requirements/test-cases/{case_id}/approve")
    def approve_test_case(case_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "review.write")
        if not ctx["reviewer"]:
            raise HTTPException(403, "Test cases are approved by a named, signed-in person.")
        db = bridge.connect()
        try:
            try:
                c = bridge.approve_case(db, ctx["tenant"], case_id, ctx["reviewer"])
            except LookupError:
                raise HTTPException(404, "No such test case in your workspace.") from None
            except ValueError as error:
                raise HTTPException(409, safe_error(error)) from None
        finally:
            db.close()
        _audit(ctx, "test_case.approve", True, test_case=case_id)
        return {"test_case": c}

    # -- Phase 4: executions (the EXISTING Qpilot run executes; results come from its files)
    def _saved_account(db, tenant: str, t, ids: list[str]) -> tuple[str, str]:
        projects = sorted({c.split("-", 1)[1].rsplit("-", 1)[0].split("-")[0] for c in ids if c.startswith("TC-")}
                          | ({t.project_key.upper()} if t.project_key else set()))
        for p in projects:  # (the project's saved account for THIS website only)
            user, pw = workflow.test_account(db, tenant, p, t.environment, t.url)
            if user and pw:
                return user, pw
        return "", ""

    def _preflight(db, ctx: dict, body: ExecutionBody, ids: list[str]) -> dict:
        from .privacy import load_policy
        t = body.target
        if t.privacy_mode and t.privacy_mode != load_policy().mode:
            raise HTTPException(409, "Privacy settings changed. Review them before starting.")
        has_account = bool(t.test_username and t.test_password) or (
            t.use_saved_account and all(_saved_account(db, ctx["tenant"], t, ids)))
        reusable = False
        if ids and t.type == "web" and body.strategy == "requirements":
            from .atlassian import automations
            reusable = all((case := bridge.get_case(db, ctx["tenant"], cid))
                           and (saved := automations.compatible(db, ctx["tenant"], case, t.public()))
                           and (saved.get("design") or {}).get("steps")
                           and (saved.get("requirement_coverage") or {}).get("status") == "complete" for cid in ids)
        return execution_preflight.check(
            validated_cases_only=reusable,
            strategy=body.strategy, case_count=len(ids), url=t.url, authorized=t.authorized, app_type=t.type,
            llm_provider=t.llm_provider, llm_model=t.llm_model, api_key=t.api_key, has_account=has_account,
            probe=PREFLIGHT_PROBE, demo_checkout=t.demo_checkout,
            payment=(t.payment_provider, t.payment_sandbox_confirmed), api=(t.api_spec_url, t.api_allow),
            ios=t.ios if t.type == "ios" else None, android={
                "mode": t.android_mode, "device_id": t.device_id, "package_name": t.package_name})

    @app.post("/api/requirements/executions/preflight")
    def preflight_execution(body: ExecutionBody, authorization: str | None = A, x_qa_token: str | None = Q):
        """Can this execution test anything? Every prerequisite with a recovery action; nothing is created."""
        ctx = _context(authorization, x_qa_token, "run.write")
        db = bridge.connect()
        try:
            ids = _scope_cases(db, ctx["tenant"], body.scope)
            return {**_preflight(db, ctx, body, ids), "case_ids": ids}
        finally:
            db.close()

    @app.post("/api/requirements/executions")
    def start_execution(body: ExecutionBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        if not body.target.authorized:
            raise HTTPException(400, "Confirm that you own the application or have permission to test it.")
        db = bridge.connect()
        try:
            ids = _scope_cases(db, ctx["tenant"], body.scope)
            if body.strategy != "autonomous" and not ids:
                raise HTTPException(400, "No approved test case matches this selection. Generate test cases from "
                                         "accepted ideas first.")
            # a run that cannot automate anything is never started (it used to end 'complete', all 'Not automated')
            pre = _preflight(db, ctx, body, ids)
            if not pre["ok"]:
                first = next(p for p in pre["problems"] if p["blocking"])
                _audit(ctx, "execution.preflight", False, problems=[p["code"] for p in pre["problems"]])
                raise HTTPException(409, first["message"])
            from .privacy import load_policy
            mode = load_policy().mode
            if body.target.privacy_mode and body.target.privacy_mode != mode:
                raise HTTPException(409, "Privacy settings changed. Review them before starting.")
            if body.target.llm_provider and not pre["ai"]["provider"]:
                raise HTTPException(409, pre["ai"]["reason"] or "The selected provider is unavailable.")
            target_settings = {"privacy_mode": mode}
            if pre["needs_ai"] or body.target.llm_provider or pre["ai"]["provider"]:
                target_settings.update(llm_provider=pre["ai"]["provider"],
                                       llm_model=pre["ai"]["model"] or body.target.llm_model)
            body = body.model_copy(update={"target": body.target.model_copy(update=target_settings)})
            if body.retry_of:
                parent = bridge.get_execution(db, ctx["tenant"], body.retry_of)
                if not parent or not set(ids).issubset(set(parent["case_ids"]) | {c["id"] for c in parent["excluded"]}):
                    raise HTTPException(400, "Retry cases must belong to the original execution in this workspace.")
            bridge.plan_dependencies(db, ctx["tenant"])  # (the current links / preconditions; AI and manual kept)
            try:
                planned = bridge.plan(db, ctx["tenant"], ids, body.strategy, body.target.public(), actor=ctx["actor"])
            except (LookupError, ValueError) as error:
                raise HTTPException(400, safe_error(error)) from None
            ex = planned["execution"]
            ex["requested_requirements"] = list(dict.fromkeys(body.scope.requirements)) or ex["requirements"]
            if body.retry_of:
                ex["retry_of"] = body.retry_of
            t = body.target
            projects = sorted({c.split("-", 1)[1].rsplit("-", 1)[0].split("-")[0] for c in ex.get("case_ids", [])
                               if c.startswith("TC-")} | ({t.project_key.upper()} if t.project_key else set()))
            if t.save_target and t.url:
                for p in projects:
                    workflow.save_target(db, ctx["tenant"], p, t.url, environment=t.environment, actor=ctx["actor"],
                                         username=t.test_username, password=t.test_password)
            if t.use_saved_account and not (t.test_username and t.test_password):
                user, pw = _saved_account(db, ctx["tenant"], t, ex.get("case_ids", []))
                if user and pw:
                    t = t.model_copy(update={"test_username": user, "test_password": pw})
            # large executions run in batches, one after another (atlassian/scheduler.py)
            from .atlassian import scheduler
            launch = {"target": t, "strategy": body.strategy,
                      "tests": {x["tc"]: x for x in planned["requirement_tests"]},
                      "caller": ctx["actor"] if ctx["mode"] in ("principal", "oidc") else None,
                      "authorization": authorization, "x_qa_token": x_qa_token}
            if body.strategy != "autonomous" and len(ex["case_ids"]) > scheduler.BATCH_SIZE:
                cases_all = [c for c in (bridge.get_case(db, ctx["tenant"], cid) for cid in ex["case_ids"]) if c]
                ex["batches"] = scheduler.plan_batches(ex["case_ids"], cases_all,
                                                       (ex.get("prerequisites") or {}).get("chains") or {},
                                                       validated=set(ex.get("automation_reuse") or {}))
            batch = scheduler.next_batch(ex)
            try:
                job = _launch_for(launch, batch["case_ids"] if batch else ex["case_ids"])
            except (HTTPException, OSError) as error:
                reason = safe_error(getattr(error, "detail", str(error)))
                _checkpoint(db, ctx["tenant"], ex, "failed", reason)
                raise HTTPException(getattr(error, "status_code", 503), f"The test run could not start: {reason}") from None
            if batch:
                batch.update(status="running", run_id=str(job))
                _PENDING[ex["id"]] = launch  # (in memory only: it may hold the typed password / keys)
            bridge.save_execution(db, ctx["tenant"], ex)
            from . import server as _server
            bridge.attach_run(db, ctx["tenant"], ex["id"], str(job), boot=_server.BOOT_ID)
        finally:
            db.close()
        _watch(ctx["tenant"], ex["id"], int(job))
        _audit(ctx, "execution.start", True, execution=ex["id"], strategy=body.strategy, cases=len(ex["case_ids"]),
               target=(body.target.url or body.target.api_spec_url or body.target.package_name)[:200],
               batches=len(ex.get("batches") or []))
        return {"execution": {**ex, "status": "running", "run_id": str(job)}, "job": job}

    @app.get("/api/requirements/executions")
    def executions(limit: int = 50, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            out = []
            for ex in bridge.list_executions(db, ctx["tenant"], limit):
                out.append(_with_outcome(_settle_execution(db, ctx["tenant"], ex)))
            return {"executions": out}
        finally:
            db.close()

    @app.get("/api/requirements/executions/{execution_id}")
    def execution(execution_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            ex = bridge.get_execution(db, ctx["tenant"], execution_id)
            if not ex:
                raise HTTPException(404, "No such execution in your workspace.")
            ex = _with_outcome(_settle_execution(db, ctx["tenant"], ex))
            from . import server
            job = _job_of(ex)
            try:
                live = server._public(job) if job else None
            except (KeyError, TypeError, ValueError):  # (the live view is extra: results come from the run's files)
                live = None
            rows = bridge.results(db, ctx["tenant"], execution_id)
            archived = None
            if not job:
                folders = [b.get("run_folder") for b in reversed(ex.get("batches") or [])] + [
                    r.get("run_folder") for r in rows]
                folder = next((d for name in folders if name and (d := server._plain_run_dir(name))), None)
                reader = ctx["actor"] if ctx["mode"] in ("principal", "oidc") else None
                if folder and server._refuse_job({"run": folder.name}, reader) is None:
                    from .execution_events import read_events
                    screenshots = sorted(f for f in (folder / "screenshots").glob("*.png") if server._run_file(f))
                    frames = sorted(f for f in (folder / "live").glob("*.jpg") if server._run_file(f))
                    image = next(iter(frames or screenshots), None)
                    agents = server._read_json(folder / "agents.json", {})
                    summary = server._read_json(folder / "summary.json", {})
                    archived = {"agents": agents.get("agents", []), "events": read_events(folder, limit=300)["events"],
                                "image": f"/runs/{folder.name}/{image.parent.name}/{image.name}" if image else "",
                                "login_outcome": summary.get("login_outcome")}
            return {"execution": ex, "live_job_id": ex["run_id"] if job else None, "results": rows, "archived": archived,
                    "ledger": bridge.ledger(db, ctx["tenant"], ex),
                    "live": {k: live.get(k) for k in ("status", "current", "stages", "run", "lines", "elapsed",
                                                      "pages", "cases", "scripts", "report_ready", "live_pages",
                                                      "started", "tests", "id")
                             if k in live} if live else None}
        finally:
            db.close()

    @app.post("/api/requirements/executions/{execution_id}/cancel")
    def cancel_execution(execution_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        db = bridge.connect()
        try:
            ex = bridge.get_execution(db, ctx["tenant"], execution_id)
        finally:
            db.close()
        if not ex:
            raise HTTPException(404, "No such execution in your workspace.")
        from . import server
        job = _job_of(ex)
        if not job or job.get("status") != "running":
            return {"execution": execution_id, "cancelling": False}
        server.stop_run(int(ex["run_id"]), authorization, x_qa_token)
        _audit(ctx, "execution.cancel", True, execution=execution_id)
        return {"execution": execution_id, "cancelling": True}

    @app.post("/api/requirements/executions/{execution_id}/resume")
    def resume_execution(execution_id: str, body: ResumeBody, authorization: str | None = A,
                         x_qa_token: str | None = Q):
        """Continue an interrupted batched execution with its first batch not done (the checkpoint). A typed password
        or key is never stored, so it is given again here."""
        from .atlassian import scheduler
        ctx = _context(authorization, x_qa_token, "run.write")
        db = bridge.connect()
        try:
            previous = bridge.get_execution(db, ctx["tenant"], execution_id)
            if not previous:
                raise HTTPException(404, "No such execution in your workspace.")
            pending = scheduler.next_batch(previous)
            if previous["status"] != "interrupted" or not pending:
                raise HTTPException(409, "This execution has nothing to resume.")
            stored = {k: v for k, v in (previous.get("target") or {}).items() if k in ExecutionTarget.model_fields
                      and v not in ("[set]",)}
            t = ExecutionTarget.model_validate({**stored, **body.model_dump(exclude_none=True)})
            if t.use_saved_account and not (t.test_username and t.test_password):
                user, pw = _saved_account(db, ctx["tenant"], t, previous.get("case_ids", []))
                if user and pw:
                    t = t.model_copy(update={"test_username": user, "test_password": pw})
            pre = _preflight(db, ctx, ExecutionBody(strategy=previous["strategy"], target=t),
                             pending.get("attempt_ids", pending["case_ids"]))
            if not pre["ok"]:
                raise HTTPException(409, next(p["message"] for p in pre["problems"] if p["blocking"]))
        except Exception:
            db.close()
            raise
        with _BATCH_LOCK:
            try:
                ex = bridge.get_execution(db, ctx["tenant"], execution_id)
                if not ex:
                    raise HTTPException(404, "No such execution in your workspace.")
                if ex.get("status") != "interrupted" or not scheduler.next_batch(ex):
                    raise HTTPException(409, "This execution has nothing to resume.")
                launch = {"target": t, "strategy": ex["strategy"],
                          "tests": {x["tc"]: x for x in bridge.tests_for_execution(db, ctx["tenant"], ex)},
                          "caller": ctx["actor"] if ctx["mode"] in ("principal", "oidc") else None,
                          "authorization": authorization, "x_qa_token": x_qa_token}
                nxt = scheduler.next_batch(ex)
                for cid in nxt.get("attempt_ids", nxt["case_ids"]):
                    case = bridge.get_case(db, ctx["tenant"], cid)
                    if (not case or case["version"] != ex["case_versions"].get(cid)
                            or case["source_version"] != ex["source_versions"].get(cid)):
                        raise HTTPException(409, f"{cid} changed since this execution. Review it and start a new attempt.")
                job = _launch_for(launch, nxt.get("attempt_ids", nxt["case_ids"]))
                nxt.update(status="running", run_id=str(job))
                from . import server as _server
                ex.update(status="running", run_id=str(job), studio_boot=_server.BOOT_ID)
                ex.pop("provider_failure", None)
                ex.pop("finished_at", None)
                _PENDING[ex["id"]] = launch
                bridge.save_execution(db, ctx["tenant"], ex)
            finally:
                db.close()
        _watch(ctx["tenant"], execution_id, job)
        _audit(ctx, "execution.resume", True, execution=execution_id, batch=nxt["n"])
        return {"execution": execution_id, "batch": nxt["n"], "job": job}

    # -- prerequisites between test cases (atlassian/prerequisites.py): the persistent graph a run follows
    @app.get("/api/requirements/dependencies")
    def dependencies(authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            return bridge.dependency_graph(db, ctx["tenant"])
        finally:
            db.close()

    @app.get("/api/requirements/dependencies/view")
    def dependency_view(execution: str = "", authorization: str | None = A, x_qa_token: str | None = Q):
        """W13: the prerequisite graph with each case's real outcome in one execution, plus the engine-level graph
        of that execution's run (P4: autonomous and hybrid cases) when its run folder has one."""
        ctx = _context(authorization, x_qa_token, "run.read")
        if execution and not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", execution):
            raise HTTPException(400, "Unknown execution id.")
        db = bridge.connect()
        try:
            if execution and not bridge.get_execution(db, ctx["tenant"], execution):
                raise HTTPException(404, "No such execution in your workspace.")
            view = bridge.dependency_view(db, ctx["tenant"], execution)
            ex = bridge.get_execution(db, ctx["tenant"], view["execution"]["id"]) if view["execution"] else None
            rows = bridge.results(db, ctx["tenant"], ex["id"]) if ex else []
        finally:
            db.close()
        from . import server
        from .dependencies import run_view
        engine = None
        if ex:
            folders = [b.get("run_folder") for b in reversed(ex.get("batches") or [])] + [r.get("run_folder") for r in rows]
            folder = next((d for name in folders if name and (d := server._plain_run_dir(name))), None)
            reader = ctx["actor"] if ctx["mode"] in ("principal", "oidc") else None
            if folder and server._refuse_job({"run": folder.name}, reader) is None:
                engine = run_view(folder)
        return view | {"engine": engine}

    @app.post("/api/requirements/dependencies/plan")
    def plan_dependencies(body: DependencyPlanBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "review.write")
        db = bridge.connect()
        try:
            from .llm import request_scope
            with request_scope(_planner_config(body)[0]) if body.use_ai else nullcontext():
                graph = bridge.plan_dependencies(db, ctx["tenant"], use_ai=body.use_ai)
        finally:
            db.close()
        _audit(ctx, "dependencies.plan", True, edges=len(graph["edges"]), cycles=len(graph["cycles"]),
               ai=body.use_ai)
        return graph

    @app.put("/api/requirements/dependencies")
    def set_dependency(body: DependencyBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "review.write")
        db = bridge.connect()
        try:
            for cid in (body.case_id, body.requires_id):
                if not bridge.get_case(db, ctx["tenant"], cid):
                    raise HTTPException(404, f"{cid} is not a test case of this workspace.")
            try:
                from .atlassian import prerequisites
                prerequisites.set_manual(db, ctx["tenant"], body.case_id, body.requires_id, body.present,
                                         body.reason)
            except ValueError as error:
                raise HTTPException(400, safe_error(error)) from None
            graph = bridge.dependency_graph(db, ctx["tenant"])
        finally:
            db.close()
        _audit(ctx, "dependencies.set", True, case=body.case_id, requires=body.requires_id, present=body.present)
        return graph

    @app.get("/api/requirements/accountability")
    def accountability(authorization: str | None = A, x_qa_token: str | None = Q):
        """Every imported requirement with its criteria, cases, prerequisites, engine, latest outcomes, blockers and
        the coverage figures kept apart (requirement / automation / execution coverage, pass rate)."""
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            return bridge.accountability(db, ctx["tenant"])
        finally:
            db.close()

    @app.get("/api/requirements/traceability")
    def traceability(q: str = "", coverage: str = "", authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            rows = bridge.matrix(db, ctx["tenant"])
        finally:
            db.close()
        if q:
            rows = [r for r in rows if q.lower() in json.dumps(r).lower()]
        if coverage:
            rows = [r for r in rows if r["coverage"] == coverage]
        return {"rows": rows, "total": len(rows)}

    @app.get("/api/requirements/coverage/execution")
    def execution_coverage(authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            return {"coverage": bridge.coverage(db, ctx["tenant"]), "impacted": bridge.impacted(db, ctx["tenant"])}
        finally:
            db.close()

    # -- the guided workflow and the application under test
    def _connection_state(db, ctx: dict, connection_id: str = "") -> str:
        """The Jira connection for the workflow: 'connected' only after Atlassian really answered (a saved token
        is 'unverified'; a refused one 'failed')."""
        from .atlassian import connection_status
        states = [_conn_state(db, ctx, c) for c in store.list_connections(db, ctx["tenant"])
                  if c.product == Product.jira and (not connection_id or c.id == connection_id)]
        return connection_status.summary(states, "jira")["state"]

    def _connection_ready(db, ctx: dict) -> bool:
        return _connection_state(db, ctx) == "connected"

    def _workflow_answer(db, ctx: dict, draft: dict) -> dict:
        connection_id = draft.get("connection_id") or ""
        project = (draft.get("project_key") or "").upper()
        conn = _connection_state(db, ctx, connection_id)
        imp = JOBS.latest(ctx["tenant"], connection_id, project)
        if imp is None:
            recent = store.sync_runs(db, ctx["tenant"], connection_id, limit=100)
            imp = next((row for row in recent if row["mode"] != "space"
                        and (not project or project in row["result"].get("projects", []))), {})
            imp = {**imp, "error": (imp.get("result") or {}).get("error", "")}
        if draft.get("execution_id"):  # (its real state first: a run whose job is gone is never 'running')
            ex = bridge.get_execution(db, ctx["tenant"], draft["execution_id"])
            if ex:
                _settle_execution(db, ctx["tenant"], ex)
        return {"draft": draft, "state": workflow.state(db, ctx["tenant"], draft, connection_ready=conn == "connected",
                                                        connection_state=conn,
                                                        import_state=(imp or {}).get("status", ""),
                                                        import_error=(imp or {}).get("error", "")),
                "steps": list(workflow.STEPS)}

    @app.get("/api/requirements/workflow")
    def get_workflow(authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            return _workflow_answer(db, ctx, workflow.get_draft(db, ctx["tenant"], ctx["actor"]))
        finally:
            db.close()

    @app.put("/api/requirements/workflow/draft")
    def put_draft(body: DraftBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            try:
                d = workflow.update_draft(db, ctx["tenant"], ctx["actor"], body.changes, body.draft_id)
            except ValueError as error:
                raise HTTPException(409, str(error)) from None
            return _workflow_answer(db, ctx, d)
        finally:
            db.close()

    @app.post("/api/requirements/workflow/new")
    def new_workflow(body: DraftBody, authorization: str | None = A, x_qa_token: str | None = Q):
        """New Test: a fresh draft. Executions, reports, requirements and test cases are all kept."""
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            d = workflow.new_draft(db, ctx["tenant"], ctx["actor"], **body.changes)
            _audit(ctx, "workflow.new", True, draft=d["id"])
            return _workflow_answer(db, ctx, d)
        finally:
            db.close()

    @app.get("/api/requirements/targets/resolve")
    def resolve_target(requirements: str = "", environment: str = "test", authorization: str | None = A,
                       x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        reqs = [r.strip() for r in requirements.split(",") if r.strip()][:100]
        db = bridge.connect()
        try:
            return workflow.resolve(db, ctx["tenant"], reqs, environment if environment in ("test", "staging")
                                    else "test")
        finally:
            db.close()

    @app.put("/api/requirements/targets")
    def put_target(body: TargetBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        if not body.authorized:
            raise HTTPException(400, "Confirm that you own the application or have permission to test it.")
        from .safety import UrlError, check_target
        try:
            check_target(body.url, resolve=False)
        except UrlError as error:
            raise HTTPException(400, str(error)) from None
        db = bridge.connect()
        try:
            try:
                t = workflow.save_target(db, ctx["tenant"], body.project_key, body.url, environment=body.environment,
                                         actor=ctx["actor"], app_type=body.app_type, username=body.test_username,
                                         password=body.test_password)
            except ValueError as error:
                raise HTTPException(400, str(error)) from None
        finally:
            db.close()
        _audit(ctx, "target.save", True, project=body.project_key, environment=body.environment)
        return {"target": t}

    @app.delete("/api/requirements/targets/{project_key}/account")
    def forget_target_account(project_key: str, environment: str = "test", authorization: str | None = A,
                              x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        db = bridge.connect()
        try:
            workflow.forget_account(db, ctx["tenant"], project_key.upper(), environment)
        finally:
            db.close()
        _audit(ctx, "target.account.delete", True, project=project_key)
        return {"removed": True}

    @app.post("/api/requirements/targets/check")
    def check_target_url(body: UrlBody, authorization: str | None = A, x_qa_token: str | None = Q):
        _context(authorization, x_qa_token, "run.write")
        from . import target_check
        return target_check.check(body.url)

    # -- defects and controlled Jira write-back (Phase 5)
    from .atlassian import defects as dfx, writeback as wb

    def _wb_db():
        db = bridge.connect()
        dfx.ensure(db)
        wb.ensure(db)
        return db

    @app.get("/api/requirements/defects")
    def list_defects(status: str = "", requirement: str = "", authorization: str | None = A,
                     x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _wb_db()
        try:
            rows = dfx.list_defects(db, ctx["tenant"], status, requirement)
        finally:
            db.close()
        counts: dict[str, int] = {}
        for d in rows:
            counts[d["status"]] = counts.get(d["status"], 0) + 1
        return {"defects": rows, "total": len(rows), "counts": counts}

    @app.get("/api/requirements/defects/{defect_id}")
    def get_defect(defect_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _wb_db()
        try:
            dfx.refresh(db, ctx["tenant"])
            d = dfx.get_defect(db, ctx["tenant"], defect_id)
        finally:
            db.close()
        if not d:
            raise HTTPException(404, "No such defect in your workspace.")
        return {"defect": d}

    @app.post("/api/requirements/defects/{defect_id}/dismiss")
    def dismiss_defect(defect_id: str, body: DismissBody, authorization: str | None = A,
                       x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "review.write")
        if not ctx["reviewer"]:
            raise HTTPException(403, "A defect is dismissed only by a named, signed-in person.")
        db = _wb_db()
        try:
            d = dfx.dismiss(db, ctx["tenant"], defect_id, ctx["reviewer"], body.reason)
        except LookupError:
            raise HTTPException(404, "No such defect in your workspace.") from None
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        finally:
            db.close()
        _audit(ctx, "defect.dismiss", True, defect=defect_id)
        return {"defect": d}

    def _wb_state(db, ctx: dict) -> list[dict]:
        token = credentials.status(ctx["tenant"], wb.WRITE_TOKEN)["configured"]
        conns = [c for c in store.list_connections(db, ctx["tenant"]) if c.product == Product.jira]
        return [{**wb.readiness(db, ctx["tenant"], c.id, token), "site_url": c.site_url} for c in conns]

    @app.get("/api/requirements/writeback")
    def writeback_state(status: str = "", authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _wb_db()
        try:
            return {"connections": _wb_state(db, ctx), "writes": wb.list_writes(db, ctx["tenant"], status),
                    "server_allows": wb.server_allows(), "server_setting": wb.SERVER_ENV,
                    "write_token": credentials.status(ctx["tenant"], wb.WRITE_TOKEN),
                    "can_review": _can_review(authorization, x_qa_token, ctx)}
        finally:
            db.close()

    @app.put("/api/requirements/writeback/settings/{connection_id}")
    def writeback_settings(connection_id: str, body: WritebackSettingsBody, authorization: str | None = A,
                           x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "tenant.manage")
        db = _wb_db()
        try:
            _connection(db, ctx, connection_id, Product.jira)
            s = wb.set_settings(db, ctx["tenant"], connection_id, enabled=body.enabled, project_key=body.project_key,
                                issue_type=body.issue_type, actor=ctx["actor"])
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        finally:
            db.close()
        return {"settings": s}

    @app.put("/api/requirements/writeback/token")
    def put_write_token(body: TokenBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "tenant.manage")
        try:
            state = credentials.set_token(ctx["tenant"], wb.WRITE_TOKEN, body.token)
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        _audit(ctx, "token.set", True, secret_name=wb.WRITE_TOKEN)
        return {"credential": state}

    @app.delete("/api/requirements/writeback/token")
    def delete_write_token(authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "tenant.manage")
        removed = credentials.delete_token(ctx["tenant"], wb.WRITE_TOKEN)
        _audit(ctx, "token.delete", True, secret_name=wb.WRITE_TOKEN)
        return {"removed": removed, "credential": credentials.status(ctx["tenant"], wb.WRITE_TOKEN)}

    @app.post("/api/requirements/writeback/proposals")
    def propose_write(body: ProposalBody, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.write")
        if bool(body.execution_id) == bool(body.defect_id):
            raise HTTPException(400, "Propose either an execution's results or one defect.")
        db = _wb_db()
        try:
            if body.execution_id:
                writes = wb.propose_results_comment(db, ctx["tenant"], body.execution_id, ctx["actor"])
            else:
                dfx.refresh(db, ctx["tenant"])
                writes = [wb.propose_defect(db, ctx["tenant"], body.defect_id, ctx["actor"])]
        except LookupError:
            raise HTTPException(404, "Not found in your workspace.") from None
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        finally:
            db.close()
        return {"writes": writes}

    @app.get("/api/requirements/writeback/{write_id}")
    def get_write(write_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _wb_db()
        try:
            w = wb.get_write(db, ctx["tenant"], write_id)
        finally:
            db.close()
        if not w:
            raise HTTPException(404, "No such write in your workspace.")
        return {"write": w}

    def _decide_write(write_id: str, answer: str, authorization, x_qa_token) -> dict:
        ctx = _context(authorization, x_qa_token, "review.write")
        if not ctx["reviewer"]:
            raise HTTPException(403, "A Jira write is approved only by a named, signed-in reviewer.")
        db = _wb_db()
        try:
            fn = wb.approve if answer == "yes" else wb.reject
            return {"write": fn(db, ctx["tenant"], write_id, ctx["reviewer"])}
        except LookupError:
            raise HTTPException(404, "No such write in your workspace.") from None
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        finally:
            db.close()

    @app.post("/api/requirements/writeback/{write_id}/approve")
    def approve_write(write_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        return _decide_write(write_id, "yes", authorization, x_qa_token)

    @app.post("/api/requirements/writeback/{write_id}/reject")
    def reject_write(write_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        return _decide_write(write_id, "no", authorization, x_qa_token)

    @app.post("/api/requirements/writeback/{write_id}/send")
    def send_write(write_id: str, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "tenant.manage")
        db = _wb_db()
        try:
            w = wb.get_write(db, ctx["tenant"], write_id)
            if not w:
                raise HTTPException(404, "No such write in your workspace.")
            conn = _connection(db, ctx, w["connection_id"], Product.jira)
            w = wb.send(db, ctx["tenant"], write_id, ctx["actor"], connection=conn,
                        secret=credentials.resolver(ctx["tenant"]), base_url=CLIENT_BASE_URL)
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        finally:
            db.close()
        return {"write": w}

    # -- overview, coverage, audit
    @app.get("/api/requirements/overview")
    def overview(authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = bridge.connect()
        try:
            conns = _safe_list(db, ctx)
            conn_states = {c.id: _conn_state(db, ctx, c) for c in conns}
            rows = store.list_sources(db, ctx["tenant"], include_missing=True)
            analyses = store.list_analyses(db, ctx["tenant"])
            stale = sum(1 for a in analyses if an.stale(db, ctx["tenant"], a))
            runs = store.sync_runs(db, ctx["tenant"], limit=1)
            activity = []

            def add(at: str, label: str, resource: str, view: str) -> None:
                if at:
                    activity.append({"at": at, "label": label, "resource": resource, "view": view})

            if runs:
                add(runs[0]["finished_at"], "Import · " + runs[0]["status"], runs[0]["connection_id"], "history")
            if analyses:
                latest = max(analyses, key=lambda analysis: analysis.analyzed_at)
                add(latest.analyzed_at.isoformat(), "Requirement analyzed", latest.requirement.title, "analysis")
            generation = db.execute(
                "SELECT id, at FROM req_test_case_history WHERE tenant_id = ? AND "
                "(event LIKE 'generated from %' OR event LIKE 'regenerated %') ORDER BY at DESC LIMIT 1",
                (ctx["tenant"],)).fetchone()
            if generation:
                add(generation["at"], "Test case generated", generation["id"], "builder")
            for execution in bridge.list_executions(db, ctx["tenant"], limit=5):
                add(execution["created_at"], "Execution created", execution["id"], "execution")
                add(execution.get("finished_at"), "Execution report available", execution["id"], "reports")
        finally:
            db.close()
        jira_rows = [r for r in rows if r["source"].kind == SourceKind.jira_issue]
        return {
            "activity": sorted(activity, key=lambda event: event["at"], reverse=True)[:6],
            "connections": [{"id": c.id, "product": c.product.value, "site_url": c.site_url,
                             "credential": credentials.status(ctx["tenant"], c.token_ref,
                                                              site=c.site_url)["configured"],
                             "state": conn_states[c.id]["state"], "state_message": conn_states[c.id]["message"],
                             "checked_at": conn_states[c.id]["checked_at"]}
                            for c in conns],
            "requirements": sum(1 for r in jira_rows if r["present"]),
            "pages": sum(1 for r in rows if r["source"].kind == SourceKind.confluence_page and r["present"]),
            "missing": sum(1 for r in rows if not r["present"]),
            "analysed": len(analyses), "stale_analyses": stale,
            "criteria": sum(len(a.requirement.criteria) for a in analyses),
            "conflicts_open": sum(1 for a in analyses for x in a.conflicts if x.status == "open"),
            "quality_issues": sum(len(a.issues) for a in analyses),
            "pending_reviews": sum(1 for a in analyses for s in a.suggestions if s.review.value == "needs_review"),
            "last_import": runs[0] if runs else None,
            "running_imports": sum(1 for j in JOBS._jobs.values() if j["tenant"] == ctx["tenant"]
                                   and j["status"] == "running"),
            "capabilities": CAPABILITIES,
        }

    @app.get("/api/requirements/coverage")
    def coverage(authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "run.read")
        db = _db()
        try:
            analyses = store.list_analyses(db, ctx["tenant"])
            rows = []
            totals: dict[str, int] = {}
            for a in analyses:
                counts: dict[str, int] = {}
                for status in a.coverage.values():
                    counts[status.value] = counts.get(status.value, 0) + 1
                    totals[status.value] = totals.get(status.value, 0) + 1
                rows.append({"requirement": a.requirement.id, "title": a.requirement.title,
                             "criteria": len(a.requirement.criteria), "coverage": counts,
                             "stale": bool(an.stale(db, ctx["tenant"], a))})
        finally:
            db.close()
        return {"basis": "approved test ideas (executed coverage comes with Phase 5 traceability)",
                "totals": totals, "requirements": rows}

    @app.get("/api/requirements/audit")
    def audit(limit: int = 100, authorization: str | None = A, x_qa_token: str | None = Q):
        ctx = _context(authorization, x_qa_token, "audit.read" if _logged_in() else "run.read")
        from . import audit_store
        events = audit_store.list_audits(limit=500, tenant_id=ctx["tenant"])
        mine = [e for e in events if str(e.get("action", "")).startswith(ACTION_PREFIX)]
        return {"events": mine[: max(1, min(500, limit))]}


# ---------------------------------------------------------------- small helpers

def _logged_in() -> bool:
    from .dashboard_auth import auth_mode
    return auth_mode() in ("principal", "oidc")


def _safe_list(db, ctx) -> list[Connection]:
    try:
        return store.list_connections(db, ctx["tenant"])
    except ValueError:
        return []


def _natural(key: str):
    import re
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", key)]


def _progress(result: dict) -> dict:
    return {k: (len(v) if isinstance(v, list) else v) for k, v in result.items()
            if k in ("new", "changed", "unchanged", "reappeared", "pages", "failed_items", "new_keys",
                     "changed_keys")}


def _require_valid(client: Client, conn: Connection, filters: ImportFilter) -> None:
    query = jira.build_jql(filters.project, filters.types or conn.work_item_types, jira.filter_jql(filters),
                           order=False)
    errors = jira.validate_jql(client, query)
    if errors:
        raise ValueError("Jira refused the JQL filter: " + "; ".join(errors)[:400])


def _criterion(c) -> dict:
    cit = c.citations[0]
    return {"id": c.id, "text": c.text, "given": c.given, "when": c.when, "then": c.then,
            "extraction": c.extraction.value, "review": c.review.value, "automatable": c.automatable,
            "not_automatable_reason": c.not_automatable_reason,
            "citation": {"source": cit.source.source_id, "kind": cit.source.kind.value, "version": cit.source.version,
                         "locator": cit.locator, "quote": cit.quote, "url": cit.source.url}}


def _analysis_view(db, tenant: str, analysis) -> dict:
    data = analysis.model_dump(mode="json")
    return {"analysis": data, "summary": an.summary(analysis), "stale_reasons": an.stale(db, tenant, analysis),
            "history": store.analysis_history(db, tenant, analysis.requirement.id),
            "analyzed_at": analysis.analyzed_at.isoformat(), "generated_at": datetime.now(UTC).isoformat()}
