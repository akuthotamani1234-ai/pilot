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


def test_values_travel_as_psql_variables_never_inside_the_sql_text(monkeypatch):
    """(S1) The source is the run's address (typed by a person): it is a psql variable (:'source', quoted by psql),
    so no value - quotes, a cut at 300 characters or SQL - can ever be read as SQL."""
    from types import SimpleNamespace

    from backend import pg_tenancy
    sent = []
    monkeypatch.setattr(pg_tenancy, "apply_migrations_psql", lambda **k: {})
    monkeypatch.setattr(pg_tenancy, "run_psql_vars", lambda sql, values, **k: sent.append((sql, values)) or
                        SimpleNamespace(returncode=0, stdout="t1\n", stderr=""))
    source = "a" * 299 + "', 'x'); DROP TABLE principals; --"
    pg_tenancy.index_run_pg("r1", "t1", source=source, dsn="postgresql://fixture.test/db")
    sql, values = sent[0]
    assert "DROP TABLE" not in sql and "a" * 10 not in sql and ":'source'" in sql
    assert values["source"] == source[:300]
    pg_tenancy.get_principal_pg("p'1", dsn="postgresql://fixture.test/db")
    assert sent[-1][1] == {"pid": "p'1"} and "p'1" not in sent[-1][0]


def test_psql_variable_names_are_checked_and_values_are_separate_arguments(monkeypatch):
    from backend import postgres_drill
    seen = {}
    monkeypatch.setattr(postgres_drill.subprocess, "run", lambda args, **k: seen.update(args=args, **k))
    postgres_drill.run_psql_vars("SELECT :'v';", {"v": "x'; DROP TABLE t; --"}, dsn="postgresql://u@h:5/db")
    assert "-v" in seen["args"] and "v=x'; DROP TABLE t; --" in seen["args"] and seen["input"] == "SELECT :'v';"
    with pytest.raises(ValueError):
        postgres_drill.run_psql_vars("SELECT 1;", {"bad name": "x"}, dsn="postgresql://u@h:5/db")
