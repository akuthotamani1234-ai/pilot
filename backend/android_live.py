"""Live picture of the Android device under test, for Studio's Live Studio panel.

The frame is taken with ADB on this machine and served only to the local Studio page; it never leaves the
computer. Frames are rate limited per device so a slow emulator is not loaded by viewers, and a device that is
still booting simply reports its state instead of an error.
"""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from .android import _adb_path
from .android_emulator import AVD_NAME, _launches

MIN_INTERVAL_S = 0.9            # at most ~1 frame per second per device, shared by every viewer
CAPTURE_TIMEOUT_S = 6
MAX_SIDE = 1000                 # longest side in pixels: readable in the panel, far smaller than a raw PNG
SERIAL = re.compile(r"[A-Za-z0-9._:-]{1,120}\Z")
PNG = b"\x89PNG\r\n\x1a\n"

_frames: dict[str, tuple[float, bytes, str]] = {}
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


class LiveUnavailable(ValueError):
    """The request cannot name a device this Studio may show."""


def resolve(device: str) -> str | None:
    """Return the ADB serial for a device choice, or None while a selected emulator is still launching."""
    if not isinstance(device, str) or not device:
        raise LiveUnavailable("Select an Android device first.")
    if device.startswith("avd:"):
        name = device[4:]
        if not AVD_NAME.fullmatch(name):
            raise LiveUnavailable("Select a valid installed emulator.")
        return next((serial for serial, item in list(_launches.items())
                     if item.get("name") == name and item["process"].poll() is None), None)
    if not SERIAL.fullmatch(device):
        raise LiveUnavailable("Select a valid Android device.")
    return device


def _lock(serial: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(serial, threading.Lock())


def _shrink(png: bytes) -> tuple[bytes, str]:
    """Downscale to JPEG with macOS `sips` when available; otherwise keep the PNG unchanged."""
    sips = shutil.which("sips")
    if not sips:
        return png, "image/png"
    with tempfile.TemporaryDirectory(prefix="qpilot-live-") as folder:
        source, target = os.path.join(folder, "s.png"), os.path.join(folder, "s.jpg")
        with open(source, "wb") as stream:
            stream.write(png)
        try:
            done = subprocess.run([sips, "-s", "format", "jpeg", "-s", "formatOptions", "60",
                                   "-Z", str(MAX_SIDE), source, "--out", target],
                                  capture_output=True, timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return png, "image/png"
        if done.returncode or not os.path.isfile(target):
            return png, "image/png"
        with open(target, "rb") as stream:
            jpeg = stream.read()
    return (jpeg, "image/jpeg") if jpeg.startswith(b"\xff\xd8") else (png, "image/png")


def frame(device: str) -> dict:
    """One current frame: {"state": "live", "image": bytes, "type": mime} or {"state": "starting"|"booting"}."""
    serial = resolve(device)
    if serial is None:
        return {"state": "starting"}
    adb = _adb_path()
    if not adb:
        raise LiveUnavailable("ADB is not available. Install Android Platform-Tools.")
    with _lock(serial):
        cached = _frames.get(serial)
        if cached and time.monotonic() - cached[0] < MIN_INTERVAL_S:
            return {"state": "live", "serial": serial, "image": cached[1], "type": cached[2]}
        try:
            shot = subprocess.run([adb, "-s", serial, "exec-out", "screencap", "-p"],
                                  capture_output=True, timeout=CAPTURE_TIMEOUT_S, check=False)
        except subprocess.TimeoutExpired:
            return {"state": "busy", "serial": serial}
        except OSError as error:
            raise LiveUnavailable("ADB could not be started.") from error
        if shot.returncode or not shot.stdout.startswith(PNG):
            # adbd is not up yet, the device is offline, or the screen is not composited yet.
            return {"state": "booting", "serial": serial}
        image, kind = _shrink(shot.stdout)
        _frames[serial] = (time.monotonic(), image, kind)
        return {"state": "live", "serial": serial, "image": image, "type": kind}


READ_INTERVAL_S = 2.0           # on-device text reading costs ~0.3 s; at most one reading per 2 s per device
_reads: dict[str, dict] = {}


def read(device: str) -> dict:
    """What the latest frame says, read on this computer, and what changed since the previous reading.

    Lines carry boxes normalised to the frame (top-left origin) so the panel can outline them on the picture.
    """
    from .perception import PerceptionUnavailable, read_text, text_changes

    current = frame(device)
    if current["state"] != "live":
        return {"state": current["state"]}
    serial = current["serial"]
    with _lock(serial):
        previous = _reads.get(serial)
        if previous and time.monotonic() - previous["at"] < READ_INTERVAL_S:
            return previous["result"]
        try:
            ocr = read_text(current["image"])
        except PerceptionUnavailable as error:
            return {"state": "unavailable", "detail": str(error)}
        texts = [line["text"] for line in ocr["lines"]]
        changes = text_changes(previous["texts"], texts) if previous else {"appeared": [], "disappeared": []}
        result = {"state": "live", "lines": [{"text": line["text"][:200], "box": [round(v, 4) for v in line["box"]]}
                                             for line in ocr["lines"][:80]], **changes}
        _reads[serial] = {"at": time.monotonic(), "texts": texts, "result": result}
        return result
