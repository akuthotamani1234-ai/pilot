"""Android/Appium environment, APK validation and UI hierarchy helpers."""

from contextvars import ContextVar
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

import requests
from defusedxml import ElementTree

DEFAULT_APPIUM_URL = "http://127.0.0.1:4723"
ANDROID_EXECUTION_REVISION = 3  # explicit account policy must reach the worker unchanged
MAX_APK_BYTES = 500 * 1024 * 1024
PACKAGE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$")
RISKY_ACTION = re.compile(
    r"\b(pay|purchase|buy|checkout|delete|remove|transfer|send|submit|save|create|update|confirm|"
    r"place order|change password|log ?out|sign ?out|sign ?in|log ?in|sign ?up|register|unsubscribe|deactivate|"
    r"accept|allow|share|invite|post|publish|upload|install|grant|erase|reset|wipe|add|increase|decrease|clear|register|book|order|subscribe|"
    r"toggle|favorite|favourite|bookmark|pin|star|permission|camera|photo|gallery|microphone|location|contact|scanner|"
    r"crash|force close)\b",
    re.I,
)
# Emergency wall-clock when discovery_timeout_s / interaction_timeout_s is 0 (until exhausted).
EXHAUSTIVE_WALL_CLOCK_S = 6 * 60 * 60


def repeat_family(element: dict):
    """Unlabelled look-alike controls on one screen (rating stars start1..start5, the same icon in every card):
    trying one of them shows what they do; tapping all of them only spends the exploration time."""
    if element.get("navigation_role") or element.get("text") or element.get("accessibility_id"):
        return None  # labelled controls and tabs/menu items each lead somewhere of their own
    resource = re.sub(r"\d+", "#", (element.get("resource_id") or "").rsplit("/", 1)[-1])
    return (element.get("class_name"), resource) if resource else None
# Android's runtime ("dangerous") permissions: the ones a user grants in a prompt, and the only ones `pm grant` can give.
RUNTIME_PERMISSIONS = {
    "CAMERA", "RECORD_AUDIO", "ACCESS_FINE_LOCATION", "ACCESS_COARSE_LOCATION", "ACCESS_BACKGROUND_LOCATION",
    "ACCESS_MEDIA_LOCATION", "POST_NOTIFICATIONS", "READ_MEDIA_IMAGES", "READ_MEDIA_VIDEO", "READ_MEDIA_AUDIO",
    "READ_MEDIA_VISUAL_USER_SELECTED", "READ_EXTERNAL_STORAGE", "WRITE_EXTERNAL_STORAGE", "READ_CONTACTS",
    "WRITE_CONTACTS", "GET_ACCOUNTS", "READ_CALENDAR", "WRITE_CALENDAR", "READ_PHONE_STATE", "READ_PHONE_NUMBERS",
    "CALL_PHONE", "READ_CALL_LOG", "WRITE_CALL_LOG", "SEND_SMS", "RECEIVE_SMS", "READ_SMS", "BODY_SENSORS",
    "ACTIVITY_RECOGNITION", "BLUETOOTH_CONNECT", "BLUETOOTH_SCAN", "BLUETOOTH_ADVERTISE", "NEARBY_WIFI_DEVICES",
}
SAFE_NAVIGATION = re.compile(
    r"\b(home|dashboard|menu|tab|back|close|about|settings|profile|search|navigation|"
    r"expand|collapse|drawer|products?|details?|cart|catalog|help|"
    r"registration|validation|broken)\b",
    re.I,
)


class AndroidEnvironmentError(RuntimeError):
    """A missing or invalid Android/Appium prerequisite, with a user-facing explanation."""


# Scoped to the discovery worker. Never accept a deadline from uploaded capabilities.
discovery_limit = ContextVar("discovery_limit", default=None)


def check_device_budget(teardown=False):
    limit = discovery_limit.get()
    if limit is None:
        return None
    remaining = limit["end" if teardown else "work"] - time.monotonic()
    if remaining <= 0 or limit.get("expired"):
        raise AndroidEnvironmentError("Android device/session is unavailable: monotonic deadline reached")
    return remaining


def _local_appium_url(server_url: str) -> str:
    parsed = urlparse(server_url)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise AndroidEnvironmentError("For safety, Appium must be reachable only on this computer.")
    if parsed.username or parsed.password:
        raise AndroidEnvironmentError("Do not put credentials in the Appium server URL.")
    if parsed.query or parsed.fragment:
        raise AndroidEnvironmentError("The Appium URL cannot include a query or fragment.")
    try:
        _ = parsed.port
    except ValueError as e:
        raise AndroidEnvironmentError("Enter a valid Appium server port.") from e
    return server_url.rstrip("/")


def _adb_path() -> str | None:
    from .finalization import folder_is_linked
    found = shutil.which("adb")
    if found:
        return found
    sdk = _sdk_path()
    if sdk:
        candidate = Path(sdk) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
        if not folder_is_linked(candidate) and candidate.is_file():
            return str(candidate)
    return None


def _sdk_path() -> str | None:
    from .finalization import folder_is_linked
    sdk = os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME")
    sdk_path = Path(sdk) if sdk else None
    if sdk_path and folder_is_linked(sdk_path):
        sdk = None
        sdk_path = None
    if sdk_path and sdk_path.is_dir():
        return sdk
    local = os.environ.get("LOCALAPPDATA")
    candidate = Path(local) / "Android" / "Sdk" if local else None
    if candidate and not folder_is_linked(candidate) and candidate.is_dir():
        return str(candidate)
    # Default install locations, so the UI finds the SDK even when no env var is set.
    for default in (
        Path.home() / "Library" / "Android" / "sdk",   # macOS (Android Studio default)
        Path.home() / "Android" / "Sdk",               # Linux (Android Studio default)
        Path.home() / "Android" / "sdk",
    ):
        if not folder_is_linked(default) and default.is_dir():
            return str(default)
    return sdk


def _appium_path() -> str | None:
    from .finalization import folder_is_linked
    found = shutil.which("appium")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    candidate = (
        Path(local)
        / "BlowAI"
        / "AndroidTools"
        / "node_modules"
        / ".bin"
        / ("appium.cmd" if os.name == "nt" else "appium")
        if local
        else None
    )
    if candidate and not folder_is_linked(candidate) and candidate.is_file():
        return str(candidate)
    # Common install locations, so Appium is found even when it is not on PATH.
    if os.name != "nt":
        for default in (Path("/opt/homebrew/bin/appium"), Path("/usr/local/bin/appium")):
            if default.is_file():  # is_file() follows the Homebrew symlink to appium's entry point
                return str(default)
    return None


def _java_path() -> str | None:
    from .finalization import folder_is_linked
    home = os.environ.get("JAVA_HOME")
    name = "java.exe" if os.name == "nt" else "java"
    candidate = Path(home) / "bin" / name if home else None
    if candidate and not folder_is_linked(candidate) and candidate.is_file():
        return str(candidate)
    # Android Studio bundles a JDK 17+ (macOS); prefer it over the /usr/bin/java stub that
    # reports "Unable to locate a Java Runtime" when no real JDK is installed.
    if os.name != "nt":
        mac_jbr = Path("/Applications/Android Studio.app/Contents/jbr/Contents/Home") / "bin" / name
        if mac_jbr.is_file():
            return str(mac_jbr)
    found = shutil.which("java")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    candidate = Path(local) / "BlowAI" / "jdk-21" / "bin" / name if local else None
    if candidate and not folder_is_linked(candidate) and candidate.is_file():
        return str(candidate)
    return None


def _run_cli(program: str, args: list[str], timeout: int) -> subprocess.CompletedProcess:
    command = [program, *args]
    if os.name == "nt" and program.lower().endswith((".cmd", ".bat")):
        command = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", subprocess.list2cmdline(command)]
    return subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False
    )


def parse_devices(output: str) -> list[dict]:
    """Parse `adb devices -l` rows without depending on localized descriptions."""
    devices = []
    for line in output.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 2:
            continue
        devices.append({"device_id": fields[0], "status": fields[1], "details": " ".join(fields[2:])[:300]})
    return devices


def _uiautomator_installation() -> str | None:
    """Confirm the registered package and entrypoint without starting another Node CLI."""
    home = Path(os.environ.get("APPIUM_HOME") or Path.home() / ".appium")
    package = home / "node_modules" / "appium-uiautomator2-driver"
    manifest = home / "node_modules" / ".cache" / "appium" / "extensions.yaml"
    try:
        from .finalization import folder_is_linked
        if folder_is_linked(manifest) or folder_is_linked(package):
            return None
        if manifest.stat().st_size > 262144:
            return None
        drivers = manifest.read_text(encoding="utf-8").split("\nplugins:", 1)[0]
        if not re.search(r"(?m)^  uiautomator2:\s*$", drivers):
            return None
        if not re.search(r"(?m)^    pkgName: appium-uiautomator2-driver\s*$", drivers):
            return None
        metadata = json.loads((package / "package.json").read_text(encoding="utf-8"))
        if metadata.get("name") != "appium-uiautomator2-driver" or metadata.get("appium", {}).get("driverName") != "uiautomator2":
            return None
        entrypoint = (package / metadata["main"]).resolve()
        entrypoint.relative_to(package.resolve())
        if entrypoint.is_file():
            return f"UiAutomator2 {metadata['version']} registered package and entrypoint verified in Appium home."
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


# Soft environment errors: the setup UI may still offer "start emulator" when these are the only failures.
DEVICE_ABSENCE_ERRORS = (
    "No Android device is connected.",
    "No authorized Android device is ready",
)


