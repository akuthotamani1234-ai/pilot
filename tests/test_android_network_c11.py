"""C11: more of a network interruption on Android - with a MOCKED adb and driver (simulated here: no emulator or
device in this environment; on a real run the result says 'emulator verified' or what adb reports).

  interrupted load   the network goes away while the app is starting: it must stay open
  session recovery   signed in before the cut, still signed in after the network came back
  offline action     a declared SAFE action tapped without a network: done once after reconnecting (passed), done
                     twice (duplicate submission), never done and never said (lost silently), or refused and said
  safety             a protected action is never tapped; an undeclared action is 'requires configuration'; the phone's
                     network is put back as it was every time"""
import json

import pytest

from backend.android_checks import Checks, count_text, login_screen, parse_network_action
from tests.test_android_network_r10 import Phone, Session


class AppPhone(Phone):
    """The R10 pretend phone plus: sign-in state, an app that closes when the network goes while it starts, and a
    'Add to cart' action whose result ('Added to cart') is shown once per submission."""

    def __init__(self, behaviour="good", device="emulator-5554", qemu="1", **kw):
        super().__init__("good", **kw)
        self.behaviour, self.device, self.qemu = behaviour, device, qemu
        self.signed_in, self.notes, self.pending, self.tapped = True, 0, 0, []
        self.starting = False

    def shell(self, *args, timeout=20):
        if args[:2] == ("getprop", "ro.kernel.qemu"):
            return self.qemu + "\n"
        was_online = self.online()
        out = super().shell(*args, timeout=timeout)
        if args[0] == "svc" and not was_online and self.online() and self.pending:  # (back online: queue sent)
            self.notes += self.pending * (2 if self.behaviour == "duplicate" else 1)
            self.pending = 0
        if args[0] == "svc" and not self.online() and self.starting and self.behaviour == "load_crash":
            self.current_package = "com.android.launcher"
        if args[0] == "svc" and self.online() and self.behaviour == "signs_out" and self.offline_seen:
            self.signed_in = False
        return out

    def activate_app(self, package):
        super().activate_app(package)
        self.starting = True

    def terminate_app(self, package):
        self.starting = False

    def find_element(self, by, selector):
        phone = self

        class El:
            def click(self):
                phone.tapped.append(selector)
                if phone.behaviour in ("good", "duplicate"):
                    phone.pending += 1
                # ("lost": dropped; "refuses": dropped, but the screen says offline)
        if "Add to cart" not in selector:
            raise LookupError("no such element")
        return El()

    def inspect(self):
        if not self.signed_in:
            return {"elements": [{"type": "input", "text": ""}, {"text": "Sign in", "type": "button"},
                                 {"type": "input", "password": True, "text": ""}]}
        screen = super().inspect()
        if self.behaviour == "lost" and not self.online():
            screen = {"elements": [{"text": "Today's deals"}]}
        screen["elements"] = screen["elements"] + [{"text": "Added to cart"} for _ in range(self.notes)] + \
            [{"text": "Add to cart", "type": "button"}]
        return screen


def _check(phone, tmp_path, action=None):
    session = Session()
    config = {"package_name": "com.shop", "device_id": phone.device}
    if action is not None:
        config["network_action"] = json.dumps(action) if isinstance(action, dict) else action
    c = Checks(phone, config, "adb", tmp_path, phone.inspect, session)
    c.shell = phone.shell
    c.sleep = lambda s: None
    return c, session


SAVE = {"tap": "Add to cart", "result": "Added to cart"}


def _outcomes(session):
    return {t["check"]: t["outcome"] for t in session.tried}


def test_a_good_app_keeps_the_session_and_does_a_pending_action_once(tmp_path):
    phone = AppPhone("good")
    c, session = _check(phone, tmp_path, SAVE)
    c.run_network()
    net = c.results["network"]
    assert net["verification"] == "emulator verified" and net["interrupted_load"] is True and net["session_kept"]
    assert net["offline_action"] == {"action": "Add to cart", "tapped": True, "offline_said": "You are offline",
                                     "count": 1}
    got = _outcomes(session)
    assert got["'Add to cart' made without a network was done once after the network came back"] == "passed"
    assert got["The session is kept after the network came back"] == "passed"
    assert session.findings == []
    assert phone.net == {"wifi": True, "data": True} and phone.tapped == ['new UiSelector().text("Add to cart")']


