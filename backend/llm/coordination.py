"""AI request coordination ACROSS worker processes: one credential's request limit, each run's budget by reservation,
usage reconciled with what the provider reported, and nothing lost when a worker dies.

Every Studio run is its own process, so the in-process request slots of llm/__init__.py cannot see a second run that
uses the same API key. This coordinator is a small SQLite file (standard library; WAL; one short transaction per
step) shared by the processes of one installation:

  credential  an OPAQUE id (provider + a one-way hash of the key) - the key itself is never stored or logged
  reserve()   before a request: wait for a free slot of that credential (QPILOT_AI_MAX_IN_FLIGHT_PER_CREDENTIAL), then
              ADMIT it only if the run's budget can take it: measured cost of its finished requests + the estimates of
              its requests in flight + this estimate <= the run's budget. Several workers reserving at once cannot
              together pass the budget (the check and the reservation are one transaction).
  release()   after it: the estimate is replaced by the usage the provider reported (measured), or kept as an estimate
              when it reported none; the status (ok / failed / cancelled) and retries are recorded
  expiry      a reservation not released by its deadline (a crashed worker) is EXPIRED at the next reserve() - its slot
              comes back and the record says so. Its ESTIMATE KEEPS COUNTING against the run's budget and the key's
              cap: the worker may have crashed after the provider answered (and billed), so the conservative upper
              estimate (input + every reserved output token) stays charged. A worker that releases late still records
              the usage the provider reported, which then replaces the estimate.
  usage()     per run: requests, measured vs estimated tokens, estimated cost, unknown-priced requests, retries,
              rate-limit events, budget consumed / remaining, and (W11) the token cap / retry cap left.
  token cap   (W11) LLM_MAX_TOKENS_RUN: like the budget, by reservation in the same transaction - the run's tokens
              used or held + this request's input and reserved output must fit; it also caps a model whose price
              is unknown (whose cost cannot be budgeted). Estimates are Qpilot's, never the provider's invoice.
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_requests (
  id TEXT PRIMARY KEY, credential TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL, execution TEXT NOT NULL,
  state TEXT NOT NULL, created REAL NOT NULL, expires REAL NOT NULL, finished REAL,
  est_in INTEGER NOT NULL, reserved_out INTEGER NOT NULL, est_cost REAL, priced INTEGER NOT NULL,
  in_tokens INTEGER, out_tokens INTEGER, cost REAL, measured INTEGER NOT NULL DEFAULT 0,
  retries INTEGER NOT NULL DEFAULT 0, rate_limited INTEGER NOT NULL DEFAULT 0, status TEXT
);
CREATE INDEX IF NOT EXISTS ai_requests_active ON ai_requests (credential, state);
CREATE INDEX IF NOT EXISTS ai_requests_exec ON ai_requests (execution);
"""


# tokens used (finished: reported or estimated) or held (in flight / expired: input + every reserved output token)
RUN_TOKENS_SQL = ("SELECT COALESCE(SUM(CASE WHEN state = 'done' AND in_tokens IS NOT NULL THEN in_tokens + "
                  "COALESCE(out_tokens, 0) ELSE est_in + reserved_out END), 0) FROM ai_requests WHERE execution = ? "
                  "AND state IN ('active', 'done', 'expired')")


def retries_used(execution: str) -> int:
    """The retries this run has made (a request that was a retry of an earlier attempt counts once)."""
    db = _connect()
    try:
        return db.execute("SELECT COUNT(*) FROM ai_requests WHERE execution = ? AND retries > 0",
                          (execution,)).fetchone()[0]
    finally:
        db.close()


class AdmissionRefused(Exception):
    """The run's budget cannot take this request (said, never silently exceeded)."""


def db_path() -> Path:
    if os.environ.get("QPILOT_AI_COORD_DB"):
        return Path(os.environ["QPILOT_AI_COORD_DB"])
    from ..config import settings
    return Path(settings.runs_dir) / ".ai_coordination.sqlite"


def _connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


def credential_budget() -> float | None:
    """QPILOT_AI_CREDENTIAL_BUDGET_USD: the most ONE key may spend across every run of this installation (estimated
    from list prices and reported usage). None = no cap beyond each run's own budget."""
    try:
        value = float(os.environ.get("QPILOT_AI_CREDENTIAL_BUDGET_USD") or 0)
    except ValueError:
        return None
    return value if value > 0 else None


