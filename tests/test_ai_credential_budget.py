"""One AI key, one total: QPILOT_AI_CREDENTIAL_BUDGET_USD caps what a key may spend across EVERY run of the
installation (e.g. a prepaid $5 balance shared by autonomous, requirement-based and hybrid runs), on top of each run's
own budget. Local reservations only - no AI request is made."""
import pytest

from backend.llm import coordination as co


def _reserve(execution, est_cost, budget=2.0, credential="openai:shared"):
    return co.reserve(provider="openai", model="gpt-4o-mini", credential=credential, execution=execution, est_in=10,
                      reserved_out=10, est_cost=est_cost, budget_usd=budget, max_in_flight=10, ttl_s=60)


def test_three_runs_on_one_key_cannot_together_pass_its_total_cap(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_AI_COORD_DB", str(tmp_path / "coord.sqlite"))
    monkeypatch.setenv("QPILOT_AI_CREDENTIAL_BUDGET_USD", "1.0")
    first = _reserve("autonomous-run", 0.4)
    _reserve("requirements-run", 0.4)
    with pytest.raises(co.AdmissionRefused, match="total cap of \\$1 across all runs"):
        _reserve("hybrid-run", 0.4)  # (its own run budget of $2 would have taken it)
    co.release(first, status="ok", in_tokens=10, out_tokens=10, cost=0.1, measured=True)
    _reserve("hybrid-run", 0.4)  # measured 0.1 + 0.4 + 0.4 <= 1.0
    use = co.credential_usage("openai:shared")
    assert use["cap_usd"] == 1.0 and use["in_flight"] == 2 and use["estimated_cost_usd"] == pytest.approx(0.1)
    _reserve("other", 0.9, credential="openai:another-key")  # (another key has its own total)


def test_an_unpriced_model_is_refused_under_a_total_cap_and_allowed_without_one(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_AI_COORD_DB", str(tmp_path / "coord.sqlite"))
    monkeypatch.setenv("QPILOT_AI_CREDENTIAL_BUDGET_USD", "5")
    with pytest.raises(co.AdmissionRefused, match="price is unknown"):
        _reserve("run", None)
    monkeypatch.delenv("QPILOT_AI_CREDENTIAL_BUDGET_USD")
    assert co.credential_budget() is None
    _reserve("run", None, budget=None)  # (no cap: unchanged behaviour)
