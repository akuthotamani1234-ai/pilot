"""Visual regression (optional, VISUAL_CHECK): every page's picture and layout - at desktop width (1366 px, the whole
page) and at phone width (390 x 844) - compared with the APPROVED look of this website (baseline/<site>/visual/).

What is found, for a person to judge (a page can change on purpose, so a change is never a website bug by itself):
  missing   an element of the approved page is gone (a heading, button, link, box, picture)
  added     elements the approved page did not have
  moved     elements moved or changed size; a block that moved together is ONE change ("from 'Products' on, the
            content moved 120 px down") - not every element below it
  overlap   two elements now cover each other that did not before (text or a picture pushed over another)
  picture   more of the picture changed than VISUAL_PIXEL_PERCENT (the diff picture marks the changed pixels red)
  height    the page got much longer or shorter
Carousels, ads, live regions, frames and cookie banners change by themselves: they are left out. Numbers count as one
value ('Rs. 500' = 'Rs. 600'): this check is about the layout, not the prices.

The first run of a website saves its look as the baseline. A page seen for the first time is added (there is nothing
to compare it with) - when the run FINISHES (save_baseline: an unfinished run never changes the baseline). A CHANGED
page keeps its old approved look until a person approves the new one - the 'Approve the new look' button in the app,
or `main.py --approve-visual <run> --approver NAME --reason TEXT` - so a change is never accepted silently. Each approval
records who, when, why, the run, the previous and proposed pictures (SHA-256) and the difference; the previous pictures
are kept in baseline/<site>/visual/history/. VISUAL_AUTO_APPROVE is deprecated and ignored (5 December 2026).
"""
import base64
import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from .agents.change_detection import baseline_path, page_key
from .config import settings
from .safety import is_link
from .state import QAState

# every visible element a person would notice, with a stable name and its box on the page (document coordinates)
VISUAL_JS = r"""(mask) => {
  const masks = [];  // (R3) areas a person chose to leave out: their boxes, and nothing inside them is compared
  for (const s of String(mask || '').split(',').map((x) => x.trim()).filter(Boolean)) {
    try { for (const m of document.querySelectorAll(s)) masks.push(m); } catch (e) {}
  }
  const SKIP = '.carousel, .slider, .swiper, .slick-slider, .owl-carousel, [class*="carousel"], ' +
               '[aria-roledescription="carousel"], marquee, [aria-live], iframe, ins.adsbygoogle, [id^="google_ads"], ' +
               '[id*="cookie" i], [class*="cookie" i], [id*="consent" i], [class*="consent" i]';
  const KINDS = 'h1, h2, h3, h4, button, a, input, select, textarea, img, label, nav, header, footer, form, table, [role=button]';
  const BOXY = new Set(['NAV', 'HEADER', 'FOOTER', 'FORM', 'TABLE']);
  const words = (s) => (s || '').replace(/\s+/g, ' ').trim().replace(/\d+([.,]\d+)*/g, '#').slice(0, 40);
  const name = (e) => {
    if (e.tagName === 'IMG') return words(e.getAttribute('alt')) || (e.getAttribute('src') || '').split('?')[0].split('/').pop().slice(0, 40);
    if (['INPUT', 'SELECT', 'TEXTAREA'].includes(e.tagName))
      return words(e.getAttribute('aria-label') || e.getAttribute('placeholder') || e.name || e.id || e.type);
    if (BOXY.has(e.tagName)) return words(e.id || e.getAttribute('aria-label') || '');
    return words(e.innerText || e.getAttribute('aria-label') || e.title || e.value);
  };
  const seen = {}, out = [], sx = window.scrollX, sy = window.scrollY;
  for (const e of document.querySelectorAll(KINDS)) {
    if (out.length >= 400) break;
    if (e.closest(SKIP) || masks.some((m) => m.contains(e))) continue;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (r.width < 2 || r.height < 2 || s.visibility === 'hidden' || s.display === 'none' || +s.opacity === 0) continue;
    const n = name(e);
    if (!n && !BOXY.has(e.tagName)) continue;
    let key = e.tagName.toLowerCase() + ':' + n;
    seen[key] = (seen[key] || 0) + 1;
    if (seen[key] > 1) key += ' #' + seen[key];
    out.push({k: key, b: [Math.round(r.left + sx), Math.round(r.top + sy), Math.round(r.width), Math.round(r.height)], e});
  }
  // two elements that cover each other - not one inside the other (a link around its picture)
  const small = out.filter((o) => !BOXY.has(o.e.tagName)), overlaps = [];
  for (let i = 0; i < small.length && overlaps.length < 40; i++) for (let j = i + 1; j < small.length; j++) {
    const a = small[i].b, b = small[j].b;
    const w = Math.min(a[0] + a[2], b[0] + b[2]) - Math.max(a[0], b[0]), h = Math.min(a[1] + a[3], b[1] + b[3]) - Math.max(a[1], b[1]);
    if (w <= 0 || h <= 0 || w * h < 0.3 * Math.min(a[2] * a[3], b[2] * b[3])) continue;
    if (small[i].e.contains(small[j].e) || small[j].e.contains(small[i].e)) continue;
    overlaps.push(small[i].k + ' | ' + small[j].k);
  }
  const d = document.documentElement;
  const masked = masks.map((m) => m.getBoundingClientRect()).filter((r) => r.width > 0 && r.height > 0)
    .slice(0, 50).map((r) => [Math.round(r.left + sx), Math.round(r.top + sy), Math.round(r.width), Math.round(r.height)]);
  // (C5) how this look was rendered: the window, its pixel ratio and the browser's own user agent
  const render = {viewport: [window.innerWidth, window.innerHeight], dpr: window.devicePixelRatio || 1,
                  ua: navigator.userAgent};
  return {size: [d.scrollWidth, d.scrollHeight], boxes: out.map((o) => ({k: o.k, b: o.b})), overlaps, masked, render};
}"""