def android_environment(server_url: str = DEFAULT_APPIUM_URL) -> dict:
    """Return prerequisite status; missing components are explicit, not treated as success."""
    url = _local_appium_url(server_url)
    sdk = _sdk_path()
    adb = _adb_path()
    appium = _appium_path()
    java = _java_path()
    errors = []
    if not sdk or not Path(sdk).is_dir():
        errors.append(
            "Android SDK not found. Set ANDROID_HOME or ANDROID_SDK_ROOT to the SDK root "
            "(the folder that contains platform-tools/), then restart the UI."
        )
    if not adb:
        errors.append(
            "ADB not found. Install Android SDK Platform-Tools, ensure platform-tools is on PATH "
            "(or under ANDROID_HOME), then restart the UI."
        )
    if not java:
        errors.append(
            "Java not found. Install JDK 17 or newer, set JAVA_HOME to that JDK, and ensure java is on PATH."
        )
    elif java:
        try:
            result = subprocess.run([java, "-version"], capture_output=True, text=True, timeout=10, check=False)
            version_text = result.stdout + result.stderr
            match = re.search(r'version "?(?:1\.)?(\d+)', version_text)
            if result.returncode or (match and int(match.group(1)) < 17):
                errors.append(
                    "Appium requires JDK 17 or newer. Check JAVA_HOME points at JDK 17+ "
                    f"(current probe: {java})."
                )
            elif not match:
                errors.append(
                    "Could not read the Java version string. Check JAVA_HOME points at a JDK 17+ installation."
                )
        except (OSError, subprocess.TimeoutExpired) as e:
            errors.append(f"Could not check the Java version ({java}): {e}")

    devices = []
    if adb:
        try:
            result = _run_cli(adb, ["devices", "-l"], timeout=10)
        except (OSError, subprocess.TimeoutExpired) as e:
            errors.append(
                f"Could not query Android devices via ADB ({adb}): {e}. "
                "Confirm the Android SDK Platform-Tools install and retry."
            )
        else:
            if result.returncode:
                detail = (result.stderr or result.stdout or "").strip()[:300] or f"exit code {result.returncode}"
                errors.append(f"ADB device query failed ({adb}): {detail}")
            else:
                devices = parse_devices(result.stdout)

    server = {"available": False, "url": url}
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(f"{url}/status", timeout=(0.5, 2))
            response.raise_for_status()
            payload = response.json()
        server["available"] = payload.get("value", {}).get("ready") is True
        if not server["available"]:
            errors.append(
                f"Appium answered at {url} but is not ready to create a session. "
                "Wait for the server to finish starting, or restart Appium."
            )
        server["message"] = payload.get("value", {}).get("message", "")
    except (requests.RequestException, ValueError) as e:
        server["error"] = str(e).splitlines()[0][:200]
        errors.append(
            f"Appium server is not running at {url}. Start it with "
            "`appium --address 127.0.0.1 --port 4723`, then refresh environment status."
        )

    driver_installed = False
    driver_output = ""
    driver_probe_failed = False
    if appium:
        installed = _uiautomator_installation()
        if installed:
            driver_installed, driver_output = True, installed
        else:
            try:
                result = _run_cli(appium, ["driver", "list", "--installed"], timeout=20)
                driver_output = (result.stdout + result.stderr)[:2000]
                driver_installed = result.returncode == 0 and bool(re.search(r"\buiautomator2\b", driver_output, re.I))
                driver_probe_failed = result.returncode != 0
            except (OSError, subprocess.TimeoutExpired) as e:
                driver_output = str(e)[:300]
                driver_probe_failed = True
    else:
        errors.append(
            "Appium CLI not found. Install Node.js, then install Appium 2/3 with "
            "`npm install -g appium`, and ensure the appium command is on PATH."
        )
    if appium and not driver_installed:
        appium_home = os.environ.get("APPIUM_HOME") or str(Path.home() / ".appium")
        if driver_probe_failed:
            errors.append(
                "Could not verify UiAutomator2 installation. "
                f"Check APPIUM_HOME ({appium_home}), then run `appium driver list --installed`."
            )
        else:
            errors.append(
                "UiAutomator2 driver is not installed. "
                f"With APPIUM_HOME={appium_home}, run `appium driver install uiautomator2`."
            )
    if adb:
        ready = [d for d in devices if d.get("status") == "device"]
        if not ready:
            if devices:
                seen = ", ".join(f"{d['device_id']} ({d['status']})" for d in devices[:8])
                errors.append(
                    "No authorized Android device is ready for testing. "
                    f"Seen: {seen}. Unlock the device, accept the USB debugging prompt, "
                    "or wait for the emulator home screen, then run `adb devices`."
                )
            else:
                errors.append(
                    "No Android device is connected. Start an emulator or enable USB debugging, "
                    "then run `adb devices`."
                )

    return {
        "ok": not errors,
        "appium": server,
        "appium_cli": bool(appium),
        "java": java,
        "uiautomator2": driver_installed,
        "android_sdk": str(sdk) if sdk and Path(sdk).is_dir() else None,
        "adb": adb,
        "devices": devices,
        "errors": errors,
        "driver_output": driver_output,
    }


def require_device(device_id: str, devices: list[dict]) -> None:
    selected = next((d for d in devices if d["device_id"] == device_id), None)
    if selected is None:
        raise AndroidEnvironmentError(
            f"Android device '{device_id}' is not connected. Refresh with `adb devices`, "
            "or select an installed emulator to start automatically."
        )
    status = selected["status"]
    if status == "device":
        return
    if status == "unauthorized":
        raise AndroidEnvironmentError(
            f"Android device '{device_id}' is unauthorized. Unlock it, accept the USB debugging prompt, "
            "then run `adb devices` and retry."
        )
    if status == "offline":
        raise AndroidEnvironmentError(
            f"Android device '{device_id}' is offline. Wait for the emulator to finish booting "
            "or reconnect the phone, then retry."
        )
    raise AndroidEnvironmentError(
        f"Android device '{device_id}' is {status}; reconnect or authorize it before testing."
    )


def validate_apk(path: Path) -> Path:
    """Validate an APK from controlled storage, including archive structure and size."""
    from .finalization import folder_is_linked
    path = Path(path)
    if folder_is_linked(path):
        raise AndroidEnvironmentError("The Android package is a link.")
    path = path.resolve()
    if path.suffix.lower() != ".apk":
        raise AndroidEnvironmentError("Upload an Android .apk file (filename must end with .apk).")
    if not path.is_file():
        raise AndroidEnvironmentError(
            f"The uploaded APK could not be found at {path}. Re-upload the file and retry."
        )
    size = path.stat().st_size
    if not size:
        raise AndroidEnvironmentError("The uploaded APK is empty (0 bytes). Choose a real Android package file.")
    if size > MAX_APK_BYTES:
        raise AndroidEnvironmentError(f"APK must be between 1 byte and {MAX_APK_BYTES // (1024 * 1024)} MB.")
    try:
        with zipfile.ZipFile(path) as apk:
            names = apk.namelist()
            if len(names) > 100000 or sum(item.file_size for item in apk.infolist()) > 2 * 1024 * 1024 * 1024:
                raise AndroidEnvironmentError("The APK archive exceeds safe content limits.")
            if "AndroidManifest.xml" not in names:
                raise AndroidEnvironmentError("This ZIP file is not a valid Android APK (manifest missing).")
            if not any(name == "classes.dex" or re.fullmatch(r"classes\d+\.dex", name) for name in names):
                raise AndroidEnvironmentError(
                    "This ZIP file is not a valid Android APK (DEX bytecode missing). "
                    "Upload a complete app package, not a stripped or corrupted archive."
                )
            if any(
                name.startswith(("/", "\\"))
                or re.match(r"^[A-Za-z]:", name)
                or ".." in name.replace("\\", "/").split("/")
                for name in names
            ):
                raise AndroidEnvironmentError("The APK contains an unsafe archive path.")
    except zipfile.BadZipFile as e:
        raise AndroidEnvironmentError(
            "The uploaded file is not a valid APK archive (it must be a ZIP-based Android package)."
        ) from e
    return path


