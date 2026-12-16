import json
import threading
import time

import pytest

from backend import android, android_pipeline, android_session_recovery


def test_stalled_device_has_a_finite_receipt(tmp_path, monkeypatch):
    release = threading.Event()
    finished = threading.Event()
    def stalled(config):
        release.wait(5)
        try:
            android.check_device_budget()
        except android.AndroidEnvironmentError:
            finished.set()
            raise

    monkeypatch.setattr(android_pipeline, "create_session", stalled)
    start = time.monotonic()
    try:
        with pytest.raises(android.AndroidEnvironmentError, match="deadline"):
            android_pipeline.discovery_agent(dict(config=dict(discovery_timeout_s=1), run_dir=str(tmp_path)))
        assert time.monotonic() - start < 3
        receipt = json.loads((tmp_path / "device_deadline.json").read_text())
        assert receipt["status"] == "watchdog_timeout" and receipt["cleanup"] == "unconfirmed"
    finally:
        release.set()
    assert finished.wait(2)


def test_retry_budget_preserves_unknown_session(tmp_path, monkeypatch):
    monkeypatch.setattr(android.tempfile, "gettempdir", lambda: str(tmp_path))
    with android.DeviceLock("emulator-5554") as lock:
        lock.session_state("creating")
    attempts = []
    def refuse(*args, **kwargs):
        attempts.append(kwargs)
        raise android_session_recovery.requests.ConnectionError()
    monkeypatch.setattr(android_session_recovery.requests.Session, "get", refuse)
    with pytest.raises(android.AndroidEnvironmentError, match="Quarantine retained"):
        android_session_recovery.recover("emulator-5554", "http://127.0.0.1:4723", confirmed=True)
    assert len(attempts) == 3 and lock.state_path.exists()
