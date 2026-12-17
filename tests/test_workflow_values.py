import pytest

from backend.qa_contracts import parse_contract
from backend.qa_values import collection_relation


@pytest.mark.parametrize(
    ("kind", "values", "expected"),
    [
        ("partition", [["a", "b"], ["a"], ["b"]], True),
        ("partition", [["a", "b"], ["a"], ["a"]], False),
        ("partition", [["a", "b", "c"], ["a"], ["b"]], False),
        ("subset", [["a", "b"], ["b"]], True),
        ("subset", [["a", "b"], ["c"]], False),
        ("permutation", [["a", "b"], ["b", "a"]], True),
        ("permutation", [["a", "b"], ["b", "b"]], None),
        ("restored", [["a"], ["b"]], False),
        ("contains", [["a", "b"], ["a"]], True),
        ("disjoint", [["a"], ["a"]], False),
        ("disjoint", [["a"], []], None),
    ],
)
def test_collection_relations(kind, values, expected):
    assert collection_relation(kind, values) is expected


def test_references_cannot_supply_urls_or_undefined_inputs():
    for action in ("tap", "fill"):
        flow = dict(
            id="case",
            title="Check workflow",
            approved=True,
            steps=[
                dict(action=action, reference="missing", locator=dict(strategy="css", value="input")),
                dict(action="assert_count", locator=dict(strategy="css", value="p"), value="1"),
            ],
        )
        with pytest.raises(ValueError, match="reference"):
            parse_contract(dict(advanced_web=True, test_environment=True, flows=[flow], approved_web_ids=["case"]))


def test_composer_builds_only_reachable_paths_and_keeps_all_assertions():
    from backend.web_operations import Operation
    from backend.web_workflows import compose_table, paths

    def op(kind, source, destination, action, selector, *, column=None, **data):
        return Operation(
            kind, source, destination, dict(action=action, locator=dict(strategy="css", value=selector), **data), column
        )

    entries = [
        op("paginate", "entry", "next_page", "tap", "#next"),
        op("query", "next_page", "filtered", "fill", "#search", value="sample", column=0),
        op("paginate", "next_page", "page_3", "tap", "#third"),
        op("resize", "page_3", "expanded", "select", "#size", value="25"),
        op("paginate", "unreachable", "filtered", "tap", "#discard"),
    ]
    assert all(len(path) <= 4 and path[0].source == "entry" for path in paths(entries, "entry"))
    model = {}
    flows = compose_table(
        {"columns": ["Name"], "rows": [["Alpha"], ["Beta"]], "controls": []},
        {str(i): item for i, item in enumerate(entries)},
        model,
    )
    result = parse_contract(
        dict(advanced_web=True, test_environment=True, flows=flows, approved_web_ids=[f["id"] for f in flows])
    )
    assert {f.steps[-1].action for f in result.flows} == {"assert_relation", "assert_same"}
    assert sorted(len(row["required_assertions"]) for row in model["workflow_candidates"]) == [1, 4]


def _page(number, first, rows, total, *, next_page, previous):
    keys = [f"entity-{row}" for row in rows]
    return {
        "rows": rows,
        "keys": keys,
        "source": "data-row-key",
        "schema": "schema",
        "range": [first, first + len(rows) - 1, total],
        "pager": {"page": number, "next": next_page, "previous": previous},
    }


def test_complete_witness_checks_terminal_total_and_independent_view():
    whole = _page(1, 1, ["a", "b", "c"], 3, next_page=False, previous=False)
    first = _page(1, 1, ["a", "b"], 3, next_page=True, previous=False)
    last = _page(2, 3, ["c"], 3, next_page=False, previous=True)
    assert collection_relation("complete", [whole, first, last]) is True
    assert collection_relation("complete", [whole, first, dict(last, pager=None)]) is None
    assert collection_relation("complete", [whole, first, dict(last, range=[3, 3, 4])]) is None
    assert collection_relation("complete", [whole, first, dict(last, pager=dict(last["pager"], next=True))]) is False
    assert collection_relation("complete", [whole, first, dict(last, keys=first["keys"][:1])]) is False
    assert collection_relation("complete", [whole, first, dict(last, rows=["changed"])]) is None