def validate_mobile_config(config: dict) -> dict:
    if not isinstance(config, dict):
        raise AndroidEnvironmentError('Android configuration must be an object')
    if {'api_key', 'test_username', 'test_password', 'private_inputs'} & config.keys():
        raise AndroidEnvironmentError('Keep private inputs in the per-run UI fields or environment references, not Android configuration files')
    mode = config.get("app_mode")
    if mode not in ("apk", "installed", "web"):
        raise AndroidEnvironmentError("Choose APK upload, an installed app or Android Chrome.")
    package = (config.get("package_name") or "").strip()
    start_url = (config.get("start_url") or "").strip()
    if mode == "web":
        from .safety import check_target, search_redirect, unwrap_link
        # A link copied from Bing/Google results only redirects to the site. Testing it would start on the
        # search engine and stop as soon as Chrome reached the real website (a different origin).
        start_url = unwrap_link(start_url)
        if search_redirect(start_url):
            raise AndroidEnvironmentError(
                "This is a search-engine link, not the website's address. Open the website, "
                "then copy the address shown in the browser's address bar.")
        try:
            check_target(start_url)
        except ValueError as e:
            raise AndroidEnvironmentError("Enter a valid authorized website URL: " + str(e)) from e
        if config.get("apk_path") or package not in ("", "com.android.chrome") or config.get("app_activity"):
            raise AndroidEnvironmentError("Android Chrome accepts a website URL, not APK/package/activity settings.")
        package = "com.android.chrome"
    if mode == "installed" and not PACKAGE_NAME.fullmatch(package):
        raise AndroidEnvironmentError("Enter a valid Android package name, for example com.example.myapp.")
    # APK upload mode: the server requires the UploadFile and validate_apk checks the saved path after write.
    # Do not require apk_path here — start_mobile_run validates config before the upload is stored.
    if mode == "apk" and package and not PACKAGE_NAME.fullmatch(package):
        raise AndroidEnvironmentError(
            "The APK package name is invalid. Leave it blank for upload mode, or use a name like com.example.myapp."
        )
    activity = (config.get("app_activity") or "").strip()
    if activity and not re.fullmatch(r"[A-Za-z0-9_.$]+", activity):
        raise AndroidEnvironmentError("The Android activity name contains unsupported characters.")
    device_id = (config.get("device_id") or "").strip()
    if not device_id or len(device_id) > 200 or any(c in device_id for c in "\r\n"):
        raise AndroidEnvironmentError("Select a connected Android device.")
    server_url = _local_appium_url(config.get("appium_url") or DEFAULT_APPIUM_URL)
    try:
        # 0 = until exhausted (no soft screen/action budget); hard max still applies when > 0.
        max_screens = int(config.get("max_screens", 0))
        max_actions = int(config.get("max_actions", 0))
    except (TypeError, ValueError) as e:
        raise AndroidEnvironmentError("Exploration limits must be whole numbers.") from e
    if not 0 <= max_screens <= 100 or not 0 <= max_actions <= 200:
        raise AndroidEnvironmentError("Exploration limits must be 0-100 screens and 0-200 actions (0 = until exhausted).")
    limits = {}
    for key, default, low, high in (
        # 0 depth / timeout / interactions = until exhausted (emergency wall-clock applied in the pipeline)
        ("max_depth", 0, 0, 10),
        ("discovery_timeout_s", 0, 0, 900),
        ("command_timeout_s", 20, 10, 120),
        ("session_timeout_s", 300, 60, 300),
        ("max_test_cases", 300, 1, 300),
        ("max_scroll_actions", 0, 0, 100),
        ("max_scrolls_per_screen", 0, 0, 12),
        ("max_candidates_per_screen", 0, 0, 100),
        ("max_interactions", 0, 0, 500),
        ("interaction_timeout_s", 0, 0, 3600),
        ("bot_check_wait_s", 30, 0, 120),
        ("human_wait_s", 180, 0, 300),
        # Ceilings for a changing shop page. Zero is not allowed: a wait must end.
        ("dynamic_wait_s", 12, 1, 20),
        ("dynamic_retries", 1, 0, 1),
        ("overlay_attempts", 1, 0, 2),
        ("repeated_failures", 1, 1, 3),
        ("scroll_stalls", 2, 1, 5),
    ):
        try:
            value = int(config.get(key, default))
        except (TypeError, ValueError) as e:
            raise AndroidEnvironmentError(f"{key} must be a whole number.") from e
        if not low <= value <= high:
            raise AndroidEnvironmentError(f"{key} must be between {low} and {high} (0 = until exhausted where allowed).")
        limits[key] = value
    expectations = config.get("expected_destinations") or {}
    if isinstance(expectations, str):
        entries = [line.split("=", 1) for line in expectations.splitlines() if line.strip()]
        if any(len(entry) != 2 for entry in entries):
            raise AndroidEnvironmentError("Use one navigation expectation per line: control = screen title.")
        expectations = dict(entries)
    if not isinstance(expectations, dict) or len(expectations) > 100:
        raise AndroidEnvironmentError("Provide at most 100 navigation expectations.")
    if any(
        not isinstance(k, str)
        or not isinstance(v, str)
        or not k.strip()
        or not v.strip()
        or len(k) > 160
        or len(v) > 160
        for k, v in expectations.items()
    ):
        raise AndroidEnvironmentError("Navigation expectations must contain nonempty control and screen titles.")
    expectations = {k.strip().casefold(): v.strip() for k, v in expectations.items()}
    if len(str(config.get("requirements") or "")) > 12000:
        raise AndroidEnvironmentError("Requirements must be no longer than 12000 characters.")
    expected_values = config.get("expected_values") or {}
    if isinstance(expected_values, str):
        entries = [line.split("=", 1) for line in expected_values.splitlines() if line.strip()]
        if any(len(entry) != 2 for entry in entries):
            raise AndroidEnvironmentError(
                "Use one displayed-value expectation per line: accessibility label = expected text."
            )
        expected_values = dict(entries)
    if (
        not isinstance(expected_values, dict)
        or len(expected_values) > 100
        or any(
            not isinstance(k, str) or not isinstance(v, str) or not k.strip() or len(k) > 160 or len(v) > 300
            for k, v in expected_values.items()
        )
    ):
        raise AndroidEnvironmentError("Expected displayed values must contain at most 100 short label/text pairs.")
    expected_values = {k.strip().casefold(): v.strip() for k, v in expected_values.items()}
    from .qa_contracts import parse_contract

    try:
        contract = parse_contract(config.get("qa_contract")).model_dump(mode="json")
    except ValueError as e:
        raise AndroidEnvironmentError("Invalid QA contract: " + str(e)[:500]) from e
    if contract.get('android_package') and (mode == 'web' or package and contract['android_package'] != package):
        raise AndroidEnvironmentError('The configured flows target a different native Android app')
    if (contract.get('test_environment') and any(flow.get('approved') and any(step.get('permission') for step in flow['steps'])
                                               for flow in contract['flows']) and not re.fullmatch(r'emulator-\d+', device_id)):
        raise AndroidEnvironmentError('Approved Android permission flows require a selected emulator, not a physical phone')
    if not isinstance(config.get("contract_only", False), bool):
        raise AndroidEnvironmentError("Contract-only mode must be true or false.")
    if not isinstance(config.get("interaction_testing", False), bool):
        raise AndroidEnvironmentError("Test-build mode must be true or false.")
    from .android_accounts import MODES
    account_mode = config.get("account_mode", "legacy")
    if not isinstance(account_mode, str) or account_mode not in MODES:
        raise AndroidEnvironmentError("Choose no account, an existing test account, or create one account for this run.")
    if account_mode == "signed_in" and (mode != "installed" or config.get("fresh_start")):
        raise AndroidEnvironmentError("Keeping the app signed in needs an app already installed on the device, and "
                                      "no fresh start (a fresh start clears the sign-in).")
    if account_mode == "create" and not config.get("interaction_testing"):
        raise AndroidEnvironmentError("Creating a test account requires confirmation that this is an authorized test build.")
    if not isinstance(config.get("test_all_discovered", False), bool):
        raise AndroidEnvironmentError("Test-all-discovered mode must be true or false.")
    if contract.get("test_mode") and not config.get("interaction_testing"):
        # Flows recorded in test mode may press undoable shop actions; they run only when this run is confirmed too.
        raise AndroidEnvironmentError("These flows were recorded in test mode. Tick the test-mode box to run them.")
    offline_record = config.get("offline_record", False)
    if not isinstance(offline_record, bool) or offline_record and (
            mode != "installed" or not config.get("interaction_testing") or account_mode != "none"
            or not re.fullmatch(r"emulator-\d+", device_id) or not package or config.get("fresh_start")
            or config.get("requirements") or config.get("expected_values") or expectations
            or config.get("test_all_discovered") or config.get("thorough")):
        raise AndroidEnvironmentError("Offline record testing requires an isolated installed emulator app, test mode and no other scope.")
    if config.get("contract_only") and not any(contract[k] for k in ("flows", "rules", "checks")):
        raise AndroidEnvironmentError("Contract-only mode needs at least one configured check.")
    thorough = bool(config.get("thorough", False))
    if thorough:
        # Thorough with soft budgets still set: raise floors. With 0 (= until exhausted), leave as exhaustive.
        if max_screens:
            max_screens = max(max_screens, 80)
        if max_actions:
            max_actions = max(max_actions, 150)
        if limits["max_depth"]:
            limits["max_depth"] = max(limits["max_depth"], 8)
        if limits["discovery_timeout_s"]:
            limits["discovery_timeout_s"] = max(limits["discovery_timeout_s"], 900)
        if limits["max_scroll_actions"]:
            limits["max_scroll_actions"] = max(limits["max_scroll_actions"], 60)
        if limits["max_scrolls_per_screen"]:
            limits["max_scrolls_per_screen"] = max(limits["max_scrolls_per_screen"], 8)
        if limits["max_candidates_per_screen"]:
            limits["max_candidates_per_screen"] = max(limits["max_candidates_per_screen"], 24)
        if limits["max_interactions"]:
            limits["max_interactions"] = max(limits["max_interactions"], 500)
        if limits["interaction_timeout_s"]:
            limits["interaction_timeout_s"] = max(limits["interaction_timeout_s"], 3600)
    return {
        **config,
        "qa_contract": contract,
        **limits,
        "expected_values": expected_values,
        "expected_destinations": expectations,
        "app_mode": mode,
        "start_url": start_url,
        "package_name": package,
        "app_activity": activity,
        "device_id": device_id,
        "appium_url": server_url,
        "max_screens": max_screens,
        "max_actions": max_actions,
        "thorough": thorough,
        "verify_observed_navigation": bool(config.get("verify_observed_navigation", True)),
        "account_mode": account_mode,
    }


