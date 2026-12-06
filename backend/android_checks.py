"""Phone-level checks a real Android tester adds after the screens and buttons work:

  deep links     every link the app declares (myapp://product/1) opens the app, not a crash or another app
  appearance     dark mode, a large font and another language: no text cut off or pushed off the screen
  device-only    camera, QR scanner, fingerprint, AR, NFC, Bluetooth on an emulator: "not testable here", never a pass
  performance    cold start time and memory use of the app
  network (R10)  opt-in (ANDROID_NETWORK_CHECK): Wi-Fi and mobile data are switched off while the app is open - it
                 must not close or crash (an offline message is noted when it shows one); then switched back on - the
                 app must recover: still open, no crash, no "offline" message left. The phone's network is ALWAYS put
                 back as it was, also when a step fails
                 C11: the network is also cut while the app is STARTING (an interrupted load); a signed-in user must
                 still be signed in after the network came back (session recovery); and with a declared safe action
                 (ANDROID_NETWORK_ACTION = {"tap": "Add to cart", "result": "Added to cart"}) tapped WITHOUT a network, what
                 the app did with it once the network is back: done once (passed), done twice or more (duplicate
                 submission), not done and never said (lost silently), or refused offline and said so. Each result says
                 how it was verified: on an emulator, or on a physical device as adb reports it. A protected action
                 (payment, delete, ...) is never tapped. Hybrid apps (WebView) are checked the same way - the phone's
                 network is cut for the whole app

Every phone setting changed here (dark mode, font size, the app's language) is put back afterwards, also when a
check fails. Results go to the session's findings / tries (they reach the report) and to android_checks.json.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

DEVICE_ONLY = re.compile(r"\b(camera|qr|scanner|scan|barcode|finger ?print|biometric|face ?id|augmented reality|"
                         r"\bar\b|try[- ]?on|nfc|bluetooth|usb|gps|geo ?location)\b", re.I)
ELLIPSIS = re.compile(r"(…|\.\.\.)\s*$")
SLOW_START_MS = 5000
OFFLINE_WORDS = re.compile(r"\b(you are offline|you're offline|offline|no (internet|network|connection)|not connected|"
                           r"connection (lost|failed|error)|check your (internet|connection|network)|"
                           r"unable to connect|could not connect|network error)\b", re.I)


# ---------------------------------------------------------------- pure helpers (unit-tested)

def deep_links(dumpsys: str, package: str) -> list[str]:
    """The app's own deep links from `dumpsys package <pkg>`: intent filters with VIEW + BROWSABLE and a custom
    scheme (http/https links lead to real websites: left out). 'scheme://host/path' or 'scheme://'."""
    links, block = [], {}

    def flush():
        if block.get("view") and block.get("browsable"):
            for scheme in block.get("schemes", []):
                if scheme.lower() in ("http", "https"):
                    continue
                hosts = block.get("hosts") or [""]
                paths = block.get("paths") or [""]
                for host in hosts:
                    for path in paths:
                        links.append(f"{scheme}://{host}{path if path.startswith('/') or not path else '/' + path}")

    for raw in (dumpsys or "").splitlines():
        line = raw.strip()
        if re.match(r"^[0-9a-f]+ " + re.escape(package) + r"/", line) or line.startswith("Filter:"):
            flush()
            block = {}
        elif line.startswith('Action: "android.intent.action.VIEW"'):
            block["view"] = True
        elif line.startswith('Category: "android.intent.category.BROWSABLE"'):
            block["browsable"] = True
        elif m := re.match(r'Scheme: "([^"]+)"', line):
            block.setdefault("schemes", []).append(m.group(1))
        elif m := re.match(r'Authority: "([^"]+)"', line):
            block.setdefault("hosts", []).append(m.group(1))
        elif m := re.match(r'Path(?:Prefix|Pattern)?: "?(?:PatternMatcher\{[A-Z_]+: )?([^"}]+)', line):
            block.setdefault("paths", []).append(m.group(1).replace(".*", ""))
    flush()
    return list(dict.fromkeys(links))[:10]


def _bounds(element: dict):
    m = re.match(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", str(element.get("bounds") or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def layout_problems(screen: dict, width: int, baseline: dict | None = None) -> list[str]:
    """Text a person cannot read fully: pushed past the screen's edge, or newly cut off with '…' (not cut off in
    the normal look). Compared with the same screen's normal look when given."""
    before = {e.get("resource_id") or e.get("accessibility_id") or "": e.get("text") or ""
              for e in (baseline or {}).get("elements", [])}
    out = []
    for e in screen.get("elements", []):
        text = (e.get("text") or "").strip()
        if not e.get("visible", True) or not text:
            continue
        box = _bounds(e)
        if box and width and (box[2] > width + 2 or box[0] < -2):
            out.append(f"'{text[:40]}' runs past the edge of the screen")
        elif ELLIPSIS.search(text):
            key = e.get("resource_id") or e.get("accessibility_id") or ""
            if not (key and ELLIPSIS.search(before.get(key, ""))):
                out.append(f"'{text[:40]}' is cut off")
    return list(dict.fromkeys(out))[:8]


