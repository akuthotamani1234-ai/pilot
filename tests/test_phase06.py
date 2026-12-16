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


def mixed_batch():
    raw = batch().model_dump(exclude_none=True)
    serial = dict(id="serial", title="Approved single-case disclosure", basis="Declared control relationship",
                  approved=True, steps=[
                      dict(action="assert_visible", locator=dict(strategy="css", value="#panel"), value="false"),
                      dict(action="tap", locator=dict(strategy="css", value="#expand")),
                      dict(action="assert_visible", locator=dict(strategy="css", value="#panel"), value="true")])
    raw["flows"].insert(2, serial)
    raw["approved_web_ids"].insert(2, "serial")
    return parse_contract(raw)


def test_mixed_preview_keeps_serial_barriers():
    contract = mixed_batch()
    assert not qa_web.parallel_eligible(contract)
    assert qa_web.preview_parallel_ids(contract) == {flow.id for flow in contract.flows if flow.id != "serial"}


def test_mixed_dispatch_isolated_readers_overlap_never_with_serial_barrier(tmp_path, monkeypatch):
    import threading

    contract = mixed_batch()
    run = qa_web.run_contracts
    ids = ["contract_" + f.id for f in contract.flows]
    gate = threading.Barrier(2, timeout=3)
    lock = threading.Lock()
    active = set()
    trace = []

    def worker(*args, selected, **kwargs):
        with lock:
            trace.append(("start", selected))
            active.add(selected)
            if selected == "contract_serial":
                assert active == {selected}
            else:
                assert "contract_serial" not in active
        if selected != "contract_serial":
            gate.wait()
        with lock:
            active.remove(selected)
            trace.append(("end", selected))
        return {"results": [{"id": selected, "outcome": "passed"}]}

    monkeypatch.setattr(qa_web, "run_contracts", worker)
    rows = run(tmp_path, "https://example.org", contract, workers=4)["results"]
    assert [row["id"] for row in rows] == ids
    assert all(row["outcome"] == "passed" for row in rows)
    assert all(trace.index(("end", cid)) < trace.index(("start", "contract_serial")) for cid in ids[:2])
    assert all(trace.index(("start", cid)) > trace.index(("end", "contract_serial")) for cid in ids[3:])


def test_mixed_dispatch_stop_before_second_group(tmp_path, monkeypatch):
    contract = mixed_batch()
    run = qa_web.run_contracts
    attempted = []

    def worker(*args, selected, **kwargs):
        attempted.append(selected)
        if selected == "contract_serial":
            (tmp_path / "STOP").touch()
        return {"results": [{"id": selected, "outcome": "passed"}]}

    monkeypatch.setattr(qa_web, "run_contracts", worker)
    rows = run(tmp_path, "https://example.org", contract, workers=2)["results"]
    assert len(attempted) == 3
    assert [row["outcome"] for row in rows] == ["passed", "passed", "passed", "not_run", "not_run"]


def test_mixed_dispatch_does_not_cross_barrier_after_uncertain_worker_shutdown(tmp_path, monkeypatch):
    contract = mixed_batch()
    run = qa_web.run_contracts
    attempts = []

    def worker(*args, selected, **kwargs):
        attempts.append(selected)
        if selected == "contract_" + contract.flows[0].id:
            raise RuntimeError("private error")
        return {"results": [{"id": selected, "outcome": "passed"}]}

    monkeypatch.setattr(qa_web, "run_contracts", worker)
    rows = run(tmp_path, "https://example.org", contract, workers=2)["results"]
    assert len(attempts) == 2
    assert rows[0]["outcome"] == "inconclusive"
    assert all(row["outcome"] == "not_run" for row in rows[2:])


def test_studio_preview_signs_mixed_isolation_policy(monkeypatch):
    from backend import server, web_objectives

    contract = mixed_batch()
    raw = contract.model_dump(exclude_none=True)
    review = [{"id": flow.id, "steps": [flow.title]} for flow in contract.flows]
    monkeypatch.setattr(web_objectives, "discover_objective",
                        lambda *a, **kw: {"contract": raw, "review": review})
    monkeypatch.setattr(server, "_signed_in_reader", lambda *a, **kw: None)
    monkeypatch.setattr(server, "_validate", lambda *a, **kw: None)
    req = server.RunRequest(source="https://example.org", objective_text="Review an approved batch",
                            environment="test", auth_mode="public", authorized=True,
                            llm_provider="none", parallel_local=True)
    preview = server.preview_objectives(req, authorization=None, x_qa_token=None)
    updated = parse_contract(preview["contract"])
    assert [flow.isolated for flow in updated.flows] == [True, True, False, True, True]
    assert "Runs alone" in review[2]["steps"][-1]
    assert preview["approval"] == server._approval(req.source, req.objective_text, preview["contract"])
