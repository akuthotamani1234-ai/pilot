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