def device_only_features(screens: list[dict]) -> list[str]:
    """Screens / controls that need real phone hardware (camera, scanner, fingerprint, AR...)."""
    found = []
    for s in screens:
        words = " ".join([s.get("screen_name", "")] + [str(e.get("text") or e.get("accessibility_id") or "")
                                                       for e in s.get("elements", []) if isinstance(e, dict)])
        for m in DEVICE_ONLY.finditer(words):
            name = m.group(0).strip().lower()
            if name not in found:
                found.append(name)
    return found[:12]


def start_time_ms(am_output: str) -> int | None:
    m = re.search(r"TotalTime:\s*(\d+)", am_output or "")
    return int(m.group(1)) if m else None


def memory_kb(meminfo: str) -> int | None:
    m = re.search(r"TOTAL PSS:\s*(\d+)", meminfo or "") or re.search(r"^\s*TOTAL\s+(\d+)", meminfo or "", re.M)
    return int(m.group(1)) if m else None


def screen_text(screen: dict) -> str:
    return " ".join(str(e.get(k) or "") for e in (screen or {}).get("elements") or []
                    for k in ("text", "accessibility_id", "content_desc"))


def offline_message(screen: dict) -> str:
    m = OFFLINE_WORDS.search(screen_text(screen))
    return m.group(0) if m else ""


def crash_lines(crash_log: str, package: str) -> int:
    """How many lines of the phone's crash log name the app (a new one = the app crashed)."""
    return sum(1 for line in (crash_log or "").splitlines() if package and package in line)


SIGN_IN_WORDS = re.compile(r"\b(sign ?in|log ?in|login)\b", re.I)


def login_screen(screen: dict) -> bool:
    """A sign-in screen: a password field, or an input next to a 'Sign in' / 'Log in' text."""
    elements = (screen or {}).get("elements") or []
    if any(e.get("password") for e in elements):
        return True
    return any(e.get("type") == "input" or e.get("input_capable") for e in elements) and \
        bool(SIGN_IN_WORDS.search(screen_text(screen)))


def parse_network_action(text: str) -> dict | None:
    """ANDROID_NETWORK_ACTION -> {"tap", "result"}; None when not declared; ValueError when it is not that shape."""
    if not str(text or "").strip():
        return None
    data = json.loads(text)
    if not isinstance(data, dict) or not isinstance(data.get("tap"), str) or not isinstance(data.get("result"), str) \
            or not data["tap"].strip() or not data["result"].strip():
        raise ValueError('ANDROID_NETWORK_ACTION must be {"tap": "<visible text>", "result": "<text it shows once>"}')
    return {"tap": data["tap"].strip()[:80], "result": data["result"].strip()[:80]}


def count_text(screen: dict, text: str) -> int:
    """How many elements of the screen show this text (a submitted item listed once, twice ...)."""
    want = text.casefold()
    return sum(1 for e in (screen or {}).get("elements") or [] if want in str(e.get("text") or "").casefold())


def is_emulator(device_id: str, qemu: str = "") -> bool:
    return (device_id or "").startswith("emulator-") or qemu.strip() == "1"


# ---------------------------------------------------------------- on the device

