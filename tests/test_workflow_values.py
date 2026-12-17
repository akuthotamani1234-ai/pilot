import pytest

from backend.qa_contracts import parse_contract
from backend.qa_values import collection_relation


@pytest.mark.parametrize(("kind", "values", "expected"), [
    ("partition", [["a","b"],["a"],["b"]], True),
    ("partition", [["a","b"],["a"],["a"]], False),
    ("partition", [["a","b","c"],["a"],["b"]], False),
    ("subset", [["a","b"],["b"]], True),
    ("subset", [["a","b"],["c"]], False),
    ("permutation", [["a","b"],["b","a"]], True),
    ("permutation", [["a","b"],["b","b"]], None),
    ("restored", [["a"],["b"]], False),
    ("contains", [["a","b"],["a"]], True),
    ("disjoint", [["a"],["a"]], False),
    ("disjoint", [["a"],[]], None),
])
def test_collection_relations(kind, values, expected):
    assert collection_relation(kind, values) is expected


def test_references_cannot_supply_urls_or_undefined_inputs():
    for action in ("tap", "fill"):
        flow = dict(id="case", title="Check workflow", approved=True, steps=[
            dict(action=action, reference="missing", locator=dict(strategy="css", value="input")),
            dict(action="assert_count", locator=dict(strategy="css", value="p"), value="1"),
        ])
        with pytest.raises(ValueError, match="reference"):
            parse_contract(dict(advanced_web=True, test_environment=True, flows=[flow], approved_web_ids=["case"]))
