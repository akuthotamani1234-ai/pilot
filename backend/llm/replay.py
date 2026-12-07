"""(H7) Recorded-AI benchmark mode: replay the answers an APPROVED live run recorded - never a live call.

  LLM_PROVIDER=replay  QPILOT_AI_REPLAY_DIR=<folder>     every AI request is answered from the recording whose key
                                                       is the hash of the (normalised) request; a request with no
                                                       recording is an ERROR (LLMError 'replay_missing'), never a
                                                       live call and never a guess
  QPILOT_AI_RECORD_DIR=<folder>  QPILOT_AI_RECORD_APPROVAL=<approval id>
                                                       a live run (with a real provider) writes one recording per
                                                       answered request - only when BOTH are set: the approval id is
                                                       the owner's recorded approval in runs/validation/ (Part E, L4)

The key normalises what changes from run to run but is not the question: loopback ports (a fixture listens on a new
port each run), run ids, dates / times and UUIDs. Recordings hold the redacted prompt (ask_llm redacts before this),
the answer and its token counts, the provider / model that answered, the approval id and the date.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

from ..safety import is_link

PROVIDER = "replay"
_NORMALISE = (
    (re.compile(r"\b(127\.0\.0\.1|localhost|\[::1\]):\d{2,5}\b"), r"\1:PORT"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "UUID"),
    (re.compile(r"\b\d{8}_\d{6}(?:_[0-9a-f]{4,12})?\b"), "RUNID"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?Z?)?\b"), "DATE"),
)


def normalise(text: str) -> str:
    for rx, repl in _NORMALISE:
        text = rx.sub(repl, text or "")
    return text


def key(system: str, prompt: str, images=(), response_schema: dict | None = None) -> str:
    h = hashlib.sha256()
    for part in (normalise(system), normalise(prompt), json.dumps(response_schema or {}, sort_keys=True)):
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    for img in images or ():
        h.update(hashlib.sha256(img).digest())
    return h.hexdigest()


def _file(folder: str, k: str) -> Path:
    return Path(folder) / k[:2] / f"{k}.json"


def answer(system: str, prompt: str, images=(), response_schema: dict | None = None) -> tuple[str, int, int]:
    """(text, input tokens, output tokens) from the recording; LLMError when there is none (no live fallback)."""
    from . import LLMError
    folder = os.environ.get("QPILOT_AI_REPLAY_DIR", "").strip()
    if not folder:
        raise LLMError("Recorded-AI mode needs QPILOT_AI_REPLAY_DIR (the folder of an approved run's recordings).",
                       diagnostics={"classification": "replay_missing"})
    k = key(system, prompt, images, response_schema)
    path = _file(folder, k)
    if is_link(path) or is_link(path.parent) or not path.is_file():
        raise LLMError(f"No recorded AI answer for this request (key {k[:16]}): recorded-AI mode never calls a live "
                       "AI. Record it in an approved live run, or run in deterministic mode.",
                       diagnostics={"classification": "replay_missing", "key": k})
    data = json.loads(path.read_text(encoding="utf-8"))
    return str(data["answer"]), int(data.get("tokens_in") or 0), int(data.get("tokens_out") or 0)


def record(system: str, prompt: str, images, response_schema: dict | None, text: str, tokens_in: int,
           tokens_out: int, provider: str, model: str) -> bool:
    """Keep one live answer for later replay - only in an approved recording run (both settings present)."""
    folder = os.environ.get("QPILOT_AI_RECORD_DIR", "").strip()
    approval = os.environ.get("QPILOT_AI_RECORD_APPROVAL", "").strip()
    if not folder or not approval or provider == PROVIDER:
        return False
    k = key(system, prompt, images, response_schema)
    path = _file(folder, k)
    if is_link(Path(folder)) or is_link(path.parent) or is_link(path):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"key": k, "answer": text, "tokens_in": tokens_in, "tokens_out": tokens_out,
                                "provider": provider, "model": model, "approval": approval,
                                "recorded": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                "prompt_normalised": normalise(prompt)[:4000]}, indent=1), encoding="utf-8")
    return True