class Checks:
    def __init__(self, driver, config: dict, adb: str | None, run_dir: Path, inspect, session=None):
        self.driver, self.config, self.adb, self.run_dir, self.inspect = driver, config, adb, Path(run_dir), inspect
        self.session = session
        self.package = config.get("package_name", "")
        self.device = config.get("device_id", "")
        self.results: dict = {"deep_links": [], "appearance": [], "device_only": {}, "performance": {}}
        self.sleep = time.sleep  # (tests replace it)

    def shell(self, *args: str, timeout: int = 20) -> str:
        from .android import _run_cli
        if not self.adb:
            raise RuntimeError("adb is not available")
        result = _run_cli(self.adb, ["-s", self.device, "shell", *args], timeout)
        return result.stdout or ""

    def finding(self, where: str, text: str, detail: str = ""):
        if self.session is not None:
            self.session.findings.append({"screen": where, "finding": text, "detail": detail})
            self.session.tried.append({"check": text, "outcome": "finding", "reason": text, "detail": detail,
                                       "screen": where})

    def note(self, check: str, outcome: str, detail: str = ""):
        if self.session is not None:
            self.session.tried.append({"check": check, "outcome": outcome, "detail": detail})

    def relaunch(self):
        try:
            self.driver.terminate_app(self.package)
        except Exception:
            pass
        self.driver.activate_app(self.package)
        self.sleep(2.5)

    def in_front(self) -> bool:
        try:
            return self.driver.current_package == self.package
        except Exception:
            return False

    # -- deep links
    def run_deep_links(self):
        links = deep_links(self.shell("dumpsys", "package", self.package), self.package)
        if not links:
            self.note("Deep links", "none declared", "the app declares no custom links (myapp://...) to open it")
            return
        for url in links:
            try:
                self.driver.execute_script("mobile: deepLink", {"url": url, "package": self.package})
                time.sleep(2.5)
                ok = self.in_front()
            except Exception as error:
                ok, why = False, type(error).__name__
            else:
                why = "" if ok else "another app or the home screen was in front"
            self.results["deep_links"].append({"url": url, "opened": ok, "why": why})
            if ok:
                self.note(f"Deep link {url} opens the app", "passed")
            else:
                self.finding("deep link", f"The deep link {url} did not open the app", why)
        self.relaunch()

    # -- appearance
    def run_appearance(self):
        width = 0
        try:
            width = int(self.driver.get_window_size().get("width") or 0)
        except Exception:
            pass
        self.relaunch()
        normal = self.inspect()
        font_before = (self.shell("settings", "get", "system", "font_scale").strip() or "1.0")
        looks = [("dark mode", ("cmd", "uimode", "night", "yes"), ("cmd", "uimode", "night", "no")),
                 ("large font (130%)", ("settings", "put", "system", "font_scale", "1.3"),
                  ("settings", "put", "system", "font_scale", font_before if font_before != "null" else "1.0")),
                 ("German language", ("cmd", "locale", "set-app-locales", self.package, "--locales", "de-DE"),
                  ("cmd", "locale", "set-app-locales", self.package, "--locales", ""))]
        for name, on, off in looks:
            problems, opened = [], False
            try:
                self.shell(*on)
                self.relaunch()
                opened = self.in_front()
                if opened:
                    problems = layout_problems(self.inspect(), width, normal)
            except Exception as error:
                self.note(f"The app in {name}", "not testable here", type(error).__name__)
                continue
            finally:
                try:
                    self.shell(*off)  # (always put back, also after a failure)
                except Exception:
                    pass
            self.results["appearance"].append({"look": name, "opened": opened, "problems": problems})
            if not opened:
                self.finding("appearance", f"The app did not open in {name}")
            elif problems:
                self.finding(normal.get("screen_name", "the start screen"), f"In {name}: " + "; ".join(problems[:3]))
            else:
                self.note(f"The start screen in {name}: no text cut off", "passed")
        self.relaunch()

    # -- hardware the emulator does not have
    def run_device_only(self, screens: list[dict]):
        qemu = ""
        try:
            qemu = self.shell("getprop", "ro.kernel.qemu")
        except Exception:
            pass
        features = device_only_features(screens)
        emulator = is_emulator(self.device, qemu)
        self.results["device_only"] = {"emulator": emulator, "features": features}
        if emulator:
            for feature in features:
                self.note(f"'{feature}'", "not testable here",
                          "an emulator has no real camera / scanner / fingerprint sensor: its screen may open, the "
                          "feature itself needs a real phone")

    # -- performance
    def run_performance(self):
        activity = ""
        for line in reversed(self.shell("cmd", "package", "resolve-activity", "--brief", self.package).splitlines()):
            if "/" in line:
                activity = line.strip()
                break
        starts = []
        if activity:
            for _ in range(3):
                ms = start_time_ms(self.shell("am", "start", "-W", "-S", "-n", activity, timeout=40))
                if ms:
                    starts.append(ms)
                time.sleep(1)
        memory = memory_kb(self.shell("dumpsys", "meminfo", self.package))
        perf = {"cold_start_ms": sorted(starts)[len(starts) // 2] if starts else None, "cold_starts_ms": starts,
                "memory_kb": memory}
        self.results["performance"] = perf
        if perf["cold_start_ms"] and perf["cold_start_ms"] > SLOW_START_MS:
            self.finding("app start", f"The app takes {perf['cold_start_ms'] / 1000:.1f} s to start (more than "
                                      f"{SLOW_START_MS / 1000:.0f} s)", f"cold starts: {starts} ms")
        else:
            self.note("App start time and memory", "measured",
                      f"cold start {perf['cold_start_ms']} ms, memory {memory} KB")

    # -- network interruption (R10, opt-in)
    def _crashes(self) -> int:
        try:
            return crash_lines(self.shell("logcat", "-d", "-b", "crash"), self.package)
        except Exception:
            return 0

    def _online(self) -> bool:
        try:
            out = self.shell("dumpsys", "connectivity")
        except Exception:
            return False
        m = re.search(r"Active default network:\s*(\S+)", out)
        return bool(m) and m.group(1).lower() != "none"

    def run_network(self):
        """Cut Wi-Fi and mobile data with the app open, then bring them back: the app must not crash, and must
        recover. The phone's network is put back as it was in every case."""
        was = {}
        for key in ("wifi_on", "mobile_data"):
            try:
                was[key] = self.shell("settings", "get", "global", key).strip()
            except Exception:
                was[key] = ""
        crashes = self._crashes()
        self.relaunch()
        if not self.in_front():
            self.note("Network interruption", "not testable here", "the app was not in front before the network was cut")
            return
        result = {"cut": False, "alive_offline": None, "offline_message": "", "restored": False,
                  "reconnected": False, "alive_after": None, "still_offline": "", "crashed": False,
                  "verification": self._verification(), "interrupted_load": None, "signed_in_before": None,
                  "session_kept": None}
        self.results["network"] = result
        try:
            before = self.inspect()
            result["signed_in_before"] = not login_screen(before)
        except Exception:
            before = None
        try:
            try:  # (C11: the network goes away while the app is starting - its first requests are interrupted)
                self.driver.terminate_app(self.package)
            except Exception:
                pass
            self.driver.activate_app(self.package)
            self.shell("svc", "wifi", "disable")
            self.shell("svc", "data", "disable")
            result["cut"] = True
            self.sleep(3)
            result["interrupted_load"] = self.in_front()
            self.relaunch()  # (opened again without a network: what a user sees on a train)
            result["alive_offline"] = self.in_front()
            if result["alive_offline"]:
                result["offline_message"] = offline_message(self.inspect())
        finally:
            for key, svc in (("wifi_on", "wifi"), ("mobile_data", "data")):  # (always as it was)
                try:
                    self.shell("svc", svc, "disable" if was.get(key) == "0" else "enable")
                except Exception:
                    pass
            result["restored"] = True
        for _ in range(15):
            if self._online():
                result["reconnected"] = True
                break
            self.sleep(2)
        self.sleep(2)
        self.relaunch()
        result["alive_after"] = self.in_front()
        after = None
        if result["alive_after"]:
            after = self.inspect()
            result["still_offline"] = offline_message(after) if result["reconnected"] else ""
            if result["signed_in_before"] and result["reconnected"]:
                result["session_kept"] = not login_screen(after)
        result["crashed"] = self._crashes() > crashes
        where = "network interruption"
        if result["interrupted_load"] is False:
            self.finding(where, "The app closed when the network went away while it was starting")
        elif result["interrupted_load"]:
            self.note("The network went away while the app was starting", "passed", "the app stayed open")
        if result["session_kept"] is False:
            self.finding(where, "The user was signed out after the network came back (the session was not recovered)",
                         "signed in before the network was cut; a sign-in screen after it came back")
        elif result["session_kept"]:
            self.note("The session is kept after the network came back", "passed")
        elif result["signed_in_before"] is False:
            self.note("Session recovery", "not testable here", "the app was on a sign-in screen before the network "
                                                               "was cut (no signed-in session to keep)")
        if result["crashed"]:
            self.finding(where, "The app crashed when the network was cut or came back",
                         "a new entry of the app in the phone's crash log")
        if result["alive_offline"] is False:
            self.finding(where, "The app closed when it was opened without a network")
        elif result["offline_message"]:
            self.note("Without a network the app says so", "passed", f"it shows '{result['offline_message']}'")
        else:
            self.note("Without a network", "noted", "the app stayed open and showed no offline message (it may "
                                                    "work from saved data)")
        if not result["reconnected"]:
            self.note("Recovery after the network came back", "not testable here",
                      "the phone did not report a network again within 30 s")
        elif result["alive_after"] is False:
            self.finding(where, "The app did not open again after the network came back")
        elif result["still_offline"]:
            self.finding(where, f"After the network came back the app still says '{result['still_offline']}'")
        elif not result["crashed"]:
            self.note("The app recovers after the network came back", "passed")
        self._offline_action(result)

    def _verification(self) -> str:
        """How this run's network results are verified: on an emulator, or on a physical device as adb reports it."""
        try:
            qemu = self.shell("getprop", "ro.kernel.qemu")
        except Exception:
            qemu = ""
        if is_emulator(self.device, qemu):
            return "emulator verified"
        return "real-device verified (adb reports a physical device)" if self.device else "not verified"

    def tap_text(self, text: str) -> bool:
        """Tap the element showing exactly this text (tests replace it)."""
        try:
            self.driver.find_element("-android uiautomator", f'new UiSelector().text("{text}")').click()
            return True
        except Exception:
            return False

    def _offline_action(self, result: dict) -> None:
        """C11: a declared safe action tapped WITHOUT a network - pending, done once, duplicated or lost?"""
        from .actions import action_risk
        from .config import settings
        where = "network interruption"
        try:
            action = parse_network_action(self.config.get("network_action") or settings.android_network_action)
        except ValueError as error:
            self.note("An action made without a network", "requires configuration", str(error))
            return
        if not action:
            self.note("An action made without a network (pending, duplicate or lost)", "requires configuration",
                      "declare a safe action: ANDROID_NETWORK_ACTION = {\"tap\": \"...\", \"result\": \"...\"}")
            return
        if action_risk(action["tap"], "") == "protected":  # (the run's own action policy: safe, a test-account
            # action or a write this run allows; payment, delete ... are never tapped)
            self.note("An action made without a network", "blocked",
                      f"'{action['tap']}' is a protected action in this run (payment, delete, an unallowed write ...): "
                      "it is never tapped")
            return
        out = {"action": action["tap"], "tapped": False, "offline_said": "", "count": None}
        result["offline_action"] = out
        was = {}
        for key in ("wifi_on", "mobile_data"):
            try:
                was[key] = self.shell("settings", "get", "global", key).strip()
            except Exception:
                was[key] = ""
        self.relaunch()
        before = count_text(self.inspect(), action["result"])
        try:
            self.shell("svc", "wifi", "disable")
            self.shell("svc", "data", "disable")
            self.sleep(2)
            out["tapped"] = self.tap_text(action["tap"])
            self.sleep(2)
            out["offline_said"] = offline_message(self.inspect()) if out["tapped"] else ""
        finally:
            for key, svc in (("wifi_on", "wifi"), ("mobile_data", "data")):  # (always as it was)
                try:
                    self.shell("svc", svc, "disable" if was.get(key) == "0" else "enable")
                except Exception:
                    pass
        if not out["tapped"]:
            self.note("An action made without a network", "not testable here",
                      f"'{action['tap']}' was not on the screen the app opens on")
            return
        for _ in range(15):
            if self._online():
                break
            self.sleep(2)
        self.sleep(5)  # (time for a queued request to be sent)
        out["count"] = count_text(self.inspect(), action["result"]) - before
        n = out["count"]
        if n > 1:
            self.finding(where, f"Duplicate submission: '{action['tap']}' made once without a network was done {n} "
                                "times after the network came back", f"'{action['result']}' appears {n} more time(s)")
        elif n == 1:
            self.note(f"'{action['tap']}' made without a network was done once after the network came back",
                      "passed", "pending operation completed, no duplicate")
        elif out["offline_said"]:
            self.note(f"'{action['tap']}' without a network was refused and the app said so", "passed",
                      f"it showed '{out['offline_said']}' and did not do it later")
        else:
            self.finding(where, f"'{action['tap']}' made without a network was lost silently",
                         "it was not done after the network came back, and the app never said it failed")

    def run_all(self, screens: list[dict]) -> dict:
        from .config import settings
        steps = [("device_only", lambda: self.run_device_only(screens)), ("deep_links", self.run_deep_links),
                 ("appearance", self.run_appearance), ("performance", self.run_performance)]
        if self.config.get("network_check") or settings.android_network_check:
            steps.append(("network", self.run_network))
        for name, step in steps:
            try:
                step()
            except Exception as error:  # one part failing never stops the others or the run
                self.results.setdefault("errors", {})[name] = f"{type(error).__name__}: {str(error)[:160]}"
        try:
            (self.run_dir / "android_checks.json").write_text(json.dumps(self.results, indent=2), encoding="utf-8")
        except OSError:
            pass
        return self.results
