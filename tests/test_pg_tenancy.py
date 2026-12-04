"""Gate G Postgres tenancy helpers when POSTGRES_URL is configured."""
import os

import pytest

from backend.pg_tenancy import (
    get_principal_pg,
    list_runs_for_tenant_pg,
    postgres_configured,
    runs_visible_to_principal_pg,
)
from backend.postgres_drill import isolation_drill


@pytest.mark.skipif(not postgres_configured() and not os.getenv("POSTGRES_URL"),
                    reason="POSTGRES_URL not configured")
def test_pg_tenancy_reads_isolation_drill_rows():
    drill = isolation_drill()
    assert drill.get("ok") is True
    principal = get_principal_pg("drill-pa")
    assert principal is not None
    assert principal["tenant_id"] == "drill-a"
    assert principal["role"] == "admin"
    runs = list_runs_for_tenant_pg("drill-a")
    assert any(r["run_id"] == "drill-run-a" for r in runs)
    assert not any(r["run_id"] == "drill-run-b" for r in runs)
    visible = runs_visible_to_principal_pg("drill-pa")
    assert visible["ok"] is True
    assert visible["backend"] == "postgres"
    assert visible["gate_g_complete"] is False
    assert any(r["run_id"] == "drill-run-a" for r in visible["runs"])


def test_a_long_source_cut_at_a_quote_never_ends_its_sql_literal(monkeypatch):
    """The source is the run's address (typed by a person): cut to 300 characters BEFORE its quotes are doubled, so a
    cut can never leave a lone quote that closes the literal and lets the rest be read as SQL."""
    from types import SimpleNamespace

    from backend import pg_tenancy
    sent = []
    monkeypatch.setattr(pg_tenancy, "apply_migrations_psql", lambda **k: {})
    monkeypatch.setattr(pg_tenancy, "run_psql", lambda sql, **k: sent.append(sql) or SimpleNamespace(
        returncode=0, stdout="t1\n", stderr=""))
    source = "a" * 299 + "', 'x'); DROP TABLE principals; --"
    pg_tenancy.index_run_pg("r1", "t1", source=source, dsn="postgresql://fixture.test/db")
    value = sent[0].split("VALUES (", 1)[1].split(", ")[2]
    assert value == "'" + "a" * 299 + "'''" and "DROP TABLE" not in sent[0]
