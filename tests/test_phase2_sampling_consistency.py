"""Phase 2: one sampling default for every entry point. The command line used to open every listed item
(SWARM_SAMPLE default 0) while the Studio, Jira and MCP runs opened 3 (the profile default). An explicit value wins."""
import os
import subprocess
import sys

from backend import profiles

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _settings_sample(env_value=None) -> int:
    env = {k: v for k, v in os.environ.items() if k != "SWARM_SAMPLE"}
    env["QPILOT_IGNORE_DOTENV"] = "1"
    if env_value is not None:
        env["SWARM_SAMPLE"] = env_value
    out = subprocess.run([sys.executable, "-c", "from backend.config import settings; print(settings.swarm_sample)"],
                         cwd=ROOT, env=env, capture_output=True, text=True, timeout=120, check=True)
    return int(out.stdout.strip().splitlines()[-1])


def test_the_command_line_default_is_the_profile_default():
    assert _settings_sample() == profiles.DEFAULT_PRODUCT_SAMPLE == profiles.PROFILES["standard"]["product_sample"]


def test_an_explicit_value_is_kept():
    assert _settings_sample("0") == 0
    assert _settings_sample("7") == 7


def test_the_sample_option_overrides_the_environment(monkeypatch):
    import main
    from backend.config import settings
    monkeypatch.setattr(settings, "swarm_sample", 3)
    monkeypatch.setenv("SWARM_SAMPLE", "3")
    main._apply({"sample": 0})
    assert settings.swarm_sample == 0 and os.environ["SWARM_SAMPLE"] == "0"
    main._apply({"sample": None})
    assert settings.swarm_sample == 0  # (not given: unchanged)