# two pictures -> the share of pixels that changed, where, and a diff picture (changes red over the faded new picture)
DIFF_JS = r"""async ([a, b, tol, maxH, masks]) => {
  const hidden = (x, y) => (masks || []).some((m) => x >= m[0] && x < m[0] + m[2] && y >= m[1] && y < m[1] + m[3]);
  const load = (src) => new Promise((ok, bad) => { const i = new Image(); i.onload = () => ok(i);
                                                    i.onerror = () => bad(new Error('not a picture')); i.src = src; });
  const [A, B] = await Promise.all([load(a), load(b)]);
  const w = Math.min(A.width, B.width), h = Math.min(A.height, B.height, maxH);
  const pixels = (img) => { const c = document.createElement('canvas'); c.width = w; c.height = h;
                            const x = c.getContext('2d'); x.drawImage(img, 0, 0); return x.getImageData(0, 0, w, h).data; };
  const pa = pixels(A), pb = pixels(B), out = new ImageData(w, h), o = out.data;
  let changed = 0, box = null;
  for (let p = 0; p < pa.length; p += 4) {
    const i0 = p / 4, x0 = i0 % w, y0 = (i0 - x0) / w;
    if (masks && masks.length && hidden(x0, y0)) {  // (a masked area: not compared, shown grey in the diff)
      o[p] = o[p + 1] = o[p + 2] = 200; o[p + 3] = 255; continue;
    }
    if (Math.abs(pa[p] - pb[p]) + Math.abs(pa[p + 1] - pb[p + 1]) + Math.abs(pa[p + 2] - pb[p + 2]) > tol) {
      changed++; o[p] = 230; o[p + 1] = 30; o[p + 2] = 30; o[p + 3] = 255;
      const i = p / 4, x = i % w, y = (i - x) / w;
      if (!box) box = [x, y, x, y];
      else { box[0] = Math.min(box[0], x); box[1] = Math.min(box[1], y); box[2] = Math.max(box[2], x); box[3] = Math.max(box[3], y); }
    } else {
      for (let k = 0; k < 3; k++) o[p + k] = 255 - (255 - pb[p + k]) * 0.3;
      o[p + 3] = 255;
    }
  }
  let diff = '';
  if (changed) { const c = document.createElement('canvas'); c.width = w; c.height = h;
                 c.getContext('2d').putImageData(out, 0, 0); diff = c.toDataURL('image/png'); }
  return {percent: 100 * changed / Math.max(1, w * h), box, diff, old_size: [A.width, A.height], new_size: [B.width, B.height]};
}"""

PIXEL_TOLERANCE = 60   # summed RGB difference of one pixel that still counts as the same (smoothed text edges)
MAX_HEIGHT = 8000      # px of a whole-page picture compared (very long pages: the top part)
WIDTHS = ("desktop", "phone", "device")  # (C5) "device": the look in a device profile (VISUAL_DEVICES)
# (C5) a look that waits for a person: it changed, it was taken in another rendering configuration than its approved
# look, or it is a new configuration of a page that already has an approved look in another one
NEEDS_APPROVAL = ("changed", "config_changed", "new_config")
INDEX = "index.json"


def enabled() -> bool:
    return settings.visual_check


def capture_file(run_dir: Path, slug: str) -> Path:
    return run_dir / "visual" / f"{slug}.json"


def save_capture(run_dir: Path, slug: str, url: str, desktop: dict | None, phone: dict | None,
                 device: dict | None = None) -> str:
    """The crawler's layout of one page (its screenshots are named in it) -> runs/<run>/visual/<slug>.json."""
    from .finalization import folder_is_linked, write_text_unless_linked
    folder = Path(run_dir)
    visual_dir = folder / "visual"
    if folder_is_linked(folder) or is_link(visual_dir):
        return ""
    visual_dir.mkdir(exist_ok=True)
    name = f"{slug}.json"
    data = {"url": url, "desktop": desktop, "phone": phone}
    if device:
        data["device"] = device
    text = json.dumps(data)
    if not write_text_unless_linked(visual_dir, name, text):
        return ""
    return f"visual/{name}"


