"""Live Android screen for Studio: device resolution, rate limiting, booting states, access and memory warning."""
import subprocess

import pytest
from fastapi.testclient import TestClient

from backend import android_emulator as emu, android_live as live, server
from tests.test_android_api import HEADERS

PNG = b"\x89PNG\r\n\x1a\n" + b"frame"


class Running:
    def poll(self):
        return None


@pytest.fixture
def device(monkeypatch):
    state = {"calls": 0, "stdout": PNG, "code": 0}

    def run(command, **kwargs):
        assert command[1:] == ["-s", "emulator-5554", "exec-out", "screencap", "-p"]
        assert not kwargs.get("shell")
        state["calls"] += 1
        return subprocess.CompletedProcess(command, state["code"], state["stdout"], b"")

    monkeypatch.setattr(live, "_frames", {})
    monkeypatch.setattr(live, "_adb_path", lambda: "adb")
    monkeypatch.setattr(live.subprocess, "run", run)
    monkeypatch.setattr(live, "_shrink", lambda png: (b"\xff\xd8jpeg", "image/jpeg"))
    monkeypatch.setattr(live, "_launches", {})
    return state


def test_device_names_are_validated_and_launching_emulators_resolve_later(device, monkeypatch):
    for bad in ("", "x; rm -rf /", "../emulator", "avd:../bad", "a" * 200):
        with pytest.raises(live.LiveUnavailable):
            live.resolve(bad)
    assert live.resolve("avd:demo") is None
    assert live.frame("avd:demo") == {"state": "starting"}
    monkeypatch.setitem(live._launches, "emulator-5554", {"process": Running(), "name": "demo"})
    assert live.resolve("avd:demo") == "emulator-5554"
    assert live.frame("avd:demo")["state"] == "live"


def test_frames_are_shared_between_viewers_within_the_interval(device):
    first = live.frame("emulator-5554")
    second = live.frame("emulator-5554")
    assert first["state"] == second["state"] == "live"
    assert first["image"] == b"\xff\xd8jpeg" and first["type"] == "image/jpeg"
    assert device["calls"] == 1


def test_booting_or_offline_device_reports_state_not_error(device):
    device["code"], device["stdout"] = 1, b"error: device offline"
    assert live.frame("emulator-5554") == {"state": "booting", "serial": "emulator-5554"}
    device["code"], device["stdout"] = 0, b"not a png"
    assert live.frame("emulator-5554")["state"] == "booting"


def test_capture_timeout_is_reported_as_busy(device, monkeypatch):
    def slow(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs.get("timeout"))

    monkeypatch.setattr(live.subprocess, "run", slow)
    assert live.frame("emulator-5554")["state"] == "busy"


def test_live_endpoint_serves_frames_and_states(device, monkeypatch):
    monkeypatch.setattr(server, "jobs", {})
    with TestClient(server.app, base_url="http://127.0.0.1:8000") as client:
        ok = client.get("/api/android/live", params={"device": "emulator-5554"})
        assert ok.status_code == 200 and ok.headers["content-type"] == "image/jpeg"
        assert ok.headers["cache-control"] == "no-store" and ok.headers["x-live-state"] == "live"
        assert ok.content == b"\xff\xd8jpeg"
        bad = client.get("/api/android/live", params={"device": "x;y"})
        assert bad.status_code == 400
        starting = client.get("/api/android/live", params={"device": "avd:demo"})
        assert starting.status_code == 204 and starting.headers["x-live-state"] == "starting"


def test_signed_in_studio_shows_only_the_callers_running_device(device, monkeypatch):
    monkeypatch.setattr(server, "_signed_in_reader", lambda *args, **kwargs: "alice")
    monkeypatch.setattr(server, "jobs", {1: {"target_type": "android", "status": "running", "live_device": "emulator-5554",
                                             "principal_id": "bob", "run": ""}})
    with TestClient(server.app, base_url="http://127.0.0.1:8000") as client:
        refused = client.get("/api/android/live", params={"device": "emulator-5554"}, headers=HEADERS)
        assert refused.status_code == 403 and device["calls"] == 0
        server.jobs[1]["principal_id"] = "alice"
        allowed = client.get("/api/android/live", params={"device": "emulator-5554"}, headers=HEADERS)
        assert allowed.status_code == 200