def credential_usage(credential: str) -> dict:
    """What one key has used across all runs of this installation (estimated cost, requests)."""
    db = _connect()
    try:
        row = db.execute("SELECT COUNT(*), COALESCE(SUM(CASE WHEN state = 'done' THEN COALESCE(cost, est_cost) "
                         "WHEN state = 'expired' THEN est_cost END), 0),"
                         " SUM(state = 'active') FROM ai_requests WHERE credential = ?", (credential,)).fetchone()
    finally:
        db.close()
    cap = credential_budget()
    out = {"requests": row[0], "estimated_cost_usd": round(row[1] or 0, 6), "in_flight": row[2] or 0}
    if cap:
        out.update(cap_usd=cap, remaining_usd=round(max(0.0, cap - (row[1] or 0)), 6))
    return out


def credential_id(provider: str, key: str) -> str:
    """Opaque and stable: the same key gives the same id; the id gives nothing back about the key."""
    if not key:
        return f"{provider}:no-key"
    return f"{provider}:" + hashlib.sha256(f"qpilot-credential|{provider}|{key}".encode()).hexdigest()[:20]


def execution_id() -> str | None:
    """The run these requests belong to: its run folder (a worker, or a request scope with a run folder).
    None outside any run: such a call is admitted on its own (no budget piles up across unrelated calls)."""
    from .. import cost
    scope = cost._request_usage.get()
    if scope is not None and scope[1]:
        return Path(scope[1]).name
    if os.environ.get("QPILOT_EXECUTION_ID"):
        return os.environ["QPILOT_EXECUTION_ID"]
    run_dir = getattr(cost, "_run_dir", None)
    return Path(run_dir).name if run_dir else None


def _expire(db, now: float) -> int:
    return db.execute("UPDATE ai_requests SET state = 'expired', status = 'expired: the worker did not release it' "
                      "WHERE state = 'active' AND expires < ?", (now,)).rowcount


def reserve(*, provider: str, model: str, credential: str, execution: str, est_in: int, reserved_out: int,
            est_cost: float | None, budget_usd: float | None, max_in_flight: int, ttl_s: float,
            deadline: float | None = None, stopping=lambda: False, token_budget: int | None = None) -> str:
    """A reservation id once a slot is free and the budget admits the request; raises AdmissionRefused (budget or the
    run's token cap) or TimeoutError (no slot before the deadline)."""
    rid = uuid.uuid4().hex
    db = _connect()
    try:
        while True:
            if stopping():
                raise TimeoutError("the run is stopping")
            now = time.time()
            db.execute("BEGIN IMMEDIATE")
            try:
                _expire(db, now)
                if budget_usd and est_cost is not None:
                    spent = db.execute(
                        "SELECT COALESCE(SUM(CASE WHEN state IN ('active', 'expired') THEN est_cost ELSE COALESCE(cost, est_cost) END), 0)"
                        " FROM ai_requests WHERE execution = ? AND state IN ('active', 'done', 'expired')", (execution,)).fetchone()[0]
                    if spent + est_cost > budget_usd + 1e-12:
                        db.execute("COMMIT")
                        raise AdmissionRefused(
                            f"AI budget of ${budget_usd:g} for this run cannot take another request (used or reserved "
                            f"${spent:.4f}, this one ~${est_cost:.4f})")
                if token_budget:  # (W11: the run's token cap - counted even when the model's price is unknown)
                    tokens = db.execute(RUN_TOKENS_SQL, (execution,)).fetchone()[0]
                    if tokens + est_in + reserved_out > token_budget:
                        db.execute("COMMIT")
                        raise AdmissionRefused(
                            f"AI token cap of {token_budget} for this run cannot take another request (used or "
                            f"reserved {tokens}, this one up to {est_in + reserved_out}) - LLM_MAX_TOKENS_RUN")
                cap = credential_budget()
                if cap:  # the KEY's total across every run of this installation (e.g. a prepaid $5 balance)
                    if est_cost is None:
                        db.execute("COMMIT")
                        raise AdmissionRefused(
                            f"{provider} {model or ''}: its price is unknown, so it cannot be admitted under the key's "
                            f"total cap of ${cap:g} (QPILOT_AI_CREDENTIAL_BUDGET_USD)")
                    used = db.execute(
                        "SELECT COALESCE(SUM(CASE WHEN state IN ('active', 'expired') THEN est_cost ELSE COALESCE(cost, est_cost) END), 0)"
                        " FROM ai_requests WHERE credential = ? AND state IN ('active', 'done', 'expired')", (credential,)).fetchone()[0]
                    if used + est_cost > cap + 1e-12:
                        db.execute("COMMIT")
                        raise AdmissionRefused(
                            f"the AI key's total cap of ${cap:g} across all runs cannot take another request (used or "
                            f"reserved ${used:.4f}, this one ~${est_cost:.4f}) - QPILOT_AI_CREDENTIAL_BUDGET_USD")
                active = db.execute("SELECT COUNT(*) FROM ai_requests WHERE credential = ? AND state = 'active'",
                                    (credential,)).fetchone()[0]
                if active < max(1, max_in_flight):
                    db.execute("INSERT INTO ai_requests (id, credential, provider, model, execution, state, created, "
                               "expires, est_in, reserved_out, est_cost, priced) VALUES (?,?,?,?,?, 'active', ?,?,?,?,?,?)",
                               (rid, credential, provider, model or "", execution, now, now + ttl_s, int(est_in),
                                int(reserved_out), est_cost, 0 if est_cost is None else 1))
                    db.execute("COMMIT")
                    return rid
                db.execute("COMMIT")
            except AdmissionRefused:
                raise
            except Exception:
                db.execute("ROLLBACK")
                raise
            if deadline is not None and time.monotonic() > deadline:
                raise TimeoutError(f"no free {provider} request slot for this credential before the deadline")
            time.sleep(0.05)
    finally:
        db.close()


