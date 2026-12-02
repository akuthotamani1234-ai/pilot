"""What the SELECTED model can take: context window, output limit, images, structured output - and how much discovered
evidence a planning prompt may carry for it.

Values are the published limits of the model families this Studio already prices (backend/cost.py); anything else -
an unknown model, Hugging Face, a local Ollama model - gets CONSERVATIVE defaults (Ollama: the context it is really
run with, OLLAMA_NUM_CTX). Every answer says where its numbers come from. Nothing here invents a capability: an
installation can state its model's real limits with QPILOT_MODEL_CONTEXT_TOKENS / QPILOT_MODEL_OUTPUT_TOKENS.

evidence_budget(): the bytes of discovered evidence one planning prompt carries =
    (context - reserved output - instructions - MANDATORY content (approved cases, assertions)) as bytes,
    then at most QPILOT_EVIDENCE_MAX_BYTES (a big context is not a reason to send irrelevant evidence),
    at least a small floor (a tiny model still gets its most relevant evidence; the planners batch the rest).
Mandatory content is never cut to make room: it is subtracted first, and the planners batch cases instead.
"""
from __future__ import annotations

import os
import re

BYTES_PER_TOKEN = 3.5  # (a conservative average for English + JSON)
# provider -> [(model name pattern, context tokens, output tokens, vision)] - the first match wins
KNOWN = {
    "openai": [(r"gpt-5", 400_000, 128_000, True), (r"gpt-4\.1", 1_047_576, 32_768, True),
               (r"gpt-4o", 128_000, 16_384, True)],
    "gemini": [(r"gemini-(1\.5|2\.\d|flash|pro)|flash|pro", 1_048_576, 8_192, True)],
    # (Qpilot asks Anthropic for at most 8,000 output tokens: _ask_once max_tokens)
    "anthropic": [(r"claude|haiku|sonnet|opus", 200_000, 8_000, True)],
}
CONSERVATIVE = {"context": 8_192, "output": 2_048}


def capabilities(provider: str | None = None, model: str | None = None) -> dict:
    """{'provider', 'model', 'context_tokens', 'output_tokens', 'vision', 'structured_output', 'source'}."""
    from . import OLLAMA_VISION, current_config
    cfg = current_config()
    provider = provider or getattr(cfg, "llm_provider", "") or ""
    model = model if model is not None else (getattr(cfg, "llm_model", "") or "")
    out = {"provider": provider, "model": model, "structured_output": provider != "none"}
    for pattern, ctx, output, vision in KNOWN.get(provider, []):
        if re.search(pattern, model or "", re.I):
            out.update(context_tokens=ctx, output_tokens=output, vision=vision,
                       source="published limits of this model family")
            break
    else:
        if provider == "ollama":
            out.update(context_tokens=int(getattr(cfg, "ollama_num_ctx", 0) or CONSERVATIVE["context"]),
                       output_tokens=CONSERVATIVE["output"], vision=bool(OLLAMA_VISION.search(model or "")),
                       source="the context this local model is run with (OLLAMA_NUM_CTX); conservative output")
        else:
            out.update(context_tokens=CONSERVATIVE["context"], output_tokens=CONSERVATIVE["output"],
                       vision=bool(re.search(r"-vl-|vision|-vl$|llama-4", model or "", re.I)),
                       source="unknown model: conservative defaults")
    if os.environ.get("QPILOT_MODEL_CONTEXT_TOKENS"):
        out.update(context_tokens=int(os.environ["QPILOT_MODEL_CONTEXT_TOKENS"]), source="stated by the installation")
    if os.environ.get("QPILOT_MODEL_OUTPUT_TOKENS"):
        out.update(output_tokens=int(os.environ["QPILOT_MODEL_OUTPUT_TOKENS"]), source="stated by the installation")
    if provider == "none":
        out.update(context_tokens=0, output_tokens=0, vision=False, source="rules only: no AI")
    return out


def evidence_budget(mandatory_bytes: int = 0, instructions_bytes: int = 6000, *, floor: int = 3000) -> int:
    """Bytes of discovered evidence for ONE planning prompt with the selected model (see the module doc)."""
    cap = int(os.environ.get("QPILOT_EVIDENCE_MAX_BYTES") or 120_000)
    c = capabilities()
    if not c["context_tokens"]:
        return floor
    reserved = min(c["output_tokens"], max(1, c["context_tokens"] // 4))  # (room kept for the answer)
    free = (c["context_tokens"] - reserved) * BYTES_PER_TOKEN - instructions_bytes - mandatory_bytes
    return int(max(floor, min(cap, free * 0.8)))  # (a margin: token counts are estimates)
