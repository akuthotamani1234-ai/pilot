"""Application-specific expected behavior, shared by native, hybrid and browser QA."""

import ast
import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, model_validator

from .safety import check_target, is_metadata_host

ID = r"^[A-Za-z][A-Za-z0-9_-]{0,63}$"
SECRET_REF = r"^(?:QPILOT|BLOWAI)_SECRET_[A-Z0-9_]{1,80}$"  # noqa: S105 - reference pattern, not a credential
# Approved workflows retain protected-action rules in every exploration mode.
IRREVERSIBLE = re.compile(
    r"\b(pay|payment|purchase|buy|checkout|place ?order|order|delete|remove|erase|transfer|send|permission|"
    r"uninstall|reset|clear app state|log ?out|sign ?out|password change|change password|sort|crash|force close|share)\b",
    re.I,
)
# Test mode ("test everything except checkout"): the person confirmed a test build, or a test / demo website they
# may test. A tester then also uses what can be undone or costs nothing: remove an item from the cart, log out, sort,
# view "My orders", a free newsletter, a contact message. These stay blocked even then. Each entry is the plain
# reason the report shows for a control that was never pressed.
TEST_MODE_NEVER = tuple((reason, re.compile(r"\b(?:" + words + r")\b", re.I)) for reason, words in (
    ("checkout, payment and placing an order are never tested",
     r"check ?out|pay|pay ?now|payments?|pay ?pal|apple ?pay|google ?pay|purchase|buy|buy ?now|"
     r"place (?:an |the |your |my )?order|(?:confirm|submit|complete|finish) (?:the |your |my |this )?"
     r"(?:order|purchase|payment)|order now|re-?order|credit card|card details|book now|reserve now|"
     r"book (?:a |the |this |your )?(?:room|table|flight|ticket|seat|stay|trip|appointment)"),
    ("paid subscriptions and upgrades are never started",
     r"(?:paid|premium|monthly|yearly|annual) (?:subscription|plan|membership)|upgrade|membership|free trial|"
     r"start (?:a |your |the )?(?:free )?trial|subscribe (?:now|to (?:premium|pro|plus))"),
    ("deleting or closing an account is never tested",
     r"(?:delete|close|deactivate|remove|cancel|erase) (?:my |your |the |this )?(?:account|profile|user)|deactivate"),
    ("changing the test account's password is never tested",
     r"change (?:your |my |the )?password|password change|new password"),
    ("crash and force-close buttons are never pressed", r"crash|force ?close|force ?stop"),
    ("sharing, sending to other apps, phone calls and SMS are never used",
     r"share|send to|sms|text message|call|call us|dial|phone call|whats ?app|invite"),
    ("money is never moved", r"transfer|donate|withdraw|top ?up"),
    # (CartNShop's 'Add Product' creates a real product in the shop's shared database, for every shopper)
    ("admin and seller tools are never used: they change the shop for everyone",
     r"admin(?:istrator|istration)?(?: panel| dashboard| area)?|seller(?: dashboard| panel| account)?|"
     r"sell (?:a |an |your |my )?(?:product|item)s?|(?:add|create|list|publish) (?:a |an |new |your |my )?"
     # ('Tap to add product to cart' is My Demo App's Add To Cart: a shopper's action, not a seller's)
     r"(?:product|listing|item for sale)s?(?! (?:to|in|into) (?:the |your |my )?(?:cart|bag|basket|wish ?list|"
     r"favou?rites))|(?:edit|delete|update) (?:a |the |this |my )?(?:product|listing)s?|"
     r"sold products|my (?:products|listings)|manage (?:products|orders|users|inventory|store)|inventory"),
    ("downloads, uploads and app installs are not used", r"download|upload|install|uninstall"),
    # My Demo App's "Reset App State": test mode already clears the app's data before every check
    ("not pressed: it resets the app's data; test mode already starts every check from cleared data",
     r"reset (?:the )?app(?: state| data)?"),
    ("device data and permissions are never changed",
     r"factory reset|wipe|erase|reset (?:app|all|device|data|everything)|clear (?:app|all) data|clear app state|"
     r"permission|grant"),
))
# In a native app these open the camera, the contacts or another app (an e-mail app): never followed there. On a
# website they are pages and forms of the site itself (Contact us, Email a friend), kept inside the approved origin.
TEST_MODE_NEVER_NATIVE = ("device features (camera, scanner, location, fingerprint, USB, photos, contacts, e-mail) "
                          "and other apps are never used",
                          re.compile(r"\b(camera|photo|gallery|microphone|location|locate|contacts?|e-?mail|scanner|scan|"
                                     r"qr|finger ?print|biometrics?|face ?id|usb|allow|accept)\b", re.I))
DEVICE_ACTIONS = ("back", "rotate", "background", "hide_keyboard", "network")


def never_in_test_mode(text: str, native: bool = False) -> str:
    """'' when a tester may press a control with this label in test mode, else the plain reason it is never pressed.
    Outside test mode the stricter IRREVERSIBLE / NEVER_TAP / RISKY_ACTION rules apply unchanged. (A menu item that
    only opens an app's own screen - "QR Code Scanner" - is checked with native=False: the screen may open, its
    device feature is never used.)"""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text or "").replace("_", " ").replace("-", " ")
    for reason, pattern in TEST_MODE_NEVER:
        if pattern.search(words):
            return reason
    if native and TEST_MODE_NEVER_NATIVE[1].search(words):
        return TEST_MODE_NEVER_NATIVE[0]
    return ""


def protected(text: str, test_mode: bool = False, native: bool = True) -> str:
    """Why a control is never pressed ('' = it may be): the test-mode rules, or the stricter default."""
    if test_mode:
        return never_in_test_mode(text, native)
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text or "").replace("_", " ")
    return "Matches a protected-action rule; it was not tapped." if IRREVERSIBLE.search(words) else ""
ANDROID_TEST_PERMISSIONS = {
    'android.permission.CAMERA', 'android.permission.RECORD_AUDIO',
    'android.permission.ACCESS_FINE_LOCATION', 'android.permission.ACCESS_COARSE_LOCATION',
    'android.permission.POST_NOTIFICATIONS', 'android.permission.READ_MEDIA_IMAGES',
    'android.permission.READ_MEDIA_VIDEO', 'android.permission.READ_MEDIA_VISUAL_USER_SELECTED',
    'android.permission.READ_EXTERNAL_STORAGE',
    'android.permission.READ_MEDIA_AUDIO',
}


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Locator(Model):
    strategy: Literal["accessibility_id", "resource_id", "text", "xpath", "css"]
    value: str = Field(min_length=1, max_length=500)
    component_tag: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{0,39}$")
    item_path: str | None = Field(default=None, max_length=301, pattern=r"^/[\w/.-]+$")