def _label(key: str) -> str:
    """'button:Add to cart #2' -> "button 'Add to cart'"."""
    tag, _, text = key.partition(":")
    text = text.rsplit(" #", 1)[0] if " #" in text else text
    return f"{tag} '{text}'" if text else tag


def compare_layout(old: dict, new: dict, move_px: int) -> list[dict]:
    """What changed between the approved layout and this one (see the top of this file)."""
    ob, nb = {x["k"]: x["b"] for x in old.get("boxes", [])}, {x["k"]: x["b"] for x in new.get("boxes", [])}
    out = []
    missing = [k for k in ob if k not in nb]
    if missing:
        out.append({"kind": "missing", "detail": f"{len(missing)} element(s) of the approved page are gone: "
                    + ", ".join(_label(k) for k in missing[:8]), "items": missing[:40]})
    added = [k for k in nb if k not in ob]
    if added:
        out.append({"kind": "added", "detail": f"{len(added)} new element(s): " + ", ".join(_label(k) for k in added[:8]),
                    "items": added[:40]})
    moves = []
    for k in ob:
        if k not in nb:
            continue
        (x0, y0, w0, h0), (x1, y1, w1, h1) = ob[k], nb[k]
        resized = abs(w1 - w0) > max(move_px, 0.25 * w0) or abs(h1 - h0) > max(move_px, 0.25 * h0)
        if resized or abs(x1 - x0) > move_px or abs(y1 - y0) > move_px:
            moves.append({"k": k, "d": (x1 - x0, y1 - y0), "resized": resized, "old": ob[k], "new": nb[k]})
    step = lambda m: (round(m["d"][0] / move_px), round(m["d"][1] / move_px))  # noqa: E731
    groups: dict[tuple, list] = {}
    for m in moves:
        if not m["resized"]:
            groups.setdefault(step(m), []).append(m)
    together = {g for g, ms in groups.items() if len(ms) >= 3}  # a block moved: content above it grew / shrank
    for g in sorted(together, key=lambda g: -len(groups[g])):
        ms = sorted(groups[g], key=lambda m: (m["old"][1], m["old"][0]))
        dx, dy = ms[0]["d"]
        out.append({"kind": "moved", "detail": f"from {_label(ms[0]['k'])} on, {len(ms)} elements moved together "
                    f"({dx:+d} px across, {dy:+d} px down)", "items": [m["k"] for m in ms[:40]]})
    alone = sorted((m for m in moves if m["resized"] or step(m) not in together), key=lambda m: (m["old"][1], m["old"][0]))
    for m in alone[:10]:
        (x0, y0, w0, h0), (x1, y1, w1, h1) = m["old"], m["new"]
        out.append({"kind": "moved", "detail": f"{_label(m['k'])}: " + (
            f"size {w0}x{h0} -> {w1}x{h1} px" if m["resized"] else f"moved {x1 - x0:+d} px across, {y1 - y0:+d} px down"),
            "items": [m["k"]]})
    if len(alone) > 10:
        out.append({"kind": "moved", "detail": f"... and {len(alone) - 10} more element(s) moved", "items": []})
    new_overlaps = [o for o in new.get("overlaps", []) if o not in set(old.get("overlaps", []))]
    if new_overlaps:
        out.append({"kind": "overlap", "detail": f"{len(new_overlaps)} new overlap(s): " + "; ".join(
            " covers ".join(_label(k) for k in o.split(" | ")) for o in new_overlaps[:5]), "items": new_overlaps[:20]})
    h0, h1 = (old.get("size") or [0, 0])[1], (new.get("size") or [0, 0])[1]
    if h0 and abs(h1 - h0) > max(100, 0.15 * h0):
        out.append({"kind": "height", "detail": f"the page is {h1 - h0:+d} px {'longer' if h1 > h0 else 'shorter'} "
                    f"({h0} -> {h1} px)", "items": []})
    return out


def compare_pictures(page, old_png: Path, new_png: Path, diff_png: Path, masks: list | None = None) -> dict:
    """The share of the picture that changed (%), and the diff picture written to diff_png when anything changed.
    masks: boxes [x, y, w, h] (page coordinates) not compared - the areas a person chose to leave out (VISUAL_MASK)."""
    from .finalization import folder_is_linked
    old_png, new_png, diff_png = Path(old_png), Path(new_png), Path(diff_png)
    if folder_is_linked(old_png) or folder_is_linked(new_png) or folder_is_linked(diff_png):
        raise OSError("The picture is a link.")
    def url(p: Path) -> str:
        return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()
    r = page.evaluate(DIFF_JS, [url(old_png), url(new_png), PIXEL_TOLERANCE, MAX_HEIGHT, list(masks or [])])
    diff = r.pop("diff")
    if diff:
        from .finalization import write_bytes_unless_linked
        write_bytes_unless_linked(diff_png, base64.b64decode(diff.split(",", 1)[1]))
    r["percent"] = round(r["percent"], 2)
    return r


def _bkey(key: str) -> str:
    return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:12]


