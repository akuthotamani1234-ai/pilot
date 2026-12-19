"""Doomsday branch: fixes so an Android run does not stop (or silently pass) at the first obstacle.

Each test pins one real-app failure found on 2026-12-18/19 (My Demo App, Google Clock, StackLab shoe store).
"""
from types import SimpleNamespace

import pytest

from backend import android, android_code, android_evidence


# --- OTP vs phone-number box (StackLab: "What's your mobile number? We'll send an OTP" was taken for a code screen) ---

def _box(**k):
    return {"input_capable": True, "visible": True, "locators": [{"strategy": "id", "value": "f"}], **k}


def test_phone_number_entry_is_not_mistaken_for_a_one_time_code_box():
    # The screen that COLLECTS the number the code will be sent to is not the screen that ASKS for the code.
    screen = {"screen_name": "Login", "elements": [
        {"text": "We'll send you a confirmation OTP on this number", "visible": True},
        _box(hint="Mobile number", resource_id="com.app:id/phone")]}
    assert android_code.code_field(screen) is None


def test_a_real_code_box_next_to_a_phone_label_is_still_found():
    screen = {"screen_name": "Verify", "elements": [
        {"text": "Enter the OTP sent to your mobile number", "visible": True},
        _box(hint="Enter OTP", resource_id="com.app:id/otp")]}
    assert android_code.code_field(screen) is not None


# --- Appium newCommandTimeout must outlast the wait for a person (StackLab: 180 s wait, 120 s timeout -> session lost) ---

def test_command_timeout_outlasts_the_wait_for_a_person():
    caps = android.build_capabilities({"app_mode": "installed", "device_id": "emulator-5554",
                                       "package_name": "com.app", "appium_url": "http://127.0.0.1:4723",
                                       "human_wait_s": 180})
    assert caps["appium:newCommandTimeout"] >= 180 + 60


def test_command_timeout_has_a_floor_without_a_human_wait():
    caps = android.build_capabilities({"app_mode": "installed", "device_id": "emulator-5554",
                                       "package_name": "com.app", "appium_url": "http://127.0.0.1:4723",
                                       "human_wait_s": 0})
    assert caps["appium:newCommandTimeout"] >= 120


# --- stop_app: a longer, real terminate timeout (Google Clock keeps a service running; 500 ms "still running" = false error) ---

class _StopDriver:
    def __init__(self, script_result=None, raises=None):
        self.calls = []
        self._script_result = script_result
        self._raises = raises

    def execute_script(self, name, args):
        self.calls.append((name, args))
        if self._raises:
            raise self._raises
        return self._script_result

    def terminate_app(self, package, timeout=None):
        self.calls.append(("terminate_app", package, timeout))
        return True


def test_stop_app_uses_mobile_terminate_with_a_generous_timeout():
    driver = _StopDriver(script_result=True)
    assert android.stop_app(driver, "com.app") is True
    assert driver.calls[0][0] == "mobile: terminateApp"
    assert driver.calls[0][1]["timeout"] >= 5000  # not Appium's 500 ms default


def test_stop_app_treats_a_not_running_app_as_stopped():
    # mobile: terminateApp returns False when the app was not running: it is stopped, so no fallback and no error.
    driver = _StopDriver(script_result=False)
    assert android.stop_app(driver, "com.app") is True
    assert [c[0] for c in driver.calls] == ["mobile: terminateApp"]


def test_stop_app_reports_still_running_without_raising():
    # A "still running" timeout from both paths: report not-confirmed-stopped; the caller re-activates (warm start).
    class StillRunning:
        def __init__(self):
            self.calls = []

        def execute_script(self, name, args):
            self.calls.append(name)
            raise RuntimeError("Could not terminate: still running after timeout")

        def terminate_app(self, package, timeout=None):
            self.calls.append("terminate_app")
            raise RuntimeError("still running")

    assert android.stop_app(StillRunning(), "com.app") is False


def test_stop_app_propagates_a_lost_device():
    driver = _StopDriver(raises=RuntimeError("invalid session id"))
    with pytest.raises(RuntimeError):
        android.stop_app(driver, "com.app")


