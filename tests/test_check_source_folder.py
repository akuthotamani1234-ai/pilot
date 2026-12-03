"""The Studio's source check: a GitHub link and an existing project folder are recognised without opening anything;
a folder path that does not exist is said to be a missing folder - never sent on as a website address."""
from fastapi.testclient import TestClient

from backend import server


def _check(source):
    with TestClient(server.app, base_url="http://127.0.0.1:8000") as client:
        return client.get("/api/check", params={"source": source}).json()


def test_github_and_existing_folder_are_recognised(tmp_path):
    assert _check("https://github.com/example-org/example-repo") == {
        "kind": "github", "ok": True, "title": "example-repo", "url": "https://github.com/example-org/example-repo"}
    folder = tmp_path / "shop"
    folder.mkdir()
    assert _check(str(folder))["kind"] == "folder" and _check(str(folder))["ok"] is True


def test_a_missing_folder_is_not_treated_as_a_website(tmp_path):
    for path in (str(tmp_path / "missing"), "~/qpilot-no-such-folder-42", "C:\\no\\such\\folder"):
        c = _check(path)
        assert c["kind"] == "folder" and c["ok"] is False and "No folder was found" in c["error"], (path, c)
        assert "https://" not in c["url"]