class PermissionPolicy(Model):
    approved: bool = False
    app_label: str = Field(min_length=1, max_length=100)
    allowed: list[str] = Field(min_length=1, max_length=10)
    emulator_only: Literal[True] = True
    restore_after_flow: Literal[True] = True

    @model_validator(mode='after')
    def supported_permissions(self):
        if len(set(self.allowed)) != len(self.allowed) or not set(self.allowed) <= ANDROID_TEST_PERMISSIONS:
            raise ValueError('List each supported Android test permission once')
        return self


class OverlayChoice(Model):
    """An approved popup choice. The target is matched exactly and refused when it looks protected."""

    match_text: str = Field(min_length=1, max_length=160)
    action: Literal["tap_text"] = "tap_text"
    target_text: str = Field(min_length=1, max_length=160)
    purpose: str = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def safe_target(self):
        from .android_dynamic import overlay_target_rejected

        rejected = overlay_target_rejected(self.target_text)
        if rejected:
            raise ValueError(rejected)
        return self


class Step(Model):
    action: Literal[
        "tap",
        "fill",
        "select",
        "assert_text",
        "assert_visible",
        "assert_not_visible",
        "assert_enabled",
        "assert_screen",
        "context",
        "swipe",
        "drag",
        "scroll_to",
        "assert_checked",
        "assert_toast",
        "relaunch",
        "permission_state",
        "request_permission",
        "handle_permission",
        "assert_permission",
        # Things a manual tester does with the phone itself (Android only)
        "back",
        "rotate",
        "background",
        "hide_keyboard",
        # switch the phone's Wi-Fi and mobile data off / on (the app must cope without internet; always on again after)
        "network",
        "long_press",
        # Android Chrome: open a page of the approved website, and check (then close) a browser message (alert)
        "open",
        "assert_alert",
        "capture_title", "assert_title", "capture_text", "assert_same", "capture_number", "cart_add", "cart_update", "assert_membership", "assert_order", "assert_items", "assert_record", "reset_collection", "check", "uncheck", "assert_value", "assert_valid", "assert_range_rejected", "assert_url", "assert_number", "assert_count", "assert_rows", "snapshot_collection", "assert_relation", "capture_identity", "assert_identity",
        # Open a product's detail page and confirm its name / price match the listing (read-only).
        "assert_detail_name", "assert_detail_price",
        # After a product search, confirm the searched item appears among the results (read-only).
        "assert_query_filter",
        # Open a category/brand and confirm its product count matches the badge (read-only).
        "assert_category_count",
        # After a no-match search, confirm it does not return the whole catalogue (read-only).
        "assert_empty_search",
    ]
    locator: Locator | None = None
    target: Locator | None = None
    value: str | None = Field(default=None, max_length=1000)
    secret_ref: str | None = Field(default=None, pattern=SECRET_REF)
    purpose: Literal["navigation", "test_form"] = "navigation"
    reference: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,30}$")
    witness: Literal["paged", "ordered"] | None = None
    relation: Literal["complete", "ordered", "monotonic", "partition", "permutation", "restored", "subset", "contains", "disjoint"] | None = None
    sort_column: int | None = Field(default=None, ge=0, lt=24)
    operands: list[str] = Field(default_factory=list, max_length=10)
    reveal_panel: str | None = Field(default=None, pattern=r"^#[a-zA-Z][\w-]{0,60}$")
    sensitive: bool = False
    permission: str | None = None
    permissions: list[str] | None = Field(default=None, min_length=1, max_length=10)

    @model_validator(mode="after")
    def valid_step(self, info: ValidationInfo):
        if self.reference and (self.action not in ("fill", "select") or self.value is not None or
                               self.secret_ref or self.sensitive):
            raise ValueError("Typed references are restricted to public form values")
        if self.sort_column is not None and (self.action != "assert_relation" or self.relation not in ("ordered", "monotonic")):
            raise ValueError("Sort columns belong to ordering assertions")
        if self.witness and self.action != "snapshot_collection":
            raise ValueError("Witness types belong to collection snapshots")
        if self.action == "assert_relation":
            if (not self.relation or self.value is not None or self.reference or not self.locator or
                    len(self.operands) < (3 if self.relation in ("partition", "complete") else 2) or
                    (self.relation not in ("partition", "complete") and len(self.operands) != 2) or
                    len(set(self.operands)) != len(self.operands)):
                raise ValueError("A collection relation requires distinct typed operands")
        elif self.relation or self.operands:
            raise ValueError("Relation operands belong to assert_relation")
        if self.reveal_panel is not None and (self.action != "tap" or self.purpose != "navigation"
                                              or not self.locator or self.locator.strategy != "css"):
            raise ValueError("A disclosure binding belongs to a reviewed browser tap only")
        if self.action in ("open", "assert_alert"):
            if self.locator is not None or self.target is not None:
                raise ValueError("Open and assert_alert steps act on the browser, not a control")
            if not self.value:
                raise ValueError("Open needs a page address; assert_alert needs the expected message")
            if self.action == "open":
                parts = urlsplit(self.value)
                if parts.scheme not in ("http", "https") or parts.username or parts.password:
                    raise ValueError("Open needs an http(s) address without credentials")
                check_target(self.value, resolve=False)
        if self.action == "assert_toast" and (self.locator is not None or self.target is not None or not self.value):
            raise ValueError("Android Toast assertions need only the expected message")
        if self.permissions is not None and (self.action != 'request_permission'
                or self.permission not in self.permissions or len(set(self.permissions)) != len(self.permissions)
                or not set(self.permissions) <= ANDROID_TEST_PERMISSIONS):
            raise ValueError('Batch permission requests must list each supported permission once, including the selected permission')
        permission_actions = {'permission_state', 'request_permission', 'handle_permission', 'assert_permission'}
        if self.action in permission_actions:
            if self.permission not in ANDROID_TEST_PERMISSIONS:
                raise ValueError('Choose a supported Android test permission')
            choices = {'permission_state': {'granted', 'denied'}, 'handle_permission': {'allow', 'allow_once', 'allow_while_using', 'deny'},
                       'assert_permission': {'granted', 'denied'}}
            if self.action in choices and self.value not in choices[self.action]:
                raise ValueError('Choose a valid permission state or prompt response')
        elif self.permission is not None:
            raise ValueError('Permission names belong only to permission steps')
        if self.action in ("swipe", "scroll_to") and self.value not in ("up", "down", "left", "right"):
            raise ValueError("Swipe needs an up, down, left or right direction")
        if self.action in ("drag", "scroll_to") and self.target is None:
            raise ValueError("Drag and scroll_to need a destination locator")
        if self.target is not None and self.action not in ("drag", "scroll_to"):
            raise ValueError("Only drag and scroll_to steps accept a destination locator")
        if self.action in DEVICE_ACTIONS:
            if self.locator is not None:
                raise ValueError("Back, rotate, background and hide_keyboard steps act on the phone, not a control")
            if self.action == "rotate" and self.value not in ("portrait", "landscape"):
                raise ValueError("Rotate needs portrait or landscape")
            if self.action == "background":
                seconds = self.value or ""
                if not seconds.isdigit() or not 1 <= int(seconds) <= 30:
                    raise ValueError("Background needs a whole number of seconds between 1 and 30")
            if self.action == "network" and self.value not in ("off", "on"):
                raise ValueError("Network needs off or on")
            if self.action in ("back", "hide_keyboard") and self.value is not None:
                raise ValueError("Back and hide_keyboard steps take no value")
        if self.action not in ("context", "assert_screen", "relaunch", "permission_state", "handle_permission", "assert_permission",
                               "open", "assert_alert", "assert_toast", "assert_detail_name", "assert_detail_price",
                               "assert_query_filter", "assert_category_count", "assert_empty_search", *DEVICE_ACTIONS) and self.locator is None:
            raise ValueError("This step needs a locator")
        if self.action in ("assert_detail_name", "assert_detail_price", "assert_query_filter", "assert_category_count", "assert_empty_search") and (self.locator is not None or self.target is not None or not self.value):
            raise ValueError("Detail, search and category assertions read the whole results page and need only the expected value")
        if self.action in ("assert_category_count", "assert_empty_search") and not re.fullmatch(r"[0-9]{1,6}", self.value or ""):
            raise ValueError("Category count and catalogue size must be nonnegative integers")
        if self.action in ("context", "assert_screen", "assert_text", "select", "assert_toast") and self.value is None and not self.reference:
            raise ValueError("This step needs an expected value")
        if self.action == "context" and self.value not in ("native", "webview"):
            raise ValueError("Context must be native or webview")
        if self.action == "fill":
            if sum(x is not None for x in (self.value, self.secret_ref, self.reference)) != 1:
                raise ValueError("Fill needs exactly one value or secret_ref")
            password = self.sensitive or bool(re.search(r"password|passwd|token|secret", self.locator.value, re.I))
            if password and not self.secret_ref:
                raise ValueError("Sensitive fields require a secret_ref, never an inline value")
        elif self.secret_ref or self.sensitive:
            raise ValueError("Secret references belong only to fill steps")
        # Flows made in test mode use the test-mode rules (a cart's Remove button may be pressed, checkout never);
        # every other contract keeps the stricter rule. The runtime checks the live control again.
        test_mode = bool((info.context or {}).get("test_mode"))
        # A test-mode tap marked "navigation" only opens an app's own screen (a "QR Code Scanner" menu item): the
        # device-feature words are not checked for it; checkout and the rest of the never-list still are.
        if self.action in ("tap", "long_press") and protected(
                self.locator.value, test_mode,
                native=self.locator.strategy != "css" and not (test_mode and self.purpose == "navigation")):
            raise ValueError("Irreversible actions cannot be approved by a QA contract")
        if self.action == "assert_enabled" and self.value not in (None, "true", "false"):
            raise ValueError("Enabled expectations must be true or false")
        if self.action == 'assert_checked' and self.value not in (None, 'true', 'false'):
            raise ValueError('Checked expectations must be true or false')
        return self


