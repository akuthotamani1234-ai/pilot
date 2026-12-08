"""S3: a link swapped in between the "is it a link?" check and the open is refused at the open (POSIX: O_NOFOLLOW;
every platform: the opened handle must still be the plain file the path names). The link's target is never written,
emptied or read."""
import os
import sys
from pathlib import Path

import pytest

from backend import finalization, safety

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX race test; Windows: pending (Part G)")


def _swap_after_check(monkeypatch, path: Path, target: Path):
    """The checks pass, then - before the open - the file is replaced by a link to `target`."""
    real = finalization.folder_is_linked

    def check_then_swap(p):
        answer = real(p)
        if path.exists() and not path.is_symlink():
            path.unlink()
            path.symlink_to(target)
        return answer
    monkeypatch.setattr(finalization, "folder_is_linked", check_then_swap)


def test_a_link_swapped_in_after_the_check_is_refused_on_write(tmp_path, monkeypatch):
    secret = tmp_path / "outside.txt"
    secret.write_text("owner data")
    run = tmp_path / "run"
    run.mkdir()
    victim = run / "report.json"
    victim.write_text("{}")
    _swap_after_check(monkeypatch, victim, secret)
    assert finalization.write_bytes_unless_linked(victim, b"overwrite") is False
    assert secret.read_text() == "owner data"  # neither written nor truncated


def test_a_swapped_link_is_refused_on_append_and_on_copy(tmp_path, monkeypatch):
    secret = tmp_path / "outside.txt"
    secret.write_text("owner data")
    run = tmp_path / "run"
    run.mkdir()
    log = run / "log.txt"
    log.write_text("")
    _swap_after_check(monkeypatch, log, secret)
    assert finalization.append_text_unless_linked(log, "more") is False
    assert secret.read_text() == "owner data"
    src = run / "shot.png"
    src.write_bytes(b"png")
    dest = run / "copy.png"
    dest.write_bytes(b"")
    _swap_after_check(monkeypatch, dest, secret)
    assert finalization.copy_unless_linked(src, dest) is False
    assert secret.read_text() == "owner data"


def test_a_swapped_link_is_not_read(tmp_path, monkeypatch):
    secret = tmp_path / "outside.json"
    secret.write_text('{"token": "x"}')
    run = tmp_path / "run"
    run.mkdir()
    state = run / "state.json"
    state.write_text("{}")

    real = finalization._path_is_linked

    def check_then_swap(p):
        answer = real(p)
        state.unlink()
        state.symlink_to(secret)
        return answer
    monkeypatch.setattr(finalization, "_path_is_linked", check_then_swap)
    assert finalization.read_json(state, "refused") == "refused"


def test_open_no_follow_refuses_a_link_and_a_linked_folder(tmp_path):
    target = tmp_path / "t.txt"
    target.write_text("keep")
    link = tmp_path / "l.txt"
    link.symlink_to(target)
    with pytest.raises(OSError):
        safety.open_no_follow(link, os.O_WRONLY | os.O_TRUNC)
    assert target.read_text() == "keep"
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    (real_dir / "f.txt").write_text("keep")
    linked_dir = tmp_path / "linked"
    linked_dir.symlink_to(real_dir, target_is_directory=True)
    with pytest.raises(safety.LinkRefused):
        safety.open_no_follow(linked_dir / "f.txt", os.O_WRONLY | os.O_TRUNC)
    assert (real_dir / "f.txt").read_text() == "keep"


def test_plain_files_still_work(tmp_path):
    run = tmp_path / "run"
    assert finalization.write_bytes_unless_linked(run / "a.bin", b"1") is True
    assert finalization.append_text_unless_linked(run / "a.log", "x") is True
    assert finalization.append_text_unless_linked(run / "a.log", "y") is True
    assert (run / "a.log").read_text() == "xy"
    assert finalization.write_text_unless_linked(run, "b.txt", "hello") is True
    assert finalization.copy_unless_linked(run / "b.txt", run / "c.txt") is True
    assert (run / "c.txt").read_text() == "hello"
    assert finalization.write_bytes_unless_linked(run / "a.bin", b"22") is True
    assert (run / "a.bin").read_bytes() == b"22"  # truncated, then written
    (run / "j.json").write_text('{"a": 1}')
    assert finalization.read_json(run / "j.json", None) == {"a": 1}
