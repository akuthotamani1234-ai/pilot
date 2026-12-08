"""R2 / KB-1: observation records what actually changed - item identities, order, count and address separately - and
an address-only change is never classified as a list change. The generated oracle checks only the kind of change
that was observed (R6, list half)."""
from backend import observe
from backend.agents import test_design


def _snap(url, items, lines=None):
    return {"url": url, "lines": lines or ["Shop"], "values": {}, "messages": [], "controls": [], "links": [],
            "linkTexts": {}, "items": items, "dialog": False, "dialogs": [], "scroll": 0, "headings": ["Shop"]}


ITEMS = ["Alpha lamp", "Beta chair", "Gamma desk"]


def test_an_address_only_change_is_not_a_list_change():
    # 'Per page: 50' on a 3-item page: the query changes, the same items stay listed in the same order
    ev = observe.diff(_snap("https://shop.test/offers", ITEMS), _snap("https://shop.test/offers?limit=50", ITEMS))
    assert ev["effect"] == "address"
    assert ev["list_changed"] is False
    assert ev["list_change"] == {"identity": False, "order": False, "count": False, "address": True,
                                 "before": 3, "after": 3}


def test_an_empty_search_query_is_an_address_change():
    ev = observe.diff(_snap("https://shop.test/search", ITEMS), _snap("https://shop.test/search?q=", ITEMS))
    assert ev["effect"] == "address" and not ev["list_changed"]


def test_other_items_are_an_identity_change():
    ev = observe.diff(_snap("https://shop.test/s", ITEMS), _snap("https://shop.test/s?q=lamp", ITEMS[:1]))
    assert ev["effect"] == "list"
    assert ev["list_change"]["identity"] and ev["list_change"]["count"] and ev["list_change"]["address"]
    assert not ev["list_change"]["order"]


def test_the_same_items_in_another_order_are_an_order_change():
    ev = observe.diff(_snap("https://shop.test/s", ITEMS), _snap("https://shop.test/s", ITEMS[::-1]))
    assert ev["effect"] == "list"
    assert ev["list_change"]["order"] and not ev["list_change"]["identity"] and not ev["list_change"]["count"]


def test_an_address_change_with_new_text_stays_a_text_change():
    ev = observe.diff(_snap("https://shop.test/s", ITEMS),
                      _snap("https://shop.test/s?view=grid", ITEMS, lines=["Shop", "Grid view"]))
    assert ev["effect"] == "text" and not ev["list_changed"]


def test_nothing_changed_is_nothing():
    ev = observe.diff(_snap("https://shop.test/s", ITEMS), _snap("https://shop.test/s", ITEMS))
    assert ev["effect"] == "nothing"
    assert ev["list_change"]["address"] is False


def test_another_page_is_navigation_not_a_list_change():
    ev = observe.diff(_snap("https://shop.test/s", ITEMS), _snap("https://shop.test/other", ITEMS))
    assert ev["effect"] == "navigates" and not ev["list_change"]["address"]


def _learned(effect, change=None):
    page = {"slug": "offers", "url": "https://shop.test/offers", "title": "Offers", "auth": False,
            "itemLinks": {"selector": ".item a"},
            "behaviour": [{"control": "Per page", "selector": "#limit", "action": "select", "value": "50",
                           "effect": effect, "message": "", "tone": "", "to": "", "list_change": change,
                           "revealed": [], "added": []}]}
    return test_design.learned_cases([page])


def test_an_address_case_asks_only_for_the_address_change():
    cases = _learned("address", {"identity": False, "order": False, "count": False, "address": True})
    spec = cases[0]["spec"]
    assert spec["effect"] == "address" and spec["item_selector"] is None and spec["list_change"] is None
    assert "address" in cases[0]["expected"].lower()


def test_an_order_case_carries_the_kind_of_change_it_saw():
    cases = _learned("list", {"identity": False, "order": True, "count": False, "address": False})
    spec = cases[0]["spec"]
    assert spec["list_change"] == {"identity": False, "order": True, "count": False}
    assert "order" in cases[0]["expected"]


def test_the_generated_oracle_has_no_assertion_stronger_than_the_observation():
    from backend.agents import script_generator as g
    src = g.LEARNED_HELPERS
    assert "kind.get('order')" in src and "effect == 'address'" in src
    assert "names != set(listed_before)" not in src  # (the KB-1 assertion: other items, whatever was observed)


def test_lasting_links_are_kept_for_a_reread_after_an_account_action():
    before = _snap("https://shop.test/#/product/1", ITEMS)
    after = _snap("https://shop.test/#/product/1", ITEMS, lines=["Shop", "Product added."])
    before["links"] = ["https://shop.test/#/", "https://shop.test/#/cart", "https://shop.test/#/product/1"]
    after["links"] = before["links"] + ["https://shop.test/#/product/2"]
    ev = observe.diff(before, after)
    assert ev["kept_links"] == before["links"]

    explorer = observe.Explorer.__new__(observe.Explorer)
    explorer.counts = {"learned": 0, "no_effect": 0, "failed": 0, "blocked": 0}
    explorer.states = set()
    out = {"behaviour": [], "tried": [], "new_urls": [], "changed": [], "host": "shop.test"}
    t = {"name": "Add to cart", "selector": "#add", "action": "click"}
    observe.Explorer._record(explorer, t, "test_account", {**ev, "effect": "message", "tone": "ok"},
                             "https://shop.test/#/product/1", [], out)
    # the cart (no item count in its link text) is read again; the page itself is not
    assert "https://shop.test/#/cart" in out["changed"] and "https://shop.test/#/" in out["changed"]
    assert "https://shop.test/#/product/1" not in out["changed"]


def test_an_account_action_that_failed_changes_nothing_to_reread():
    before = _snap("https://shop.test/p", ITEMS)
    before["links"] = ["https://shop.test/cart"]
    ev = observe.diff(before, {**before})
    explorer = observe.Explorer.__new__(observe.Explorer)
    explorer.counts = {"learned": 0, "no_effect": 0, "failed": 0, "blocked": 0}
    explorer.states = set()
    out = {"behaviour": [], "tried": [], "new_urls": [], "changed": [], "host": "shop.test"}
    observe.Explorer._record(explorer, {"name": "Add", "selector": "#a", "action": "click"}, "test_account",
                             ev, "https://shop.test/p", [], out)
    assert out["changed"] == []
