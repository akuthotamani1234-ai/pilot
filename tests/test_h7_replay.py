"""H7: recorded-AI mode answers from an approved run's recordings - and never calls a live AI."""
from __future__ import annotations

import pytest

from backend import llm
from backend.llm import replay


def test_a_recording_is_written_only_in_an_approved_recording_run(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_AI_RECORD_DIR", str(tmp_path))
    monkeypatch.delenv("QPILOT_AI_RECORD_APPROVAL", raising=False)
    assert not replay.record("s", "p", [], None, "a", 1, 2, "openai", "m")
    monkeypatch.setenv("QPILOT_AI_RECORD_APPROVAL", "validation-2026-12-07-owner")
    assert replay.record("s", "p", [], None, "a", 1, 2, "openai", "m")
    assert not replay.record("s", "p", [], None, "a", 1, 2, "replay", "m")  # (a replay is never recorded again)


def test_replay_answers_the_same_request_across_ports_run_ids_and_dates(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_AI_RECORD_DIR", str(tmp_path))
    monkeypatch.setenv("QPILOT_AI_RECORD_APPROVAL", "approval-1")
    replay.record("sys", "Test http://127.0.0.1:51234/cart run 20261207_101500_ab12 on 2026-12-07", [], None,
                  "ANSWER", 10, 3, "openai", "m")
    monkeypatch.setenv("QPILOT_AI_REPLAY_DIR", str(tmp_path))
    text, t_in, t_out = replay.answer("sys", "Test http://127.0.0.1:40001/cart run 20261208_090000_ff00 on 2026-12-08")
    assert (text, t_in, t_out) == ("ANSWER", 10, 3)


def test_a_missing_recording_is_an_error_never_a_live_call(tmp_path, monkeypatch):
    monkeypatch.setenv("QPILOT_AI_REPLAY_DIR", str(tmp_path))
    with pytest.raises(llm.LLMError) as error:
        replay.answer("sys", "never recorded")
    assert error.value.diagnostics["classification"] == "replay_missing"


def test_the_replay_provider_goes_through_ask_llm_without_network(tmp_path, monkeypatch):
    import requests
    monkeypatch.setattr(requests, "post", lambda *a, **k: pytest.fail("a live call was made"))
    monkeypatch.setenv("LLM_PROVIDER", "replay")
    monkeypatch.setenv("QPILOT_AI_REPLAY_DIR", str(tmp_path))
    config = llm.request_config(provider="replay", privacy_mode=None)
    with llm.request_scope(config):
        assert llm.llm_enabled()
        with pytest.raises(llm.LLMError, match="No recorded AI answer"):
            llm.ask_llm("a question nobody recorded", max_attempts=1)
