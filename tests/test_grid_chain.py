"""The product-card-grid chain: GRID_SAMPLE output -> snapshot_witness -> collection_relation.

Proves the existing relation oracles fire on a grid sample (not just a <table>), and
that they DISCRIMINATE - a real subset/search passes, a foreign row fails. The grid
sample used here is the exact shape captured live from automationexercise.com/products.
"""

from backend.qa_values import snapshot_witness, collection_relation
from backend.web_objectives import valid_grid_sample


def _grid(n=8):
    rows = [["Blue Top", "Rs. 500"], ["Men Tshirt", "Rs. 400"], ["Sleeveless Dress", "Rs. 1000"],
            ["Stylish Dress", "Rs. 1500"], ["Winter Top", "Rs. 600"], ["Summer White Top", "Rs. 400"],
            ["Madame Top For Women", "Rs. 1000"], ["Fancy Green Top", "Rs. 700"]][:n]
    keys = ["1", "2", "3", "4", "5", "6", "7", "8"][:n]
    return {"columns": ["name", "price"], "rows": rows, "keys": keys, "keysSource": "card", "reported": None}


def test_grid_sample_is_valid_and_fingerprints():
    g = _grid()
    assert valid_grid_sample(g)
    assert len(snapshot_witness(g, None)) == 8


def test_subset_passes_for_a_real_filter_and_fails_reversed():
    base = snapshot_witness(_grid(8), None)
    filtered = snapshot_witness(_grid(3), None)       # first 3 cards, a true subset
    # collection_relation subset: operands [first, other] -> other ⊂ first
    assert collection_relation("subset", [base, filtered]) is True
    assert collection_relation("subset", [filtered, base]) is False   # base is not ⊂ the smaller set


def test_contains_finds_a_real_product_and_rejects_a_foreign_one():
    base = snapshot_witness(_grid(8), None)
    member = snapshot_witness({**_grid(8), "rows": [["Men Tshirt", "Rs. 400"]], "keys": ["2"]}, None)
    foreign = snapshot_witness({"columns": ["name", "price"], "rows": [["NOT ON PAGE", "Rs. 9"]], "keys": ["zzz"]}, None)
    assert collection_relation("contains", [base, member]) is True
    assert collection_relation("contains", [base, foreign]) is False


def test_restored_passes_when_the_set_returns():
    base = snapshot_witness(_grid(8), None)
    again = snapshot_witness(_grid(8), None)
    assert collection_relation("restored", [base, again]) is True
    assert collection_relation("restored", [base, snapshot_witness(_grid(5), None)]) is False