def public_route_path(path):
    """Conservative paths eligible for autonomous/parallel public navigation."""
    return bool(re.fullmatch(r"/[A-Za-z0-9_./-]{0,240}", path or "")
                and not path.startswith("//") and ".." not in path and not protected(path)
                and not re.search(r"auth|session|token|secret|password|download|upload|export|"
                                  r"unsubscribe|logout|remove|delete|update|create|checkout|billing|"
                                  r"payment|register|consent", path, re.I))


def public_destination(value):
    """Preserve the exact query. Only declarative resource routes, never arbitrary parameters."""
    if public_route_path(value):
        return True
    path, _, query = (value or "").partition("?")
    if not public_route_path(path) or len(query) > 160:
        return False
    route = re.fullmatch(
        r"(?:route|view)=([a-z]+(?:/[a-z]+){0,3})"
        r"(?:&(?:language=[a-z]{2}(?:-[a-z]{2})?|([a-z]+)_id=[1-9][0-9]{0,8}))?", query)
    if not route:
        return False
    segments = route[1].split("/")
    resources = {"article", "blog", "catalog", "category", "collection", "common", "detail",
                 "details", "home", "index", "information", "item", "list", "news", "offers",
                 "page", "product", "products", "shop", "special", "store"}
    return set(segments) <= resources and (not route[2] or route[2] == segments[-1])


def retrieval_destination(route, term):
    """Only a single literal search term may cross the reviewed form boundary."""
    from urllib.parse import quote_plus
    match = re.fullmatch(r"(/[a-zA-Z0-9_/-]*/?(?:search|find|results?)/?)\?(q|query|search|term)=([^&]+)",
                         route or "", re.I)
    return bool(match and public_route_path(match[1]) and match[1].strip("/").split("/")[-1].lower()
                in {"search", "find", "result", "results"} and match[3] == quote_plus(term or ""))


def catalog_destination(route, term):
    from urllib.parse import quote

    path, _, query = (route or "").partition("?")
    return bool(public_route_path(path) and re.fullmatch(r"(?:q|query|search|term)=" + re.escape(
        quote(term or "", safe="")), query))


def navigation_assertion(steps, index):
    """A navigation tap must have an immediately following exact public path."""
    step = steps[index]
    if (step.action != "tap" or step.purpose != "navigation" or index + 1 >= len(steps)):
        return None
    after = steps[index + 1]
    path = after.value or ""
    if after.action == "assert_url" and public_destination(path):
        return path
    return None


def disclosure_assertion(steps, tap_index):
    """Return a proved disclosure prerequisite's target (zero-based tap)."""
    if not 0 < tap_index < len(steps) - 2:
        return None
    before, tap, after = steps[tap_index - 1:tap_index + 2]
    if (before.action == after.action == "assert_visible" and before.value == "false"
            and after.value == "true" and before.locator == after.locator
            and tap.action == "tap" and tap.purpose == "navigation"
            and tap.reveal_panel and before.locator and tap.reveal_panel == before.locator.value
            and all(loc and loc.strategy == "css" and not loc.component_tag and not loc.item_path
                    and re.fullmatch(r"#[a-zA-Z][\w-]{0,60}", loc.value)
                    for loc in (before.locator, tap.locator)) and before.locator != tap.locator):
        return before.locator.value
    return None


def property_start(steps):
    """Find the actual property after proven route or disclosure prerequisites."""
    index = 0
    while index + 2 < len(steps):
        before = steps[index]
        navigation = (before.action in ("assert_visible", "assert_text", "assert_title")
                      and navigation_assertion(steps, index + 1))
        if not (navigation or disclosure_assertion(steps, index + 1)):
            break
        index += 3
    return index


