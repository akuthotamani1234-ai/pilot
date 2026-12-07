"""Execution profiles: Quick, Standard, Thorough, Large application, Custom - one authoritative resolver.

A profile is a named set of REQUESTED limits. resolve() turns a profile (+ any custom values) into the EFFECTIVE
limits of one run, applying the installation's hard caps; the Studio's preview and the worker read the very same
result: the server hands the worker exactly env_for(resolved) and keeps resolved in the run folder
(execution_profile.json), and the worker (main.py) writes the values it really loaded (effective_config.json) - the
two are compared by the acceptance tests. Nothing is silently overridden: every effective value that differs from
the requested one carries its limiting factor.

Defaults (why):
  quick       smoke / first look: 25 pages, depth 3, 8 actions per page, 60 cases, 20 min run, 1 heal round, no
              continuation - the critical workflows only, in minutes
  standard    regular functional / regression testing: the installation's own defaults (config.py: MAX_PAGES 0 =
              until exhausted within HARD_PAGE_CAP, 15 actions, 30 min crawl, 300 cases, 90 min run, 2 heal rounds,
              every route visited) - what a run without a profile does, so existing callers are unchanged
  thorough    deep testing: the Studio's existing Thorough budgets (80 actions, 60 min crawl, 500 cases, every sample,
              every listed item: product_sample 0)
              + 2 coverage-continuation rounds and 6 evidence batches
  large       large sites / big API specs / many screens: 2,000 pages within the hard cap, 1,000 cases, 4 h run, 12
              evidence batches over 1 h, 4 continuation rounds - bounded batches and resumable analysis, not one
              giant step
  custom      the user's own values for any key below (starting from standard)
(The numbers above for standard are config.py's defaults; standard always reads the installation's CURRENT values.)

A profile never bypasses authorization, the action-safety rules, the hard caps (HARD_PAGE_CAP, QPILOT_HARD_*), the
AI budget ceiling, or a stop / emergency deadline: they apply after the profile.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .safety import is_link

PROFILE_FILE = "execution_profile.json"
EFFECTIVE_FILE = "effective_config.json"
NAMES = ("quick", "standard", "thorough", "large", "custom")

# key -> (environment variable the worker reads, type, applies to target types, what it means)
KEYS = {
    "max_pages": ("MAX_PAGES", int, ("web",), "pages discovered (0 = until exhausted within the hard cap)"),
    "max_depth": ("MAX_DEPTH", int, ("web",), "link depth (0 = no depth limit)"),
    "max_actions_per_page": ("MAX_INTERACTIONS_PER_PAGE", int, ("web",), "actions tried per page"),
    "crawl_time_limit_min": ("CRAWL_TIME_LIMIT_MIN", float, ("web",), "discovery time (minutes)"),
    "max_test_cases": ("MAX_TEST_CASES", int, ("web", "android"), "test cases per run"),
    "run_time_limit_min": ("RUN_TIME_LIMIT_MIN", float, ("web", "android"), "whole run time (minutes)"),
    "page_timeout_ms": ("PAGE_TIMEOUT_MS", int, ("web",), "per page / per test step timeout (ms)"),
    "test_workers": ("TEST_WORKERS", int, ("web",), "parallel browser workers"),
    "max_heal_rounds": ("MAX_HEAL_ROUNDS", int, ("web",), "self-healing rounds"),
    "llm_budget_usd": ("LLM_BUDGET_USD", float, ("web", "android", "api", "ios"), "AI cost limit (USD, estimated)"),
    "evidence_max_batches": ("QPILOT_EVIDENCE_MAX_BATCHES", int, ("web", "android"), "evidence batches analysed"),
    "evidence_time_s": ("QPILOT_EVIDENCE_TIME_S", float, ("web",), "evidence analysis time (s)"),
    "continuation_rounds": ("QPILOT_CONTINUATION_ROUNDS", int, ("web",), "coverage-continuation rounds"),
    "continuation_cases": ("QPILOT_CONTINUATION_CASES", int, ("web",), "cases per continuation round"),
    "pattern_samples": ("PATTERN_SAMPLES", int, ("web",), "samples per page type (0 = every page)"),
    "product_sample": ("SWARM_SAMPLE", int, ("web",), "items opened per listing (0 = every listed item)"),
    "record_video": ("RECORD_VIDEO", bool, ("web",), "record video"),
}

STANDARD = {"max_pages": 0, "max_depth": 0, "max_actions_per_page": 15, "crawl_time_limit_min": 30.0,
            "max_test_cases": 300, "run_time_limit_min": 90.0, "page_timeout_ms": 20000, "test_workers": 4,
            "max_heal_rounds": 2, "llm_budget_usd": 2.0, "evidence_max_batches": 4, "evidence_time_s": 900.0,
            "continuation_rounds": 0, "continuation_cases": 25, "pattern_samples": 0, "record_video": False,
            "product_sample": 3}
# (R0-a) A Studio / Jira / MCP run without Thorough opens this many items of each listing (SWARM_SAMPLE). It used to
# be set by the server alone and was missing from the preview and effective_config.json; it is a profile key now.
DEFAULT_PRODUCT_SAMPLE = 3
PROFILES = {
    "quick": {**STANDARD, "max_pages": 25, "max_depth": 3, "max_actions_per_page": 8, "crawl_time_limit_min": 10.0,
              "max_test_cases": 60, "run_time_limit_min": 20.0, "max_heal_rounds": 1, "llm_budget_usd": 1.0,
              "evidence_max_batches": 1, "evidence_time_s": 180.0, "pattern_samples": 2,
              "product_sample": 2},
    "standard": dict(STANDARD),
    "thorough": {**STANDARD, "max_actions_per_page": 80, "crawl_time_limit_min": 60.0, "max_test_cases": 500,
                 "run_time_limit_min": 180.0, "max_heal_rounds": 3, "llm_budget_usd": 5.0, "evidence_max_batches": 6,
                 "evidence_time_s": 1800.0, "continuation_rounds": 2, "continuation_cases": 40, "pattern_samples": 0,
                 "product_sample": 0},
    "large": {**STANDARD, "max_pages": 2000, "max_actions_per_page": 30, "crawl_time_limit_min": 120.0,
              "max_test_cases": 1000, "run_time_limit_min": 240.0, "max_heal_rounds": 2, "llm_budget_usd": 10.0,
              "evidence_max_batches": 12, "evidence_time_s": 3600.0, "continuation_rounds": 4,
              "continuation_cases": 50, "pattern_samples": 3},
}

# the installation's hard caps: a profile or a custom value never goes above them
HARD = {"max_pages": ("HARD_PAGE_CAP", 5000), "max_test_cases": ("QPILOT_HARD_MAX_TEST_CASES", 5000),
        "run_time_limit_min": ("QPILOT_HARD_RUN_TIME_MIN", 480), "test_workers": ("QPILOT_HARD_TEST_WORKERS", 16),
        "llm_budget_usd": ("LLM_BUDGET_USD", 50), "evidence_max_batches": ("QPILOT_HARD_EVIDENCE_BATCHES", 50),
        "continuation_rounds": ("QPILOT_HARD_CONTINUATION_ROUNDS", 10), "max_actions_per_page": ("QPILOT_HARD_ACTIONS", 100),
        "crawl_time_limit_min": ("QPILOT_HARD_CRAWL_MIN", 480), "max_heal_rounds": ("QPILOT_HARD_HEAL_ROUNDS", 5)}


def standard() -> dict:
    """'standard' = this installation's own defaults (config.py / .env) at the time of the run - so a run with the
    standard profile does exactly what a run without a profile does, including any .env customisation."""
    from .config import settings
    attr = {"max_actions_per_page": "max_interactions_per_page"}
    env_only = {"evidence_max_batches", "evidence_time_s", "continuation_rounds", "continuation_cases",
                "product_sample"}
    out = {}
    for key, default in STANDARD.items():
        if key in env_only:
            raw = os.environ.get(KEYS[key][0])
            out[key] = type(default)(float(raw)) if raw not in (None, "") else default
        else:
            out[key] = getattr(settings, attr.get(key, key), default)
    return out


def hard_cap(key: str):
    env, default = HARD.get(key, (None, None))
    if env is None:
        return None
    if key == "max_pages":  # (the very cap discovery enforces)
        from .config import settings
        return int(settings.hard_page_cap)
    if key == "llm_budget_usd":  # (the installation's AI budget is a CEILING per run - config.resolved_budget)
        from .config import settings
        return float(settings.llm_budget_usd) if settings.llm_budget_usd > 0 else float(default)
    try:
        return type(STANDARD[key])(float(os.environ.get(env) or default))
    except ValueError:
        return type(STANDARD[key])(default)


def _cast(key: str, value):
    kind = KEYS[key][1]
    if kind is bool:
        return value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
    number = kind(float(value))
    if number < 0:
        raise ValueError(f"{key} must be 0 or more")
    return number


def resolve(profile: str | None, custom: dict | None = None, target_type: str = "web") -> dict:
    """{'profile', 'target_type', 'requested', 'effective', 'limits': [{'key', 'requested', 'effective', 'why'}],
    'not_applicable': [...]} - the SAME result for the preview and for the run."""
    name = (profile or "standard").strip().lower()
    if name not in NAMES:
        raise ValueError(f"Unknown execution profile '{profile}'. Choose one of: {', '.join(NAMES)}.")
    base = standard()
    requested = dict(base if name in ("standard", "custom") else {**base, **PROFILES[name]})
    unknown = sorted(set(custom or {}) - set(KEYS))
    if unknown:
        raise ValueError(f"Unknown setting(s): {', '.join(unknown)}")
    for key, value in (custom or {}).items():
        if value is None or value == "":
            continue
        requested[key] = _cast(key, value)
    effective, limits, not_applicable = {}, [], []
    for key, value in requested.items():
        if target_type not in KEYS[key][2]:
            not_applicable.append(key)
            continue
        cap = hard_cap(key)
        eff = value
        why = ""
        if cap is not None:
            if key == "max_pages" and value == 0:  # (0 = until exhausted: the hard cap is the limit)
                why = f"0 means until exhausted, within the installation's hard cap of {cap}"
            elif value > cap or (value == 0 and key in ("max_test_cases", "run_time_limit_min")):
                eff, why = cap, f"limited by the installation's hard cap ({HARD[key][0]} = {cap})"
        effective[key] = eff
        if why:
            limits.append({"key": key, "requested": value, "effective": eff, "why": why})
    return {"profile": name, "target_type": target_type, "requested": requested, "effective": effective,
            "limits": limits, "not_applicable": not_applicable,
            "notes": ["Authorization, action safety, the AI budget ceiling and stop / emergency deadlines always "
                      "apply after the profile."]}


def env_for(resolved: dict) -> dict[str, str]:
    """The worker environment for these effective limits (the run reads exactly these)."""
    out = {}
    for key, value in resolved["effective"].items():
        env = KEYS[key][0]
        out[env] = ("true" if value else "false") if isinstance(value, bool) else str(value)
    out["QPILOT_EXECUTION_PROFILE"] = resolved["profile"]
    return out


def save(run_dir, resolved: dict) -> None:
    path = Path(run_dir) / PROFILE_FILE
    if not is_link(path) and path.parent.is_dir() and not is_link(path.parent):
        path.write_text(json.dumps(resolved, indent=1), encoding="utf-8")


def loaded(settings_obj, run_dir=None) -> dict:
    """What the worker REALLY loaded (main.py writes it): the profile keys from its settings and environment."""
    out = {}
    attr = {"max_actions_per_page": "max_interactions_per_page", "evidence_max_batches": None,
            "evidence_time_s": None, "continuation_rounds": None, "continuation_cases": None,
            "pattern_samples": None, "product_sample": "swarm_sample"}
    for key, (env, kind, _targets, _what) in KEYS.items():
        name = attr.get(key, key)
        if name and hasattr(settings_obj, name):
            out[key] = getattr(settings_obj, name)
        elif os.environ.get(env) is not None:
            raw = os.environ[env]
            out[key] = (raw.lower() in ("1", "true", "yes")) if kind is bool else kind(float(raw))
    out["profile"] = os.environ.get("QPILOT_EXECUTION_PROFILE", "")
    if run_dir:
        path = Path(run_dir) / EFFECTIVE_FILE
        if not is_link(path) and path.parent.is_dir():
            path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out
