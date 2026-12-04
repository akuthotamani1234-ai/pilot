"""Required product options before "Add to cart" (size, colour, variants, required boxes and fields) - real Chromium.

The generated tests' own helpers (RESULT_HELPERS) run against small pages: they must choose a valid AVAILABLE value for
every option the item needs, and tell apart a missing prerequisite, an unavailable product, an unsupported control and
a real defect - never report a defect only because an option was not chosen.
"""
import pytest

from backend.agents.script_generator import JOURNEY_HELPERS, RESULT_HELPERS

ADD = "#add"


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def h(browser):
    ns = {}
    exec("import re\nimport pytest\nfrom playwright.sync_api import expect\n" + JOURNEY_HELPERS + RESULT_HELPERS, ns)
    page = browser.new_page()
    ns["page"] = page
    yield ns
    page.close()


def _form(page, inner, after=""):
    page.set_content(f"<html><body><nav><select id='lang'><option value=''>Language</option><option>EN</option>"
                     f"</select></nav><main><h1>Trail Shirt</h1><p class=price>$20.00</p><form id=f "
                     f"onsubmit='event.preventDefault(); window.sent = new FormData(this)'>{inner}"
                     f"<button id=add type=submit>Add to cart</button></form>{after}</main></body></html>")


def test_a_placeholder_list_gets_its_first_available_value_never_a_disabled_or_sold_out_one(h):
    page = h["page"]
    _form(page, "<label for=s>Size</label><select id=s name=size required><option value=''>Choose a size</option>"
                "<option disabled>XS</option><option>S (Sold out)</option><option>M</option><option>L</option>"
                "</select>")
    chosen = h["_choose_options"](page, ADD)
    assert chosen == ["Size: M"]
    assert page.locator("#s").input_value() == "M"
    assert page.locator("#lang").input_value() == "", "a menu outside the item's form is never touched"
    h["_options_ready"](page, ADD, "'Trail Shirt'")  # (nothing missing: no skip)
    assert h["_LAST_OPTIONS"]["values"]["Size"] == ["XS", "S (Sold out)", "M", "L"]


def test_radio_groups_swatches_required_boxes_and_safe_custom_text_are_filled(h):
    page = h["page"]
    _form(page, "<fieldset><legend>Colour</legend><label><input type=radio name=c value=red disabled> Red</label>"
                "<label><input type=radio name=c value=blue> Blue</label></fieldset>"
                "<div role=radiogroup aria-label=Fit><span role=radio aria-checked=false aria-disabled=true>Slim</span>"
                "<span role=radio aria-checked=false onclick=\"this.setAttribute('aria-checked','true')\">Regular"
                "</span></div><label><input type=checkbox name=t required> I accept the custom-print terms</label>"
                "<label for=e>Engraving</label><input id=e name=engrave required maxlength=5>"
                "<label for=q>Quantity</label><input id=q name=qty type=number value=1 min=1>")
    chosen = h["_choose_options"](page, ADD)
    assert "Colour: Blue" in chosen and "Fit: Regular" in chosen
    assert any(c.endswith(": ticked") for c in chosen) and "Engraving: QA te" in chosen
    assert page.locator("input[name=c][value=blue]").is_checked()
    assert page.locator("[role=radio]:has-text('Regular')").get_attribute("aria-checked") == "true"
    assert page.locator("#q").input_value() == "1", "a quantity that already has a value keeps it"
    h["_options_ready"](page, ADD, "'Trail Shirt'")


def test_options_that_already_have_a_value_are_left_as_they_are(h):
    page = h["page"]
    _form(page, "<label for=s>Size</label><select id=s name=size><option>M</option><option selected>L</option></select>"
                "<label><input type=radio name=c value=red checked> Red</label><label><input type=radio name=c "
                "value=blue> Blue</label>")
    assert h["_choose_options"](page, ADD) == []
    assert page.locator("#s").input_value() == "L"


def test_an_item_whose_every_size_is_sold_out_is_an_unavailable_product_not_a_defect(h):
    page = h["page"]
    _form(page, "<label for=s>Size</label><select id=s name=size required><option value=''>Choose a size</option>"
                "<option disabled>S</option><option>M - out of stock</option></select>")
    h["_choose_options"](page, ADD)
    with pytest.raises(pytest.skip.Exception, match="unavailable product: .*Size"):
        h["_options_ready"](page, ADD, "'Trail Shirt'")


def test_a_required_file_upload_is_an_unsupported_control(h):
    page = h["page"]
    _form(page, "<label for=u>Your logo</label><input id=u name=logo type=file required>")
    h["_choose_options"](page, ADD)
    with pytest.raises(pytest.skip.Exception, match="unsupported control: .*Your logo"):
        h["_options_ready"](page, ADD, "'Trail Shirt'")


def test_a_required_control_nobody_recognised_is_a_missing_prerequisite(h):
    page = h["page"]
    _form(page, "<label for=m>Gift wrap</label><select id=m name=wrap multiple required><option>Red</option>"
                "<option>Gold</option></select>")
    h["_choose_options"](page, ADD)
    with pytest.raises(pytest.skip.Exception, match="missing prerequisite: .*Gift wrap"):
        h["_options_ready"](page, ADD, "'Trail Shirt'")


def test_the_website_asking_for_an_option_that_was_chosen_is_a_defect(h):
    page = h["page"]
    _form(page, "<label for=s>Size</label><select id=s name=size required><option value=''>Choose a size</option>"
                "<option>M</option></select>", after="<p role=alert id=msg></p>")
    h["_choose_options"](page, ADD)
    said = h["_messages"](page)
    page.evaluate("document.getElementById('msg').innerText = 'Please choose a size.'")
    with pytest.raises(AssertionError, match="Size: M was chosen, yet the website says 'Please choose a size.'"):
        h["_add_refused"](page, said, "Clicking 'Add to cart'")


def test_the_website_asking_for_an_option_no_control_offers_is_unsupported_not_a_defect(h):
    page = h["page"]
    _form(page, "", after="<p role=alert id=msg></p>")
    h["_choose_options"](page, ADD)
    said = h["_messages"](page)
    page.evaluate("document.getElementById('msg').innerText = 'Please select a colour first.'")
    with pytest.raises(pytest.skip.Exception, match="unsupported control"):
        h["_add_refused"](page, said, "Clicking 'Add to cart'")


def test_other_messages_after_adding_are_left_to_the_usual_judgement(h):
    page = h["page"]
    _form(page, "", after="<p role=status id=msg></p>")
    h["_choose_options"](page, ADD)
    said = h["_messages"](page)
    page.evaluate("document.getElementById('msg').innerText = 'Added to your cart'")
    assert h["_add_refused"](page, said, "Clicking 'Add to cart'") == ["Added to your cart"]


@pytest.mark.parametrize("line, ok", [
    ("Trail Shirt (M) $20.00", True),          # the chosen size is shown
    ("Trail Shirt $20.00", True),              # no size shown at all: nothing to compare (fine)
    ("Trail Shirt (L) $20.00", False),         # another size of the same list: wrong
    ("Trail Shirt Size: XL $20.00", False)])
def test_the_cart_line_must_not_show_another_value_of_a_chosen_option(h, line, ok):
    h["_LAST_OPTIONS"]["values"] = {"Size": ["S", "M", "L", "XL"]}
    same, why = h["_variant_shown"](line, ["Size: M"])
    assert same is ok, why
    if not ok:
        assert why.startswith("Size M was chosen, the cart line shows")