def _vkey(p: dict) -> str:
    """The page, as a visitor or logged in (the same address can look different); another browser configuration's look
    has its own approved look: 'page [firefox]', 'page [webkit]', 'page [chrome]', 'page [msedge]',
    'page [device: Pixel 7]' (R3, C5). The crawl's Chromium look keeps the plain key (older baselines still match)."""
    return page_key(p["url"]) + (" (logged in)" if p.get("auth") else "") + \
        (f" [{p['engine']}]" if p.get("engine") and p["engine"] != "chromium" else "")


def _page_of(key: str) -> str:
    """The page part of a key: 'cart (logged in) [firefox]' -> 'cart (logged in)'."""
    return re.sub(r" \[[^\]]*\]$", "", key)


UA_VERSION = re.compile(r"\d+(?:[._]\d+)*")


def render_differences(then: dict | None, now: dict | None) -> tuple[list[str], list[str]]:
    """(C5) How the configuration of the approved look and this one differ. Returns (differences that make the
    comparison a different configuration - a person approves it, never automatic; notes). A difference is: the engine,
    the branded channel, the device profile, the window width or height, the pixel ratio or the user agent apart from
    its version numbers. A browser update (only version numbers changed) is a note. An approved look saved before the
    configuration was recorded is compared as before, with a note."""
    if not isinstance(now, dict):
        return [], []
    if not isinstance(then, dict):
        return [], ["the approved look was saved before its rendering configuration was recorded"]
    out, notes = [], []
    for field, label in (("engine", "browser engine"), ("channel", "browser channel"), ("device", "device profile")):
        a, b = str(then.get(field) or ""), str(now.get(field) or "")
        if a != b:
            out.append(f"{label} {a or 'none'} -> {b or 'none'}")
    va, vb = then.get("viewport") or [], now.get("viewport") or []
    if len(va) == 2 and len(vb) == 2:
        if va[0] != vb[0]:
            out.append(f"window width {va[0]} -> {vb[0]} px")
        if va[1] != vb[1]:
            out.append(f"window height {va[1]} -> {vb[1]} px")
    da, db = then.get("dpr"), now.get("dpr")
    if isinstance(da, (int, float)) and isinstance(db, (int, float)) and abs(da - db) > 0.01:
        out.append(f"device pixel ratio {da:g} -> {db:g}")
    ua, ub = str(then.get("ua") or ""), str(now.get("ua") or "")
    if ua and ub and ua != ub:
        if UA_VERSION.sub("#", ua) == UA_VERSION.sub("#", ub):
            notes.append("the browser's version changed (same browser and settings)")
        else:
            out.append("user agent changed")
    return out, notes


def load_index(site_key: str) -> dict:
    from .my_tests import baseline_is_linked
    path = baseline_path(site_key) / "visual" / INDEX
    if baseline_is_linked(path):
        return {"pages": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"pages": {}}


def _store(site_key: str, index: dict, key: str, cap: dict, run_dir: Path, title: str, run_id: str) -> None:
    """This run's look of one page becomes its approved look (pictures copied into the baseline)."""
    from .agents.change_detection import relative_path_is_linked
    from .my_tests import baseline_is_linked
    vdir = baseline_path(site_key) / "visual"
    if baseline_is_linked(vdir):
        return
    vdir.mkdir(parents=True, exist_ok=True)
    widths = {}
    for w in WIDTHS:
        c = cap.get(w)
        if not c or not c.get("shot") or not (run_dir / c["shot"]).exists():
            continue
        name = f"{_bkey(key)}_{w}.png"
        shot = run_dir / c["shot"]
        dest = vdir / name
        rel = Path(c["shot"])
        if relative_path_is_linked(run_dir, rel) or is_link(dest) or baseline_is_linked(dest):
            continue
        shutil.copyfile(shot, dest)
        widths[w] = dict(c, shot=name)
    if widths:
        index["pages"][key] = {"url": cap.get("url"), "title": title, "widths": widths, "run_id": run_id,
                               "approved": datetime.now().strftime("%Y-%m-%d %H:%M")}


def _save_index(site_key: str, index: dict) -> None:
    from .my_tests import baseline_is_linked
    vdir = baseline_path(site_key) / "visual"
    index_path = vdir / INDEX
    if baseline_is_linked(vdir) or baseline_is_linked(index_path):
        return
    vdir.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(index, indent=1), encoding="utf-8")