def test_order_requires_permutation_and_numeric_order():
    before = dict(rows=["c", "a", "b"], schema="same", ordering=None)
    after = dict(rows=["a", "b", "c"], schema="same", ordering=[0, "ascending"], values=["2", "20", "100"])
    assert collection_relation("ordered", [before, after]) is True
    assert collection_relation("ordered", [before, dict(after, values=["2", "100", "20"])]) is False
    assert collection_relation("ordered", [before, dict(after, rows=["a", "b", "d"])]) is False
    assert collection_relation("ordered", [before, dict(after, values=None)]) is None


def test_operation_coverage_defers_verified_cases_and_tracks_partial_groups(monkeypatch):
    from backend.approved_web import flow_signature
    from backend.qa_contracts import Flow
    from backend import web_objectives as web

    def make_case(key):
        steps = [
            {"action": "snapshot_collection", "locator": {"strategy": "css", "value": "table:visible"}, "value": name}
            for name in ("base", "after")
        ]
        steps.append(
            dict(action="assert_relation", locator=steps[0]["locator"], relation="contains", operands=["base", "after"])
        )
        return dict(id=key, title="Verify filter " + key, steps=steps, workflow=True, approved=True)

    a, b, c = [make_case(key) for key in ("a", "b", "c")]
    model = {
        "workflow_candidates": [
            {"id": f["id"], "operations": [op]} for f, op in zip((a, b, c), ("query", "query", "refine"))
        ]
    }
    monkeypatch.setattr(web, "MAX_APPROVED_BATCH", 1)
    initial, _ = web.schedule_autonomous_cases([a, b, c], [a, b, c], model, set())
    assert initial == [a]
    verified = {flow_signature(Flow.model_validate(a))}
    pending, _ = web.schedule_autonomous_cases([a, b, c], [a, b, c], model, verified)
    assert pending == [c]
    assert [g["status"] for g in model["operation_coverage"]["combinations"]] == ["partially_verified", "open"]
    verified.add(flow_signature(Flow.model_validate(c)))
    pending, _ = web.schedule_autonomous_cases([a, b, c], [a, b, c], model, verified)
    assert pending == [b]
    assert model["operation_coverage"]["verified"] == 1
    assert not model["operation_coverage"]["gate_b_credit"]


def test_record_identity_composition_binds_capture_to_the_same_link():
    from backend.web_workflows import compose_record_identity

    link = {"strategy": "css", "value": "a[href='/record/17']"}
    flow = dict(
        id="legacy",
        title="Compare record",
        approved=True,
        steps=[
            dict(action="tap", locator=link),
            dict(action="assert_url", locator=dict(strategy="css", value="html"), value="/record/17"),
        ],
    )
    composed = compose_record_identity(flow)["contract"]["flows"][0]

    def parse():
        return parse_contract(
            dict(advanced_web=True, test_environment=True, flows=[composed], approved_web_ids=[composed["id"]])
        )

    assert parse().flows[0].steps[-1].action == "assert_identity"
    composed["steps"][0]["locator"] = dict(strategy="css", value="a[href='/record/18']")
    with pytest.raises(ValueError, match="same approved public record link"):
        parse()
    assert flow["steps"][0]["action"] == "tap"