@pytest.mark.parametrize("behaviour, finding", [
    ("duplicate", "Duplicate submission: 'Add to cart' made once without a network was done 2 times after the network "
                  "came back"),
    ("lost", "'Add to cart' made without a network was lost silently"),
    ("signs_out", "The user was signed out after the network came back (the session was not recovered)"),
    ("load_crash", "The app closed when the network went away while it was starting")])
def test_a_planted_defect_is_a_finding(tmp_path, behaviour, finding):
    phone = AppPhone(behaviour)
    c, session = _check(phone, tmp_path, SAVE)
    c.run_network()
    found = [f["finding"] for f in session.findings]
    assert finding in found, found
    assert phone.net == {"wifi": True, "data": True}  # (always put back)


def test_an_action_refused_offline_and_said_is_not_a_finding(tmp_path):
    phone = AppPhone("refuses")
    c, session = _check(phone, tmp_path, SAVE)
    c.run_network()
    assert _outcomes(session)["'Add to cart' without a network was refused and the app said so"] == "passed"
    assert not [f for f in session.findings if "Add to cart" in f["finding"]]


def test_a_protected_or_undeclared_action_is_never_tapped(tmp_path):
    for action, outcome in (({"tap": "Delete account", "result": "Deleted"}, "blocked"),
                            ({"tap": "Save note", "result": "Note saved"}, "blocked"),  # (a write, not allowed here)
                            ({"tap": "Pay now", "result": "Paid"}, "blocked"),
                            (None, "requires configuration"), ('{"tap": 1}', "requires configuration")):
        phone = AppPhone("good")
        c, session = _check(phone, tmp_path, action)
        c.run_network()
        notes = [t for t in session.tried if t["check"].startswith("An action made without a network")]
        assert [t["outcome"] for t in notes] == [outcome], (action, notes)
        assert phone.tapped == [] and phone.net == {"wifi": True, "data": True}


def test_how_the_result_was_verified_is_said_never_assumed(tmp_path):
    c, _ = _check(AppPhone(device="R5CT1234", qemu="0"), tmp_path)
    assert c._verification() == "real-device verified (adb reports a physical device)"
    c, _ = _check(AppPhone(device="192.168.1.20:5555", qemu="1"), tmp_path)
    assert c._verification() == "emulator verified"
    c, _ = _check(AppPhone(device="", qemu=""), tmp_path)
    assert c._verification() == "not verified"


def test_helpers_read_screens_and_settings_strictly():
    assert login_screen({"elements": [{"type": "input", "password": True}]})
    assert login_screen({"elements": [{"type": "input"}, {"text": "Log in"}]})
    assert not login_screen({"elements": [{"text": "Log in to see deals"}]})  # (a text alone, no field)
    assert count_text({"elements": [{"text": "Added to cart"}, {"text": "added to cart!"}, {"text": "Saved"}]},
                      "Added to cart") == 2
    assert parse_network_action("") is None
    assert parse_network_action('{"tap": " Add to cart ", "result": "Added to cart"}') == SAVE
    for bad in ('{"tap": "x"}', '["x"]', '{"tap": "", "result": "y"}'):
        with pytest.raises(ValueError):
            parse_network_action(bad)


def test_ios_network_checks_are_established_as_unsupported_and_change_nothing():
    """C11 (iOS): what an iOS run can do is established, not forced - the Simulator shares the Mac's network and
    XCUITest has no network switch, so every scenario is 'unsupported - not verified' with the reason."""
    from backend import ios
    sim = ios.network_support(ios.IosConfig(bundle_id="com.shop.app"))
    assert sim["status"] == "unsupported" and sim["automated"] is False and sim["target"] == "the iOS Simulator"
    assert "shares the Mac's network" in sim["reason"] and "never done without the owner's explicit authorization" \
        in sim["reason"]
    assert set(sim["scenarios"].values()) == {"unsupported"} and len(sim["scenarios"]) == 10
    assert sim["verification"] == "unsupported - not verified"
    dev = ios.network_support(ios.IosConfig(bundle_id="com.shop.app", real_device=True, udid="0" * 25,
                                            xcode_org_id="TEAM123"))
    assert dev["target"] == "a real device" and "no command to switch an iOS device's network" in dev["reason"]
    assert not any("Safari" in a and "not Safari" not in a for a in sim["alternatives"])