def facet_order_control(steps):
    """Return the approved numeric order binding for a composed facet workflow."""
    local = steps[property_start(steps):]
    if [s.action for s in local] != ["assert_checked", "assert_membership", "check", "assert_checked",
                                     "assert_membership", "select", "assert_order", "assert_membership"]:
        return None
    if ([local[i].value for i in (0,1,3,4,7)] != ["false","mixed","true","matching","matching"]
            or not local[0].locator or not local[1].locator or not local[5].locator or not local[6].locator
            or any(local[i].locator != local[0].locator for i in (2,3))
            or any(local[i].locator != local[1].locator for i in (4,7))
            or local[5].value not in ("price,asc","price,desc")
            or local[6].value != ("ascending" if local[5].value.endswith("asc") else "descending")):
        return None
    return local[0], local[5], local[6]


def membership_control(steps):
    """Require the complete filter/membership/restore oracle on one destination."""
    composed = facet_order_control(steps)
    if composed:
        return composed[0].locator
    start = property_start(steps)
    local = steps[start:]
    actions = ["assert_checked", "assert_membership", "check", "assert_checked",
               "assert_membership", "uncheck", "assert_checked", "assert_membership"]
    if [step.action for step in local] != actions:
        return None
    if [local[i].value for i in (0, 1, 3, 4, 6, 7)] != [
            "false", "mixed", "true", "matching", "false", "restored"]:
        return None
    field, collection = local[0].locator, local[1].locator
    if not field or not collection or any(local[i].locator != field for i in (2, 3, 5, 6)) or any(
            local[i].locator != collection for i in (4, 7)):
        return None
    return field


class Flow(Model):
    workflow: bool = False
    basis: Literal["Reviewed table search", "Reviewed table pagination", "Reviewed table size",
                   "Reviewed table difference", "Reviewed table filter", "Reviewed table order",
                   "Declared document destination", "Reviewed GET retrieval", "Approved disposable basket", "Reviewed item membership", "Reviewed exact name search", "Reviewed page transition", "Reviewed line arithmetic", "Reviewed price sort direction", "Declared field constraints", "Native radio group exclusion",
                   "Approved filter and restoration property", "Approved option retention",
                   "Declared numeric ordering", "Independent checkbox states",
                   "Declared control relationship", "Approved cross-page consistency",
                   "Reviewed local collection", "Reviewed catalog retrieval",
                   "Observed product grid", "Observed product detail", "Observed product search",
                   "Observed category count", "Observed empty search"] | None = None
    id: str = Field(pattern=ID)
    title: str = Field(min_length=1, max_length=180)
    approved: bool = False
    authentication: bool = False
    steps: list[Step] = Field(min_length=1, max_length=40)
    setup_flow: str | None = Field(default=None, pattern=ID)
    frame: str | None = Field(default=None, min_length=1, max_length=500)
    isolated: bool = False
    backend_checks: list[str] = Field(default_factory=list, max_length=10)
    timeout_s: int = Field(default=90, ge=10, le=300)

    @model_validator(mode="after")
    def has_oracle(self):
        if not any(s.action.startswith("assert_") for s in self.steps):
            raise ValueError("Every flow needs an explicit assertion of its result")
        if self.authentication:
            submissions = [
                i for i, step in enumerate(self.steps) if step.action == "tap" and step.purpose == "test_form"
            ]
            if not submissions or not any(
                step.action in ("assert_screen", "assert_text", "assert_not_visible")
                for step in self.steps[submissions[-1] + 1 :]
            ):
                raise ValueError("Authentication needs a submission followed by explicit result evidence")
        return self


class NumberSource(Model):
    locator: Locator | None = None
    number: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def one_source(self):
        if (self.locator is None) == (self.number is None):
            raise ValueError("A number source needs exactly one locator or number")
        if self.number is not None:
            finite_decimal(self.number)
        return self


class Rule(Model):
    id: str = Field(pattern=ID)
    title: str = Field(min_length=1, max_length=180)
    setup_flow: str | None = Field(default=None, pattern=ID)
    actual: Locator
    variables: dict[str, NumberSource] = Field(min_length=1, max_length=12)
    expression: str = Field(min_length=1, max_length=300)
    tolerance: str = "0.01"

    @model_validator(mode="after")
    def safe_expression(self):
        if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,30}", k) for k in self.variables):
            raise ValueError("Invalid business-rule variable name")
        evaluate(self.expression, {k: Decimal(1) for k in self.variables}, validate_only=True)
        if not Decimal(0) <= finite_decimal(self.tolerance) <= Decimal(1):
            raise ValueError("Tolerance must be between zero and one")
        return self


class BackendCheck(Model):
    id: str = Field(pattern=ID)
    title: str = Field(min_length=1, max_length=180)
    kind: Literal["http", "sqlite"]
    setup_flow: str | None = Field(default=None, pattern=ID)
    url: str | None = Field(default=None, max_length=2000)
    token_ref: str | None = Field(default=None, pattern=SECRET_REF)
    status: int = Field(default=200, ge=100, le=599)
    json_pointer: str = Field(default="", max_length=500)
    database_ref: str | None = Field(default=None, pattern=r"^(?:QPILOT|BLOWAI)_DB_[A-Z0-9_]{1,80}$")
    query: str | None = Field(default=None, max_length=2000)
    parameters: list[Any] = Field(default_factory=list, max_length=30)
    expected: Any

    @model_validator(mode="after")
    def read_only(self):
        if isinstance(self.expected, (dict, list)) or any(isinstance(p, (dict, list)) for p in self.parameters):
            raise ValueError("Backend checks compare one scalar value")
        if self.kind == "http":
            if not self.url or self.database_ref or self.query:
                raise ValueError("HTTP checks need a URL and cannot contain SQL")
            check_target(self.url, resolve=False)
            if self.json_pointer and not self.json_pointer.startswith("/"):
                raise ValueError("JSON pointers must be empty or start with /")
        else:
            if not self.database_ref or not self.query or self.url or self.token_ref:
                raise ValueError("SQLite checks need a database_ref and a SELECT query")
            if not re.match(r"\s*SELECT\b", self.query, re.I) or ";" in self.query:
                raise ValueError("Only a single SELECT statement is allowed")
        return self


def origin(url):
    p = urlsplit(url)
    check_target(url, resolve=False)
    if p.username or p.password:
        raise ValueError("Approved origins cannot contain credentials, queries or fragments")
    return f"{p.scheme.lower()}://{p.hostname.lower()}:{p.port or (443 if p.scheme == 'https' else 80)}"


