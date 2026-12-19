"""Trusted execution of approved application contracts; shared by browser and Android adapters."""

import inspect
import json
import os
import re
import time
from pathlib import Path

from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException, WebDriverException

from .qa_contracts import (
    contract_case_budget,
    displayed_number,
    disclosure_assertion,
    evaluate,
    finite_decimal,
    origin,
    parse_contract,
    protected,
    property_start,
)
from .qa_oracles import check_http, check_sqlite
from .safety import redact


def _text_selector(text: str) -> str:
    """A UiSelector for a control's visible text that ignores spaces before and after it - used only when the exact
    text finds nothing (CartNShop's checkbox reads 'I Agree To The Terms & Condition ' on one screen and without the
    space on the next: the exact match called the check 'not repeatable'). The words still match exactly."""
    core = str(text or "").strip()
    if not core or "\\E" in core:
        return "new UiSelector().text(" + json.dumps(text) + ")"
    return "new UiSelector().textMatches(" + json.dumps("^\\s*\\Q" + core + "\\E\\s*$") + ")"


def assertion_phase(steps, index, *, destination_aware=False):
    """Index is one-based. Local prerequisites stay prerequisites after navigation."""
    start = property_start(steps) if destination_aware else 0
    if index <= start:
        # Each proved three-step setup transition has its own precondition
        # and postcondition, including subsequent same-document reveals.
        return "precondition" if (index - 1) % 3 == 0 else "postcondition"
    if (any(not s.action.startswith("assert_") for s in steps[index:])
            and all(s.action.startswith("assert_") for s in steps[start:index])):
        return "precondition"
    return "postcondition"

class ControlMissing(AssertionError):
    """An expected control could not be found at all (hidden by the keyboard, scrolled away, or really gone). Kept
    apart from a control that was found with the wrong text or state: only the caller knows whether it is a finding."""


