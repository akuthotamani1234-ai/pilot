"""Isolated accounts for parallel workers (P3) - the backend side. The leasing itself happens in the generated suite's
conftest (backend/templates/conftest.py, "Isolated accounts"), which must stay self-contained.

  TEST_POOL_ACCOUNTS   user:password,user:password - equivalent test accounts the owner created for parallel testing
                       (never created by Qpilot). Secret: redacted like TEST_PASSWORD, passed only to the test workers.
  summary              after the tests: account_pool.json from the lease table (account numbers, workers, leases,
                       waits, recoveries, the most accounts in use at once) - no user name, no password
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from .safety import is_link

LEASES = "account_leases.sqlite"


def pool_size(env: dict | None = None) -> int:
    env = os.environ if env is None else env
    seen = set()
    for part in (env.get("TEST_POOL_ACCOUNTS") or "").split(","):
        user, sep, pw = part.strip().partition(":")
        if sep and user.strip() and pw:
            seen.add(user.strip())
    return min(16, len(seen))


def summary(run_dir: Path) -> dict:
    """What the lease table recorded; {} when the run used no pool account."""
    path = Path(run_dir) / LEASES
    if is_link(path) or not path.is_file():
        return {}
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = db.execute("SELECT t, account, holder, action, test FROM history ORDER BY t").fetchall()
        open_leases = db.execute("SELECT account, holder FROM leases").fetchall()
    except sqlite3.Error:
        return {}
    finally:
        db.close()
    held, most = {}, 0
    for _t, account, holder, action, _test in rows:
        if action.startswith(("leased", "recovered")):
            held[account] = holder
        elif action == "released" and held.get(account) == holder:
            held.pop(account, None)
        most = max(most, len(held))
    return {"accounts_used": sorted({r[1] + 1 for r in rows}),
            "workers": sorted({r[2].split(":")[0] for r in rows}),
            "leases": sum(1 for r in rows if r[3].startswith(("leased", "recovered"))),
            "waited": sum(1 for r in rows if r[3].endswith("after waiting")),
            "recovered": sum(1 for r in rows if r[3].startswith("recovered")),
            "most_in_use_at_once": most,
            "still_held": [{"account": a + 1, "worker": h.split(":")[0]} for a, h in open_leases],
            "note": "Each account was used by one worker at a time (the lease table); account numbers follow "
                    "TEST_POOL_ACCOUNTS. No user name or password is recorded."}


def write_summary(run_dir: Path) -> dict:
    from .finalization import write_text_unless_linked
    s = summary(run_dir)
    if s:
        write_text_unless_linked(Path(run_dir), "account_pool.json", json.dumps(s, indent=1))
    return s