# --- Crash monitor: every crash of this app, not only the first (My Demo App: products 7-24; StackLab: home 10/10) ---

def _logline(t, pid, level, tag, msg):
    return f"  {t:.3f}  {pid}  {pid}  {level} {tag}: {msg}"


def test_app_problems_reports_two_distinct_crashes_with_their_times():
    pkg = "com.saucelabs.mydemoapp.android"
    lines = [
        _logline(100.0, 111, "E", "AndroidRuntime", "FATAL EXCEPTION: main"),
        _logline(100.0, 111, "E", "AndroidRuntime", f"Process: {pkg}, PID: 111"),
        _logline(100.0, 111, "E", "AndroidRuntime",
                 "java.lang.ArrayIndexOutOfBoundsException: length=6; index=7"),
        _logline(100.0, 111, "E", "AndroidRuntime", "\tat com.saucelabs.ProductCatalogFragment.onBind(x:156)"),
        _logline(205.0, 222, "E", "AndroidRuntime", "FATAL EXCEPTION: main"),
        _logline(205.0, 222, "E", "AndroidRuntime", f"Process: {pkg}, PID: 222"),
        _logline(205.0, 222, "E", "AndroidRuntime", "java.lang.NullPointerException: backpack"),
        _logline(205.0, 222, "E", "AndroidRuntime", "\tat com.saucelabs.ProductCatalogFragment.onBind(x:156)"),
    ]
    problems = android_evidence.app_problems(lines, pkg)
    assert len(problems) == 2
    assert [round(p["device_time"]) for p in problems] == [100, 205]
    assert "ArrayIndexOutOfBounds" in problems[0]["summary"]
    assert "NullPointerException" in problems[1]["summary"]


def test_app_problems_ignores_another_apps_crash():
    lines = [
        _logline(100.0, 111, "E", "AndroidRuntime", "FATAL EXCEPTION: main"),
        _logline(100.0, 111, "E", "AndroidRuntime", "Process: com.other.app, PID: 111"),
        _logline(100.0, 111, "E", "AndroidRuntime", "java.lang.RuntimeException: boom"),
    ]
    assert android_evidence.app_problems(lines, "com.saucelabs.mydemoapp.android") == []


# --- signed_in account mode: the person's own sign-in is kept, never typed or created ---

def test_signed_in_account_mode_keeps_app_data_and_needs_an_installed_app():
    from backend.android_accounts import preserves_account

    assert preserves_account({"account_mode": "signed_in"})
    good = {"app_mode": "installed", "device_id": "emulator-5554", "package_name": "com.app",
            "appium_url": "http://127.0.0.1:4723", "account_mode": "signed_in"}
    caps = android.build_capabilities(good)
    assert caps["appium:noReset"] is True  # the hand-made sign-in is not wiped


def test_a_crash_while_exploring_forces_not_ready():
    from backend.agents.reporter import decide_verdict

    state = {
        "target_type": "mobile",
        "screens": [{"id": "s", "elements": []}],
        "test_cases": [{"id": "t1"}],
        "results": [{"id": "t1", "outcome": "passed"}],
        "exploration_crashes": [{"kind": "crash", "summary": "ArrayIndexOutOfBoundsException",
                                 "after_action": "Open product 7", "on_screen": "Catalog",
                                 "where": "ProductCatalogFragment:156"}],
    }
    verdict, reasons, gates = decide_verdict(state)
    assert verdict == "Not Ready"
    assert next(g for g in gates if g["id"] == "no_crash")["status"] == "fail"
    assert any("ArrayIndex" in r for r in reasons)
    state["exploration_crashes"] = []
    _, _, gates2 = decide_verdict(state)
    assert next(g for g in gates2 if g["id"] == "no_crash")["status"] == "pass"


def test_signed_in_account_mode_never_registers_an_account():
    session = SimpleNamespace(device=SimpleNamespace(config={"account_mode": "signed_in"}, stop_path=None),
                              account="unset", given_account="unset", account_setup=None, secrets={})
    from backend import android_accounts

    android_accounts.initialize(session)
    assert session.account is None and session.given_account is False