class Contract(Model):
    strict_web: bool = False
    advanced_web: bool = False
    generated_web: bool = False
    approved_web_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    version: Literal[1] = 1
    test_environment: bool = False
    allowed_origins: list[str] = Field(default_factory=list, max_length=20)
    flows: list[Flow] = Field(default_factory=list, max_length=100)
    rules: list[Rule] = Field(default_factory=list, max_length=40)
    checks: list[BackendCheck] = Field(default_factory=list, max_length=40)
    android_permissions: "PermissionPolicy | None" = None
    android_package: str | None = Field(default=None, pattern=r'^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$')
    # Made by Android test mode (a test build or a confirmed test website): its flows may use the test-mode rules,
    # and only while that run is in test mode again (qa_runtime checks the live control with the same rules).
    test_mode: bool = False
    overlay_choices: list[OverlayChoice] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def references(self):
        for flow in self.flows:
            reveals = [i for i, step in enumerate(flow.steps) if step.reveal_panel is not None]
            if reveals and (not self.advanced_web or flow.frame or flow.isolated
                            or any(not disclosure_assertion(flow.steps, i) or i >= property_start(flow.steps)
                                   for i in reveals)
                            or any(navigation_assertion(flow.steps, i) for i in range(reveals[0] + 1, len(flow.steps)))):
                raise ValueError("Review a complete, serial disclosure path before its same-document property")
        if not self.advanced_web and any(flow.basis for flow in self.flows):
            raise ValueError("Property sources require approved advanced flows")
        if self.advanced_web and self.generated_web:
            raise ValueError("Choose one approved execution mode")
        if self.strict_web:
            if not self.flows:
                raise ValueError("Strict verification needs approved flows")
            if self.generated_web or self.advanced_web or self.android_permissions or self.overlay_choices:
                raise ValueError("Strict text transitions require a standalone contract")
            if self.approved_web_ids is None:
                self.approved_web_ids = [flow.id for flow in self.flows]
        if (self.generated_web or self.advanced_web) and not self.approved_web_ids:
            raise ValueError("Generated scenarios require approval")
        if self.approved_web_ids is not None:
            if (self.approved_web_ids != [flow.id for flow in self.flows] or not self.test_environment
                    or self.rules or self.checks or self.android_package or self.test_mode or self.allowed_origins):
                raise ValueError("Strict web flows must match the approved IDs and test environment")
            for flow in self.flows:
                steps = flow.steps
                if self.generated_web or self.advanced_web:
                    allowed = {"tap", "fill", "select", "check", "uncheck", "assert_text", "assert_url",
                               "assert_visible", "assert_enabled", "assert_value", "assert_number",
                               "assert_count", "assert_checked", "assert_valid"}
                    if self.advanced_web:
                        allowed.update({"assert_range_rejected", "capture_title", "assert_title", "capture_text", "assert_same", "capture_number", "cart_add", "cart_update", "assert_membership", "assert_order", "assert_items"})
                    if (flow.basis or "").startswith("Reviewed table "):
                        if (not self.advanced_web or flow.frame or flow.isolated or
                                steps[-1].action != "assert_rows" or not steps[-1].locator or
                                not re.fullmatch(r"table(?:#[A-Za-z][\w-]{0,60})?:visible", steps[-1].locator.value) or
                                not re.fullmatch(r"disjoint|expanded|matches:\d{1,2}|difference:\d{1,2}:\d{1,2}:\d{1,2}|(?:ascending|descending):\d{1,2}",steps[-1].value or "") or
                                any(s.action=="assert_rows" for s in steps[:-1])):
                            raise ValueError("Invalid reviewed table outcome")
                        # Enforce the operation class before scheduling. The adapter then
                        # rebuilds the exact steps from the live table before dispatch.
                        rule = steps[-1].value.split(":")[0]
                        expected = {
                            "Reviewed table search": ({"matches"}, [["fill"], ["fill","tap"]]),
                            "Reviewed table pagination": ({"disjoint"}, [["tap"]]),
                            "Reviewed table size": ({"expanded"}, [["select"]]),
                            "Reviewed table filter": ({"matches"}, [["select"]]),
                            "Reviewed table order": ({"ascending","descending"}, [["tap"]]),
                            "Reviewed table difference": ({"difference"}, [[]]),
                        }[flow.basis]
                        actions = [s.action for s in steps if not s.action.startswith("assert_")]
                        if rule not in expected[0] or actions not in expected[1]:
                            raise ValueError("Action or assertion differs from the reviewed table relationship")
                        allowed.add("assert_rows")
                    if self.advanced_web:
                        allowed.update({"snapshot_collection", "assert_relation", "capture_identity", "assert_identity"})
                    if flow.basis == "Reviewed local collection":
                        shape = [s.action for s in steps]
                        if (not self.advanced_web or not flow.workflow or flow.setup_flow or flow.authentication
                                or any(s.purpose != "navigation" or s.reference for s in steps)
                                or shape not in (["snapshot_collection", "tap", "snapshot_collection", "assert_relation"],
                                                 ["snapshot_collection", "fill", "tap", "assert_rows", "reset_collection",
                                                  "assert_value", "snapshot_collection", "assert_relation"])):
                            raise ValueError("Invalid reviewed local collection steps")
                        if "assert_rows" in shape and (
                            not re.fullmatch(r"visible_matches:\d{1,2}", steps[3].value or "")
                            or steps[0].value != "entry" or steps[6].value != "restored"
                            or steps[7].relation != "restored" or steps[7].operands != ["entry", "restored"]
                            or steps[1].locator != steps[5].locator or steps[5].value != ""
                            or not steps[0].locator == steps[3].locator == steps[6].locator == steps[7].locator
                        ):
                            raise ValueError("An exact observed filter column and restored collection are required")
                        allowed.update({"assert_rows", "reset_collection"})
                    if flow.basis == "Declared document destination":
                        if (not self.advanced_web or len(steps) != 3
                                or steps[0].action != "assert_visible" or steps[0].value != "true"
                                or steps[0].locator != steps[1].locator
                                or not navigation_assertion(steps, 1) or "?" not in steps[-1].value):
                            raise ValueError("Expected a visible link and declared document route")
                    if flow.basis in ("Reviewed GET retrieval", "Reviewed catalog retrieval"):
                        catalog = flow.basis == "Reviewed catalog retrieval"
                        if (not self.advanced_web or len(steps) != 7
                                or steps[0].action not in (("assert_record",) if catalog else ("assert_title", "assert_text"))
                                or steps[0] != steps[-1] or steps[0].value != steps[2].value
                                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 -]{2,64}", steps[2].value or "")
                                or [s.action for s in steps[1:6]] != ["assert_value","fill","assert_valid","tap","assert_url"]
                                or not (catalog_destination if catalog else retrieval_destination)(
                                    steps[5].value, steps[2].value)
                                or steps[1].value != "" or steps[3].value != "true"
                                or not steps[2].locator or not steps[4].locator
                                or not re.fullmatch(r"#[a-zA-Z][a-zA-Z0-9_-]{0,60}", steps[2].locator.value)
                                or not steps[1].locator == steps[2].locator == steps[3].locator
                                or (not catalog and steps[4].locator.value !=
                                    f"form:has({steps[2].locator.value}) button[type=submit]")
                                or (catalog and (flow.frame or flow.isolated or flow.workflow
                                    or not steps[0].locator or not public_route_path(steps[0].locator.item_path)
                                    or not re.fullmatch(r"#[a-zA-Z][a-zA-Z0-9_-]{0,60}", steps[4].locator.value)))
                                or steps[4].purpose != "test_form"):
                            raise ValueError("GET retrieval requires an approved known record, query and destination")
                        if catalog:
                            allowed.add("assert_record")
                    variables, texts = {}, set()
                    for index, step in enumerate(steps):
                        if step.action in ("capture_number", "capture_text", "capture_title"):
                            if not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", step.value or "") or step.value in variables or step.value in texts:
                                raise ValueError("Choose a unique typed reference name")
                            if step.action in ("capture_text", "capture_title"):
                                texts.add(step.value)
                            else:
                                variables[step.value] = Decimal(1)
                        elif step.action == "assert_same" and step.value not in texts:
                            raise ValueError("Reference a previous display text capture")
                        elif step.action == "assert_number":
                            evaluate(step.value or "", variables, validate_only=True)
                        elif step.action == "assert_count" and not re.fullmatch(r"[0-9]{1,6}", step.value or ""):
                            raise ValueError("Use a nonnegative item count")
                        elif step.action == "assert_range_rejected":
                            if not re.fullmatch(r"-?[0-9]{1,7}:-?[0-9]{1,6}:-?[0-9]{1,6}", step.value or ""):
                                raise ValueError("Range rejection requires attempted:min:max integers")
                            attempted, low, high = map(int, step.value.split(":"))
                            previous = steps[index - 1] if index else None
                            if (low >= high or attempted not in (low - 1, high + 1)
                                    or flow.basis != "Declared field constraints"
                                    or not previous or previous.action != "fill"
                                    or previous.locator != step.locator or previous.value != str(attempted)):
                                raise ValueError("Range rejection requires the preceding adjacent out-of-range fill")
                        elif step.action in ("assert_valid", "assert_visible") and step.value not in ("true", "false"):
                            raise ValueError("Specify true or false")
                        elif step.action == "cart_update" and (
                                flow.basis != "Approved disposable basket" or step.value not in ("0", "2")
                                or not step.locator or not step.locator.item_path
                                or sum(s.action == "cart_update" for s in steps) > 3):
                            raise ValueError("Only scoped quantity changes in disposable baskets")
                        elif step.action == "cart_add" and (flow.basis != "Approved disposable basket"
                                or not re.fullmatch(r"/(?:[\w-]+/)*(?:basket|cart)/add/[\w-]+/?", step.value or "")
                                or sum(s.action == "cart_add" for s in steps) > 2):
                            raise ValueError("Only a scoped disposable basket can receive up to two units")
                        elif step.action == "assert_membership" and (
                                flow.basis != "Reviewed item membership" or step.value not in ("mixed", "matching", "restored")
                                or membership_control(steps) is None):
                            raise ValueError("Membership requires a reviewed filter control")
                        elif step.action == "assert_order" and step.value not in ("ascending", "descending"):
                            raise ValueError("Specify ascending or descending order")
                        elif step.action == "assert_items" and not (step.value or "").strip():
                            raise ValueError("Specify the expected item name")
                    if flow.basis == "Observed product detail":
                        # Read-only listing-vs-detail check: one internal navigation tap, then two
                        # whole-page detail assertions (which carry no locator). Validate the exact
                        # shape here and skip the generic locator-bearing gate below.
                        shape = [s.action for s in steps]
                        if (not self.advanced_web or flow.workflow or flow.setup_flow or flow.authentication
                                or flow.backend_checks or not flow.approved
                                or shape != ["tap", "assert_detail_name", "assert_detail_price"]
                                or steps[0].purpose != "navigation" or not steps[0].locator
                                or steps[0].locator.strategy != "css"
                                or not re.fullmatch(r'a\[href="/[^"]+"\]', steps[0].locator.value)
                                or any(s.secret_ref or s.sensitive or s.reference or s.relation for s in steps)
                                or not steps[1].value or not steps[2].value):
                            raise ValueError("Invalid observed product detail steps")
                        continue
                    if flow.basis == "Observed product search":
                        # Read-only search-finds-item check: type a known product name into the
                        # search box, submit, and assert that product appears among the results.
                        # Size-independent (a search can return a single item), so no grid snapshot.
                        shape = [s.action for s in steps]
                        if (not self.advanced_web or not self.approved_web_ids or flow.workflow
                                or flow.setup_flow or flow.authentication or flow.backend_checks or not flow.approved
                                or shape != ["fill", "tap", "assert_query_filter"]
                                or steps[0].purpose != "navigation" or not steps[0].locator or steps[0].locator.strategy != "css"
                                or steps[1].purpose != "test_form" or not steps[1].locator or steps[1].locator.strategy != "css"
                                or any(s.secret_ref or s.sensitive or s.reference or s.relation for s in steps)
                                or not steps[0].value or steps[0].value != steps[2].value):
                            raise ValueError("Invalid observed product search steps")
                        continue
                    if flow.basis == "Observed empty search":
                        # Read-only no-match-search check: type a nonsense query, submit, and assert
                        # the results do not return the whole catalogue (whole-page, value = catalogue
                        # size). Same three-step read-only shape as the search-finds-item check.
                        shape = [s.action for s in steps]
                        if (not self.advanced_web or not self.approved_web_ids or flow.workflow
                                or flow.setup_flow or flow.authentication or flow.backend_checks or not flow.approved
                                or shape != ["fill", "tap", "assert_empty_search"]
                                or steps[0].purpose != "navigation" or not steps[0].locator or steps[0].locator.strategy != "css"
                                or steps[1].purpose != "test_form" or not steps[1].locator or steps[1].locator.strategy != "css"
                                or any(s.secret_ref or s.sensitive or s.reference or s.relation for s in steps)
                                or not steps[0].value):
                            raise ValueError("Invalid observed empty search steps")
                        continue
                    if flow.basis == "Observed category count":
                        # Read-only count check: tap a category/brand, then assert the number of
                        # products shown matches the badge count (whole-page, no locator).
                        shape = [s.action for s in steps]
                        if (not self.advanced_web or flow.workflow or flow.setup_flow or flow.authentication
                                or flow.backend_checks or not flow.approved
                                or shape != ["tap", "assert_category_count"]
                                or steps[0].purpose != "navigation" or not steps[0].locator
                                or steps[0].locator.strategy != "css"
                                or not re.fullmatch(r'a\[href="/[^"]+"\]', steps[0].locator.value)
                                or any(s.secret_ref or s.sensitive or s.reference or s.relation for s in steps)
                                or not steps[1].value):
                            raise ValueError("Invalid observed category count steps")
                        continue
                    if (not flow.approved or flow.authentication or flow.setup_flow or flow.backend_checks
                            or not steps[-1].action.startswith("assert_")
                            or any(s.action not in allowed or (s.purpose != "navigation" and not (
                                       self.advanced_web and s.action == "tap" and s.purpose == "test_form"))
                                   or s.secret_ref
                                   or s.sensitive or not s.locator or s.locator.strategy != "css"
                                   or (s.action.startswith("assert_") and s.value is None and s.action != "assert_relation") for s in steps)):
                        raise ValueError("Review the permitted steps and specify a final assertion")
                    continue
                if (not flow.approved or flow.authentication or flow.setup_flow or flow.backend_checks
                        or len(steps) < 3 or steps[-2].action != "tap" or steps[-1].action != "assert_text"
                        or any(s.action != "assert_text" for s in steps[:-2])
                        or any(s.purpose != "navigation" or s.sensitive or s.secret_ref or not s.locator
                               or s.locator.strategy != "css" for s in steps)
                        or not any(s.locator == steps[-1].locator and s.value != steps[-1].value
                                   for s in steps[:-2])):
                    raise ValueError("Supply approved exact text preconditions, a navigation tap and a changed text outcome")

        if not (self.generated_web or self.advanced_web) and any(
                s.action in {"capture_title", "assert_title", "capture_text", "assert_same", "capture_number", "cart_add", "cart_update", "assert_membership", "assert_order", "assert_items", "assert_record", "reset_collection", "check", "uncheck", "assert_value", "assert_valid", "assert_range_rejected", "assert_url", "assert_number", "assert_count"}
                for f in self.flows for s in f.steps):
            raise ValueError("Operation requires a reviewed web objective")
        if self.test_mode and not self.test_environment:
            raise ValueError("Test-mode flows belong to an approved test environment")
        origins = {origin(url) for url in self.allowed_origins}
        for flow in self.flows:
            for step in flow.steps:
                if step.action == "open" and origins and origin(step.value) not in origins:
                    raise ValueError("Every page a flow opens must be inside its approved origins")
        if any(is_metadata_host(urlsplit(u).hostname, resolve=False) for u in self.allowed_origins):
            raise ValueError("Metadata services are never approved targets")
        ids = [x.id for x in [*self.flows, *self.rules, *self.checks]]
        if len(ids) != len(set(ids)):
            raise ValueError("Flow, rule and backend-check IDs must be unique")
        flow_ids = {f.id for f in self.flows}
        checks = {check.id: check for check in self.checks}
        attached = set()
        for flow in self.flows:
            for identifier in flow.backend_checks:
                if identifier not in checks or checks[identifier].setup_flow:
                    raise ValueError("Attached backend checks must exist and cannot have a setup_flow")
                if identifier in attached:
                    raise ValueError("A backend check can attach to only one workflow")
                attached.add(identifier)
        for item in [*self.flows, *self.rules, *self.checks]:
            if item.setup_flow and item.setup_flow not in flow_ids:
                raise ValueError("Unknown setup_flow")
        by_id = {f.id: f for f in self.flows}
        for flow in self.flows:
            visited, cursor, budget = set(), flow, 0
            while cursor:
                if cursor.id in visited:
                    raise ValueError('Setup flows cannot contain a cycle')
                visited.add(cursor.id)
                budget += cursor.timeout_s
                if len(visited) > 5 or budget > 600:
                    raise ValueError('Setup chains are limited to five flows and 600 seconds')
                cursor = by_id.get(cursor.setup_flow)
            if flow.workflow and (not self.advanced_web or not self.approved_web_ids or flow.isolated
                                  or flow.frame or not any(s.relation for s in flow.steps)
                                  or any(s.action not in {"tap", "fill", "select", "capture_text", "snapshot_collection",
                                                         "assert_relation", "assert_same"}
                                         and not (flow.basis == "Reviewed local collection"
                                                  and s.action in ("assert_rows", "assert_value", "reset_collection"))
                                         for s in flow.steps)
                                  or sum(s.action in ("tap", "fill", "select", "reset_collection")
                                         for s in flow.steps)>4):
                raise ValueError("Invalid bounded collection workflow")
            sort_target = None
            for step in flow.steps:
                if flow.workflow and step.action == "tap" and step.locator:
                    header = re.fullmatch(
                        r"table#[A-Za-z][\w-]{0,60}:visible th:nth-child\((\d{1,2})\) \[role=button\]\[aria-label\]",
                        step.locator.value)
                    if header:
                        sort_target = int(header[1])-1
                if flow.workflow and step.relation in ("ordered", "monotonic") and (
                        sort_target is None or step.sort_column != sort_target):
                    # Old plans can still be read for review. The evidence reader
                    # refuses to credit ordering without a bound sort column.
                    if step.sort_column is not None:
                        raise ValueError("Ordering assertion differs from the approved sort control")
            bindings = {}
            chain = []
            cursor = flow
            while cursor:
                chain.insert(0, cursor)
                cursor = by_id.get(cursor.setup_flow)
            for part in chain:
                for index, step in enumerate(part.steps):
                    if step.action == "capture_identity":
                        if (not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", step.value or "") or
                                index+2>=len(part.steps) or part.steps[index+1].locator != step.locator or
                                not navigation_assertion(part.steps,index+1) or "?" in part.steps[index+2].value):
                            raise ValueError("Identity capture requires the same approved public record link")
                    if step.action == "assert_identity":
                        if (bindings.get(step.value) != "identity" or not step.locator or
                                step.locator.value != 'link[rel="canonical"]'):
                            raise ValueError("Expected a captured record identity and a canonical detail witness")
                    if (step.reference or step.relation or step.action in
                            ("snapshot_collection", "capture_identity", "assert_identity")) and (
                            not self.advanced_web or not self.approved_web_ids):
                        raise ValueError("Typed workflow steps require approved advanced web execution")
                    if step.reference and bindings.get(step.reference) != "text":
                        raise ValueError("Unknown or incompatible text reference")
                    operand_type = ("paged" if step.relation == "complete" else
                                    "ordered" if step.relation in ("ordered", "monotonic") else "collection")
                    if any(bindings.get(ref) != operand_type for ref in step.operands):
                        raise ValueError("Unknown or incompatible collection reference")
                    types = {"capture_text": "text", "capture_title": "text",
                             "capture_number": "number", "snapshot_collection": "collection", "capture_identity": "identity"}
                    if step.action == "snapshot_collection" and (
                            not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", step.value or "") or
                            not re.fullmatch(r"(?:table(?:#[A-Za-z][\w-]{0,60})?|grid):visible", step.locator.value)):
                        raise ValueError("Invalid collection capture")
                    if step.action in types:
                        if step.value in bindings and self.advanced_web:
                            raise ValueError("Duplicate case variable")
                        bindings[step.value] = step.witness or types[step.action]
            permissions = {s.permission for s in flow.steps if s.permission} | {p for s in flow.steps for p in s.permissions or []}
            if permissions and flow.approved and self.test_environment and (self.android_permissions is None or not self.android_permissions.approved
                                or not permissions <= set(self.android_permissions.allowed)):
                raise ValueError('Permission tests require an approved emulator permission policy listing every requested permission')
        for check in self.checks:
            if check.kind == "http" and origin(check.url) not in origins:
                raise ValueError("Every API URL needs an explicitly approved origin")
        for flow in self.flows:
            if any(s.action == "context" and s.value == "webview" for s in flow.steps) and not origins:
                raise ValueError("WebView flows need explicitly approved origins")
        return self


