"""Windows links: a directory junction redirects a path like a symbolic link, but `Path.is_symlink()` is False for it
and any Windows user can create one without the symlink privilege. Every "do not follow a link" check goes through
backend/safety.py is_link (the generated tests' conftest has the same rule), and the generated tests' sandbox blocks
creating a junction out of the run like a link. On Linux / macOS a junction is simulated; the real-junction test runs
on Windows only."""
import ast
import os
import pathlib
import threading
from pathlib import Path

import pytest

from backend.finalization import folder_is_linked
from backend.safety import is_link
from tests.conftest import SYMLINK_SKIP, skip_when_symlink_refused

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def junctions(monkeypatch):
    """Paths in the returned set read as Windows junctions (simulated where there are none)."""
    marked: set[Path] = set()
    real = pathlib.Path.is_junction
    monkeypatch.setattr(pathlib.Path, "is_junction", lambda self: Path(self) in marked or real(self))
    return marked


def test_a_junction_is_a_link_although_is_symlink_says_no(tmp_path, junctions):
    folder = tmp_path / "elsewhere"
    folder.mkdir()
    assert not is_link(folder)
    junctions.add(folder)
    assert not folder.is_symlink() and is_link(folder)


def test_a_junction_on_the_way_to_a_run_file_makes_it_another_runs_file(tmp_path, junctions):
    run = tmp_path / "runs" / "r1"
    run.mkdir(parents=True)
    from backend.run_rules import _read
    (run / "qx_live.json").write_text("{\"ok\": 1}", encoding="utf-8")
    assert _read(run / "qx_live.json") == {"ok": 1} and not folder_is_linked(run)
    junctions.add(run)
    assert folder_is_linked(run) and folder_is_linked(run / "deeper")
    assert _read(run / "qx_live.json") is None


def test_the_generated_tests_conftest_refuses_a_junction_and_blocks_creating_one_out_of_the_run(
        tmp_path, monkeypatch, junctions, template_conftest):
    monkeypatch.setenv("QA_RUN_DIR", str(tmp_path))
    mod = template_conftest()
    shots = tmp_path / "shots"
    shots.mkdir()
    assert not mod._output_is_linked(shots / "a.png")
    junctions.add(shots)
    assert mod._is_link(shots) and mod._output_is_linked(shots / "a.png")

    outside = tmp_path.parent / "outside-the-run"
    assert "_winapi.CreateJunction" in mod._FILE_EVENTS
    monkeypatch.setitem(mod._SANDBOX, "thread", threading.get_ident())
    with pytest.raises(PermissionError, match="blocked by the test sandbox: _winapi.CreateJunction"):
        mod._audit("_winapi.CreateJunction", (str(outside), str(tmp_path / "j")))
    mod._audit("_winapi.CreateJunction", (str(tmp_path / "a"), str(tmp_path / "b")))  # (inside the run: allowed)
    # shutil reports Path objects (not strings): an escape given as a Path is blocked too, inside the run is not
    with pytest.raises(PermissionError, match="shutil.rmtree"):
        mod._audit("shutil.rmtree", (outside, None))
    with pytest.raises(PermissionError, match="shutil.copyfile"):
        mod._audit("shutil.copyfile", (tmp_path / "a", outside / "copy"))
    mod._audit("shutil.copyfile", (tmp_path / "a", tmp_path / "b"))


@pytest.mark.skipif(os.name != "nt", reason="Windows only: directory junctions exist only on Windows")
def test_a_real_windows_junction_is_refused(tmp_path):
    import _winapi
    target, link = tmp_path / "target", tmp_path / "junction"
    target.mkdir()
    _winapi.CreateJunction(str(target), str(link))  # (no privilege needed - unlike a symbolic link)
    assert link.is_junction() and not link.is_symlink()
    assert is_link(link) and folder_is_linked(link / "file.json")


def test_every_link_check_in_the_backend_also_sees_junctions():
    """`x.is_symlink()` on its own is only allowed inside the two is_link helpers."""
    allowed = {(ROOT / "backend" / "safety.py", "is_link"), (ROOT / "backend" / "templates" / "conftest.py", "_is_link")}
    bare = []
    for path in (ROOT / "backend").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        owners = {}
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef):
                for node in ast.walk(fn):
                    owners.setdefault(id(node), fn.name)
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "is_symlink" and (path, owners.get(id(node))) not in allowed):
                bare.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert bare == []


def test_a_windows_refusal_to_create_a_symlink_plants_a_junction_or_skips_with_the_reason(tmp_path):
    def refused(*_args, **_kwargs):
        error = OSError(1, "A required privilege is not held by the client")
        error.winerror = 1314
        raise error

    folder, file = tmp_path / "folder", tmp_path / "file.txt"
    folder.mkdir()
    file.write_text("x", encoding="utf-8")
    made = []
    planted = skip_when_symlink_refused(refused, lambda target, link: made.append((target, link)))
    planted(folder, tmp_path / "a")  # a folder link -> a junction to the same folder: the test still runs
    planted("folder", tmp_path / "b", target_is_directory=True)  # (relative to the link's folder)
    assert made == [(str(folder), str(tmp_path / "a")), (str(folder), str(tmp_path / "b"))]
    with pytest.raises(pytest.skip.Exception, match="WinError 1314"):  # a file link: nothing equivalent - skipped
        planted(file, tmp_path / "c")
    with pytest.raises(pytest.skip.Exception, match="WinError 1314"):  # (no junction maker: skipped too)
        skip_when_symlink_refused(refused)(folder, tmp_path / "d")
    assert "environment restriction" in SYMLINK_SKIP

    def other(*_args, **_kwargs):
        raise FileExistsError("b exists")

    with pytest.raises(FileExistsError):  # (any other failure is still a failure)
        skip_when_symlink_refused(other)("a", "b")
    assert skip_when_symlink_refused(lambda *a: "made")("a", "b") == "made"