def _managed_web_chromedriver(config: dict) -> str | None:
    """Reuse an installed managed driver only when its major matches device Chrome."""
    from .finalization import folder_is_linked
    root = Path(__file__).resolve().parent.parent
    candidates = [root / "tools" / "chromedriver" / name for name in ("chromedriver.exe", "chromedriver")] + \
                 [root / "runs" / "android_verification_tools" / name for name in ("chromedriver.exe", "chromedriver")]
    adb = _adb_path()
    owned = [path for path in candidates if not folder_is_linked(path) and path.is_file()]
    if not adb or not owned:
        return None
    try:
        installed = _run_cli(adb, ["-s", config["device_id"], "shell", "dumpsys", "package", "com.android.chrome"], 10)
        chrome = re.search(r"versionName=(\d+)\.", installed.stdout)
        for candidate in owned:
            version = _run_cli(str(candidate), ["--version"], 5)
            driver = re.search(r"ChromeDriver (\d+)\.", version.stdout)
            if chrome and driver and chrome[1] == driver[1] and version.returncode == 0:
                return str(candidate.resolve())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def build_capabilities(config: dict) -> dict:
    config = validate_mobile_config(config)
    caps = {
        "platformName": "Android",
        "appium:automationName": "UiAutomator2",
        "appium:udid": config["device_id"],
        # Longer than the wait for a person (a one-time code): Appium otherwise ends the idle session mid-wait
        # (StackLab, 2026-12-19: 180 s wait, 120 s timeout -> session lost, device quarantined).
        "appium:newCommandTimeout": max(120, int(config.get("human_wait_s") or 0) + 120),
        "appium:uiautomator2ServerLaunchTimeout": 90000,
        "appium:uiautomator2ServerInstallTimeout": 60000,
        "appium:adbExecTimeout": 60000,
        "appium:autoGrantPermissions": False,
        "appium:settings[disableIdLocatorAutocompletion]": True,
        "appium:settings[enableMultiWindows]": True,
        # Keep transient Android validation toasts queryable; rendered-screen stability is checked separately.
        "appium:settings[enableNotificationListener]": True,
        "appium:settings[waitForIdleTimeout]": 250,
    }
    chromedriver = os.environ.get("QPILOT_CHROMEDRIVER") or os.environ.get("BLOWAI_CHROMEDRIVER")
    if chromedriver:
        caps["appium:chromedriverExecutable"] = str(Path(chromedriver).resolve(strict=True))
    if config["app_mode"] == "web":
        caps["browserName"] = "Chrome"
        if "appium:chromedriverExecutable" not in caps:
            managed = _managed_web_chromedriver(config)
            if managed:
                caps["appium:chromedriverExecutable"] = managed
            else:
                # No local driver matches the device's Chrome: offer a folder of drivers, and (only when the owner
                # turns it on) let Appium fetch the matching ChromeDriver. The server must also allow
                # 'chromedriver_autodownload' (ensure_appium_ready passes the flag under the same env switch).
                folder = os.environ.get("QPILOT_CHROMEDRIVER_DIR") or str(
                    Path(__file__).resolve().parent.parent / "tools" / "chromedriver")
                if Path(folder).is_dir():
                    caps["appium:chromedriverExecutableDir"] = str(Path(folder).resolve())
                if os.environ.get("QPILOT_CHROMEDRIVER_AUTODOWNLOAD") == "1":
                    caps["appium:chromedriverAutodownload"] = True
        caps["appium:noReset"] = True
        caps["appium:chromeOptions"] = {"args": ["--no-first-run", "--no-default-browser-check", "--disable-fre"]}
        return caps
    # a hybrid app's WebView: Appium picks the ChromeDriver matching the WebView's Chrome version from a folder of
    # drivers (tools/chromedriver, or QPILOT_CHROMEDRIVER_DIR); downloading one is only allowed when the owner turns it
    # on (QPILOT_CHROMEDRIVER_AUTODOWNLOAD=1 - the Appium server must also allow 'chromedriver_autodownload')
    if "appium:chromedriverExecutable" not in caps:
        folder = os.environ.get("QPILOT_CHROMEDRIVER_DIR") or str(Path(__file__).resolve().parent.parent / "tools"
                                                                   / "chromedriver")
        if Path(folder).is_dir():
            caps["appium:chromedriverExecutableDir"] = str(Path(folder).resolve())
        if os.environ.get("QPILOT_CHROMEDRIVER_AUTODOWNLOAD") == "1":
            caps["appium:chromedriverAutodownload"] = True
    caps["appium:ensureWebviewsHavePages"] = True  # (only WebViews that show a page are offered as contexts)
    caps["appium:nativeWebScreenshot"] = True  # (a screenshot in a WebView context shows the real device screen)
    if config["app_mode"] == "apk":
        caps["appium:app"] = str(validate_apk(Path(config["apk_path"])))
        if config.get("account_mode") in {"existing", "create"}:
            caps["appium:noReset"] = True
            caps["appium:forceAppLaunch"] = True
    else:
        caps["appium:appPackage"] = config["package_name"]
        caps["appium:noReset"] = True
        caps["appium:forceAppLaunch"] = True
    if config["app_activity"]:
        caps["appium:appActivity"] = config["app_activity"]
    # The launcher can be a short-lived splash activity. Accept a handoff only
    # within this app; inspect_driver still verifies the foreground package.
    caps["appium:appWaitActivity"] = "*"
    caps["appium:appWaitDuration"] = 60000
    if config.get("package_name"):
        caps["appium:appWaitPackage"] = config["package_name"]
    return caps


class DeviceLock:
    """OS-held lock: it is automatically released even if the controlling process dies."""

    def __init__(self, device_id: str, *, recovery=False):
        self.recovery = recovery
        key = hashlib.sha256(device_id.encode()).hexdigest()
        self.path = Path(tempfile.gettempdir()) / "blowai-device-locks" / (key + ".lock")
        self.stream = None
        self.state_path = self.path.with_suffix(".state")

    def __enter__(self):
        self.path.parent.mkdir(exist_ok=True)
        self.stream = self.path.open("a+b")
        try:
            self.stream.seek(0, 2)
            if not self.stream.tell():
                self.stream.write(b"0")
                self.stream.flush()
            self.stream.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            self.stream.close()
            self.stream = None
            raise AndroidEnvironmentError(
                "The selected Android device is already controlled by another session."
            ) from e
        # A symlinked state file is never trusted (guards against a planted link); that stays a hard error.
        if self.state_path.is_symlink():
            self.__exit__()
            raise AndroidEnvironmentError(
                "Android session state is unsafe (unexpected link at the state path). Remove it and retry.")
        # A leftover marker means a prior session did not confirm teardown. But we only reach here holding the
        # exclusive OS lock, which a live session keeps for its whole lifetime and the OS releases when that
        # process dies. So a marker here is from a dead owner and is safe to reconcile automatically — otherwise
        # one crashed run would block every future run until someone deleted the file by hand.
        if self.state_path.exists() and not self.recovery:
            try:
                self.state_path.unlink(missing_ok=True)
            except OSError as e:
                self.__exit__()
                raise AndroidEnvironmentError(
                    "Android device/session is unavailable: a stale session marker could not be cleared. "
                    "Delete the .state file in the device-locks folder and retry.") from e
        return self

    def session_state(self, value):
        # Only while holding the OS lock; the persistent state survives process death.
        if value == "0":
            self.state_path.unlink(missing_ok=True)
            return
        # Atomically publish a durable marker before starting a remote session.
        # Failed replacement leaves the previous uncertainty marker intact.
        with tempfile.NamedTemporaryFile(dir=self.state_path.parent, delete=False) as out:
            temporary = Path(out.name)
            out.write(value.encode("ascii"))
            out.flush()
            os.fsync(out.fileno())
        try:
            os.replace(temporary, self.state_path)
        finally:
            temporary.unlink(missing_ok=True)

    def clear_confirmed(self, session_id):
        if self.state_path.is_file() and not self.state_path.is_symlink() and (
                self.state_path.read_bytes() == ("1:" + session_id).encode("ascii")):
            self.session_state("0")

    def __exit__(self, *_args):
        if self.stream is not None:
            self.stream.close()
            self.stream = None


class _LockedDriver:
    def __init__(self, driver, device_lock, client=None, cleanup_timeout=300):
        self.driver = driver
        self.device_lock = device_lock
        self.client = client
        self.cleanup_timeout = cleanup_timeout
        self.close_attempted = False
        self.close_error = None

    def __getattr__(self, name):
        return getattr(self.driver, name)

    def quit(self):
        if self.close_attempted:
            if self.close_error:
                raise self.close_error
            return
        self.close_attempted = True
        try:
            if self.client is not None:
                # A teardown may execute multiple bounded ADB commands.
                self.client.timeout = self.cleanup_timeout
            self.driver.quit()
            self.device_lock.session_state("0")
        except BaseException as exc:
            self.close_error = exc
            raise
        finally:
            self.device_lock.__exit__()


def _normalize_resolved_activity(package: str, component_line: str) -> str | None:
    """Turn `com.app/.Splash` or `com.app/com.app.Splash` into an Appium appActivity value."""
    if "/" not in component_line:
        return None
    activity = component_line.split("/", 1)[1].strip()
    if not activity:
        return None
    if activity.startswith("."):
        return activity
    if activity.startswith(package):
        return activity
    return activity


