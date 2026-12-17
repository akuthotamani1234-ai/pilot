"""Pure contract and receipt tests. Browser acceptance evidence is recorded separately."""

import copy

import pytest

from backend.qa_contracts import parse_contract
from backend.qa_web import row_verdict
from backend.web_objectives import table_cases

URL = "https://example.test/list/"
SAMPLE = dict(
    columns=["Club name", "Points For", "Points Against", "+/-"],
    rows=[["Alpha", "5", "2", "3"], ["Beta", "8", "1", "7"]],
    next="/list/?page=2",
    orders=[{"i": 1, "dir": "ascending"}],
    controls=[
        dict(kind="search", label="Search clubs", name="query", id="find", initial="", button="input"),
        dict(kind="select", label="Club name", id="club", initial="all", options=[["A", "Alpha"]]),
        dict(kind="select", label="Limit", id="limit", initial="2", options=[["4", "4"]]),
    ],
)


def contract(flows):
    return parse_contract(
        dict(test_environment=True, advanced_web=True, flows=flows, approved_web_ids=[f["id"] for f in flows])
    )


def test_derive_table_actions_from_schema():
    flows = table_cases(SAMPLE, URL)
    result = contract(flows)
    assert {f.steps[-1].value for f in result.flows} == {
        "difference:1:2:3",
        "matches:0",
        "expanded",
        "disjoint",
        "descending:1",
    }
    assert len(result.flows) == 6
    assert all(f.steps[-1].action == "assert_rows" for f in result.flows)


@pytest.mark.parametrize(
    "ref", ["/list/?page=2&delete=1", "/account/?page=2", "https://outside.test/list/?page=2", "/list/?page=3"]
)
def test_only_a_single_same_path_page_increment_is_bound(ref):
    assert not any(f["basis"].endswith("pagination") for f in table_cases(dict(SAMPLE, next=ref), URL))


def test_tampered_table_operation_is_rejected():
    flows = table_cases(SAMPLE, URL)
    flows[0]["steps"][-1]["value"] = "run_untrusted_code"
    with pytest.raises(ValueError):
        contract(flows)


def test_unjustified_arithmetic_and_ambiguous_search_are_not_compiled():
    data = copy.deepcopy(SAMPLE)
    data["columns"] = ["Town", "Quantity", "Count", "Percentage"]
    assert not any(f["basis"].endswith(("search", "difference")) for f in table_cases(data, URL))


def test_same_rows_and_missing_response_are_not_pagination():
    facts = dict(before=2, after=2, removed=0, added=0, mismatches=0, transport="GET", response=200)
    assert row_verdict("disjoint", facts) == "inconsistent"
    assert row_verdict("disjoint", dict(facts, response=None)) is None
    assert row_verdict("disjoint", dict(facts, added=2, removed=2)) == "disjoint"
    assert row_verdict("expanded", dict(facts, added=2, after=4, limit=4)) == "expanded"
    assert row_verdict("expanded", dict(facts, added=3, removed=1, after=4, limit=4)) == "inconsistent"


def test_filter_sort_and_formula_require_row_evidence():
    facts = dict(before=2, after=2, removed=0, added=0, mismatches=0, transport="local")
    assert row_verdict("matches:0", facts) == "inconsistent"
    assert row_verdict("matches:0", dict(facts, removed=1, after=1)) == "matches:0"
    ordered = dict(facts, reordered=True, direction="ascending")
    assert row_verdict("ascending:1", ordered) == "ascending:1"
    assert row_verdict("ascending:1", dict(ordered, added=1, removed=1)) == "inconsistent"
    assert row_verdict("difference:1:2:3", dict(facts, sample=[6, 4, 1])) == "inconsistent"
    assert row_verdict("difference:1:2:3", dict(facts, sample=[6, 4, 2], mismatches=1)) == "inconsistent"


def test_missing_and_malformed_tables_leave_only_independent_proposals():
    from types import SimpleNamespace

    from playwright.sync_api import Error

    from backend.web_objectives import observed_tables
    from backend.web_operations import local_bindings
    from backend.web_workflows import compose_table

    samples = {
        "unsupported": None,
        "invalid": dict(SAMPLE, orders=[{"i": 50, "dir": "ascending"}]),
        "detached": Error("table detached"),
        "valid": dict(SAMPLE, tableId="valid"),
    }

    def read(_, key):
        sample = samples[key]
        if isinstance(sample, Error):
            raise sample
        return sample

    page = SimpleNamespace(locator=lambda _: SimpleNamespace(evaluate_all=lambda _: list(samples)), evaluate=read)
    model = {"unknown": []}
    observed = observed_tables(page, model)
    assert observed == [samples["valid"]]
    assert model["incomplete"]
    assert [item["reason"] for item in model["unresolved_table_observations"]] == [
        "table_sample_missing",
        "table_sample_malformed",
        "table_observation_unavailable",
    ]
    for missing in (None, samples["invalid"], {}):
        atomic = table_cases(missing, URL)
        assert atomic == []
        assert compose_table(missing, local_bindings(missing, atomic), model) == []
    assert table_cases(observed[0], URL)
    assert "workflow_candidates" not in model


def test_linked_local_search_can_use_its_observed_id_selector():
    sample = dict(SAMPLE, tableId="records", controls=[
        dict(kind="local_search", selector="#search-records", label="Search", initial="")])
    assert any(flow["basis"] == "Reviewed table search" for flow in table_cases(sample, URL))


def test_local_collection_with_no_declared_controls_binds_filter_reset_and_expansion():
    from backend.qa_values import fingerprint, snapshot_witness
    from backend.web_operations import local_bindings
    from backend.web_workflows import compose_table
    from backend.workflow_evidence import matches_requirements, requirements

    def button(name):
        return dict(selector=f'button[data-testid="{name}-button"]', identity=name)

    sample = dict(columns=["ID", "Name", "Price", "Date Stocked"],
                  rows=[["1", "Apple", "2", "Jan"], ["2", "Pear", "3", "Feb"]], controls=[],
                  tableId=None, local=dict(expand=button("show-more"), filter=dict(
                      field='input[placeholder="Filter by product name"]', label="filter by product name",
                      column=1, initial="", apply=button("filter"), reset=button("reset"))))
    assert not table_cases(sample, URL)
    flows = contract(compose_table(sample, local_bindings(sample, []), {})).flows
    assert len(flows) == 2
    flow = next(f for f in flows if any(s.action == "assert_rows" for s in f.steps))
    spec = requirements(flow)
    assertion_id = f"{flow.id}:4"
    column, query, entry = spec[assertion_id]["visible_query"]
    digest = fingerprint(snapshot_witness(sample))
    facts = dict(column=column, query_digest=query, before_rows_digest=digest, before=2, after=1,
                 added=0, removed=1, mismatches=0, matching=1, retained=1, transport="local")
    evidence = dict(assertion_id=assertion_id, rows_observation=facts, row_origin=dict(entry, digest=digest))
    assert matches_requirements([evidence], spec)
    assert row_verdict("visible_matches:1", facts) == "visible_matches:1"
    assert row_verdict("visible_matches:1", dict(facts, retained=0)) == "inconsistent"
    assert row_verdict("visible_matches:1", dict(facts, mismatches=1)) == "inconsistent"
    for altered in (dict(facts, column=0), dict(facts, query_digest=fingerprint("unknown")),
                    dict(facts, before_rows_digest=fingerprint("changed"))):
        assert not matches_requirements([dict(evidence, rows_observation=altered)], spec)
    sample["local"]["filter"]["reset"]["identity"] = "reset account"
    assert "local_reset" not in local_bindings(sample, [])