class ContractRuntime:
    def __init__(self, adapter, contract, private_inputs=None):
        self.adapter = adapter
        self.contract = parse_contract(contract)
        self.private = private_inputs or {"secrets": {}, "databases": {}}
        self.checks = 0
        self.evidence = []
        self.assertion = None
        self.steps = []
        self.sensitive = False
        self.authentication_verified = False
        from .android_events import Timeline
        stop = getattr(adapter, "stop_path", None)
        self.timeline = Timeline(stop.parent if stop else None, secrets=self.private["secrets"].values())
        self.rotated = False
        self.timeout_s = 90
        self.deadline = time.monotonic() + self.timeout_s

    def _budget(self):
        if time.monotonic() > self.deadline:
            raise TimeoutError(f"The approved flow exceeded its {self.timeout_s} second limit")
        self.adapter.guard()

    def _blocked(self, identity: str, navigation: bool = False) -> bool:
        """The live control is checked again: test-mode rules only for a test-mode contract on an adapter that is
        itself in test mode (Android test mode, re-confirmed for this run); otherwise the strict rule. A test-mode
        navigation tap (opening an app's own screen) skips only the device-feature words."""
        test_mode = self.contract.test_mode and getattr(self.adapter, "test_mode", False)
        native = getattr(self.adapter, "active", "native") != "webview" and not (test_mode and navigation)
        return bool(protected(identity, test_mode, native=native))

    def _find(self, locator, optional=False):
        # Simple adapters (and older ones) take only the locator: for them a missing control raises, which an
        # optional lookup turns into None.
        if not optional:
            return self.adapter.find(locator)
        if "optional" in inspect.signature(self.adapter.find).parameters:
            return self.adapter.find(locator, optional=True)
        try:
            return self.adapter.find(locator)
        except NoSuchElementException:
            return None

    def _flow(self, flow_id):
        flow = next(f for f in self.contract.flows if f.id == flow_id)
        if not self.contract.test_environment or not flow.approved:
            raise ValueError("This flow and its test environment must be approved")
        if flow.setup_flow:
            self._flow(flow.setup_flow)
        table = self.contract.advanced_web and (flow.basis or "").startswith("Reviewed table ")
        if table:
            self.adapter.bind_table(flow)
        if flow.workflow:
            self.adapter.bind_collection_workflow(flow)
        from .qa_values import Captured, collection_relation, fingerprint
        from .qa_contracts import facet_order_control
        facet = facet_order_control(flow.steps) if flow.basis == "Reviewed item membership" else None
        texts = self.case_texts
        inputs = []
        facet_before_order = None
        for index, step in enumerate(flow.steps, 1):
            with self.timeline.action(step.model_dump(), index, flow.id):
                reviewed_operation = None
                if step.reference:
                    captured_input = self.case_values[step.reference]
                    inputs.append(dict(step=f"{flow.id}:{index}", variable=step.reference,
                                       source=captured_input.source, locator=captured_input.locator,
                                       digest=fingerprint(captured_input.value)))
                    step = step.model_copy(update={"value": captured_input.value})
                self._budget()
                if isinstance(self.adapter, AndroidContractAdapter):
                    self.adapter.permissions.before_step(step.action)
                if step.action in {'permission_state', 'handle_permission', 'assert_permission'}:
                    if not isinstance(self.adapter, AndroidContractAdapter):
                        raise ValueError('Android permission steps require native emulator testing')
                    if step.action == 'permission_state':
                        self.adapter.permissions.set_state(step.permission, step.value)
                    elif step.action == 'handle_permission':
                        self.evidence.append({'contract_id': flow.id, 'kind': 'permission_prompt',
                                              **self.adapter.permissions.handle(step.permission, step.value)})
                        self.checks += 1
                    else:
                        self.adapter.permissions.assert_state(step.permission, step.value)
                        self.checks += 1
                elif step.action == 'relaunch':
                    if not isinstance(self.adapter, AndroidContractAdapter):
                        raise ValueError('App relaunch steps require native Android testing')
                    self.adapter.relaunch()
                elif step.action == "context":
                    self.adapter.context(step.value)
                elif step.action == "open":
                    opener = getattr(self.adapter, "open", None)
                    if opener is None:
                        raise ValueError("Open steps need a browser (Android Chrome or a website run)")
                    opener(step.value)
                elif step.action == "assert_alert":
                    reader = getattr(self.adapter, "alert_text", None)
                    if reader is None:
                        raise ValueError("Browser-message checks need Android Chrome")
                    shown = reader(min(8.0, max(0.0, self.deadline - time.monotonic())))
                    assert shown is not None, f"Expected the browser message {step.value!r}; no message appeared."
                    assert shown.strip() == step.value.strip(), f"Expected the browser message {step.value!r}; found {shown[:200]!r}."
                    self.checks += 1
                elif step.action == "assert_toast":
                    if not isinstance(self.adapter, AndroidContractAdapter) or self.adapter.active != "native":
                        raise ValueError("Android Toast assertions require native Android testing")
                    self.adapter.assert_toast(step.value, min(2.5, max(0.0, self.deadline - time.monotonic())))
                    self.checks += 1
                elif step.action in ("back", "rotate", "background", "hide_keyboard", "network"):
                    device = getattr(self.adapter, "device_action", None)
                    if device is None:
                        raise ValueError("Back, rotate, background and hide_keyboard steps require Android testing")
                    if step.action == "rotate":
                        self.rotated = self.rotated or step.value != "portrait"
                    device(step.action, step.value)
                elif step.action == "assert_screen":
                    self.adapter.assert_screen(step.value)
                    self.checks += 1
                elif step.action == "assert_not_visible":
                    # A closing dialog or a list update can take a moment: wait (bounded) for it to go.
                    deadline = min(self.deadline, time.monotonic() + 5)
                    while self._find(step.locator, optional=True) and time.monotonic() < deadline:
                        self._budget()
                        time.sleep(.2)
                    assert not self._find(step.locator, optional=True), (
                        "The configured control should not be visible."
                    )
                    self.checks += 1
                else:
                    # A missing control is a failed visibility/state assertion; an ambiguous locator
                    # remains an automation error. Keeping these separate prevents locator problems
                    # from being reported as app defects, while making missing UI real test evidence.
                    if (self.contract.generated_web or self.contract.advanced_web) and step.action in (
                            "fill", "check", "uncheck", "select", "tap", "reset_collection"):
                        action = "search" if step.purpose == "test_form" else step.action
                        if flow.workflow:
                            reviewed_operation = self.adapter.validate_workflow_control(step)
                        if table:
                            self.adapter.bind_table(flow, filled=step.purpose=="test_form")
                            if step.purpose!="test_form":
                                self.adapter.validate_control(self._find(step.locator), action)
                        elif (step.action == "select" and self.contract.advanced_web and
                                (flow.basis in ("Reviewed price sort direction", "Declared numeric ordering")
                                 or facet and facet[1] == step)):
                            self.adapter.validate_price_sort(self._find(step.locator), step.value)
                            if flow.basis == "Declared numeric ordering" or facet:
                                witness = next((future for future in flow.steps[index:]
                                                if future.action == "assert_order"), None)
                                if witness is not None:
                                    self.adapter.wait_for_order_witness(
                                        witness, timeout_s=min(14, max(0, self.deadline - time.monotonic())))
                                    if facet:
                                        facet_before_order = self.adapter.order_observation
                        elif reviewed_operation not in ("order", "local_reset"):
                            self.adapter.validate_control(self._find(step.locator), action)
                        if step.action not in ("tap", "reset_collection"):
                            self.adapter.reserve_action()
                    if step.action in ("capture_number", "capture_text", "capture_title"):
                        source = self._find(step.locator)
                        if self.adapter.input_sensitive(source):
                            raise ValueError("Only public display text can supply numeric references")
                        if step.action in ("capture_text", "capture_title"):
                            raw = source.get_attribute("title") if step.action == "capture_title" else self.adapter.text(source)
                            texts[step.value] = " ".join((raw or "").split())
                            if not texts[step.value]:
                                raise ValueError("Empty reference text")
                        else:
                            self.adapter.numbers[step.value] = displayed_number(self.adapter.text(source))
                        captured = texts[step.value] if step.action != "capture_number" else self.adapter.numbers[step.value]
                        self.case_values[step.value] = Captured(captured, f"{flow.id}:{index}", step.locator.value)
                        self.steps.append({"text": f"{flow.id}: step {index} {step.action}", "ok": True})
                        continue
                    if step.action == "capture_identity":
                        value = self.adapter.record_identity(step.locator)
                        if value is None:
                            raise ValueError("Ambiguous public record identity")
                        self.case_values[step.value] = Captured(value, f"{flow.id}:{index}", step.locator.value)
                        continue
                    if step.action == "snapshot_collection":
                        value = self.adapter.snapshot_collection(step.locator, witness=step.witness)
                        self.case_values[step.value] = Captured(value, f"{flow.id}:{index}", step.locator.value)
                        self.adapter.observe_state(f"{flow.id}:{index}")
                        continue
                    if self.contract.approved_web_ids and step.action.startswith("assert_"):
                        self.assertion = {
                            "case_id": "contract_" + flow.id, "assertion_id": f"{flow.id}:{index}",
                            "type": step.action, "expected": step.value, "actual": None,
                            "source": flow.basis or ("Explicit user instruction" if self.contract.generated_web else "Approved requirement"),
                            "state": assertion_phase(flow.steps, index, destination_aware=self.contract.advanced_web),
                            "timestamp_ns": time.time_ns(), "comparison": "unobserved",
                        }
                        if inputs:
                            self.assertion["runtime_inputs"] = list(inputs)
                        if step.action == "assert_number":
                            number = evaluate(step.value, self.adapter.numbers)
                            self.assertion.update(expected=format(number.normalize(), "f"), expression=step.value)
                        if step.action == "assert_detail_name":
                            self.assertion.update(expected=" ".join((step.value or "").split()))
                        if step.action == "assert_detail_price":
                            self.assertion.update(expected=format(displayed_number(step.value).normalize(), "f"), expression=step.value)
                        if step.action == "assert_query_filter":
                            self.assertion.update(expected="true", expression=step.value)
                        if step.action == "assert_empty_search":
                            self.assertion.update(expected="true", expression=step.value)
                        if step.action == "assert_range_rejected":
                            self.assertion.update(expected="rejected", expression=step.value)
                        if step.action == "assert_identity":
                            capture = self.case_values[step.value]
                            self.assertion.update(expected=capture.value, expression=step.value,
                                text_capture=dict(source=capture.source, locator=capture.locator,
                                                  variable=step.value, digest=fingerprint(capture.value)))
                        if step.action == "assert_same":
                            self.assertion.update(expected=texts[step.value], expression=step.value)
                            if flow.workflow or any(s.reference or s.relation or s.action=="assert_identity" for s in flow.steps):
                                capture = self.case_values[step.value]
                                self.assertion["text_capture"] = dict(source=capture.source, locator=capture.locator,
                                                                     variable=step.value, digest=fingerprint(capture.value))
                        if step.action == "assert_relation":
                            values = [self.case_values[key] for key in step.operands]
                            self.assertion.update(expected="true", expression=None, relation=step.relation,
                                                  provenance=[dict(source=v.source, locator=v.locator, variable=k, digest=fingerprint(v.value))
                                                              for k, v in zip(step.operands, values)],
                                                  collections=[v.value for v in values])
                        if step.action == "assert_rows" and flow.basis == "Reviewed local collection":
                            capture = self.case_values["entry"]
                            self.assertion["row_origin"] = dict(source=capture.source, locator=capture.locator,
                                                                variable="entry", digest=fingerprint(capture.value))
                        self.evidence.append(self.assertion)
                    if (self.contract.generated_web or self.contract.advanced_web) and step.action.startswith("assert_") and step.action != "assert_text":
                        deadline = min(self.deadline, time.monotonic() + 8)
                        while True:
                            self._budget()
                            if step.action == "assert_identity":
                                actual = self.adapter.record_identity(step.locator, canonical=True)
                            elif step.action == "assert_relation":
                                collections = self.assertion["collections"]
                                result = collection_relation(step.relation, collections)
                                if step.sort_column is not None:
                                    observed = collections if step.relation == "monotonic" else collections[-1:]
                                    if any((w.get("ordering") or [None])[0] != step.sort_column for w in observed):
                                        result = None
                                actual = None if result is None else str(result).lower()
                            else:
                                actual = self.adapter.observe_property(step)
                            self.assertion.update(actual=actual, timestamp_ns=time.time_ns())
                            if "text_capture" in self.assertion and actual is not None:
                                self.assertion["text_actual_digest"] = fingerprint(actual)
                            if facet and step.action in ("assert_membership","assert_order"):
                                self.assertion["facet_observation"] = (
                                    self.adapter.membership_observation if step.action == "assert_membership"
                                    else self.adapter.order_observation)
                                if step.action == "assert_order":
                                    self.assertion["facet_before_order"] = facet_before_order
                            if step.action == "assert_range_rejected":
                                self.assertion["range_observation"] = self.adapter.range_observation
                            if step.action == "assert_rows" and actual is not None:
                                self.assertion["rows_observation"] = self.adapter.rows_observation
                            if step.action == "assert_record" and actual is not None:
                                self.assertion["record_path"] = step.locator.item_path
                                self.assertion["resolution"] = getattr(self.adapter, "record_resolution", "approved_collection")
                            if actual == self.assertion["expected"]:
                                self.assertion["comparison"] = "passed"
                                if getattr(self.adapter, "model", None):
                                    self.adapter.observe_state(self.assertion["assertion_id"])
                                self.assertion = None
                                self.checks += 1
                                break
                            if time.monotonic() >= deadline:
                                if actual is not None:
                                    self.assertion["comparison"] = "mismatch"
                                raise AssertionError("Approved property did not hold")
                            time.sleep(.15)
                        self.steps.append({"text": f"{flow.id}: step {index} {step.action}", "ok": True})
                        continue
                    optional_assertion = step.action in ("assert_visible", "assert_text", "assert_enabled", "assert_checked")
                    element = self._find(step.locator, optional=optional_assertion)
                    if step.action == "cart_update":
                        self.adapter.update_local_unit(element, step.locator.item_path, step.value)
                    elif step.action == "cart_add":
                        self.adapter.add_local_unit(element, step.value)
                    elif step.action == 'request_permission':
                        if not isinstance(self.adapter, AndroidContractAdapter):
                            raise ValueError('Android permission requests require native emulator testing')
                        self.adapter.permissions.request(element, step.permission, self.adapter.identity(element), step.permissions)
                    elif step.action in ("swipe", "drag", "scroll_to"):
                        # A web page scrolls as a whole (its container is <html>, whose words are the whole page): only
                        # the control scrolled to is checked there, and again when it is tapped.
                        web_scroll = step.action == "scroll_to" and getattr(self.adapter, "active", "") == "webview"
                        identities = [] if web_scroll else [self.adapter.identity(element)]
                        if step.target:
                            identities.append(step.target.value)
                        target = self.adapter.find(step.target) if step.action == "drag" else None
                        if target is not None:
                            identities.append(self.adapter.identity(target))
                        if any(self._blocked(identity) for identity in identities):
                            raise ValueError("Blocked a gesture on an irreversible control")
                        if step.action == "swipe":
                            self.adapter.swipe(element, step.value)
                        elif step.action == "scroll_to":
                            attempts = self.adapter.scroll_to(element, step.target, step.value)
                            self.evidence.append({"contract_id":flow_id,"kind":"bounded_scroll","attempts":attempts})
                        else:
                            self.adapter.drag(element, target)
                    elif step.action == "long_press":
                        identity = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", self.adapter.identity(element)).replace("_", " ")
                        if self._blocked(identity):
                            raise ValueError("Blocked an irreversible live control")
                        if not hasattr(self.adapter, "long_press"):
                            raise ValueError("Long-press steps require native Android testing")
                        self.adapter.long_press(element)
                    elif step.action in ("tap", "reset_collection"):
                        identity = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", self.adapter.identity(element)).replace("_", " ")
                        reviewed_tokens = {"order": r"\bsort\b", "local_reset": r"\breset\b"}
                        guarded_identity = re.sub(reviewed_tokens[reviewed_operation], "", identity, flags=re.I) \
                            if reviewed_operation in reviewed_tokens else identity
                        if self._blocked(guarded_identity, navigation=step.purpose == "navigation"):
                            raise ValueError("Blocked an irreversible live control")
                        if step.action == "reset_collection" and reviewed_operation != "local_reset":
                            raise ValueError("Reset requires a reviewed local collection")
                        opens_login_screen = bool(
                            re.search(r"\b(open|go to)\s+(the\s+)?(login|log in|sign in)\s+(screen|page)\b", identity, re.I)
                        )
                        if (
                            step.purpose == "navigation"
                            and not opens_login_screen
                            and re.search(r"\b(login|log in|sign in|submit|register|save|create|add)\b", identity, re.I)
                        ):
                            raise ValueError("A form submission must be explicitly marked test_form")
                        assert self.adapter.enabled(element), "The configured action is disabled."
                        if isinstance(self.adapter, AndroidContractAdapter) and step.purpose != "navigation":
                            from .android_dynamic import data_change_blocked

                            locator = step.locator.model_dump() if hasattr(step.locator, "model_dump") else step.locator
                            write_blocked = data_change_blocked(
                                identity, test_build=bool(self.adapter.config.get("interaction_testing")),
                                locator=locator, contract=self.contract)
                            if write_blocked:
                                raise ValueError(write_blocked)
                        if isinstance(self.adapter, AndroidContractAdapter):
                            self.adapter.tap(element, refind=lambda locator=step.locator: self._find(locator))
                        else:
                            if self.contract.advanced_web:
                                panel = disclosure_assertion(flow.steps, index - 1)
                                if panel and index <= property_start(flow.steps):
                                    self.adapter.validate_disclosure(element, step.locator.value, panel)
                            if self.contract.advanced_web:
                                from .qa_contracts import navigation_assertion
                                destination = navigation_assertion(flow.steps, index - 1)
                                self.adapter.approved_destination = None
                                if table:
                                    self.adapter.bind_table(flow, filled=step.purpose=="test_form")
                                elif flow.basis in ("Reviewed GET retrieval", "Reviewed catalog retrieval"):
                                    self.adapter.validate_retrieval(flow, element, filled=True)
                                elif (flow.basis == "Reviewed page transition" and index < len(flow.steps)
                                      and flow.steps[index].action == "assert_url" and "?" in flow.steps[index].value):
                                    self.adapter.validate_isolated_navigation(element, flow.steps[index].value, numbered=True)
                                elif flow.isolated or destination:
                                    self.adapter.validate_isolated_navigation(element, destination)
                                    if index>=2 and flow.steps[index-2].action=="capture_identity":
                                        if fingerprint(self.adapter.approved_destination) != self.case_values[flow.steps[index-2].value].value:
                                            raise ValueError("Record link changed after identity capture")
                                        self.adapter.search_destination = self.adapter.approved_destination
                                        self.adapter.search_status = None
                                        self.adapter.search_response_url = None
                            self.adapter.tap(element)
                    elif step.action in ("check", "uncheck"):
                        element.set_checked(step.action == "check", timeout=5000)
                    elif step.action == "fill":
                        if flow.basis in ("Reviewed GET retrieval", "Reviewed catalog retrieval"):
                            self.adapter.validate_retrieval(flow, self._find(flow.steps[4].locator), filled=False)
                        self.sensitive = True  # Filled forms never enter screenshots or model input.
                        value = self.private["secrets"][step.secret_ref] if step.secret_ref else step.value
                        try:
                            self.adapter.fill(element, value)
                        except Exception as error:
                            if isinstance(self.adapter, AndroidContractAdapter):
                                from .android_runtime import device_unavailable

                                if device_unavailable(error):
                                    raise RuntimeError("Android device/session is unavailable during the input step.") from None
                            raise RuntimeError(f"The configured input step failed ({type(error).__name__}); entered values were omitted.") from None
                    elif step.action == "assert_text":
                        native_receipt = None
                        if isinstance(self.adapter, AndroidContractAdapter):
                            # A native assertion receipt contains comparison metadata,
                            # not arbitrary account data, field contents or screen text.
                            native_receipt = dict(kind="native_text_assertion", contract_id=flow.id,
                                                  assertion_id=f"{flow.id}:{index}", action="assert_text",
                                                  comparison="unobserved", observed=False,
                                                  timestamp_ns=time.time_ns())
                            self.evidence.append(native_receipt)
                        deadline = min(self.deadline, time.monotonic() + 8)
                        actual = ""
                        while True:
                            self._budget()
                            try:
                                if element is not None and self.adapter.input_sensitive(element):
                                    raise ValueError("Input contents cannot be asserted as report text")
                                actual = self.adapter.text(element) if element is not None else ""
                                if native_receipt is not None:
                                    native_receipt.update(observed=element is not None and actual is not None,
                                                          timestamp_ns=time.time_ns())
                                if self.assertion is not None:
                                    self.assertion.update(actual=actual if element is not None else None,
                                                          timestamp_ns=time.time_ns())
                                # (spaces around or doubled inside are not part of what a person reads: CartNShop's
                                # 'Terms & Condition ' made a check 'not repeatable')
                                if element is not None and (actual == step.value if self.contract.strict_web else
                                                            " ".join(str(actual).split()) == " ".join(str(step.value).split())):
                                    break
                            except StaleElementReferenceException:
                                pass
                            if time.monotonic() >= deadline:
                                if self.assertion is not None and element is not None:
                                    self.assertion["comparison"] = "mismatch"
                                if native_receipt is not None and native_receipt["observed"]:
                                    native_receipt["comparison"] = "mismatch"
                                detail = "control was not visible" if element is None else f"found {actual[:200]!r}"
                                raise AssertionError(f"Expected text {step.value!r}; {detail}.")
                            time.sleep(.15)
                            element = self._find(step.locator, optional=True)
                        if native_receipt is not None:
                            native_receipt["comparison"] = "passed"
                        if self.assertion is not None:
                            self.assertion["comparison"] = "passed"
                            if getattr(self.adapter, "model", None):
                                self.adapter.observe_state(self.assertion["assertion_id"])
                            self.assertion = None
                        self.checks += 1
                    elif step.action == "select":
                        if isinstance(self.adapter, AndroidContractAdapter) and self.adapter.active == 'native' and step.purpose != 'test_form':
                            raise ValueError('Native selection must be explicitly marked test_form')
                        self.adapter.select(element, step.value)
                        if not self.contract.approved_web_ids:
                            self.checks += 1
                    elif step.action == "assert_visible":
                        # A dialog fading in or a result arriving after a request: wait (bounded) for it to appear.
                        deadline = min(self.deadline, time.monotonic() + 5)
                        uncover = getattr(self.adapter, "uncover", None)
                        if element is None and uncover and uncover():  # the soft keyboard was covering it
                            element = self._find(step.locator, optional=True)
                        while element is None and time.monotonic() < deadline:
                            self._budget()
                            time.sleep(.2)
                            element = self._find(step.locator, optional=True)
                        if element is None:
                            raise ControlMissing("The configured control is not visible.")
                        assert self.adapter.visible(element), "The configured control is not visible."
                        self.checks += 1
                    elif step.action == "assert_enabled":
                        expected = (step.value or "true").lower() == "true"
                        assert element is not None and self.adapter.enabled(element) == expected, (
                            "Control enabled state does not match the configured expectation."
                        )
                        self.checks += 1
                    elif step.action == 'assert_checked':
                        expected = (step.value or 'true') == 'true'
                        deadline = min(self.deadline, time.monotonic() + 8)
                        while element is not None and self.adapter.checked(element) != expected and time.monotonic() < deadline:
                            time.sleep(.2)
                            element = self._find(step.locator, optional=True)
                        assert element is not None and self.adapter.checked(element) == expected, 'Control checked state does not match the expected result'
                        self.checks += 1
                self.steps.append({"text": f"{flow.id}: step {index} {step.action}", "ok": True})
        if flow.authentication:
            self.authentication_verified = True
        for identifier in flow.backend_checks:
            self._backend_check(next(check for check in self.contract.checks if check.id == identifier))

    def _backend_check(self, check):
        self._budget()
        with self.timeline.action({"action": "assert_backend"}, flow=check.id):
            record = (check_http(check, self.contract.allowed_origins, self.private["secrets"])
                      if check.kind == "http" else check_sqlite(check, self.private["databases"]))
            self.evidence.append({"contract_id": check.id, **record})
            self.checks += 1

    def execute(self, contract_id):
        if not self.contract.test_environment:
            raise ValueError("The configured test environment is not approved")
        self.case_values = {}
        self.case_texts = {}
        if hasattr(self.adapter, "numbers"):
            self.adapter.numbers.clear()
        self.timeout_s = contract_case_budget(self.contract, contract_id)
        self.deadline = time.monotonic() + self.timeout_s
        try:
            if any(f.id == contract_id for f in self.contract.flows):
                self._flow(contract_id)
            elif any(r.id == contract_id for r in self.contract.rules):
                rule = next(r for r in self.contract.rules if r.id == contract_id)
                if rule.setup_flow:
                    self._flow(rule.setup_flow)
                self._budget()
                variables = {
                    key: displayed_number(self.adapter.text(self.adapter.find(source.locator)))
                    if source.locator
                    else finite_decimal(source.number)
                    for key, source in rule.variables.items()
                }
                actual = displayed_number(self.adapter.text(self.adapter.find(rule.actual)))
                expected = evaluate(rule.expression, variables)
                self.evidence.append(
                    {
                        "contract_id": rule.id,
                        "kind": "business_rule",
                        "expected": str(expected),
                        "actual": str(actual),
                        "expression": rule.expression,
                    }
                )
                assert abs(actual - expected) <= finite_decimal(rule.tolerance), (
                    f"Business rule {rule.id}: expected {expected}, found {actual}."
                )
                self.checks += 1
            else:
                check = next(c for c in self.contract.checks if c.id == contract_id)
                if check.setup_flow:
                    self._flow(check.setup_flow)
                self._backend_check(check)
        except Exception as error:
            message = redact(str(error), list(self.private["secrets"].values()))
            if isinstance(error, AssertionError):
                # The kind of failure travels with it (ControlMissing vs. a wrong value); secrets are removed.
                raise type(error)(message) from None
            raise RuntimeError(message) from None
        finally:
            try:
                if self.rotated:
                    try:  # the next test must start in the normal orientation, even after a failure
                        self.adapter.device_action("rotate", "portrait")
                    except Exception:
                        pass
                if getattr(self.adapter, "offline", False):
                    try:  # the internet is ALWAYS switched on again, even when the check failed
                        self.adapter.device_action("network", "on")
                    except Exception:
                        pass
                if isinstance(self.adapter, AndroidContractAdapter):
                    restored = self.adapter.permissions.restore()
                    if restored:
                        self.evidence.append({'contract_id': contract_id, 'kind': 'permission_cleanup', 'restored': restored})
            finally:
                try:
                    self.adapter.context(getattr(self.adapter, "default_context", "native"))
                finally:
                    self.timeline.close()


