"""Tests for the product-card-grid recognizer's validator (web_objectives.valid_grid_sample).

The GRID_SAMPLE browser script itself was validated live on
automationexercise.com/products (34 cards -> 34 clean [name, price] rows with 34
unique keys). These tests pin the Python-side contract that decides whether a
grid observation is usable: a malformed or ambiguous sample must be rejected, never
treated as a pass, exactly like valid_table_sample.
"""

from backend.web_objectives import valid_grid_sample


def _good():
    # The shape GRID_SAMPLE returns, as observed live on a real shop.
    return {
        "columns": ["name", "price"],
        "rows": [["Blue Top", "Rs. 500"], ["Men Tshirt", "Rs. 400"],
                 ["Sleeveless Dress", "Rs. 1000"], ["Stylish Dress", "Rs. 1500"]],
        "keys": ["1", "2", "3", "4"],
        "keysSource": "card",
        "reported": None,
    }


def test_good_sample_is_valid():
    assert valid_grid_sample(_good())


def test_reported_total_may_be_a_non_negative_int():
    s = _good(); s["reported"] = 34
    assert valid_grid_sample(s)


def test_rejects_too_few_rows():
    s = _good(); s["rows"] = s["rows"][:3]; s["keys"] = s["keys"][:3]
    assert not valid_grid_sample(s)


def test_rejects_rows_keys_length_mismatch():
    s = _good(); s["keys"] = s["keys"][:3]
    assert not valid_grid_sample(s)


def test_rejects_duplicate_keys():
    s = _good(); s["keys"] = ["1", "1", "3", "4"]
    assert not valid_grid_sample(s)


def test_rejects_a_missing_name():
    s = _good(); s["rows"][1][0] = ""
    assert not valid_grid_sample(s)


def test_rejects_wrong_columns():
    s = _good(); s["columns"] = ["title", "cost"]
    assert not valid_grid_sample(s)


def test_rejects_row_that_is_not_a_name_price_pair():
    s = _good(); s["rows"][0] = ["Blue Top", "Rs. 500", "extra"]
    assert not valid_grid_sample(s)


def test_rejects_overlong_cell():
    s = _good(); s["rows"][0][0] = "x" * 181
    assert not valid_grid_sample(s)


def test_rejects_bad_keys_source():
    s = _good(); s["keysSource"] = "guess"
    assert not valid_grid_sample(s)


def test_rejects_negative_reported_total():
    s = _good(); s["reported"] = -5
    assert not valid_grid_sample(s)


def test_rejects_non_dict():
    assert not valid_grid_sample(None)
    assert not valid_grid_sample([])
