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

    def op(kind, source, destination, action, selector, **data):
        return Operation(
            kind, source, destination, dict(action=action, locator=dict(strategy="css", value=selector), **data)
        )

    entries = [
        op("paginate", "entry", "next_page", "tap", "#next"),
        op("query", "next_page", "filtered", "fill", "#search", value="sample"),
        op("paginate", "next_page", "page_3", "tap", "#third"),
        op("resize", "page_3", "expanded", "select", "#size", value="25"),
        op("paginate", "unreachable", "filtered", "tap", "#discard"),
    ]
    assert all(len(path) <= 4 and path[0].source == "entry" for path in paths(entries, "entry"))
    model = {}
    flows = compose_table(
        {},
        {str(i): item for i, item in enumerate(entries)},
        [dict(basis="Reviewed table search", steps=[dict(value="matches:0")])],
        model,
    )
    result = parse_contract(
        dict(advanced_web=True, test_environment=True, flows=flows, approved_web_ids=[f["id"] for f in flows])
    )
    assert {f.steps[-1].action for f in result.flows} == {"assert_relation", "assert_same"}
    assert sorted(len(row["required_assertions"]) for row in model["workflow_candidates"]) == [1, 4]