def parse_contract(value=None):
    if isinstance(value, str):
        if len(value) > 64000:
            raise ValueError("The QA contract must be no larger than 64 KB")
        value = json.loads(value) if value.strip() else {}
    if isinstance(value, Contract):
        value = value.model_dump(mode="json")
    test_mode = isinstance(value, dict) and value.get("test_mode") is True
    try:
        return Contract.model_validate(value or {}, context={"test_mode": test_mode})
    except ValidationError as error:
        messages = [
            ".".join(map(str, e["loc"])) + ": " + e["msg"] for e in error.errors(include_input=False, include_url=False)
        ]
        raise ValueError("; ".join(messages)[:1000]) from None


def finite_decimal(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError("Expected a finite decimal number") from error
    if not number.is_finite() or abs(number) > Decimal("1e15"):
        raise ValueError("Expected a bounded finite decimal number")
    return number


def displayed_number(text):
    matches = re.findall(r"[-+]?\d[\d,]*(?:\.\d+)?", text)
    if len(matches) != 1:
        raise ValueError("A numeric locator must identify text containing exactly one number")
    return finite_decimal(matches[0].replace(",", ""))


def evaluate(expression, variables, validate_only=False):
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise ValueError("Invalid business expression") from None
    if len(list(ast.walk(tree))) > 60:
        raise ValueError("Business expression is too complex")

    def visit(node):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Name) and node.id in variables:
            return variables[node.id]
        if isinstance(node, ast.Constant) and type(node.value) in (int, float, str):
            return finite_decimal(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            left, right = visit(node.left), visit(node.right)
            if validate_only:
                return Decimal(1)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            return left / right
        raise ValueError("Only numbers, declared variables and + - * / are allowed")

    return finite_decimal(visit(tree))


def flow_chain(contract, flow_id):
    by_id = {flow.id: flow for flow in contract.flows}
    while flow_id:
        flow = by_id[flow_id]
        yield flow
        flow_id = flow.setup_flow


def contract_case_budget(contract, contract_id):
    if any(f.id == contract_id for f in contract.flows):
        return sum(f.timeout_s for f in flow_chain(contract, contract_id))
    item = next((i for i in [*contract.rules, *contract.checks] if i.id == contract_id), None)
    setup = sum(f.timeout_s for f in flow_chain(contract, item.setup_flow)) if item and item.setup_flow else 0
    return min(600, max(90, setup + 30))


def contract_cases(contract):
    result = []
    attached = {identifier for flow in contract.flows for identifier in flow.backend_checks}
    for kind, items in (("flow", contract.flows), ("rule", contract.rules), ("backend", contract.checks)):
        for item in items:
            if kind == "backend" and item.id in attached:
                continue  # the check runs after its UI workflow, without repeating a mutation
            approved = contract.test_environment and (kind != "flow" or item.approved)
            if getattr(item, "setup_flow", None):
                approved = approved and all(f.approved for f in flow_chain(contract, item.setup_flow))
            if kind == "flow":
                expected = "; ".join(step.action + (" = " + step.value if step.value is not None else "") for step in item.steps if step.action.startswith("assert_"))
                if item.backend_checks:
                    expected += "; backend checks: " + ", ".join(item.backend_checks)
            elif kind == "rule":
                expected = "Displayed number = " + item.expression + " (tolerance " + item.tolerance + ")"
            else:
                expected = ("HTTP " + str(item.status) + " " + item.json_pointer if item.kind == "http" else "Read-only database scalar") + " = " + repr(item.expected)
            result.append(
                {
                    "id": "contract_" + item.id,
                    "contract_id": item.id,
                    "title": item.title,
                    "kind": "contract",
                    "category": kind,
                    "type": "workflow",
                    "element_ids": [],
                    "expected": expected,
                    "requirement": "User-supplied QA contract",
                    "generation_source": "contract",
                    "blocked": not approved,
                    "automation_note": "Approve this flow and its test environment before execution."
                    if not approved
                    else "",
                    "functionality_status": "confirmed" if approved else "blocked",
                    "authentication": kind == "flow" and any(f.authentication for f in flow_chain(contract, item.id)),
                    "plan": [["assert_contract", [item.id]]] if approved else [],
                    # Explicit contracts are the business-outcome oracle (web + Android).
                    "verification": "business" if approved else "interaction",
                }
            )
    return result


def write_authorization_gap(*, environment: str, writes_ok: bool, allow_actions: list[str] | None = None,
                            action_class: str = "write") -> str:
    """Why a write / consequential workflow stays blocked — never auto-enabled by environment=test alone.

    Returns '' when the existing authorization settings already permit the action class on staging with writes_ok.
    """
    from .actions import permission_needed

    allow_actions = list(allow_actions or [])
    if environment != "staging" or not writes_ok:
        return (f"Write/business mutation blocked: missing {permission_needed(action_class)}. "
                "environment=test (or production) never enables writes by itself.")
    if action_class in ("delete", "logout", "password") and action_class not in allow_actions:
        return f"Write blocked: missing permission — {permission_needed(action_class)}"
    if action_class == "pay" and ("pay" not in allow_actions):
        return f"Write blocked: missing permission — {permission_needed('pay')}"
    return ""


def business_outcome_requires_oracle(case: dict, *, has_requirements: bool = False,
                                     has_contract: bool = False) -> str:
    """Empty when the case may claim a business outcome; otherwise the precise missing oracle/permission.

    Authorized read-only search/filter/pagination/sort cases that already assert defined outcomes are allowed.
    Unsubmitted form / input-only checks stay interaction. Writes need staging + writes_ok + unique data + cleanup
    elsewhere; this helper only names the missing outcome oracle.
    """
    from .assert_strength import verification_credit

    credit = verification_credit(case)
    if credit == "business":
        return ""
    if credit == "smoke":
        return "Smoke/page-load check only — not a business outcome"
    kind = case.get("kind") or case.get("journey") or ""
    if kind in ("form",) or case.get("journey") == "form":
        if has_requirements or has_contract:
            return ""
        return ("Unsubmitted form / input-only check: values may be retained, but Save/create/update/search "
                "persistence needs an explicit requirement or QA contract (and write authorization for sends)")
    if has_requirements or has_contract:
        return ""
    return "Business outcome needs an explicit requirement or QA contract"