def visual_check_agent(state: QAState) -> QAState:
    """Compare every page's look with its approved look (see the top of this file). Only reads the baseline: new looks
    are kept by keep_new_looks() when the run finishes."""
    log = state.get("log", [])
    if not enabled():
        return {"log": log + ["Visual check: off (VISUAL_CHECK=false)."]}
    run_dir, site = Path(state["run_dir"]), state["site_key"]
    from .finalization import folder_is_linked
    if folder_is_linked(run_dir):
        note = "Visual check: this run's folder is a link, so the look was not saved."
        return {"visual": {}, "log": log + [note]}
    pages = [p for p in state.get("app_map", []) if p.get("visual") and not p.get("error")]
    left_out = max(0, len(pages) - settings.visual_max_pages)
    pages = pages[:settings.visual_max_pages]
    index = load_index(site)
    first = not index["pages"]
    report = {"first_run": first, "pages": [], "left_out": left_out, "pixel_percent": settings.visual_pixel_percent,
              "move_px": settings.visual_move_px}
    if pages:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                tab = browser.new_page()
                for p in pages:
                    report["pages"].append(_check_page(tab, p, run_dir, site, index))
            finally:
                browser.close()
    configs = extra_configs()
    if configs and pages:  # (R3, C5) the same pages in each other browser configuration, compared with that
        # configuration's own approved look; one that cannot run here is reported as not verified, never as the same
        report["browsers"] = {"chromium": "the crawl's look"}
        for cfg in configs:
            engine = cfg["id"]
            if cfg.get("blocked"):
                looks, note = [], cfg["blocked"]
            else:
                looks, note = _engine_looks(cfg, pages, run_dir)
            report["browsers"][engine] = note
            report.setdefault("configurations", []).append({
                "id": engine, "label": cfg["label"], "engine": cfg["engine"], "channel": cfg.get("channel") or "",
                "device": cfg.get("device") or "", "pages": len(looks),
                "verification": "compared" if looks else "blocked - not verified", "note": note})
            if not looks:
                report.setdefault("not_verified", []).append({"configuration": cfg["label"], "reason": note})
                continue
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    tab = browser.new_page()
                    for q in looks:
                        report["pages"].append(dict(_check_page(tab, q, run_dir, site, index), browser=engine))
                finally:
                    browser.close()
    if settings.visual_auto_approve:  # (DEPRECATED, ignored since 5 December 2026: a changed look is never accepted
        # automatically - a named person approves it with a reason, see approve())
        report["auto_approve_ignored"] = True
        log = log + ["Visual check: VISUAL_AUTO_APPROVE is deprecated and ignored - every changed look waits for a "
                     "person's approval."]
    counts = {s: sum(1 for r in report["pages"] if r["status"] == s)
              for s in ("same", "changed", "new", "approved", "config_changed", "new_config")}
    report["counts"] = dict(counts, compared=counts["same"] + counts["changed"] + counts["approved"]
                            + counts["config_changed"])
    from .finalization import write_text_unless_linked
    if not is_link(run_dir):
        write_text_unless_linked(run_dir, "visual.json", json.dumps(report, indent=1))
    if first:
        msg = (f"Visual check: no approved look yet - the look of {counts['new']} page(s) becomes it when this run "
               "finishes (compared from the next run).")
    else:
        msg = (f"Visual check: {report['counts']['compared']} page(s) compared with the approved look - "
               f"{counts['changed']} changed (to review), {counts['same']} the same, {counts['new']} new.")
        if counts["config_changed"] or counts["new_config"]:
            msg += (f" {counts['config_changed'] + counts['new_config']} look(s) in a new or different rendering "
                    "configuration wait for a person's approval.")
    if report.get("not_verified"):
        msg += " Not verified: " + "; ".join(f"{x['configuration']} ({x['reason']})" for x in report["not_verified"]) + "."
    print(f"  [visual] {msg[len('Visual check: '):]}", flush=True)
    return {"visual": report["counts"], "log": log + [msg]}


