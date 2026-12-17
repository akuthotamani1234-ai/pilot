"""AI output must use observed selectors, messages and approved account scope."""

from backend.ai_grounding import account_permission_reason, grounding_problem


def test_rejects_ambiguous_product_text_and_heading_assertions():
    assert grounding_problem('page.locator("text=Phone").click()', [])
    assert grounding_problem('page.get_by_text("Phone").click()', [])
    assert grounding_problem('expect(page.locator("h2")).to_have_text("CART")', [])
    assert grounding_problem('page.get_by_role("link",name="Phone",exact=True).click()', []) is None
    assert grounding_problem('expect(page.locator("h2")).to_have_count(2)', []) is None


def test_message_assertions_require_observation_or_an_owner_requirement():
    code = 'assert any("incorrect" in m for m in _said(page))'
    pages = [{"behaviour": [{"message": "User does not exist"}]}]
    assert grounding_problem(code, pages)
    assert grounding_problem(code, pages, "The wrong-password message must contain incorrect") is None
    assert grounding_problem('assert any("does not exist" in m for m in _said(page))', pages) is None


def test_named_headings_must_exist_in_observed_dom():
    pages = [{"title": "STORE", "headings": [{"text": "Products"}]}]
    assert grounding_problem('expect(page.get_by_role("heading",name="CART")).to_be_visible()', pages)
    assert grounding_problem('expect(page.get_by_role("heading",name="STORE")).to_be_visible()', pages)
    assert (
        grounding_problem('expect(page.get_by_role("heading",name="Products",exact=True)).to_be_visible()', pages)
        is None
    )


def test_account_mutations_and_positive_login_need_approved_scope():
    signup = {"title": "Register a new account", "steps": ["Submit the signup form"], "expected": "Account created"}
    assert account_permission_reason(signup, allow_signup=False, has_account=False)
    assert account_permission_reason(signup, allow_signup=True, has_account=False) == ""
    login = {"title": "Log in", "expected": "The user is logged in successfully"}
    assert account_permission_reason(login, allow_signup=False, has_account=False)
    assert account_permission_reason(login, allow_signup=False, has_account=True) == ""
    assert (
        account_permission_reason(
            {"title": "Login with wrong password is rejected"}, allow_signup=False, has_account=False
        )
        == ""
    )


def test_ai_code_gets_one_grounded_repair_attempt(monkeypatch):
    from backend.agents import script_generator as gen

    calls = []
    bad = 'from playwright.sync_api import expect\n\ndef test_ai_flow_1(page):\n    page.goto("https://fixture.test")\n    expect(page.locator("h1")).to_have_text("STORE")\n'
    good = 'from playwright.sync_api import expect\n\ndef test_ai_flow_1(page):\n    page.goto("https://fixture.test")\n    expect(page).to_have_title("STORE")\n'

    def ask(prompt, **kwargs):
        calls.append(prompt)
        return bad if len(calls) == 1 else good

    monkeypatch.setattr(gen, "ask_llm", ask)
    page = {
        "slug": "home",
        "url": "https://fixture.test",
        "title": "STORE",
        "buttons": [],
        "inputs": [],
        "forms": [],
        "links": [],
        "headings": [],
    }
    flow = {
        "id": "ai_flow_1",
        "title": "Check the tab title",
        "guest": True,
        "pages": ["home"],
        "test_data": "",
        "steps": ["Open the page"],
        "expected": "The document title is STORE",
    }
    code = gen._llm_flows([flow], {"home": page})
    assert "to_have_title" in code
    assert len(calls) == 2 and "OBSERVED PAGES" in calls[1]


def test_detail_component_read_survives_url_change_before_dom_commit():
    import pytest
    from playwright.sync_api import Error, expect, sync_playwright

    from backend.agents.script_generator import _scope_route_reads
    from backend.ai_grounding import COMPONENT_READS, dom_tokens

    listing = '<main class="list">' + '<p data-test="name">other</p>' * 6 + '</main>'
    detail = '<article class="detail"><p data-test="name">selected</p></article>'
    url = 'https://fixture.test/details'
    source = (f'expect(page).to_have_url("{url}")\n'
              """value = page.locator('[data-test="name"]').inner_text().strip()\n""")
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page()
        page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=detail))
        page.goto(url)
        fields = page.evaluate(COMPONENT_READS)
        page.set_content(listing)
        repeated = page.evaluate(COMPONENT_READS)["repeated"]
        pages = [{"url": url, "component_reads": fields["reads"]},
                 {"url": "https://fixture.test/list", "repeated_fields": repeated, "dom_tokens": dom_tokens(listing)}]
        env = {"page": page, "expect": expect}
        with pytest.raises(Error, match="strict mode violation"):
            exec(source, env)
        scoped = _scope_route_reads(source, pages)
        assert '.detail ' in scoped and '.first' not in scoped
        page.evaluate("html => setTimeout(() => document.body.innerHTML = html, 50)", detail)
        exec(scoped, env)
        assert env["value"] == "selected"
        browser.close()


def test_focused_script_evidence_keeps_relevant_selectors_in_small_context():
    import json

    from backend.agents.script_generator import _focused_script_evidence

    page = {
        "url": "https://example.test/products",
        "buttons": [{"selector": f".unrelated-{i}", "text": "Unrelated action " * 10} for i in range(40)]
        + [{"selector": "#apply-filter", "text": "Apply filter"}],
        "inputs": [{"selector": "#product-search", "placeholder": "Search product name"}],
        "itemLinks": {"selector": ".product-card"},
    }
    raw = _focused_script_evidence("Search for a product and apply filter.", page)
    observed = json.loads(raw)
    assert len(raw) <= 1900
    assert {entry[1] for entry in observed["controls"]} >= {"#apply-filter", "#product-search"}
    assert observed["result_link_selector"] == ".product-card"


def test_site_smoke_script_only_includes_retained_checks():
    from backend.agents.script_generator import site_script

    page = {"slug": "shop", "url": "https://example.test/shop"}
    code = site_script([page], {"test_page_loads"})
    compile(code, "test_site.py", "exec")
    assert "def test_page_loads" in code
    assert "def test_no_console_errors" not in code
    assert "def test_images_load" not in code


def test_rejects_foreign_assertion_syntax_before_execution():
    from backend.agents.script_generator import validate_script

    source = "def test_search(page):\n    expect(page.locator('.results')).should(have.text('Blue Top'))\n"
    assert "Unsupported Playwright Python assertion" in validate_script(source)
    valid = "def test_search(page):\n    expect(page.locator('.results')).to_contain_text('Blue Top')\n"
    assert validate_script(valid) is None


def test_record_name_does_not_establish_detail_link_text():
    selector = ".results a"
    href = "https://example.test/records/1"
    page = {"url": "https://example.test/records", "itemLinks": {
        "selector": selector, "links": [{"href": href, "text": "North region"}],
    }, "links": [{"href": href, "text": "View record", "visible": True}]}
    source = "expect(page.locator('.results a')).to_contain_text('North region')"
    assert "link text differs" in grounding_problem(source, [page])
    page["links"][0]["text"] = "North region details"
    assert grounding_problem(source, [page]) is None
