"""R0-d: a cleanup adapter is chosen only by explicit configuration - never by the target's address."""
from __future__ import annotations

from backend import data_lifecycle as dl


def _which(fn) -> str:
    return getattr(fn, "__qualname__", "").split(".<locals>")[0]


def test_the_targets_address_never_selects_an_adapter(tmp_path, monkeypatch):
    for key in ("QPILOT_CLEANUP_ADAPTER", "QPILOT_CLEANUP_URL", "ADMIN_PORTAL_URL"):
        monkeypatch.delenv(key, raising=False)
    import tests.lifecycle_adapters  # noqa: F401  (registers 'admin_portal', as a plugin would)
    for source in ("http://127.0.0.1:8768/", "http://adminportal.local/users", "http://admin-portal.test/"):
        chosen = dl.choose_remote_delete(tmp_path, {"url": source, "source": source})
        assert _which(chosen) == "created_jsonl_delete", source


def test_explicit_configuration_selects_the_registered_adapter(tmp_path, monkeypatch):
    import tests.lifecycle_adapters  # noqa: F401
    monkeypatch.delenv("QPILOT_CLEANUP_ADAPTER", raising=False)
    monkeypatch.setenv("ADMIN_PORTAL_URL", "http://127.0.0.1:9/")  # (the older explicit setting still works)
    assert _which(dl.choose_remote_delete(tmp_path, {})) == "admin_portal_delete"
    monkeypatch.delenv("ADMIN_PORTAL_URL")
    monkeypatch.setenv("QPILOT_CLEANUP_ADAPTER", "tests.lifecycle_adapters:demo_store_cart_delete")
    monkeypatch.setenv("QPILOT_CLEANUP_URL", "http://127.0.0.1:9/")
    # (a named plugin factory is imported and called with the configured address; this one needs a cookie too)
    try:
        dl.choose_remote_delete(tmp_path, {})
    except TypeError as error:
        assert "sid_cookie" in str(error)
    monkeypatch.setenv("QPILOT_CLEANUP_ADAPTER", "not_registered")
    assert _which(dl.choose_remote_delete(tmp_path, {})) == "created_jsonl_delete"


def test_a_registered_plugin_is_used_and_names_are_validated(tmp_path, monkeypatch):
    calls = []
    dl.register_cleanup_adapter("my_portal", lambda url: calls.append(url) or (lambda record: {"deleted": False}))
    monkeypatch.setenv("QPILOT_CLEANUP_ADAPTER", "my_portal")
    monkeypatch.setenv("QPILOT_CLEANUP_URL", "https://portal.example.test/")
    dl.choose_remote_delete(tmp_path, {})
    assert calls == ["https://portal.example.test/"]
    try:
        dl.register_cleanup_adapter("Bad Name", lambda url: None)
    except ValueError:
        pass
    else:
        raise AssertionError("an invalid adapter name was accepted")


def test_backend_holds_no_fixture_adapter_or_address_heuristic():
    from pathlib import Path
    text = (Path(dl.__file__)).read_text(encoding="utf-8")
    for word in ("8768", "adminportal", "admin-portal", "def admin_portal_delete", "def demo_store_cart_delete"):
        assert word not in text, word
