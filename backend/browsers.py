"""Which browser and which screen size the generated tests run in (W1/W2), and the cross-browser comparison of runs.

  TEST_BROWSER   chromium (default) | firefox | webkit | chrome | msedge
                 chromium / firefox / webkit are Playwright's own engines (`playwright install firefox webkit`);
                 chrome / msedge are the branded browsers installed on the machine (Playwright 'channel').
                 WebKit is Playwright's build of the WebKit engine - it is NOT Safari, and a pass in it is not a Safari
                 verification.
  TEST_VIEWPORT  desktop (default, 1366x900) | laptop (1280x800) | tablet (820x1180) | tablet-landscape (1180x820) |
                 mobile (390x844) | mobile-landscape (844x390) | WIDTHxHEIGHT (a custom size)

The executor resolves both into QA_BROWSER / QA_VIEWPORT for the generated suite's conftest.py, which launches exactly
that engine and writes what it really launched (engine name, version, user agent) to <run>/browser.json - so a report
can show the browser the tests ran in, not only the one that was asked for.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ENGINES: dict[str, tuple[str, str | None]] = {  # name -> (Playwright browser type, channel)
    "chromium": ("chromium", None),
    "firefox": ("firefox", None),
    "webkit": ("webkit", None),
    "chrome": ("chromium", "chrome"),
    "msedge": ("chromium", "msedge"),
}
LABELS = {"chromium": "Chromium", "firefox": "Firefox", "webkit": "WebKit (Playwright build, not Safari)",
          "chrome": "Google Chrome", "msedge": "Microsoft Edge"}
# the same sizes the device matrix and the visual check use (desktop 1366x900, phone 390x844)
VIEWPORTS: dict[str, tuple[int, int]] = {"desktop": (1366, 900), "laptop": (1280, 800), "tablet": (820, 1180),
                                         "tablet-landscape": (1180, 820), "mobile": (390, 844),
                                         "mobile-landscape": (844, 390)}
_CUSTOM = re.compile(r"^\s*(\d{3,4})\s*[x×]\s*(\d{3,4})\s*$", re.I)
MIN_SIDE, MAX_SIDE = 240, 3840


def launch_proxy() -> dict:
    """The machine's proxy (HTTPS_PROXY / HTTP_PROXY) as Playwright launch options, local addresses (and NO_PROXY's)
    always direct - Firefox otherwise sends even 127.0.0.1 through the proxy. No proxy: {}. (The generated tests' own
    copy is conftest._proxy_settings: that file runs without this package.)"""
    from urllib.parse import urlparse
    raw = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or os.environ.get("HTTP_PROXY") \
        or os.environ.get("http_proxy") or ""
    if not raw:
        return {}
    u = urlparse(raw if "://" in raw else "http://" + raw)
    if not u.hostname:
        return {}
    proxy = {"server": f"{u.scheme or 'http'}://{u.hostname}{f':{u.port}' if u.port else ''}"}
    if u.username:
        proxy.update(username=u.username, password=u.password or "")
    keep = []
    for item in (os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "").split(","):
        item = item.strip()
        if item and "/" not in item and item != "::":
            keep.append("." + item[2:] if item.startswith("*.") else item)
    for local in ("localhost", "127.0.0.1"):
        if local not in keep:
            keep.append(local)
    proxy["bypass"] = ",".join(keep)
    return {"proxy": proxy}


def normalize_browser(name: str | None) -> str:
    """The browser's key; ValueError for one Qpilot does not know (never a silent fallback to Chromium)."""
    key = (name or "chromium").strip().lower().replace(" ", "")
    key = {"edge": "msedge", "googlechrome": "chrome", "gecko": "firefox"}.get(key, key)
    if key not in ENGINES:
        raise ValueError(f"Unknown browser '{name}'. Choose one of: {', '.join(ENGINES)}.")
    return key


def parse_viewport(value: str | None) -> dict:
    """{"name", "width", "height", "mobile"}: a preset name or WIDTHxHEIGHT. ValueError for anything else."""
    raw = (value or "desktop").strip().lower()
    if raw in VIEWPORTS:
        w, h = VIEWPORTS[raw]
        return {"name": raw, "width": w, "height": h, "mobile": raw.startswith(("mobile", "tablet"))}
    m = _CUSTOM.match(raw)
    if not m:
        raise ValueError(f"Unknown screen size '{value}'. Use {', '.join(VIEWPORTS)} or WIDTHxHEIGHT (e.g. 1280x720).")
    w, h = int(m.group(1)), int(m.group(2))
    if not (MIN_SIDE <= w <= MAX_SIDE and MIN_SIDE <= h <= MAX_SIDE):
        raise ValueError(f"Screen size {w}x{h} is outside {MIN_SIDE}..{MAX_SIDE} pixels per side.")
    return {"name": f"{w}x{h}", "width": w, "height": h, "mobile": w < 768}