def release(rid: str, *, status: str, in_tokens: int | None = None, out_tokens: int | None = None,
            cost: float | None = None, measured: bool = False, retries: int = 0, rate_limited: bool = False) -> None:
    db = _connect()
    try:
        db.execute("UPDATE ai_requests SET state = 'done', finished = ?, status = ?, in_tokens = ?, out_tokens = ?, "
                   "cost = ?, measured = ?, retries = ?, rate_limited = ? WHERE id = ? AND state IN ('active', 'expired')",
                   (time.time(), status[:120], in_tokens, out_tokens, cost, 1 if measured else 0, retries,
                    1 if rate_limited else 0, rid))
    finally:
        db.close()


@contextmanager
def slot(**kw):
    """reserve() ... release(): the body sets result['status'/'in'/'out'/'cost'/'measured'/'rate_limited']."""
    rid = reserve(**{k: v for k, v in kw.items() if k != "retries"})
    result = {"status": "cancelled"}
    try:
        yield result
    finally:
        release(rid, status=result.get("status", "cancelled"), in_tokens=result.get("in"), out_tokens=result.get("out"),
                cost=result.get("cost"), measured=bool(result.get("measured")), retries=kw.get("retries", 0),
                rate_limited=bool(result.get("rate_limited")))


def usage(execution: str, budget_usd: float | None = None, token_budget: int | None = None,
          retry_cap: int | None = None) -> dict:
    db = _connect()
    try:
        rows = [dict(r) for r in db.execute("SELECT * FROM ai_requests WHERE execution = ?", (execution,))]
    finally:
        db.close()
    done = [r for r in rows if r["state"] == "done"]
    expired = [r for r in rows if r["state"] == "expired" and r["priced"]]
    held = sum(r["est_cost"] or 0 for r in expired)  # (crashed workers: their upper estimate stays charged)
    cost = sum((r["cost"] if r["cost"] is not None else r["est_cost"] or 0) for r in done if r["priced"]) + held
    out = {"requests": len(rows), "finished": len(done), "in_flight": sum(r["state"] == "active" for r in rows),
           "expired": sum(r["state"] == "expired" for r in rows),
           "measured_requests": sum(1 for r in done if r["measured"]),
           "estimated_requests": sum(1 for r in done if not r["measured"]),
           "input_tokens": sum(r["in_tokens"] or 0 for r in done), "output_tokens": sum(r["out_tokens"] or 0 for r in done),
           "unknown_price_requests": sum(1 for r in rows if not r["priced"]),
           "estimated_cost_usd": round(cost, 6), "expired_estimate_usd": round(held, 6),
           # (each attempt is its own row: a row with retries=k is the k-th retry - counted once, not k times)
           "retries": sum(1 for r in rows if r["retries"]),
           "tokens_used_or_held": sum((r["in_tokens"] + (r["out_tokens"] or 0)) if r["state"] == "done"
                                      and r["in_tokens"] is not None else r["est_in"] + r["reserved_out"]
                                      for r in rows if r["state"] in ("active", "done", "expired")),
           "rate_limit_events": sum(r["rate_limited"] for r in rows),
           "note": "Qpilot's estimate from list prices and reported usage - not the provider's invoice."}
    if budget_usd:
        out.update(budget_usd=budget_usd, budget_remaining_usd=round(max(0.0, budget_usd - cost), 6))
    if token_budget:
        out.update(token_budget=token_budget,
                   tokens_remaining=max(0, token_budget - out["tokens_used_or_held"]))
    if retry_cap:
        out.update(retry_cap=retry_cap, retries_remaining=max(0, retry_cap - out["retries"]))
    return out
