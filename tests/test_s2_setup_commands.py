"""S2: a project's install / start commands run as argument lists; a shell only where the command needs one."""
from __future__ import annotations

import subprocess
import sys

import pytest

from backend.agents import setup_agent as sa


@pytest.mark.skipif(sa.IS_WINDOWS, reason="POSIX parsing")
def test_detected_commands_become_argument_lists_without_a_shell():
    assert sa._command("npm install") == (["npm", "install"], False)
    assert sa._command('python -m http.server 8000 --bind 127.0.0.1 --directory "/srv/my site"') == (
        ["python", "-m", "http.server", "8000", "--bind", "127.0.0.1", "--directory", "/srv/my site"], False)
    assert sa._command("npm run dev -- --port 3000") == (["npm", "run", "dev", "--", "--port", "3000"], False)


@pytest.mark.skipif(sa.IS_WINDOWS, reason="POSIX parsing")
def test_shell_syntax_is_never_split_into_arguments():
    for cmd in ("npm ci && npm run build", "echo a | cat", "PORT=3000 node app.js", "node a.js > out.log", "ls *.js"):
        argv, shell = sa._command(cmd)
        assert argv == ["/bin/sh", "-c", cmd] and shell is False, cmd


def test_an_injected_argument_is_one_argument_not_a_command(tmp_path):
    marker = tmp_path / "pwned"
    log = tmp_path / "log.txt"
    if sa.IS_WINDOWS:
        pytest.skip("POSIX")
    # a folder name that would run a command in a shell is a single argument of an argument list
    sa._run(f'{sys.executable} -c "import sys; print(sys.argv[1])" "x; touch {marker}"', tmp_path, log)
    assert not marker.exists() and f"x; touch {marker}" in log.read_text()


def test_the_only_shell_call_is_the_windows_cmd_branch(monkeypatch):
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: seen.append(("run", argv, k.get("shell", False))))
    monkeypatch.setattr(sa, "IS_WINDOWS", False)
    sa._spawn(["npm", "install"], True, wait=True)  # (POSIX: the flag cannot turn a shell on)
    monkeypatch.setattr(sa, "IS_WINDOWS", True)
    sa._spawn("npm install", True, wait=True)
    assert seen == [("run", ["npm", "install"], False), ("run", "npm install", True)]