def test_facet_composition_reuses_existing_membership_and_sort_guards():
    from backend.qa_contracts import facet_order_control, membership_control
    from backend.web_workflows import compose_facet_order

    def step(action, locator, value=None):
        return dict(action=action, locator=dict(strategy="css", value=locator), value=value)

    field = 'input[type=checkbox][name="category_id"][value="allowed"]'
    rows = "a[href] h5"
    facet = dict(
        id="facet",
        title="Filter",
        basis="Reviewed item membership",
        approved=True,
        steps=[
            step("assert_checked", field, "false"),
            step("assert_membership", rows, "mixed"),
            step("check", field),
            step("assert_checked", field, "true"),
            step("assert_membership", rows, "matching"),
            step("uncheck", field),
            step("assert_checked", field, "false"),
            step("assert_membership", rows, "restored"),
        ],
    )
    sort = dict(
        id="sorter",
        title="Sort",
        basis="Declared numeric ordering",
        approved=True,
        steps=[
            step("select", "select", "price,desc"),
            step("assert_value", "select", "price,desc"),
            step("assert_order", ".price", "descending"),
        ],
    )
    (composed,) = compose_facet_order([facet, sort])
    contract = parse_contract(
        dict(
            advanced_web=True,
            test_environment=True,
            flows=[facet, composed],
            approved_web_ids=[facet["id"], composed["id"]],
        )
    )
    assert membership_control(contract.flows[0].steps)
    assert facet_order_control(contract.flows[1].steps)
    assert compose_facet_order([facet]) == []
    composed["steps"][-1]["locator"]["value"] = ".different"
    with pytest.raises(ValueError, match="Membership requires"):
        parse_contract(
            dict(advanced_web=True, test_environment=True, flows=[composed], approved_web_ids=[composed["id"]])
        )


@pytest.mark.parametrize("substitute", [False, True])
def test_identity_receipt_cannot_substitute_product_11_for_approved_product_10(tmp_path, substitute):
    import json

    from backend.approved_web import classify, consistent_pass, flow_signature, freeze, reviewed_catalog_scope
    from backend.qa_values import fingerprint
    from backend.web_workflows import compose_record_identity

    entry = "https://example.test/catalog"
    base = "https://example.test"
    destination = "/product/10"
    legacy = dict(
        id="record10",
        title="Read product 10",
        approved=True,
        steps=[
            dict(action="tap", locator=dict(strategy="css", value='a[href="/product/10"]')),
            dict(action="assert_url", locator=dict(strategy="css", value="html"), value=destination),
        ],
    )
    flow_raw = compose_record_identity(legacy)["contract"]["flows"][0]
    contract = parse_contract(
        dict(advanced_web=True, test_environment=True, flows=[flow_raw], approved_web_ids=[flow_raw["id"]])
    )
    flow = contract.flows[0]
    case_id = "contract_" + flow.id
    cases = [dict(id=case_id, contract_id=flow.id, tests=["test_" + case_id])]
    freeze(contract, entry, tmp_path, cases)
    asserted_identity = fingerprint(base + ("/product/11" if substitute else destination))
    witness = fingerprint(asserted_identity)
    common = dict(case_id=case_id, timestamp_ns=1, comparison="passed", state="postcondition")
    row = dict(
        id=case_id,
        contract_id=flow.id,
        outcome="passed",
        checks=2,
        document_statuses=[200, 200],
        retrieval_response=dict(method="GET", status=200, destination_digest=fingerprint(base + destination)),
        contract_evidence=[
            dict(common, assertion_id=flow.id + ":3", type="assert_url", actual=destination, expected=destination),
            dict(
                common,
                assertion_id=flow.id + ":4",
                type="assert_identity",
                actual=asserted_identity,
                expected=asserted_identity,
                expression="record_identity",
                text_actual_digest=witness,
                text_capture=dict(
                    source=flow.id + ":1", variable="record_identity", digest=witness, locator='a[href="/product/10"]'
                ),
            ),
        ],
    )
    (tmp_path / "qa_contracts.json").write_text(contract.model_dump_json())
    (tmp_path / "test_cases.json").write_text(json.dumps(cases))

    def credit():
        (tmp_path / "results.json").write_text(json.dumps([row]))
        return flow_signature(flow) in reviewed_catalog_scope([tmp_path], entry)

    assert classify(row, flow, url=entry) == ("inconclusive" if substitute else "passed")
    assert consistent_pass(row, cases[0]) is not substitute
    assert credit() is not substitute

    # A wrong or missing GET witness cannot authorize an otherwise coherent record.
    row["retrieval_response"]["destination_digest"] = fingerprint(base + "/product/11")
    assert classify(row, flow, url=entry) == "inconclusive"
    assert not credit()
    del row["retrieval_response"]["destination_digest"]
    assert not consistent_pass(row, cases[0])
    assert not credit()