def launchable_activity(device_id: str, package: str) -> str | None:
    """Resolve the LAUNCHER activity for an installed package (SplashActivity, not a non-exported MainActivity)."""
    if not device_id or not PACKAGE_NAME.fullmatch(package or ""):
        return None
    adb = shutil.which("adb")
    if not adb:
        return None
    try:
        completed = subprocess.run(
            [adb, "-s", device_id, "shell", "cmd", "package", "resolve-activity", "--brief",
             "-c", "android.intent.category.LAUNCHER", package],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in (completed.stdout or "").splitlines():
        line = line.strip()
        if package in line and "/" in line:
            return _normalize_resolved_activity(package, line)
    return None


def create_session(config: dict):
    """One bounded UiAutomator2 session; all callers share the same device lock."""
    original = config
    config = validate_mobile_config(config)
    try:
        from appium import webdriver
        from appium.options.android import UiAutomator2Options
        from appium.webdriver.appium_connection import AppiumConnection
        from appium.webdriver.client_config import AppiumClientConfig
    except ImportError as e:
        raise AndroidEnvironmentError("Appium Python Client is missing. Install requirements.txt.") from e

    def _connect(cfg):
        options = UiAutomator2Options().load_capabilities(build_capabilities(cfg))
        # Chrome/UiAutomator startup can exceed an ordinary element-command timeout.
        client = AppiumClientConfig(remote_server_addr=cfg["appium_url"], timeout=cfg["session_timeout_s"])
        # AppiumConnection owns a separate class-level header dictionary, which
        # can shadow Selenium ClientConfig.extra_headers. Use an isolated class
        # so every request carries masking intent without changing other clients.
        class SensitiveConnection(AppiumConnection):
            extra_headers = {"X-Appium-Is-Sensitive": "1"}

            def execute(self, command, params):
                left = check_device_budget(teardown=command == "quit")
                previous = client.timeout
                if left is not None:
                    client.timeout = min(previous, left)
                try:
                    return super().execute(command, params)
                finally:
                    client.timeout = previous

        connection = SensitiveConnection(client_config=client)
        driver = webdriver.Remote(connection, options=options, client_config=client)
        client.timeout = cfg["command_timeout_s"]
        return driver, client

    check_device_budget()
    device_lock = DeviceLock(config["device_id"])
    device_lock.__enter__()
    try:
        device_lock.session_state("creating")
        try:
            driver, client = _connect(config)
        except BaseException as first:
            # MainActivity is often not exported; retry with the real LAUNCHER activity (SplashActivity).
            detail = str(first)
            if (
                config.get("app_mode") in ("installed", "apk")
                and config.get("package_name")
                and ("not exported" in detail or "Permission Denial" in detail)
            ):
                launcher = launchable_activity(config["device_id"], config["package_name"])
                current = (config.get("app_activity") or "").strip()
                aliases = {current, current.lstrip(".")}
                if current.startswith("."):
                    aliases.add(config["package_name"] + current)
                if launcher and launcher not in aliases:
                    retry = dict(config)
                    retry["app_activity"] = launcher
                    driver, client = _connect(retry)
                    # Persist onto both the validated config and the caller dict used by discovery/pytest.
                    config["app_activity"] = launcher
                    original["app_activity"] = launcher
                else:
                    raise
            else:
                raise
        session_id = getattr(driver, "session_id", None)
        if isinstance(session_id, str) and re.fullmatch(r"[A-Za-z0-9-]{1,128}", session_id):
            device_lock.session_state("1:" + session_id)
        locked = _LockedDriver(driver, device_lock, client, config["session_timeout_s"])
        if config["app_mode"] == "web":
            try:
                driver.set_page_load_timeout(20)
                driver.get(config["start_url"])
            except BaseException:
                close_session(locked)
                raise
        return locked
    except BaseException as e:
        device_lock.__exit__()
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        from .safety import redact

        hint = ""
        if "not exported" in str(e) or "Permission Denial" in str(e):
            hint = (
                " The configured activity is not exported; use the LAUNCHER/splash activity "
                "(leave activity blank or pick the app's launchable activity)."
            )
        raise AndroidEnvironmentError(
            f"Could not create an Appium session or launch the app: {redact(str(e))[:300]}{hint}"
        ) from e


def _driver_context(driver) -> str:
    """Appium context name; missing context is treated as native UI."""
    context = getattr(driver, "current_context", None)
    return context if isinstance(context, str) and context else "NATIVE_APP"


def native_ui_context(driver) -> bool:
    """True when CSS selectors must not be used (native UiAutomator hierarchy)."""
    context = _driver_context(driver)
    return context == "NATIVE_APP" or context.startswith("NATIVE")


def find_unique(driver, locator: dict):
    """A locator must select exactly one displayed element before it is usable."""
    from appium.webdriver.common.appiumby import AppiumBy

    if not isinstance(locator, dict) or "strategy" not in locator or "value" not in locator:
        raise ValueError("A locator needs strategy and value.")
    strategy = locator["strategy"]
    if strategy == "css" and native_ui_context(driver):
        raise ValueError(
            "CSS selectors belong to WebView or Android Chrome contexts, not native UI. "
            "Use accessibility_id, resource_id, text or xpath, or switch to a WebView context first."
        )
    strategies = {
        "accessibility_id": AppiumBy.ACCESSIBILITY_ID,
        "resource_id": AppiumBy.ID,
        "text": AppiumBy.ANDROID_UIAUTOMATOR,
        "xpath": AppiumBy.XPATH,
        "css": AppiumBy.CSS_SELECTOR,
    }
    if strategy not in strategies:
        raise ValueError(
            f"Unsupported locator strategy '{strategy}'. "
            "Native UI uses accessibility_id, resource_id, text or xpath; CSS is for WebView/Chrome only."
        )
    value = locator["value"]
    if strategy == "text":
        value = f"new UiSelector().text({json.dumps(value)})"
    found = [element for element in driver.find_elements(strategies[strategy], value)
             if element.is_displayed()]
    if not found and strategy == "text":  # (the same words with a space more or less around them)
        from .qa_runtime import _text_selector
        found = [element for element in driver.find_elements(strategies[strategy], _text_selector(locator["value"]))
                 if element.is_displayed()]
    if len(found) != 1:
        from selenium.common.exceptions import NoSuchElementException

        raise NoSuchElementException(
            f"The discovered {strategy} locator does not select one visible element."
        )
    return found[0]


def interaction_blocker(config: dict) -> str:
    """'' when user-like testing may run for this run, otherwise the plain reason it may not."""
    if not config.get("interaction_testing"):
        return "Test-build mode is off."
    if config.get("app_mode") == "web":
        # The ticked box is the person's confirmation that this is a test or demo website they may test. Each check
        # clears only this website's cookies and storage in Chrome, and stays inside the approved origin.
        return ""
    if config.get("app_mode") == "installed" and not re.fullmatch(r"emulator-\d+", config.get("device_id", "")):
        # Each user-like test starts from cleared app data; never clear an app on someone's real phone.
        return "For an app already installed on a physical phone, user-like testing is off (it resets app data). Use an emulator or upload the APK."
    return ""


def stop_app(driver, package: str, timeout_ms: int = 10000) -> bool:
    """Close the app before starting it again. Appium's terminate_app waits only 500 ms by default; an app with a
    running service takes longer (Google Clock, 2026-12-19: 3 of 8 tests ended in "still running after 500ms timeout",
    errors that were Qpilot's, not the app's). True = the app is no longer running; False = it could not be confirmed
    stopped (the caller re-activates it anyway, a warm start). A lost device is raised, never swallowed."""
    from .android_runtime import device_unavailable

    try:
        # Returns True when it terminated the app and False when the app was not running: either way it is not running.
        driver.execute_script("mobile: terminateApp", {"appId": package, "timeout": timeout_ms})
        return True
    except Exception as first:
        if device_unavailable(first):
            raise
    try:
        try:
            return bool(driver.terminate_app(package, timeout=timeout_ms))
        except TypeError:  # (a client without the timeout option)
            return bool(driver.terminate_app(package))
    except Exception as again:
        if device_unavailable(again):
            raise
        return False  # still running after the timeout, or an unknown teardown error: not confirmed stopped


def restart_app(driver, package: str) -> None:
    """Stop the app (allowing it time to close) and start it again."""
    stop_app(driver, package)
    driver.activate_app(package)


def reset_app_data(driver, package: str) -> None:
    """A fresh app, as after installation, so a test that changes data (a cart, a setting) starts from a known
    state. Runtime permissions the app already had are given back, so clearing does not add a permission prompt
    the app never showed before."""
    if not PACKAGE_NAME.fullmatch(package or ""):
        hint = (
            " The package looks corrupted by secret redaction; machine-readable Android artifacts must keep "
            "package identifiers intact."
            if package and "[REDACTED]" in package
            else ""
        )
        raise AndroidEnvironmentError("A valid app package is required before resetting its data." + hint)
    granted = []
    try:
        granted = [p for p in driver.execute_script("mobile: getPermissions", {"appPackage": package, "type": "granted"})
                   if isinstance(p, str) and p.removeprefix("android.permission.") in RUNTIME_PERMISSIONS][:40]
    except Exception:
        granted = []
    driver.execute_script("mobile: clearApp", {"appId": package})
    for permission in granted:  # one by one, so one refused permission does not stop the others
        try:
            driver.execute_script("mobile: changePermissions", {"appPackage": package, "permissions": [permission],
                                                                 "target": "pm", "action": "grant"})
        except Exception:
            pass
    driver.activate_app(package)


def close_session(driver) -> str:
    try:
        driver.quit()
    except Exception as e:
        from .safety import redact

        return "Session cleanup failed: " + redact(str(e))[:300]
    return ""


def capture_screenshot(driver, run_dir: Path, name: str, package_name: str | None = None) -> str | None:
    """Evidence stays inside the run. A failed capture must not mask the original failure."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Invalid evidence name")
    from .finalization import folder_is_linked
    path = run_dir / "screenshots" / (name + ".png")
    if folder_is_linked(run_dir) or folder_is_linked(path.parent) or path.is_symlink():
        return None
    path.parent.mkdir(exist_ok=True)
    try:
        if getattr(driver, "current_context", "NATIVE_APP") != "NATIVE_APP":
            # Like the native rule: a page is left out only while a box holds typed text, not because it has a box
            # (nearly every shop page has an empty search box).
            if driver.execute_script(
                    "const skip = ['hidden','submit','button','reset','image','checkbox','radio','range','color'];"
                    "return [...document.querySelectorAll('input,textarea')].some(e => !skip.includes((e.type || '')"
                    ".toLowerCase()) && e.value) || [...document.querySelectorAll('[contenteditable=true]')]"
                    ".some(e => (e.innerText || '').trim());"):
                return None
            if driver.save_screenshot(str(path)):
                _live_frame(run_dir, path)
                return path.relative_to(run_dir).as_posix()
            return None
        if package_name and driver.current_package != package_name:
            return None
        hierarchy = ElementTree.fromstring(driver.page_source)
        if any(
            node.attrib.get("text")
            and (node.attrib.get("password") == "true" or "edittext" in node.attrib.get("class", "").lower())
            for node in hierarchy.iter()
        ):
            return None
        if driver.save_screenshot(str(path)):
            _live_frame(run_dir, path)
            return path.relative_to(run_dir).as_posix()
    except Exception:
        pass
    return None


def _live_frame(run_dir: Path, shot: Path) -> None:
    """The device screen just captured (after the privacy checks above) is also the run's live frame
    (live/device.jpg: the Studio's Live Execution shows it; the frame endpoint sends PNG data with its real type)."""
    from .finalization import folder_is_linked
    folder = run_dir / "live"
    try:
        if folder_is_linked(run_dir) or (folder.exists() and folder_is_linked(folder)):
            return
        folder.mkdir(exist_ok=True)
        tmp = folder / "device.tmp"
        tmp.write_bytes(shot.read_bytes())
        tmp.replace(folder / "device.jpg")
    except OSError:
        pass


def _safe_text(node, kind: str) -> str:
    if kind == "input" or node.attrib.get("password", "false").lower() == "true":
        return ""
    return (node.attrib.get("text") or "")[:160]


def _android_scroll_axis(attributes: dict) -> str:
    """Read an exposed Android scroll orientation; unknown is handled by bounded runtime probes."""
    value = str(attributes.get("orientation", "")).strip().casefold()
    class_name = str(attributes.get("class", ""))
    if value in {"horizontal", "horizontalorientation", "h", "0"} or "Horizontal" in class_name or "ViewPager" in class_name:
        return "horizontal"
    if (value in {"vertical", "verticalorientation", "v", "1"}
            or "Vertical" in class_name
            or class_name.endswith("ScrollView")):
        return "vertical"
    return ""


def extract_screen(xml: str, package_name: str, device_id: str, activity: str = "") -> dict:
    """Normalize visible Android XML nodes; input contents are intentionally never copied."""
    try:
        root = ElementTree.fromstring(xml)
    except Exception as e:
        raise AndroidEnvironmentError(f"Could not parse Android UI hierarchy: {e}") from e
    elements = []
    element_nodes = []
    parents = {child: parent for parent in root.iter() for child in parent}
    def bounds(node_or_value):
        value = (node_or_value.attrib.get("bounds", "")
                 if hasattr(node_or_value, "attrib") else node_or_value)
        match = re.fullmatch(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", str(value or ""))
        return tuple(map(int, match.groups())) if match else None

    # Multi-window hierarchies may list the bottom system bar before the app.
    # Its bottom-right coordinates are large, but it is only a few pixels high.
    frames = [bounds(node) for node in root.iter()
              if node.attrib.get("class", "").endswith(("FrameLayout", "ViewGroup"))
              and node.attrib.get("package", package_name) == package_name
              and bounds(node) and bounds(node)[2] - bounds(node)[0] >= 300
              and bounds(node)[3] - bounds(node)[1] >= 300]
    viewport = max(frames, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), default=None)

    def rendered(node):
        if node.attrib.get("displayed", node.attrib.get("visible", "true")).lower() != "true":
            return False
        rect = bounds(node)
        clips = [viewport] if viewport else []
        ancestor = parents.get(node)
        while ancestor is not None:
            if ancestor.attrib.get("displayed", ancestor.attrib.get("visible", "true")).lower() != "true":
                return False
            if ancestor.attrib.get("scrollable") == "true" or ancestor.attrib.get("class", "").endswith(("ScrollView", "RecyclerView", "ViewPager", "WebView")):
                clip = bounds(ancestor)
                if clip:
                    clips.append(clip)
            ancestor = parents.get(ancestor)
        if rect is None:
            return True
        left, top, right, bottom = rect
        for clip in clips:
            left, top, right, bottom = max(left, clip[0]), max(top, clip[1]), min(right, clip[2]), min(bottom, clip[3])
        return right > left and bottom > top
    drawer_nodes = set()
    for candidate in root.iter():
        attrs = candidate.attrib
        if (attrs.get("class", "").endswith(("ViewGroup", "NavigationView"))
                and re.search(r"menu[-_ ](?:panel|drawer)|navigation[-_ ]drawer", attrs.get("content-desc", ""), re.I)
                and rendered(candidate)):
            drawer_nodes.update(candidate.iter())
            continue
        if (not attrs.get("class", "").endswith(("RecyclerView", "ListView", "NavigationView"))
                or not re.search(r"\b(menu|navigation)\b", attrs.get("content-desc", ""), re.I)
                or attrs.get("displayed") == "false"):
            continue
        owner = parents.get(candidate)
        while owner is not None and "DrawerLayout" not in owner.attrib.get("class", ""):
            owner = parents.get(owner)
        if owner is not None:
            drawer_nodes.update(candidate.iter())
    dialog_nodes = set()
    for candidate in root.iter():
        # The soft keyboard's own window also uses android:id/parentPanel (Gboard does); it is not a dialog over the app.
        window = candidate.attrib.get("package", "")
        if window != package_name and IME_PACKAGE.search(window):
            continue
        if (candidate.attrib.get("resource-id") == "android:id/parentPanel"
                or candidate.attrib.get("class") in ("android.app.Dialog", "android.app.AlertDialog")) and rendered(candidate):
            dialog_nodes.update(candidate.iter())
    if dialog_nodes:
        drawer_nodes.clear()
    # Native tab widgets and React Native bottom bars expose sibling buttons.
    # Require a Home anchor and at least three buttons in the same direct group;
    # a standalone Login/Submit button is never promoted to navigation.
    tab_nodes = set()
    for parent in root.iter():
        buttons = [child for child in parent if child.attrib.get("class") in
                   ("android.widget.Button", "android.widget.TabWidget")]
        has_home_anchor = any(
            re.match(r"\s*home(?=\s*(?:$|tab\b))",
                     child.attrib.get("content-desc") or child.attrib.get("text") or "", re.I)
            for child in buttons
        )
        if len(buttons) >= 3 and has_home_anchor:
            tab_nodes.update(buttons)

    def xpath_literal(value):
        if "'" not in value:
            return "'" + value + "'"
        if '"' not in value:
            return '"' + value + '"'
        return "concat(" + ', "\'", '.join("'" + part + "'" for part in value.split("'")) + ")"

    node_positions = {node: str(index) for index, node in enumerate(root.iter())}
    seen_toasts = set()
    for node in root.iter():
        attrs = node.attrib
        class_name = attrs.get("class", "")
        android_toast = class_name == "android.widget.Toast"
        if attrs.get("package") and attrs["package"] != package_name and not android_toast:
            continue
        resource_id = attrs.get("resource-id", "")
        description = attrs.get("content-desc", "")
        text = attrs.get("text", "")
        if android_toast and text.strip().casefold() == "toast message":
            continue  # UiAutomator2 adds this placeholder alongside the actual notification text.
        if android_toast and text in seen_toasts:
            continue
        if android_toast:
            seen_toasts.add(text)
        if attrs.get("password", "false").lower() == "true":
            if description == text:
                description = ""
            text = ""
        if not (class_name or resource_id or description or text):
            continue
        lower = class_name.lower()
        # Spinners and radio rows are form choices, not free-text inputs or generic buttons.
        choice_kind = (
            "spinner" if "spinner" in lower
            else "radio" if "radiobutton" in lower or lower.endswith("radiobutton")
            else ""
        )
        kind = (
            "input"
            if any(word in lower for word in ("edittext", "textfield"))
            else "choice"
            if choice_kind
            else "button"
            if "button" in lower or attrs.get("clickable") == "true"
            else "text"
            if "textview" in lower or android_toast
            else "element"
        )
        visible = rendered(node)
        enabled = attrs.get("enabled", "true").lower() == "true"
        clickable = attrs.get("clickable", "false").lower() == "true"
        locators = []
        if android_toast and text:
            locators.append({"strategy": "xpath", "value": f"//android.widget.Toast[@text={xpath_literal(text)}]"})
        if resource_id and not android_toast:
            locators.append({"strategy": "resource_id", "value": resource_id})
        if description and not android_toast:
            locators.append({"strategy": "accessibility_id", "value": description})
        if text and kind != "input" and len(text) <= 160 and not android_toast:
            locators.append({"strategy": "text", "value": text})
        if (not locators and (attrs.get("bounds") or attrs.get("scrollable") == "true")
                and re.fullmatch(r"[A-Za-z0-9_.$]+", class_name)):
            locators.append({"strategy": "xpath", "value": f"//*[@class='{class_name}']"})
        ancestor = node
        within_webview = False
        while ancestor is not None:
            if ancestor.attrib.get("class", "").endswith("WebView"):
                within_webview = ancestor is not node
                break
            ancestor = parents.get(ancestor)
        elements.append(
            {
                "type": kind,
                "class_name": class_name,
                "resource_id": resource_id,
                "accessibility_id": description,
                "text": _safe_text(node, kind),
                "visible": visible,
                "enabled": enabled,
                "clickable": clickable,
                "scrollable": attrs.get("scrollable", "false").lower() == "true",
                "scroll_axis": _android_scroll_axis(attrs),
                "checkable": attrs.get("checkable", "false").lower() == "true",
                "checked": attrs.get("checked", "false").lower() == "true",
                "selected": attrs.get("selected", "false").lower() == "true",
                "input_capable": kind == "input",
                # What an input box is for (its hint, never its contents) and whether it hides what is typed.
                "password": attrs.get("password", "false").lower() == "true",
                "required": attrs.get("required", "false").lower() == "true",
                "hint": (attrs.get("hint") or "")[:100] if kind == "input" else "",
                "choice_kind": choice_kind,
                "navigation_role": "tab" if node in tab_nodes or class_name == "android.app.ActionBar$Tab"
                    else "menu_item" if node in drawer_nodes and clickable and kind != "input" else "",
                "outside_active_drawer": bool(drawer_nodes and node not in drawer_nodes),
                "outside_active_dialog": bool(dialog_nodes and node not in dialog_nodes),
                "bounds": attrs.get("bounds"),
                "within_webview": within_webview,
                "text_comparable": kind != "input" and len(text) <= 160 and any(c.isalnum() for c in text),
                "android_toast": android_toast,
                "locators": locators,
            }
        )
        element_nodes.append(node)
        owner = parents.get(node)
        ancestors = []
        while owner is not None:
            ancestors.append(node_positions[owner])
            owner = parents.get(owner)
        elements[-1]['form_ancestors'] = ancestors
        owner = parents.get(node)
        in_list = False
        while owner is not None:
            in_list = in_list or 'ListView' in owner.attrib.get('class', '')
            owner = parents.get(owner)
        if class_name.endswith('TextView') and resource_id == 'android:id/text1' and in_list:
            elements[-1]['native_choice_option'] = True
        if class_name.endswith('Spinner'):
            labels = [child.attrib.get('text', '') for child in node.iter()
                      if child is not node and child.attrib.get('class', '').endswith('TextView')
                      and rendered(child) and child.attrib.get('text')]
            elements[-1]['selected_text'] = labels[0] if len(labels) == 1 else ''
        if class_name.endswith('RadioButton'):
            owner = parents.get(node)
            while owner is not None and not owner.attrib.get('class', '').endswith('RadioGroup'):
                owner = parents.get(owner)
            if owner is not None:
                elements[-1]['choice_group'] = owner.attrib.get('resource-id') or node_positions[owner]
    locator_counts = Counter((loc["strategy"], loc["value"]) for e in elements if e["visible"] for loc in e["locators"])
    text_counts = Counter(e["text"] for e in elements if e["visible"] and e["type"] == "text" and e["text"])

    node_elements = dict(zip(element_nodes, elements))
    for node, element in zip(element_nodes, elements):
        unique = [loc for loc in element["locators"] if locator_counts[(loc["strategy"], loc["value"])] == 1]
        if not unique and (element["resource_id"] or element["accessibility_id"]):
            attribute = "resource-id" if element["resource_id"] else "content-desc"
            target_value = element["resource_id"] or element["accessibility_id"]
            ancestor = parents.get(node)
            for _ in range(3):
                if ancestor is None:
                    break
                matches = [n for n in ancestor.iter() if n.attrib.get(attribute) == target_value]
                if len(matches) == 1:
                    for anchor in ancestor.iter():
                        label = anchor.attrib.get("text", "")
                        anchor_attribute = "text"
                        if (not label or text_counts[label] != 1 or "textview" not in anchor.attrib.get("class", "").lower()):
                            label = anchor.attrib.get("content-desc", "")
                            anchor_attribute = "content-desc"
                            if locator_counts[("accessibility_id",label)] != 1:
                                continue
                        if (not label or len(label) > 160 or not any(c.isalnum() for c in label)
                                or "edittext" in anchor.attrib.get("class", "").lower()
                                or anchor.attrib.get("password") == "true"):
                            continue
                        cursor, hops = anchor, 0
                        while cursor is not ancestor and cursor in parents:
                            cursor, hops = parents[cursor], hops + 1
                        selector = "//*[@" + anchor_attribute + "=" + xpath_literal(label) + "]" + "/.." * hops
                        selector += "//*[@" + attribute + "=" + xpath_literal(target_value) + "]"
                        unique = [{"strategy":"xpath", "value":selector}]
                        break
                if unique:
                    break
                ancestor = parents.get(ancestor)
        element["locators"] = unique + [loc for loc in element["locators"] if loc not in unique]
        element["locator_unique"] = bool(unique)
        ancestor = parents.get(node)
        while ancestor is not None:
            if (ancestor.attrib.get('scrollable') == 'true'
                    or ancestor.attrib.get('class', '').endswith(('ScrollView', 'RecyclerView', 'ViewPager', 'ViewPager2'))):
                description = ancestor.attrib.get('content-desc', '')
                resource = ancestor.attrib.get('resource-id', '')
                container = ({'strategy': 'accessibility_id', 'value': description}
                             if description and locator_counts[('accessibility_id', description)] == 1 else
                             {'strategy': 'resource_id', 'value': resource}
                             if resource and locator_counts[('resource_id', resource)] == 1 else None)
                ancestor_element = node_elements.get(ancestor)
                if (container is None and ancestor_element and ancestor_element.get('locator_unique')
                        and ancestor_element.get('locators')):
                    container = ancestor_element['locators'][0]
                axis = _android_scroll_axis(ancestor.attrib)
                target = {'container': container} if container else (
                    {'bounds': ancestor.attrib.get('bounds')} if bounds(ancestor) else None
                )
                if target:
                    direction = ('left' if element['visible'] else 'right') if axis == 'horizontal' else (
                        'up' if element['visible'] else 'down'
                    )
                    element['scroll_hint'] = {**target, 'direction': direction, 'axis': axis}
                if container:
                    element['scroll_container_locator'] = container
                element['in_scroller'] = description or resource or ancestor.attrib.get('class', '')
                break
            ancestor = parents.get(ancestor)
    from .android_dynamic import locator_confidence

    for element in elements:
        element["locator_confidence"] = locator_confidence((element.get("locators") or [None])[0])
    signatures = sorted(
        (e["class_name"], e["resource_id"], e["accessibility_id"], e["text"]) for e in elements if e["visible"]
    )
    def title_text(element):
        return (element["type"] == "text" and element["visible"] and not element["outside_active_dialog"]
                and not element.get("android_toast") and any(char.isalpha() for char in element["text"]))

    def screen_label(value):
        label = " ".join(str(value or "").split())
        if (not label or len(label) > 100 or not any(char.isalpha() for char in label)
                or re.search(r"(?:failed to load|exception|request[_ -]?id|trace[_ -]?id)", label, re.I)
                or re.search(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", label)
                or re.search(r"\+?\d[\d\s().-]{7,}\d", label)):
            return ""
        return label

    def stable_heading(value):
        label = screen_label(value)
        if (not label
                or re.match(r"^(?:hello|hi|hey|welcome|good (?:morning|afternoon|evening))\b", label, re.I)
                or re.search(r"\b(?:today|yesterday|just now|\d{1,2}:\d{2}|\d{4}-\d{2}-\d{2})\b", label, re.I)):
            return ""
        return label

    first_text = ""
    for element in elements:
        if title_text(element):
            first_text = stable_heading(element["text"])
            if first_text:
                break
    loading = bool(re.fullmatch(r"\s*(?:loading|please wait|starting|splash)[.\s…!]*", first_text, re.I))
    screen_name = first_text or activity or "Android screen"
    tab_element = next((e for e in elements if e["navigation_role"] == "tab" and e["selected"]
                        and e["visible"] and not e["outside_active_dialog"] and not e["outside_active_drawer"]), None)
    tab_label = (tab_element.get("accessibility_id") or tab_element.get("text") or "") if tab_element else ""
    tab_label = re.sub(r"\btab\s+\d+\s+of\s+\d+\b", "", tab_label, flags=re.I)
    selected_tab = screen_label(tab_label)
    containers = sorted({e["accessibility_id"] for e in elements if e["visible"] and e["type"] == "element"
                         and re.search(r"(?:^|[-_\s])(?:screen|page)(?:$|[-_\s])", e["accessibility_id"], re.I)
                         and not e["within_webview"]})
    identity = ["container", *containers] if containers else []
    if selected_tab and activity and not loading:
        identity = ([*identity, "tab", selected_tab.casefold()[:80]] if identity else
                    ["activity", activity, "tab", selected_tab.casefold()[:80]])
    # Native apps often omit a labelled page container. A stable heading plus
    # activity keeps the same page identifiable while a scroll reveals new rows.
    # The heading comes from the app's own views: text inside an embedded web page (a rotating banner) changes
    # without the native screen changing.
    # Only text that stays put while the list scrolls (a toolbar title) names the screen: run
    # android_20261109_181718_321078 lost "the same screen" after a scroll because the first visible text had moved.
    fixed_heading = next((stable_heading(e["text"]) for e in elements if title_text(e)
                          and not e["within_webview"] and not e.get("in_scroller")
                          and stable_heading(e["text"])), "")
    scroller = next((e["in_scroller"] for e in elements if e.get("in_scroller")), "")
    native_heading = next((stable_heading(e["text"]) for e in elements if title_text(e)
                           and not e["within_webview"] and stable_heading(e["text"])), "")
    if identity and fixed_heading and not loading:
        # One scroll-view description can be shared by many screens (My Demo App: "Scrollview manages views in
        # given screen size" on Products AND Login, run android_20261110_110821_90cd6d, so Login was taken for
        # Products and its form never tested): the fixed heading tells them apart.
        identity = [*identity, "heading", fixed_heading.casefold()[:120]]
    if not identity and activity and not loading:
        if fixed_heading:
            identity = ["activity", activity, "heading", fixed_heading.casefold()[:120]]
        elif scroller and native_heading:
            identity = ["activity", activity, "scroller", scroller[:120]]
        elif native_heading:
            identity = ["activity", activity, "heading", native_heading.casefold()[:120]]
    # A shared scroll-view shell can contain a product, Login or Signup. Keep
    # forms distinct without putting entered values into the screen identity.
    form_fields = sorted((e["class_name"], e["resource_id"] or e["accessibility_id"] or e.get("hint", ""), e["password"])
                         for e in elements if e["input_capable"] and not e["within_webview"]
                         and not e["outside_active_drawer"] and not e["outside_active_dialog"])
    choice_fields = sorted((e["class_name"], e["resource_id"] or e["accessibility_id"] or e.get("hint", ""),
                            e.get("choice_kind") or "")
                           for e in elements if e.get("type") == "choice" and not e["within_webview"]
                           and not e["outside_active_drawer"] and not e["outside_active_dialog"])
    action_pattern = r"\s*(?:log ?in|sign ?in|sign ?up|register|create (?:an? )?account|submit|continue|next|search|save|send)\s*"
    form_action = next((screen_label(e.get("accessibility_id") or e["text"])
                        for e in elements if e["clickable"] and not e["input_capable"]
                        and not e["within_webview"] and not e["outside_active_dialog"]
                        and re.fullmatch(action_pattern, screen_label(e.get("accessibility_id") or e["text"]), re.I)), "")
    if (form_fields or choice_fields) and not drawer_nodes and not loading:
        form_actions = sorted((e["resource_id"] or e["accessibility_id"],
                               screen_label(e.get("accessibility_id") or e["text"]).casefold())
                              for e in elements if e["clickable"] and not e["input_capable"]
                              and not e["within_webview"] and not e["outside_active_dialog"]
                              and re.fullmatch(action_pattern, screen_label(e.get("accessibility_id") or e["text"]), re.I))
        schema = json.dumps({"fields": form_fields, "choices": choice_fields, "actions": form_actions},
                            ensure_ascii=True, separators=(",", ":"))
        identity = [*identity, "form", hashlib.sha256(schema.encode()).hexdigest()[:16]]
    search_input = next((e for e in elements if e["visible"] and e["input_capable"] and not e["within_webview"]
                         and re.search(r"search", e.get("hint", "") + " " + e.get("accessibility_id", ""), re.I)), None)
    search_overlay = bool(search_input and (search_input["outside_active_dialog"] or not selected_tab))
    if search_overlay and activity and not drawer_nodes and not loading:
        identity = [*identity, "search_overlay"] if identity else ["activity", activity, "search_overlay"]
    heading_candidates = []
    for index, element in enumerate(elements):
        label = stable_heading(element.get("accessibility_id") or element["text"])
        if (not label or not element["visible"] or element["clickable"] or element["input_capable"]
                or element["within_webview"] or element["outside_active_drawer"]
                or element["outside_active_dialog"] or element.get("android_toast") or element.get("in_scroller")):
            continue
        if (element["type"] == "element"
                and re.search(r"(?:^|[-_\s])(?:screen|page)(?:$|[-_\s])", element.get("accessibility_id", ""), re.I)):
            continue
        rect = bounds(element.get("bounds"))
        heading_candidates.append((rect[1] if rect else 0, index, label))
    semantic_heading = min(heading_candidates)[2] if heading_candidates else ""
    if semantic_heading and activity and not loading:
        normalized_heading = semantic_heading.casefold()[:120]
        if (selected_tab or identity[:1] == ["container"]) and not search_overlay and not drawer_nodes \
                and normalized_heading not in identity:
            identity = [*identity, "semantic_heading", normalized_heading]
        elif not identity:
            identity = ["activity", activity, "heading", normalized_heading]
    form_title = ("Sign Up" if re.fullmatch(r"\s*sign ?up\s*", form_action, re.I) else
                  "Login" if re.fullmatch(r"\s*(?:log ?in|sign ?in)\s*", form_action, re.I) else
                  form_action.title())
    screen_name = (first_text or (form_title + " form" if form_title and form_fields else "")
                   or ("Search" if search_overlay else "")
                   or (f"{selected_tab} — {semantic_heading}" if selected_tab and semantic_heading
                       and semantic_heading.casefold() != selected_tab.casefold() else selected_tab)
                   or semantic_heading or activity or "Android screen")
    if any(e["visible"] and e["class_name"].endswith("WebView") for e in elements):
        identity, screen_name = ["embedded_webview", *identity], "Embedded web content"
    if drawer_nodes:
        screen_name = "Navigation menu"
        identity = ["drawer", *sorted({e["accessibility_id"] for e in elements if not e["outside_active_drawer"] and e["accessibility_id"]})]
    if any(e["visible"] and e["resource_id"] in ("android:id/alertTitle", "android:id/parentPanel") for e in elements):
        identity = ["dialog", first_text.casefold()[:120], *identity]
    fingerprint = json.dumps(signatures, ensure_ascii=True, separators=(",", ":"))
    screen = {
        "platform": "android",
        "package_name": package_name,
        "device_id": device_id,
        "activity": activity,
        "screen_name": screen_name[:100],
        "identity": identity,
        "loading": loading,
        "fingerprint": fingerprint,
        "elements": elements,
    }
    from .android_dynamic import stable_fingerprint

    screen["stable_fingerprint"] = stable_fingerprint(screen)
    return screen


def safe_navigation_elements(screen: dict) -> list[dict]:
    """Clickable controls allowed for bounded exploration after risky-action filtering."""
    out = []
    has_visible_inputs = any(e.get("visible") and e.get("input_capable") for e in screen.get("elements", []))
    has_login_submit = any(e.get("visible") and e.get("clickable")
                           and re.search(r"\blog ?in\b|\bsign ?in\b", e.get("text", "") + " " + e.get("accessibility_id", ""), re.I)
                           for e in screen.get("elements", []))
    # A catalogue: a list widget, or several product pictures (one per card) on the screen. A single product
    # picture belongs to a detail screen, where it may open an image viewer outside the app.
    has_product_list = any(
        e.get("visible") and e.get("class_name", "").endswith(("RecyclerView", "GridView"))
        for e in screen.get("elements", [])
    ) or sum(bool(e.get("visible") and re.search(r"\bproduct image\b", " ".join(
        (e.get("text") or "", e.get("accessibility_id") or "")), re.I)) for e in screen.get("elements", [])) >= 2
    # In a catalog, sample the first, a middle and the last product (not just the first): a crash or data bug that
    # hits only some items is otherwise missed (My Demo App, 2026-12-18: opening products 7-24 crashes the app, but
    # discovery only ever opened the first). Still bounded (at most 3), so it does not explore every card.
    product_image_ids = []
    if has_product_list and not screen.get("web_url"):
        for element in screen.get("elements", []):
            if element.get("within_webview"):
                continue
            resource = (element.get("resource_id") or "").rsplit("/", 1)[-1]
            lab = " ".join((element.get("text") or "", element.get("accessibility_id") or "", resource))
            lab = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", lab).replace("_", " ")
            if (re.search(r"\bproduct image\b", lab, re.I) and element.get("visible") and element.get("clickable")
                    and element.get("enabled") and element.get("locators") and element.get("locator_unique", True)):
                product_image_ids.append(element.get("id"))
    sampled_product_images = ({product_image_ids[i] for i in (0, len(product_image_ids) // 2, len(product_image_ids) - 1)}
                              if product_image_ids else set())
    for element in screen.get("elements", []):
        if element.get("within_webview"):
            continue  # Embedded DOM interaction belongs to an explicitly approved hybrid flow.
        if screen.get("web_url"):
            if element.get("safe_web_navigation") and element.get("visible") and element.get("enabled"):
                out.append(element)
            continue
        resource = (element.get("resource_id") or "").rsplit("/", 1)[-1]
        primary = element.get("text") or element.get("accessibility_id") or ""
        label = " ".join((element.get("text") or "", element.get("accessibility_id") or "", resource))
        label = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", label).replace("_", " ")
        # Product images are navigation in a catalog, but can open external
        # image content from a product detail page. Keep discovery in-app.
        product_image = bool(re.search(r"\bproduct image\b", label, re.I))
        if product_image and (not has_product_list or element.get("id") not in sampled_product_images):
            continue
        explicit_login_screen = primary.strip().casefold() in {
            "open login screen",
            "open log in screen",
            "open sign in screen",
        }
        risks = [re.sub(r"\s+", "", match.group().casefold()) for match in RISKY_ACTION.finditer(label)]
        navigation_tab = element.get("navigation_role") == "tab"
        navigation_menu = element.get("navigation_role") == "menu_item"
        login_menu = element.get("navigation_role") == "menu_item" and bool(re.search(r"\blog ?in\b|\bsign ?in\b", primary, re.I))
        signup_menu = element.get("navigation_role") == "menu_item" and bool(
            re.search(r"\bsign ?up\b|\bregister\b|\bregistration\b", primary, re.I)
        )
        signup_entry = bool(re.search(r"\bsign ?up\b|\bregister\b|\bregistration\b|\bcreate account\b", primary, re.I)) \
            and (not has_visible_inputs or signup_menu or has_login_submit)
        permitted = not risks or (explicit_login_screen or navigation_tab or login_menu) and set(risks) <= {"login", "signin"}
        permitted = permitted or signup_menu and set(risks) <= {"signup", "register"}
        permitted = permitted or signup_entry and set(risks) <= {"signup", "register", "create"}
        if (
            element.get("visible")
            and not element.get("outside_active_drawer")
            and not element.get("outside_active_dialog")
            and element.get("enabled")
            and element.get("clickable")
            and not element.get("input_capable")
            and element.get("locators")
            and element.get("locator_unique", True)
            and permitted
            and (navigation_tab or navigation_menu or login_menu or signup_menu or signup_entry or explicit_login_screen
                 or SAFE_NAVIGATION.search(label))
        ):
            out.append(element)
    return out


def recover_system_ui(driver, xml: str | None = None) -> bool:
    """Only the platform's known System UI ANR Wait button may be dismissed here."""
    source = xml if xml is not None else getattr(driver, "page_source", "")
    if not isinstance(source, str) or not source.strip():
        return False
    tree = ElementTree.fromstring(source)
    platform = [node for node in tree.iter() if node.attrib.get("package") in ("android", "com.android.systemui")]
    text = " ".join(node.attrib.get("text", "") for node in platform)
    if re.search(r"Process system\s+isn['’]t responding", text, re.I):
        raise AndroidEnvironmentError(
            "Android's system process is not responding. Restart the selected emulator/device before testing; "
            "the application has not been verified."
        )
    if not re.search(r"System UI\s+isn['’]t responding", text, re.I):
        return False
    nodes = [node for node in platform if node.attrib.get("resource-id") == "android:id/aerr_wait"]
    if len(nodes) != 1:
        raise AndroidEnvironmentError("Android System UI is unresponsive; its safe Wait control could not be identified")
    recoveries = getattr(driver, "_blowai_platform_recoveries", [])
    if len(recoveries) >= 2:
        raise AndroidEnvironmentError("Android System UI repeatedly stopped responding; restart the test device")
    buttons = [e for e in driver.find_elements("id", "android:id/aerr_wait") if e.is_displayed()]
    if len(buttons) != 1:
        raise AndroidEnvironmentError("The platform Wait control is not uniquely visible")
    buttons[0].click()
    driver._blowai_platform_recoveries = [*recoveries, {"kind": "system_ui_anr", "action": "Wait"}]
    print("[android] Recovered a blocking Android System UI dialog using its Wait control.", flush=True)
    return True


IME_PACKAGE = re.compile(r"inputmethod|keyboard|\.ime\b|honeyboard|swiftkey|gboard", re.I)
PERMISSION_PACKAGE = re.compile(r"permissioncontroller|packageinstaller", re.I)
DENY_BUTTONS = ("permission_deny_button", "permission_deny_and_dont_ask_again_button", "permission_deny_once_button")


def bring_app_back(driver, config: dict) -> str:
    """What is in front instead of the app, after the harmless cases were handled: '' when the app is in front.
    The soft keyboard reports its own package while a box has focus: it is hidden. In test mode an Android permission
    prompt is declined (never allowed) and noted. Anything else is another app: only its package name is returned,
    nothing of its screen is read."""
    expected = config.get("package_name")
    for _ in range(3):
        actual = getattr(driver, "current_package", expected)
        if not expected or actual == expected:
            return ""
        if IME_PACKAGE.search(actual or ""):
            try:
                driver.hide_keyboard()
            except Exception:
                driver.back()
            continue
        if PERMISSION_PACKAGE.search(actual or "") and config.get("interaction_testing") and not interaction_blocker(config):
            # The prompt can still be opening right after the tap (run android_20261110_110821_90cd6d): wait for
            # its Don't allow button for a few seconds before deciding it is another app.
            buttons, wait_until = [], time.monotonic() + 6
            while True:
                for button in DENY_BUTTONS:
                    buttons = [e for e in driver.find_elements("id", f"com.android.permissioncontroller:id/{button}")
                               if e.is_displayed()]
                    if buttons:
                        break
                if buttons or time.monotonic() >= wait_until or not PERMISSION_PACKAGE.search(
                        getattr(driver, "current_package", "") or ""):
                    break
                time.sleep(.5)
            if not buttons:
                actual = getattr(driver, "current_package", expected)
                if actual == expected:
                    return ""
                return actual
            prompt = ""
            try:
                found = driver.find_elements("id", "com.android.permissioncontroller:id/permission_message")
                prompt = found[0].text if found else ""
            except Exception:
                prompt = ""
            buttons[0].click()
            driver.__dict__.setdefault("_blowai_declined", []).append((prompt or "a permission")[:160])
            time.sleep(.5)
            continue
        return actual
    actual = getattr(driver, "current_package", expected)
    return "" if actual == expected else actual


def inspect_driver(driver, config: dict) -> dict:
    """Check the actual foreground package BEFORE reading the hierarchy of that app."""
    try:
        if config.get("app_mode") == "web":
            from .android_web import inspect_web
            return inspect_web(driver, config)
        check_device_budget()
        actual = driver.current_package
        if actual in ("android", "com.android.systemui"):
            recover_system_ui(driver)
            actual = driver.current_package
        expected = config.get("package_name")
        if expected and actual != expected:
            actual = bring_app_back(driver, config) or expected
        if expected and actual != expected:
            # The package name only - nothing of the other app's screen is read.
            raise AndroidEnvironmentError(
                f"Navigation left the selected application ({actual} came to the front); external content was "
                "not inspected."
            )
        source = driver.page_source
        if recover_system_ui(driver, source):
            source = driver.page_source
        screen = extract_screen(source, actual, config["device_id"], driver.current_activity)
        screen["android_version"] = getattr(driver, "capabilities", {}).get("platformVersion")
        return screen
    except AndroidEnvironmentError:
        raise
    except Exception as e:
        from .safety import redact

        raise AndroidEnvironmentError("Could not inspect the Android screen: " + redact(str(e))[:300]) from e