def _engine_looks(cfg: dict | str, pages: list[dict], run_dir: Path) -> tuple[list[dict], str]:
    """(R3, C5) Each page opened again in another browser configuration as a visitor (GET only, the address the crawl
    opened), saved like the crawl's (visual/<slug>__<id>.json): an engine or branded channel at desktop width (1366x900,
    whole page) and phone width (390x844), or a device profile at its own screen, pixel ratio and user agent. Pages
    behind the login are left out (this browser has no session) and said. Returns the pseudo-pages for _check_page and
    a note."""
    from urllib.parse import urlparse

    from .finalization import path_unless_linked
    from .safety import is_metadata_host
    if isinstance(cfg, str):  # (older callers: an engine name)
        cfg = {"id": cfg, "engine": cfg, "channel": "", "device": "", "label": cfg}
    cid, engine, label = cfg["id"], cfg["engine"], cfg["label"]
    public = [p for p in pages if not p.get("auth")]
    behind = len(pages) - len(public)
    out: list[dict] = []
    failed = 0
    mask = mask_selectors()
    tag = re.sub(r"[^A-Za-z0-9]+", "-", cid).strip("-").lower()
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            from .browsers import launch_proxy
            launch = dict(launch_proxy())
            if cfg.get("channel"):
                launch["channel"] = cfg["channel"]
            if cfg.get("device"):
                descriptor = dict(pw.devices[cfg["device"]])
                engine = descriptor.pop("default_browser_type", engine)
                sizes = [("device", descriptor, False)]
            else:
                sizes = [("desktop", {"viewport": {"width": 1366, "height": 900}}, True),
                         ("phone", {"viewport": {"width": 390, "height": 844}}, False)]
            browser = getattr(pw, engine).launch(**launch)
            version = browser.version
            try:
                for p in public:
                    if urlparse(p["url"]).scheme not in ("http", "https") or is_metadata_host(urlparse(p["url"]).hostname):
                        continue  # (only the web pages the crawl opened; never a cloud metadata address)
                    slug = f"{p['slug']}__{tag}"
                    looks = {}
                    for width, options, full in sizes:
                        ctx = browser.new_context(**options, ignore_https_errors=True)
                        try:
                            tab = ctx.new_page()
                            tab.goto(p["url"], wait_until="load", timeout=30000)
                            tab.wait_for_timeout(500)
                            name = f"{slug}_{width}.png"
                            dest = path_unless_linked(run_dir / "visual", name)
                            if dest is None:
                                continue
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            tab.screenshot(path=str(dest), full_page=full)
                            look = dict(tab.evaluate(VISUAL_JS, mask), shot=f"visual/{name}")
                            look["render"] = dict(look.get("render") or {}, engine=engine,
                                                  channel=cfg.get("channel") or "", device=cfg.get("device") or "",
                                                  version=version)
                            looks[width] = look
                        except Exception as e:
                            print(f"  [visual] {label}: {p['url']} ({width}) could not be opened: "
                                  f"{str(e).splitlines()[0][:100]}")
                        finally:
                            ctx.close()
                    if looks:
                        rel = save_capture(run_dir, slug, p["url"], looks.get("desktop"), looks.get("phone"),
                                           looks.get("device"))
                        if rel:
                            out.append(dict(p, slug=slug, visual=rel, engine=cid,
                                            config={"label": label, "engine": engine, "version": version,
                                                    "channel": cfg.get("channel") or "",
                                                    "device": cfg.get("device") or ""}))
                    else:
                        failed += 1
            finally:
                browser.close()
    except Exception as e:
        return [], f"blocked - not verified: {label} could not start here ({str(e).splitlines()[0][:120]})"
    note = f"{len(out)} page(s) compared with the {label} approved look"
    if failed:
        note += f"; {failed} page(s) could not be opened in {label} (not compared - never counted as the same)"
    if behind:
        note += f"; {behind} page(s) behind the login left out (this browser is not signed in)"
    return out, note


