"""Explicit recovery for an owned disposable emulator after unconfirmed Appium cleanup.

This command never starts, stops or deletes remote sessions. It clears only the
local device quarantine after the operator confirms both owned processes were
restarted and the local Appium status endpoint reports readiness.
"""
import argparse
import re

import requests

from .android import AndroidEnvironmentError, DeviceLock, _local_appium_url


def recover(device_id, appium_url, *, confirmed=False):
    if not confirmed or not re.fullmatch(r"emulator-\d+", device_id):
        raise AndroidEnvironmentError("Confirm restart of your own disposable emulator and local Appium server")
    url = _local_appium_url(appium_url)
    with DeviceLock(device_id, recovery=True) as lock:
        if not lock.state_path.exists():
            return False
        with requests.Session() as client:
            client.trust_env = False
            response = client.get(url.rstrip("/") + "/status", timeout=(3, 10))
        if response.status_code != 200 or response.json().get("value", {}).get("ready") is not True:
            raise AndroidEnvironmentError("Local Appium readiness could not be established; quarantine retained")
        lock.session_state("0")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device-id", required=True)
    parser.add_argument("--appium-url", default="http://127.0.0.1:4723")
    parser.add_argument("--confirm-owned-restart", action="store_true")
    args = parser.parse_args()
    try:
        recovered = recover(args.device_id, args.appium_url, confirmed=args.confirm_owned_restart)
    except (AndroidEnvironmentError, requests.RequestException, ValueError) as exc:
        # Do not include server responses or device state values in the terminal.
        parser.exit(1, f"Recovery not performed ({type(exc).__name__}). Quarantine retained.\n")
    print("Owned emulator quarantine cleared." if recovered else "No quarantine marker present.")


if __name__ == "__main__":
    main()