def parse_viewports(value: str | None) -> list[dict]:
    """A comma-separated list of screen sizes (RESPONSIVE_VIEWPORTS); ValueError on the first unknown one."""
    out, seen = [], set()
    for part in (value or "").split(","):
        if part.strip():
            vp = parse_viewport(part)
            if vp["name"] not in seen:
                seen.add(vp["name"])
                out.append(vp)
    return out


def spec(browser: str | None = None, viewport: str | None = None) -> dict:
    """What the executor hands the generated suite (QA_BROWSER + QA_VIEWPORT)."""
    key = normalize_browser(browser)
    engine, channel = ENGINES[key]
    return {"browser": {"name": key, "engine": engine, "channel": channel or ""}, "viewport": parse_viewport(viewport)}


def context_options(engine: str, viewport: dict) -> dict:
    """Playwright new_context() options of the screen size. Firefox has no mobile emulation (is_mobile raises
    there), so it gets the size and touch only - the report says so via mobile_emulation=False."""
    opts: dict = {"viewport": {"width": viewport["width"], "height": viewport["height"]}}
    if viewport.get("mobile"):
        opts["has_touch"] = True
        if engine != "firefox":
            opts["is_mobile"] = True
    return opts


def _channel_installed(channel: str) -> bool:
    """A branded browser on this machine (the paths Playwright itself looks in)."""
    if channel == "chrome":
        paths = {"linux": ["/opt/google/chrome/chrome"],
                 "darwin": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"],
                 "win32": [os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
                           os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")]}
    else:
        paths = {"linux": ["/opt/microsoft/msedge/msedge"],
                 "darwin": ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"],
                 "win32": [os.path.expandvars(r"%PROGRAMFILES(X86)%\Microsoft\Edge\Application\msedge.exe"),
                           os.path.expandvars(r"%PROGRAMFILES%\Microsoft\Edge\Application\msedge.exe")]}
    plat = "win32" if sys.platform.startswith("win") else "darwin" if sys.platform == "darwin" else "linux"
    return any(Path(p).is_file() for p in paths[plat])


def installed() -> dict[str, bool]:
    """Which browsers this machine can launch (installed files only - nothing is downloaded or started)."""
    out: dict[str, bool] = {}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for key, (engine, channel) in ENGINES.items():
                if channel:
                    out[key] = _channel_installed(channel)
                else:
                    try:
                        out[key] = Path(getattr(pw, engine).executable_path).is_file()
                    except Exception:
                        out[key] = False
    except Exception:
        out = dict.fromkeys(ENGINES, False)
    return out


def install_hint(key: str) -> str:
    engine, channel = ENGINES[key]
    if channel:
        return f"Install {LABELS[key]} on this machine (Qpilot never downloads it for you)."
    return f"Run: python -m playwright install {engine}   (Linux also: python -m playwright install-deps {engine})"


def read_run_browser(run_dir: str | Path) -> dict:
    """What the run's tests really launched (<run>/browser.json, written by the generated conftest.py); {} if unknown."""
    try:
        data = json.loads((Path(run_dir) / "browser.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _outcomes(run_dir: Path) -> dict[str, str]:
    """test id -> its final outcome in this run (the last record wins: a re-run after healing replaces the first)."""
    out: dict[str, str] = {}
    for f in sorted(run_dir.glob("results*.jsonl")):
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            test = rec.get("test") or rec.get("nodeid")
            if test and rec.get("outcome"):
                out[str(test)] = str(rec["outcome"])
    return out


def compare(run_dirs: list[str | Path]) -> dict:
    """The same tests in several browsers (one run per browser): which tests behave differently in which browser.

    A run whose browser.json is missing is listed as 'unverified' - its browser is not known, so it is not compared.
    Only tests present in at least two verified runs are compared; a test in one run only is listed as not compared."""
    runs, unverified = [], []
    for d in run_dirs:
        p = Path(d)
        info = read_run_browser(p)
        if not info.get("engine"):
            unverified.append(str(p.name))
            continue
        label = f"{info.get('name') or info['engine']}@{(info.get('viewport') or {}).get('name', '?')}"
        runs.append({"run": p.name, "label": label, "browser": info, "outcomes": _outcomes(p)})
    labels = [r["label"] for r in runs]
    tests = sorted({t for r in runs for t in r["outcomes"]})
    rows, only_one = [], []
    for t in tests:
        per = {r["label"]: r["outcomes"].get(t) for r in runs if t in r["outcomes"]}
        if len(per) < 2:
            only_one.append(t)
            continue
        differs = len(set(per.values())) > 1
        failed_in = sorted(k for k, v in per.items() if v not in ("passed", "skipped"))
        rows.append({"test": t, "outcomes": per, "browser_specific": differs, "failed_in": failed_in})
    specific = [r for r in rows if r["browser_specific"]]
    return {"browsers": labels, "runs": [{k: r[k] for k in ("run", "label", "browser")} for r in runs],
            "compared": len(rows), "browser_specific": specific, "same_everywhere": len(rows) - len(specific),
            "not_compared": only_one, "unverified_runs": unverified,
            "note": "Each browser is a separate run on this machine. WebKit is Playwright's WebKit build, not Safari."}