def _read_capture(run_dir: Path, rel: str) -> dict | None:
    """One saved look in this run. A link, or a path that leaves the run, is not read."""
    from .agents.change_detection import relative_path_is_linked
    if relative_path_is_linked(run_dir, str(rel or "")):
        return None
    try:
        payload = json.loads((Path(run_dir) / str(rel)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _capture(run_dir: Path, r: dict) -> dict | None:
    return _read_capture(run_dir, str(r.get("capture") or ""))


def _check_page(tab, p: dict, run_dir: Path, site: str, index: dict) -> dict:
    key = _vkey(p)
    cap = _read_capture(run_dir, str(p.get("visual") or ""))
    r = {"url": p["url"], "key": key, "title": p.get("title") or "", "slug": p["slug"], "capture": p.get("visual"),
         "widths": {}}
    if cap is None:
        r["status"] = "unreadable"
        return r
    if p.get("config"):
        r["config"] = p["config"]
    old = index["pages"].get(key)
    if not old:  # nothing to compare with: this look becomes its baseline when the run finishes - unless the page
        # already has an approved look in another configuration: then this new configuration waits for a person (C5)
        others = sorted(k for k in index["pages"] if k != key and _page_of(k) == _page_of(key))
        r["status"] = "new_config" if others else "new"
        if others:
            r["approved_in"] = others[:5]
        return r
    from .my_tests import baseline_is_linked
    vdir = baseline_path(site) / "visual"
    for w in WIDTHS:
        now, then = cap.get(w), old["widths"].get(w)
        if not now or not then:
            continue
        masks = [m for m in (now.get("masked") or []) + (then.get("masked") or []) if isinstance(m, list) and len(m) == 4]
        then = _without_masked(then, masks)  # (an approved look taken before the mask: its masked elements left out)
        changes = compare_layout(then, now, settings.visual_move_px)
        differ, notes = render_differences(then.get("render"), now.get("render"))
        if differ:
            r.setdefault("config_changed", {})[w] = differ
        if notes:
            r.setdefault("config_notes", {})[w] = notes
        if masks:
            r.setdefault("masked", {})[w] = len(masks)
        res = {"changes": changes, "shot": now.get("shot")}
        approved_file = vdir / then["shot"]
        from .agents.change_detection import relative_path_is_linked
        shot_rel = Path(str(now.get("shot") or ""))
        shot_ok = bool(now.get("shot")) and not relative_path_is_linked(run_dir, shot_rel) and (run_dir / shot_rel).is_file()
        if shot_ok and approved_file.is_file() and not baseline_is_linked(approved_file):
            from .finalization import copy_unless_linked
            approved = run_dir / "visual" / f"{p['slug']}_{w}_approved.png"  # (the report shows it next to the new one)
            if not copy_unless_linked(approved_file, approved):
                r["widths"][w] = res
                continue
            res["approved_shot"] = approved.relative_to(run_dir).as_posix()
            diff = run_dir / "visual" / f"{p['slug']}_{w}_diff.png"
            try:
                pic = compare_pictures(tab, vdir / then["shot"], run_dir / now["shot"], diff, masks)
                res["percent"] = pic["percent"]
                if diff.is_file() and not is_link(diff):
                    res["diff_shot"] = diff.relative_to(run_dir).as_posix()
                if pic["percent"] > settings.visual_pixel_percent:
                    changes.append({"kind": "picture", "detail": f"{pic['percent']:.1f}% of the picture changed "
                                    f"(more than {settings.visual_pixel_percent:g}%)", "items": []})
            except Exception as e:  # (a picture that can't be read: the layout comparison still counts)
                res["picture_error"] = str(e).splitlines()[0][:150]
        r["widths"][w] = res
    r["status"] = "changed" if any(res["changes"] for res in r["widths"].values()) else "same"
    if r.get("config_changed"):  # (C5) another rendering configuration: never 'the same', a person approves it
        r["status"] = "config_changed"
    return r


def _without_masked(look: dict, masks: list) -> dict:
    """The look without the elements that lie inside a masked area (their boxes are not compared)."""
    if not masks:
        return look
    def inside(b):
        return any(b[0] >= m[0] - 2 and b[1] >= m[1] - 2 and b[0] + b[2] <= m[0] + m[2] + 2
                   and b[1] + b[3] <= m[1] + m[3] + 2 for m in masks)
    return dict(look, boxes=[x for x in look.get("boxes") or [] if not inside(x.get("b") or [0, 0, 0, 0])])


def mask_selectors() -> str:
    """VISUAL_MASK as one comma-separated selector list (each part trimmed, at most 20 parts of 200 characters)."""
    parts = [p.strip()[:200] for p in str(settings.visual_mask or "").replace("\n", ",").split(",") if p.strip()]
    return ", ".join(parts[:20])


def extra_engines() -> list[str]:
    """VISUAL_BROWSERS: the browsers (besides the crawl's Chromium) whose look is compared with their own approved
    look - Playwright's firefox and webkit, and the installed branded channels chrome (Google Chrome) and msedge
    (Microsoft Edge), each with its own approved look (C5: a channel is no longer folded into Chromium)."""
    from .browsers import normalize_browser
    out = []
    for part in str(settings.visual_browsers or "").split(","):
        if not part.strip():
            continue
        try:
            name = normalize_browser(part)
        except ValueError:
            continue
        if name in ("firefox", "webkit", "chrome", "msedge") and name not in out:
            out.append(name)
    return out


def device_profiles() -> list[str]:
    """VISUAL_DEVICES: Playwright device profile names ('Pixel 7, iPhone 13'), each compared with its own approved look
    (its screen size, pixel ratio, user agent, touch and mobile emulation). At most 10, each at most 60 characters."""
    out = []
    for part in str(getattr(settings, "visual_devices", "") or "").replace("\n", ",").split(","):
        name = " ".join(part.split())[:60]
        if name and name not in out:
            out.append(name)
    return out[:10]


def extra_configs() -> list[dict]:
    """(C5) Every other rendering configuration of this run: {id, label, engine, channel, device, blocked}. A branded
    channel that is not installed, or a device profile Playwright does not know, is 'blocked' with the reason (reported
    as not verified, never compared). WebKit is Playwright's WebKit build - never called Safari."""
    from .browsers import ENGINES, LABELS, _channel_installed
    out = []
    for name in extra_engines():
        engine, channel = ENGINES[name]
        cfg = {"id": name, "label": LABELS.get(name, name), "engine": engine, "channel": channel or "", "device": ""}
        if channel and not _channel_installed(channel):
            cfg["blocked"] = f"blocked - not verified: {cfg['label']} is not installed on this machine"
        out.append(cfg)
    known: dict = {}
    if device_profiles():
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                known = {k: v.get("default_browser_type", "chromium") for k, v in pw.devices.items()}
        except Exception:  # (Playwright unavailable: each profile is reported as not verified below)
            known = {}
    lower = {k.lower(): k for k in known}
    for name in device_profiles():
        real = lower.get(name.lower())
        engine = known.get(real or "", "chromium")
        shown = "WebKit (Playwright build, not Safari)" if engine == "webkit" else LABELS.get(engine, engine)
        cfg = {"id": f"device: {real or name}", "label": f"{real or name} profile in {shown}", "engine": engine,
               "channel": "", "device": real or ""}
        if not real:
            cfg["blocked"] = f"blocked - not verified: '{name}' is not a device profile Playwright knows"
        out.append(cfg)
    return out


def keep_new_looks(run_dir: Path, site_key: str) -> int:
    """The run finished (save_baseline): the look of its NEW pages (no approved look yet) joins the approved look. A
    CHANGED page never does here - only approve() by a named person. Returns how many pages were kept."""
    from .agents.change_detection import run_read_block
    run_dir = Path(run_dir)
    if run_read_block(run_dir, "visual.json"):
        return 0
    try:
        if is_link(run_dir / "visual.json"):
            return 0
        report = json.loads((run_dir / "visual.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    index, n = load_index(site_key), 0
    for r in report["pages"]:
        if r["status"] == "new":  # (a page seen for the first time has no approved look to replace)
            cap = _capture(Path(run_dir), r)
            if not cap:
                continue
            _store(site_key, index, r["key"], cap, Path(run_dir), r["title"], Path(run_dir).name)
            n += 1
    if n:
        _save_index(site_key, index)
    return n


def _sha(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() and not is_link(path) else ""
    except OSError:
        return ""


def _keep_history(site_key: str, old: dict | None, run_id: str) -> dict:
    """The approved look being replaced is kept (visual/history/), never deleted: {width: {shot, sha256}}."""
    from .my_tests import baseline_is_linked
    vdir = baseline_path(site_key) / "visual"
    hdir = vdir / "history"
    out = {}
    if not old or baseline_is_linked(hdir):
        return out
    for w, c in (old.get("widths") or {}).items():
        src = vdir / str(c.get("shot") or "")
        if not c.get("shot") or baseline_is_linked(src) or not src.is_file():
            continue
        hdir.mkdir(parents=True, exist_ok=True)
        dest = hdir / f"{Path(c['shot']).stem}_before_{re.sub(r'[^A-Za-z0-9_.-]', '_', run_id)}.png"
        if not dest.exists():
            shutil.copyfile(src, dest)
        out[w] = {"shot": f"history/{dest.name}", "sha256": _sha(dest), "approved_in_run": old.get("run_id", ""),
                  "approved": old.get("approved", "")}
    return out


def approve(run_dir: Path, keys: list[str] | None = None, *, approver: str = "", reason: str = "") -> int:
    """A person approved the new look of these pages of this run (None = every page waiting for approval: changed, in
    a different rendering configuration, or a new configuration of a known page - NEEDS_APPROVAL): it becomes the baseline
    the next runs compare with. Needs the approver's name AND a reason, given at the moment of approval (a configured
    name is never an approval). Each approval is recorded (visual/approvals.jsonl and the page's 'approval'): who,
    when, why, which run, the previous and the proposed pictures (SHA-256) and the difference evidence; the previous
    pictures are kept in visual/history/. Returns how many pages were approved."""
    from .agents.change_detection import run_read_block
    run_dir = Path(run_dir)
    blocked = run_read_block(run_dir, "visual.json", "run_args.json")
    if blocked:
        raise ValueError(blocked + " The look was not approved.")
    approver, reason = " ".join(str(approver or "").split())[:120], " ".join(str(reason or "").split())[:500]
    if not approver:
        raise ValueError("A changed look is approved only by a named person: give the approver's name.")
    if not reason:
        raise ValueError("Give the reason for approving the new look (e.g. 'intended redesign of the header').")
    report = json.loads((run_dir / "visual.json").read_text(encoding="utf-8"))
    site = json.loads((run_dir / "run_args.json").read_text(encoding="utf-8"))["site_key"]
    index, n, records = load_index(site), 0, []
    for r in report["pages"]:
        if r["status"] in NEEDS_APPROVAL and (keys is None or r["key"] in keys):
            cap = _capture(run_dir, r)
            if not cap:
                continue
            previous = _keep_history(site, index["pages"].get(r["key"]), run_dir.name)
            proposed = {w: {"shot": res.get("shot"), "sha256": _sha(run_dir / str(res.get("shot") or ""))}
                        for w, res in (r.get("widths") or {}).items() if res.get("shot")}
            diff = {w: {"diff_shot": res.get("diff_shot"), "percent": res.get("percent"),
                        "changes": [c.get("detail", "") for c in res.get("changes") or []][:20]}
                    for w, res in (r.get("widths") or {}).items()}
            _store(site, index, r["key"], cap, run_dir, r["title"], run_dir.name)
            record = {"page": r["key"], "url": r.get("url"), "approver": approver, "reason": reason,
                      "at": datetime.now().isoformat(timespec="seconds"), "run_id": run_dir.name,
                      "previous": previous, "proposed": proposed, "difference": diff,
                      "configuration": r.get("config") or {}, "configuration_changed": r.get("config_changed") or {}}
            if r["key"] in index["pages"]:
                index["pages"][r["key"]]["approval"] = record
            records.append(record)
            was = r["status"]
            record["was"] = was
            if was in report.get("counts", {}):
                report["counts"][was] -= 1
            r["status"], r["approval"], n = "approved", {"approver": approver, "reason": reason,
                                                          "at": record["at"]}, n + 1
    if n:
        _save_index(site, index)
        _append_approvals(site, records)
        report["counts"]["approved"] = report["counts"].get("approved", 0) + n
        from .finalization import write_text_unless_linked
        write_text_unless_linked(run_dir, "visual.json", json.dumps(report, indent=1))
    return n


def _append_approvals(site_key: str, records: list[dict]) -> None:
    from .my_tests import baseline_is_linked
    path = baseline_path(site_key) / "visual" / "approvals.jsonl"
    if baseline_is_linked(path):
        return
    with path.open("a", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec) + "\n")
