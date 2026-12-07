"""The repository's own tests never read the owner's .env (tests/conftest.py sets QPILOT_IGNORE_DOTENV=1): the
installation's .env is skipped, a .env file a caller names explicitly is still read."""
import os
import subprocess
import sys
from pathlib import Path

from backend.config import _installation_dotenv, _load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def test_the_test_session_ignores_the_installations_dotenv():
    assert os.environ.get("QPILOT_IGNORE_DOTENV") == "1"
    assert _installation_dotenv(ROOT / ".env") and _installation_dotenv(Path(".env"))


def test_a_named_dotenv_is_still_read(tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text("QA_DOTENV_ISOLATION_PROBE=read\n", encoding="utf-8")
    monkeypatch.delenv("QA_DOTENV_ISOLATION_PROBE", raising=False)
    assert not _installation_dotenv(dotenv)
    _load_dotenv(dotenv)
    assert os.environ.pop("QA_DOTENV_ISOLATION_PROBE") == "read"


def test_a_process_started_from_the_tests_does_not_load_the_installations_dotenv(tmp_path):
    (tmp_path / ".env").write_text("SWARM_SAMPLE=3\nQA_DOTENV_ISOLATION_PROBE=leaked\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("SWARM_SAMPLE", "QA_DOTENV_ISOLATION_PROBE")}
    env["PYTHONPATH"] = str(ROOT)
    code = ("import os; from backend.config import settings; "
            "print(settings.swarm_sample, os.environ.get('QA_DOTENV_ISOLATION_PROBE'))")
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True,
                         timeout=120, check=True)
    assert out.stdout.split() == ["0", "None"], out.stdout + out.stderr[-800:]
    # (without the flag the very same file IS this installation's settings: the switch is what isolates)
    env.pop("QPILOT_IGNORE_DOTENV")
    out = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True,
                         timeout=120, check=True)
    assert out.stdout.split() == ["3", "leaked"], out.stdout + out.stderr[-800:]
