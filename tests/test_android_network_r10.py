"""R10: a network interruption on an Android phone, with a MOCKED adb and driver (no real device or emulator here).

Wi-Fi and mobile data are switched off with the app open, then on again: an app that crashes, closes, or still says
it is offline after the network is back is a finding; an app that says it is offline and recovers passes. The phone's
network is ALWAYS put back as it was - also when a step fails, and a network the owner had off stays off."""
import pytest

from backend.android_checks import Checks


class Phone:
    """adb shell + driver of a pretend phone: the network, the app in front, its screen, the crash log."""

    def __init__(self, app="good", wifi="1", data="1", inspect_fails=False):
        self.app, self.net = app, {"wifi": wifi == "1", "data": data == "1"}
        self.saved = {"wifi_on": wifi, "mobile_data": data}
        self.crash_log, self.calls, self.inspect_fails = "", [], inspect_fails
        self.current_package, self.offline_seen = "com.shop", False

    def online(self):
        return self.net["wifi"] or self.net["data"]

    def shell(self, *args, timeout=20):
        self.calls.append(" ".join(args))
        if args[:3] == ("settings", "get", "global"):
            return self.saved[args[3]] + "\n"
        if args[0] == "svc":
            self.net[args[1]] = args[2] == "enable"
            return ""
        if args[:2] == ("dumpsys", "connectivity"):
            return f"Active default network: {'100' if self.online() else 'none'}\n"
        if args[:2] == ("logcat", "-d"):
            return self.crash_log
        return ""

    # (the driver)
    def terminate_app(self, package):
        pass

    def activate_app(self, package):
        offline = not self.online()
        if offline:
            self.offline_seen = True
        if self.app == "crash" and offline:
            self.current_package = "com.android.launcher"
            self.crash_log += "FATAL EXCEPTION: main Process: com.shop, PID: 4242\n"
        else:
            self.current_package = "com.shop"

    def inspect(self):
        if self.inspect_fails and not self.online():
            raise RuntimeError("the screen could not be read")
        stuck = self.app == "stuck" and self.offline_seen
        says = (not self.online() or stuck) and self.app != "silent"
        return {"screen_name": "Home", "elements": [{"text": "You are offline. Check your connection" if says
                                                     else "Today's deals"}]}


class Session:
    def __init__(self):
        self.findings, self.tried = [], []


def _check(phone, tmp_path):
    session = Session()
    c = Checks(phone, {"package_name": "com.shop", "device_id": "emulator-5554"}, "adb", tmp_path, phone.inspect,
               session)
    c.shell = phone.shell
    c.sleep = lambda s: None
    return c, session


@pytest.mark.parametrize("app, finding, passed", [
    ("good", None, ["Without a network the app says so", "The app recovers after the network came back"]),
    ("silent", None, ["The app recovers after the network came back"]),
    ("crash", "The app crashed when the network was cut or came back", []),
    ("stuck", "After the network came back the app still says 'You are offline'",
     ["Without a network the app says so"])])
def test_cutting_and_restoring_the_network(tmp_path, app, finding, passed):
    phone = Phone(app)
    c, session = _check(phone, tmp_path)
    c.run_network()
    found = [f["finding"] for f in session.findings]
    assert (found == []) if finding is None else (finding in found), found
    c11 = ["The network went away while the app was starting", "The session is kept after the network came back"]
    assert [t["check"] for t in session.tried if t["outcome"] == "passed"] == c11 + passed
    assert phone.net == {"wifi": True, "data": True}  # (put back)
    assert {"svc wifi disable", "svc data disable", "svc wifi enable", "svc data enable"} <= set(phone.calls)
    if app == "crash":
        assert "The app closed when it was opened without a network" in found
    if app == "silent":
        assert any("showed no offline message" in t.get("detail", "") for t in session.tried)


def test_a_network_the_owner_had_off_stays_off_and_a_failing_step_still_restores(tmp_path):
    phone = Phone(data="0", inspect_fails=True)
    c, _session = _check(phone, tmp_path)
    with pytest.raises(RuntimeError):
        c.run_network()
    assert phone.net == {"wifi": True, "data": False}  # (Wi-Fi back on, mobile data off as it was)
    assert c.results["network"]["restored"] is True


def test_the_check_is_opt_in(tmp_path, monkeypatch):
    from backend.config import settings
    phone = Phone()
    c, _session = _check(phone, tmp_path)
    for name in ("run_device_only", "run_deep_links", "run_appearance", "run_performance"):
        monkeypatch.setattr(c, name, lambda *a: None)
    monkeypatch.setattr(settings, "android_network_check", False)
    assert "network" not in c.run_all([])
    assert not any(call.startswith("svc") for call in phone.calls)
    monkeypatch.setattr(settings, "android_network_check", True)
    assert c.run_all([])["network"]["reconnected"] is True