def _user_stopped(stop_path) -> bool:
    """True when the user wrote a real stop file. A link is refused."""
    if not stop_path:
        return False
    from .android import AndroidEnvironmentError
    from .android_runtime import stop_file_note

    note = stop_file_note(stop_path)
    if "link" in note:
        raise AndroidEnvironmentError(note)
    return bool(note)


class AndroidContractAdapter:
    def __init__(self, driver, config, contract, stop_path=None):
        if getattr(contract, 'android_package', None) and contract.android_package != config.get('package_name'):
            raise ValueError('The test-flow package does not match the selected Android application')
        self.driver, self.config, self.contract = driver, config, contract
        self.stop_path = Path(stop_path) if stop_path else None
        self.active = "webview" if config.get("app_mode") == "web" else "native"
        self.default_context = self.active
        # A flow that switches contexts itself keeps that control (a CSS step in native UI is then an error, as
        # before). A flow without any context step - what Jira / AI flows look like - gets the context chosen per
        # step by its locator: CSS -> the app's own WebView, accessibility id / resource id / text / xpath -> native.
        steps = [st for fl in (getattr(contract, "flows", None) or []) for st in fl.steps]
        self.auto_context = bool(contract) and config.get("app_mode") != "web" and not any(
            st.action == "context" for st in steps)
        self.context_switches: list[dict] = []  # (evidence: every automatic switch, with why)
        from .android import interaction_blocker
        from .android_permissions import PermissionSession

        # Test-mode rules apply only while this run itself is in (allowed) test mode, never from the contract alone.
        self.test_mode = not interaction_blocker(config)
        self.permissions = PermissionSession(driver, config, getattr(contract, 'android_permissions', None), self.relaunch, self.stop_path)

    def guard(self):
        from .android import AndroidEnvironmentError

        if _user_stopped(self.stop_path):
            raise InterruptedError("The approved Android flow was stopped by the user")

        if self.config.get("app_mode") == "web":
            from .android_web import current_url, guard_url
            guard_url(current_url(self.driver), self.config)
            return

        previous = self.driver.current_context
        if previous != "NATIVE_APP":
            self.driver.switch_to.context("NATIVE_APP")
        actual_package = self.driver.current_package
        if actual_package != self.config["package_name"] and not self.permissions.allows_foreground(actual_package):
            # The keyboard, or (in test mode) a permission prompt that is declined, is not leaving the app
            from .android import bring_app_back
            actual_package = bring_app_back(self.driver, self.config) or self.config["package_name"]
        if actual_package != self.config["package_name"] and not self.permissions.allows_foreground(actual_package):
            raise AndroidEnvironmentError(f"The contract left the selected Android application ({actual_package} "
                                          "came to the front)")
        if previous != "NATIVE_APP":
            self.driver.switch_to.context(previous)
            self._origin()

    def uncover(self) -> bool:
        """Hide the soft keyboard when it is shown (it can cover a form's boxes): True when it was hidden."""
        if self.active != "native":
            return False
        try:
            if self.driver.is_keyboard_shown():
                self.driver.hide_keyboard()
                return True
        except Exception:
            return False
        return False

    def relaunch(self):
        if _user_stopped(self.stop_path):
            raise InterruptedError('The Android relaunch was stopped by the user')
        if self.active != 'native' or self.config.get('app_mode') == 'web':
            raise ValueError('App relaunch requires native Android testing')
        from .android import AndroidEnvironmentError, inspect_driver
        from .android_runtime import settled_screen

        package = self.config['package_name']
        from .android import restart_app

        restart_app(self.driver, package)
        deadline = time.monotonic() + 30
        while self.driver.current_package != package:
            if time.monotonic() >= deadline:
                raise AndroidEnvironmentError('The selected Android app did not return after relaunch')
            time.sleep(.25)
        settled_screen(lambda: inspect_driver(self.driver, self.config), timeout=max(1, deadline - time.monotonic()))

    def _origin(self):
        if origin(self.driver.current_url) not in {origin(u) for u in self.contract.allowed_origins}:
            raise ValueError("The WebView left the explicitly approved origins")

    def context(self, target):
        if self.config.get("app_mode") == "web":
            if target != "webview":
                raise ValueError("Android Chrome flows stay in browser context")
            self.guard()
            return
        if target == "native":
            self.driver.switch_to.context("NATIVE_APP")
            self.active = "native"
            return
        self.guard()
        expected = "WEBVIEW_" + self.config["package_name"]
        deadline = time.monotonic() + 10
        candidates = []
        while time.monotonic() < deadline:
            candidates = [c for c in self.driver.contexts if c == expected or c.startswith(expected + ":")]
            if candidates:
                break
            time.sleep(0.25)
        if len(candidates) != 1:
            raise RuntimeError(self._webview_limitation(candidates))
        self.driver.switch_to.context(candidates[0])
        self.active = "webview"
        self._origin()

    def _webview_limitation(self, candidates: list) -> str:
        """Why the app's WebView cannot be driven - the exact limitation, never a guess."""
        if len(candidates) > 1:
            return (f"Several WebViews of the app are open ({', '.join(candidates[:4])}); the step cannot tell which "
                    "one it means")
        try:
            self.driver.switch_to.context("NATIVE_APP")
            has_webview = "android.webkit.WebView" in (self.driver.page_source or "")
        except Exception:
            has_webview = False
        if has_webview:
            return ("The app shows a WebView, but it is not debuggable, so its web content cannot be inspected: the "
                    "test build must call WebView.setWebContentsDebuggingEnabled(true) (or be a debuggable build)")
        return "No WebView of the selected app is open on this screen (its content here is native UI)"

    def _auto_context(self, strategy: str) -> None:
        if not self.auto_context:
            return
        want = "webview" if strategy == "css" else "native"
        if want != self.active:
            self.context(want)
            self.context_switches.append({"to": want, "because": f"a {strategy} locator belongs to the {want} "
                                                                 "context", "at": time.time()})

    def find(self, locator, optional=False):
        self._auto_context(locator.strategy)
        self.guard()
        strategy = locator.strategy
        deadline = time.monotonic() + (0 if optional else 8)
        if self.active == "webview":
            if strategy != "css":
                raise ValueError(
                    "WebView and Android Chrome steps need CSS selectors. "
                    f"Got '{strategy}'; switch to native context for accessibility_id, "
                    "resource_id, text or xpath."
                )
            using, value = "css selector", locator.value
        else:
            if strategy == "css":
                raise ValueError(
                    "CSS selectors belong to WebView or Android Chrome contexts, not native UI. "
                    "Add a context step to webview first, or use accessibility_id, resource_id, text or xpath."
                )
            from appium.webdriver.common.appiumby import AppiumBy

            strategies = {
                "accessibility_id": AppiumBy.ACCESSIBILITY_ID,
                "resource_id": AppiumBy.ID,
                "text": AppiumBy.ANDROID_UIAUTOMATOR,
                "xpath": AppiumBy.XPATH,
            }
            if strategy not in strategies:
                raise ValueError(
                    f"Unsupported native locator strategy '{strategy}'. "
                    "Use accessibility_id, resource_id, text or xpath."
                )
            value = "new UiSelector().text(" + json.dumps(locator.value) + ")" if strategy == "text" else locator.value
            loose = _text_selector(locator.value) if strategy == "text" else ""
            using = strategies[strategy]
        while True:
            self.guard()
            if self.config.get("app_mode") == "web":
                from .android_web import alert_safe
                matches = alert_safe(self.driver, lambda: [e for e in self.driver.find_elements(using, value)
                                                           if e.is_displayed()])
            else:
                matches = [e for e in self.driver.find_elements(using, value) if e.is_displayed()]
                if not matches and strategy == "text" and loose:  # (the same words, a space more or less around)
                    matches = [e for e in self.driver.find_elements(using, loose) if e.is_displayed()]
            if not matches and self.active == "native":
                from .android import recover_system_ui
                if recover_system_ui(self.driver):
                    continue
            if matches or time.monotonic() >= deadline:
                break
            time.sleep(.2)
        if not matches and optional:
            return None
        if len(matches) != 1:
            raise NoSuchElementException("The contract locator must select exactly one visible control")
        return matches[0]

    def assert_screen(self, title):
        from .android import inspect_driver

        if self.config.get("app_mode") == "web":
            from .android_web import alert_safe
            # The new page may still be loading after a tap: wait (bounded) for its title.
            deadline = time.monotonic() + 8
            while True:
                self.guard()
                if alert_safe(self.driver, lambda: self.driver.title or "").casefold() == title.casefold():
                    return
                if time.monotonic() > deadline:
                    raise AssertionError("Expected browser title was not reached.")
                time.sleep(.2)
        if self.auto_context:
            self._auto_context("accessibility_id")  # (a screen title is a native check: back to native first)
        assert self.active == "native", "Screen-title assertions require the native context."
        deadline = time.monotonic() + 5
        while True:
            if inspect_driver(self.driver, self.config)["screen_name"].casefold() == title.casefold():
                return
            if time.monotonic() > deadline:
                raise AssertionError("Expected native screen " + title + " was not reached.")
            time.sleep(0.2)

    def assert_toast(self, expected, wait_s=2.5):
        """Read Android's live UI hierarchy for a short-lived Toast; element handles go stale too quickly."""
        if self.auto_context:
            self._auto_context("accessibility_id")
        if self.active != "native" or self.config.get("app_mode") == "web":
            raise ValueError("Android Toast assertions require native Android testing")
        from defusedxml import ElementTree

        deadline = time.monotonic() + max(0.0, min(float(wait_s), 3.0))
        while True:
            self.guard()
            source = self.driver.page_source
            try:
                root = ElementTree.fromstring(source)
            except (ElementTree.ParseError, ValueError):
                root = None
            if root is not None and any(
                (node.get("class") == "android.widget.Toast" or node.tag == "android.widget.Toast")
                and node.get("text") == expected
                and node.get("displayed", "true").casefold() != "false"
                for node in root.iter()
            ):
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(0.08)
        raise AssertionError(f"Expected Android validation message {expected!r} was not visible.")

    def identity(self, element):
        if self.active == "webview":
            # A button's words can be in its title or (for <input type=submit>) its value, a link's in its address.
            keys = ("id", "name", "aria-label", "type", "title", "href")
            words = [element.text or "", *[(element.get_attribute(k) or "") for k in keys]]
            if (element.get_attribute("type") or "").lower() in ("submit", "button", "reset", "image"):
                words.append(element.get_attribute("value") or "")
            return " ".join(words)
        keys = ("resource-id", "content-desc")
        return " ".join([element.text or "", *[(element.get_attribute(k) or "") for k in keys]])

    def input_sensitive(self, element):
        if self.active == "webview":
            return (element.get_property("tagName") or "").lower() in ("input", "textarea")
        return (
            str(element.get_attribute("password")).lower() == "true"
            or "edittext" in (element.get_attribute("class") or "").lower()
        )

    def tap(self, element, refind=None):
        from .android_dynamic import ActionRecovery, perform_tap

        if not hasattr(self, "recovery"):
            self.recovery = ActionRecovery(retries=int(self.config.get("dynamic_retries", 1) or 0))

        def click(found):
            if self.config.get("offline_record"):
                from .android_dynamic import require_offline_editor
                require_offline_editor(self.driver, self.config, True)
            if self.active == "webview":
                # Bring the control into view. Never click through a popup with a script.
                self.driver.execute_script(
                    "arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", found)
            found.click()

        def press_label(text):
            from .android import find_unique
            find_unique(self.driver, {"strategy": "text", "value": text}).click()

        run_dir = self.stop_path.parent if self.stop_path else None

        def shoot(name):
            if run_dir is None:
                return None
            from .android import capture_screenshot
            return capture_screenshot(self.driver, Path(run_dir), name, self.config.get("package_name"))

        try:
            perform_tap(
                element, click=click, refind=refind or (lambda: element), recovery=self.recovery,
                contract=getattr(self, "contract", None), run_dir=run_dir, press_label=press_label,
                inspect=self._live_screen, shoot=shoot,
            )
        except RuntimeError as error:
            raise ValueError(str(error)) from None
        time.sleep(0.2)

    def _live_screen(self):
        try:
            from .android import inspect_driver
            return inspect_driver(self.driver, self.config)
        except Exception as error:
            from .android_web import BotCheckBlocked
            if isinstance(error, BotCheckBlocked):
                raise
            return None

    def open(self, url):
        """Open a page of the approved website in Android Chrome (a user typing or following its address)."""
        if self.config.get("app_mode") != "web":
            raise ValueError("Open steps need Android Chrome")
        from .android_web import alert_safe, guard_url

        guard_url(url, self.config)
        alert_safe(self.driver, lambda: self.driver.get(url))
        self.guard()

    def alert_text(self, wait_s=8.0):
        """The browser message (JavaScript alert) shown after the last action, closed with OK; None if none came.
        A message that would confirm checkout, payment or an account deletion is dismissed instead."""
        if self.config.get("app_mode") != "web":
            raise ValueError("Browser-message checks need Android Chrome")
        from .android_web import take_alert

        return take_alert(self.driver, wait_s)

    def fill(self, element, value):
        if self.config.get("offline_record"):
            from .android_dynamic import require_offline_editor
            require_offline_editor(self.driver, self.config, True)
            if element.text and str(element.get_attribute("showing-hint")).lower() != "true":
                raise ValueError("Editor no longer blank")
        element.clear()
        # W3C sendKeys rejects an empty value on real UiAutomator2. Clearing is
        # the intended operation for a required-field/empty-input scenario.
        if value:
            element.send_keys(value)
        if self.active == "webview" and element.get_property("value") != value:
            raise AssertionError("The browser input did not retain the supplied value; contents omitted")
        if self.active == "native" and str(element.get_attribute("password")).lower() != "true":
            actual = element.text
            # Android accessibility can expose the placeholder as text after
            # clearing. Its showing-hint flag distinguishes that from retained input.
            if value == '':
                try:
                    showing_hint = element.get_attribute('showing-hint')
                except WebDriverException:
                    # UiAutomator2 omits this optional attribute on some Android versions.
                    # clear() succeeded, so a remaining placeholder is not entered text.
                    showing_hint = None
                if showing_hint is None or str(showing_hint).lower() == 'true':
                    actual = ''
            if actual != value:
                raise AssertionError("The input did not retain the supplied value; contents omitted")
        if self.active == "native" and self.driver.is_keyboard_shown():
            self.driver.hide_keyboard()

    def select(self, element, value):
        if self.active != "webview":
            from .android_forms import select_native
            return select_native(self, element, value)
        from selenium.webdriver.support.ui import Select
        options = Select(element)
        options.select_by_value(value)
        try:
            assert options.first_selected_option.get_attribute("value") == value, "Dropdown selection was not retained"
        except StaleElementReferenceException:
            time.sleep(.5)  # the website answered the choice with a new page (sort order, page size): it was taken

    def device_action(self, action, value=None):
        """Phone-level actions a manual tester uses: the system Back button, rotation, leaving and resuming the app."""
        if _user_stopped(self.stop_path):
            raise InterruptedError("The approved Android flow was stopped by the user")
        if action == "back":
            self.driver.back()
            time.sleep(.5)
        elif action == "rotate":
            self.driver.orientation = value.upper()
            time.sleep(1.2)  # the activity may be recreated; finds below wait for its controls
        elif action == "background":
            if self.config.get("app_mode") == "web":
                raise ValueError("Background/resume steps require a native Android app")
            self.driver.background_app(int(value))  # (older drivers return after bringing the app back)
            from .android import AndroidEnvironmentError
            package = self.config["package_name"]
            deadline = time.monotonic() + 3
            while self.driver.current_package != package and time.monotonic() < deadline:
                time.sleep(.25)
            if self.driver.current_package != package:
                # Newer drivers leave the phone on its home screen: a tester taps the app again (2026-11-23: two
                # 'comes back after leaving the app' checks failed on the home screen, not because of the app)
                self.driver.activate_app(package)
            deadline = time.monotonic() + 15
            while self.driver.current_package != package:
                if time.monotonic() >= deadline:
                    raise AndroidEnvironmentError("The app did not come back after being sent to the background")
                time.sleep(.25)
            time.sleep(.5)
        elif action == "network":
            if self.config.get("app_mode") == "web":
                raise ValueError("Network steps require a native Android app")
            on = value == "on"
            self.driver.execute_script("mobile: setConnectivity", {"wifi": on, "data": on})
            self.offline = not on
            time.sleep(2 if on else 1.5)  # (the app notices the change)
        elif action == "hide_keyboard":
            if self.active == "native" and self.driver.is_keyboard_shown():
                self.driver.hide_keyboard()
        else:
            raise ValueError("Unknown device action")
        self.guard()

    def long_press(self, element):
        if self.active != "native":
            raise ValueError("Long-press currently requires the native Android context")
        self.driver.execute_script("mobile: longClickGesture", {"elementId": element.id, "duration": 1000})
        time.sleep(.4)

    def swipe(self, element, direction):
        if self.active != "native":
            raise ValueError("Approved gestures currently require the native Android context")
        self.driver.execute_script("mobile: swipeGesture", {"elementId": element.id, "direction": direction, "percent": .7})
        time.sleep(.4)

    def drag(self, element, target):
        if self.active != "native":
            raise ValueError("Approved gestures currently require the native Android context")
        bounds = target.rect
        self.driver.execute_script("mobile: dragGesture", {"elementId": element.id,
            "endX": int(bounds["x"] + bounds["width"] / 2), "endY": int(bounds["y"] + bounds["height"] / 2), "speed": 700})
        time.sleep(.4)

    def scroll_to(self, container, target, direction):
        """Seek a declared target without scrolling outside its observed native container."""
        if self.active == "webview" and self.config.get("app_mode") == "web":
            # A web page scrolls as one: bring the recorded control below the screen edge into view, like a swipe.
            element = self.find(target)
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", element)
            time.sleep(.3)
            return 1
        if self.active != "native":
            raise ValueError("Scroll-to-target currently requires native Android testing")
        deadline = time.monotonic() + 45
        for attempt in range(9):
            self.guard()
            if self.find(target, optional=True) is not None:
                return attempt
            if attempt == 8 or time.monotonic() >= deadline:
                break
            bounds = container.rect
            if attempt % 2:
                area = {"left":int(bounds["x"] + bounds["width"]*.01),
                        "top":int(bounds["y"] + bounds["height"]*.03),
                        "width":max(1,int(bounds["width"]*.98)),
                        "height":max(1,int(bounds["height"]*.45))}
            else:
                area = {"elementId":container.id}
            self.driver.execute_script("mobile: swipeGesture", {**area,"direction":direction,"percent":.7,"speed":700})
            time.sleep(.3)
        raise NoSuchElementException("The declared scroll target was not reached within eight bounded gestures")

    @staticmethod
    def text(element):
        return element.text

    @staticmethod
    def enabled(element):
        return element.is_enabled()

    def checked(self, element):
        if self.active == "webview":
            # A web check box or radio button: its own selected state
            if (element.get_attribute("type") or "").lower() not in ("checkbox", "radio"):
                raise ValueError('Checked-state assertions require a checkbox, switch or radio control')
            return bool(element.is_selected())
        checkable = str(element.get_attribute('checkable')).lower() == 'true'
        kind = element.get_attribute('class') or ''
        if not checkable and not kind.endswith(('Switch', 'CheckBox', 'RadioButton', 'ToggleButton')):
            raise ValueError('Checked-state assertions require a checkbox, switch or radio control')
        return str(element.get_attribute('checked')).lower() == 'true'

    @staticmethod
    def visible(element):
        return element.is_displayed()


def private_inputs(run_dir):
    encoded = os.environ.get("ANDROID_CONTRACT_INPUTS", "")
    if encoded:
        return json.loads(encoded)
    path = Path(run_dir) / ".private" / "contract_inputs.json"
    from .finalization import folder_is_linked
    if folder_is_linked(path.parent) or path.is_symlink() or not path.is_file():
        return {"secrets": {}, "databases": {}}
    return json.loads(path.read_text(encoding="utf-8"))
