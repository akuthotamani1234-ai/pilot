from backend import qa_web
from backend.qa_contracts import parse_contract
from backend.web_objectives import relationship_flows


def batch():
    choices = [dict(id=k, values=["a","b"]) for k in ("first","second")]
    flows = relationship_flows(dict(choices=choices, filters=[], radios=[]), {})
    for flow in flows:
        flow["isolated"] = True
    return parse_contract(dict(test_environment=True, advanced_web=True, flows=flows,
                               approved_web_ids=[f["id"] for f in flows]))


def test_dispatch_preserves_order_and_skips_completed(tmp_path, monkeypatch):
    contract = batch()
    run = qa_web.run_contracts
    ids = ["contract_" + f.id for f in contract.flows]
    attempts = []

    def worker(*args, selected, **kwargs):
        attempts.append(selected)
        if selected == ids[2]:
            raise RuntimeError("private error")
        return {"results": [{"id": selected, "outcome": "blocked"}]}

    monkeypatch.setattr(qa_web, "run_contracts", worker)
    rows = run(tmp_path, "https://example.org", contract, workers=4,
               completed={"qa_contracts.json::test_" + ids[0]})["results"]
    assert sorted(attempts) == sorted(ids[1:])
    assert [r["id"] for r in rows] == ids[1:]
    assert rows[1]["outcome"] == "inconclusive"
    assert "private" not in rows[1]["error"]
    attempts.clear()
    (tmp_path / "STOP").touch()
    rows = run(tmp_path, "https://example.org", contract, workers=2)["results"]
    assert not attempts and len(rows) == len(ids)
    assert all(r["outcome"] == "not_run" for r in rows)


def test_parallel_excludes_navigation_and_submissions():
    contract = batch()
    assert qa_web.parallel_eligible(contract)
    contract.flows[0].steps[2].action = "tap"
    assert not qa_web.parallel_eligible(contract)