def test_memory_warning_only_when_memory_is_short(monkeypatch):
    monkeypatch.setattr(emu, "available_memory_mb", lambda: 900)
    assert "900 MB" in emu.memory_warning()
    monkeypatch.setattr(emu, "available_memory_mb", lambda: 6000)
    assert emu.memory_warning() == ""
    monkeypatch.setattr(emu, "available_memory_mb", lambda: None)
    assert emu.memory_warning() == ""


def test_low_memory_launch_reports_the_warning_without_blocking(monkeypatch, tmp_path):
    state = {"devices": []}

    def launch(sdk, name, serial):
        emu._launches[serial] = {"process": Running(), "name": name}
        state["devices"] = [{"device_id": serial, "status": "device"}]
        return Running()

    monkeypatch.setattr(emu, "_launches", {})
    monkeypatch.setattr(emu, "_sdk_path", lambda: str(tmp_path))
    monkeypatch.setattr(emu, "_adb_path", lambda: "adb")
    monkeypatch.setattr(emu, "list_emulators", lambda sdk: [{"name": "demo", "device_id": "avd:demo"}])
    monkeypatch.setattr(emu, "connected_avd_name", lambda adb, serial: "demo")
    monkeypatch.setattr(emu, "_devices", lambda adb: state["devices"])
    monkeypatch.setattr(emu, "_port_available", lambda port: True)
    monkeypatch.setattr(emu, "_run_cli", lambda *args: subprocess.CompletedProcess([], 0, "1", ""))
    monkeypatch.setattr(emu, "_launch", launch)
    monkeypatch.setattr(emu, "memory_warning", lambda: "Only about 900 MB of memory is free.")
    result = emu.ensure_device_ready("avd:demo")
    assert result["started"] and result["memory_warning"].startswith("Only about 900 MB")


def test_reading_reports_what_appeared_and_is_rate_limited(monkeypatch):
    from backend import android_live, perception

    clock = [100.0]
    monkeypatch.setattr(android_live.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(android_live, "frame", lambda device: {"state": "live", "serial": "emulator-5554",
                                                               "image": b"\xff\xd8\xff", "type": "image/jpeg"})
    screens = iter([["Inbox"], ["Inbox", "Buy milk"]])
    calls = []

    def fake_read(image):
        calls.append(image)
        return {"width": 10, "height": 20, "lines": [{"text": t, "confidence": 1, "box": [0, 0, .5, .1]}
                                                    for t in next(screens)]}

    monkeypatch.setattr(perception, "read_text", fake_read)
    android_live._reads.clear()
    first = android_live.read("emulator-5554")
    assert first["state"] == "live" and first["appeared"] == [] and first["lines"][0]["text"] == "Inbox"
    clock[0] += 0.5
    assert android_live.read("emulator-5554") is first and len(calls) == 1
    clock[0] += android_live.READ_INTERVAL_S
    second = android_live.read("emulator-5554")
    assert second["appeared"] == ["Buy milk"] and second["disappeared"] == []
    android_live._reads.clear()


def test_reading_waits_for_a_live_frame_and_reports_an_unavailable_reader(monkeypatch):
    from backend import android_live, perception

    monkeypatch.setattr(android_live, "frame", lambda device: {"state": "booting", "serial": "emulator-5554"})
    assert android_live.read("emulator-5554") == {"state": "booting"}
    monkeypatch.setattr(android_live, "frame", lambda device: {"state": "live", "serial": "emulator-5556",
                                                               "image": b"x", "type": "image/png"})

    def unavailable(image):
        raise perception.PerceptionUnavailable("needs macOS")

    monkeypatch.setattr(perception, "read_text", unavailable)
    android_live._reads.clear()
    assert android_live.read("emulator-5556") == {"state": "unavailable", "detail": "needs macOS"}
