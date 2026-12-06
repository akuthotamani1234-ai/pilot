"""R3: visual baselines per browser and areas a person masks.

  per browser  VISUAL_BROWSERS=firefox: each page is also opened in Firefox and compared with ITS OWN approved look
               ('/ [firefox]'); a change in Firefox waits for a person like any other, approved independently of the
               Chromium look
  masking      VISUAL_MASK='#clock': a block that changes on every visit is left out (its pixels and the elements
               inside it); without the mask the same page is reported as changed. The run's screenshots stay unpainted.
Real Chromium and Firefox on a local page; nothing leaves this PC."""
import http.server
import json

from backend.config import settings
from tests.test_visual_and_integrations import V1, V2, _crawl_and_check, _serve

CLOCK = V1.replace("<h2>Products</h2>", "<div id=\"clock\" style=\"height:260px;background:hsl({hue},80%,45%)\">"
                   "<h3>Now {slide}</h3></div><h2>Products</h2>")


def _live_check(tmp_path, name, html):
    """Discovery, the visual check and keep_new_looks with the site UP the whole time (another engine opens the pages
    again during the visual check, as in a real run)."""
    from backend.agents.discovery import discovery_agent
    from backend.visual import keep_new_looks, visual_check_agent

    class Site(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            data = (html if self.path.split("?")[0] == "/" else "").replace("{slide}", "1").encode()
            self.send_response(200 if data else 404)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    srv, url = _serve(Site)
    run_dir = tmp_path / name
    run_dir.mkdir()
    (run_dir / "run_args.json").write_text(json.dumps({"site_key": "shop"}), encoding="utf-8")
    try:
        out = discovery_agent({"url": url + "/", "run_dir": str(run_dir), "site_key": "shop", "log": []})
        visual_check_agent({"app_map": out["app_map"], "run_dir": str(run_dir), "site_key": "shop", "run_id": name,
                            "log": []})
    finally:
        srv.shutdown()
    keep_new_looks(run_dir, "shop")
    return run_dir, json.loads((run_dir / "visual.json").read_text(encoding="utf-8"))


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "baseline_dir", tmp_path / "baseline")
    monkeypatch.setattr(settings, "crawl_scope", "page")
    monkeypatch.setattr(settings, "max_interactions_per_page", 0)
    monkeypatch.setattr(settings, "visual_check", True)


def test_each_browser_has_its_own_approved_look(tmp_path, monkeypatch):
    from backend.visual import approve, load_index
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "visual_browsers", "firefox")
    _, first = _live_check(tmp_path, "run1", V1)
    assert first["counts"]["new"] == 2 and first["browsers"]["firefox"].startswith("1 page(s) compared")
    pages = load_index("shop")["pages"]
    assert set(pages) == {"/", "/ [firefox]"} and set(pages["/ [firefox]"]["widths"]) == {"desktop", "phone"}

    _, same = _live_check(tmp_path, "run2", V1)
    assert same["counts"]["same"] == 2 and same["counts"]["changed"] == 0, same["pages"]

    run3, changed = _live_check(tmp_path, "run3", V2)
    by = {p["key"]: p for p in changed["pages"]}
    assert by["/"]["status"] == by["/ [firefox]"]["status"] == "changed"
    assert by["/ [firefox]"]["browser"] == "firefox"
    fx = by["/ [firefox]"]["widths"]["desktop"]
    assert any(c["kind"] == "missing" and "Welcome to the shop" in c["detail"] for c in fx["changes"])
    # (D3 still holds: nothing is accepted silently; the Firefox look is approved on its own)
    assert load_index("shop")["pages"]["/ [firefox]"]["run_id"] == "run1"
    assert approve(run3, ["/ [firefox]"], approver="Ana Reviewer", reason="intended redesign, checked in Firefox") == 1
    pages = load_index("shop")["pages"]
    assert pages["/ [firefox]"]["run_id"] == "run3" and pages["/"]["run_id"] == "run1"


def test_a_masked_area_is_left_out_and_without_the_mask_it_is_a_change(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    hues = iter(["0", "120", "240", "60"])
    html = lambda: CLOCK.replace("{hue}", next(hues))  # noqa: E731 (a new colour on every visit)
    _crawl_and_check(tmp_path, monkeypatch, "run1", html())
    _, unmasked = _crawl_and_check(tmp_path, monkeypatch, "run2", html())
    pic = [c for c in unmasked["pages"][0]["widths"]["desktop"]["changes"] if c["kind"] == "picture"]
    assert unmasked["counts"]["changed"] == 1 and pic, unmasked["pages"]

    monkeypatch.setattr(settings, "visual_mask", "#clock, not a selector ((")  # (a broken selector is skipped)
    run3, masked = _crawl_and_check(tmp_path, monkeypatch, "run3", html())
    page = masked["pages"][0]
    assert masked["counts"]["same"] == 1 and masked["counts"]["changed"] == 0, page
    assert page["masked"]["desktop"] >= 1 and page["widths"]["desktop"]["percent"] < settings.visual_pixel_percent
    look = json.loads((run3 / page["capture"]).read_text())["desktop"]
    assert look["masked"] and not any("Now" in b["k"] for b in look["boxes"])  # (inside the mask: not compared)


def test_a_page_another_engine_cannot_open_is_not_counted_as_the_same(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "visual_browsers", "firefox")
    _, rep = _crawl_and_check(tmp_path, monkeypatch, "run1", V1)  # (this helper stops the site before the check)
    assert "1 page(s) could not be opened in Firefox" in rep["browsers"]["firefox"]
    assert [p["key"] for p in rep["pages"]] == ["/"]


def test_mask_and_engine_settings_are_read_safely(monkeypatch):
    from backend.visual import extra_engines, mask_selectors
    monkeypatch.setattr(settings, "visual_mask", " #a ,, .b\n.c ")
    assert mask_selectors() == "#a, .b, .c"
    monkeypatch.setattr(settings, "visual_browsers", "Firefox, webkit, chromium, nonsense, firefox")
    assert extra_engines() == ["firefox", "webkit"]


# ---- C5: a baseline per rendering configuration (channel, window size, device profile, pixel ratio, user agent) ----

def test_rendering_differences_are_named_and_a_browser_update_is_only_a_note():
    from backend.visual import render_differences
    base = {"viewport": [1366, 900], "dpr": 1, "ua": "Mozilla/5.0 X11 Chrome/140.0.1.2 Safari/537.36"}
    assert render_differences(base, dict(base)) == ([], [])
    differ, _ = render_differences(base, dict(base, viewport=[1366, 768]))
    assert differ == ["window height 900 -> 768 px"]
    differ, _ = render_differences(base, dict(base, viewport=[1280, 900], dpr=2))
    assert differ == ["window width 1366 -> 1280 px", "device pixel ratio 1 -> 2"]
    differ, notes = render_differences(base, dict(base, ua=base["ua"].replace("140.0.1.2", "141.0.7.9")))
    assert differ == [] and notes == ["the browser's version changed (same browser and settings)"]
    differ, _ = render_differences(base, dict(base, ua="Mozilla/5.0 (Linux; Android 14; Pixel 7) Mobile"))
    assert differ == ["user agent changed"]
    differ, _ = render_differences(dict(base, channel=""), dict(base, channel="chrome", device="Pixel 7"))
    assert differ == ["browser channel none -> chrome", "device profile none -> Pixel 7"]
    assert render_differences(None, base) == ([], ["the approved look was saved before its rendering configuration "
                                                   "was recorded"])  # (older baselines are still compared)


def test_configurations_name_their_browser_and_an_unavailable_one_is_blocked(monkeypatch):
    from backend import browsers
    from backend.visual import extra_configs, extra_engines
    monkeypatch.setattr(settings, "visual_browsers", "webkit, chrome, edge, chromium")
    monkeypatch.setattr(settings, "visual_devices", "pixel 7, iPhone 13, No Such Phone, Pixel 7")
    monkeypatch.setattr(browsers, "_channel_installed", lambda ch: ch == "chrome")
    assert extra_engines() == ["webkit", "chrome", "msedge"]  # (a channel is its own configuration, not Chromium)
    by = {c["id"]: c for c in extra_configs()}
    assert list(by) == ["webkit", "chrome", "msedge", "device: Pixel 7", "device: iPhone 13", "device: No Such Phone"]
    assert by["webkit"]["label"] == "WebKit (Playwright build, not Safari)" and "blocked" not in by["webkit"]
    assert by["chrome"]["channel"] == "chrome" and "blocked" not in by["chrome"]
    assert by["msedge"]["blocked"] == "blocked - not verified: Microsoft Edge is not installed on this machine"
    assert by["device: Pixel 7"]["engine"] == "chromium" and by["device: Pixel 7"]["device"] == "Pixel 7"
    iphone = by["device: iPhone 13"]
    assert iphone["engine"] == "webkit" and iphone["label"] == "iPhone 13 profile in WebKit (Playwright build, not Safari)"
    assert by["device: No Such Phone"]["blocked"].startswith("blocked - not verified: 'No Such Phone' is not a device")
    assert not any("Safari" in c["label"] and "not Safari" not in c["label"] for c in by.values())


def test_a_new_configuration_of_an_approved_page_waits_for_a_person(tmp_path, monkeypatch):
    """The crawl's look is approved; then a device profile is added: its look is NOT kept automatically (a config
    change is never auto-approved) - a named person approves it with a reason, recorded with its configuration."""
    from backend.visual import approve, load_index
    _setup(tmp_path, monkeypatch)
    _live_check(tmp_path, "run1", V1)
    assert set(load_index("shop")["pages"]) == {"/"}
    look = load_index("shop")["pages"]["/"]["widths"]["desktop"]
    assert look["render"]["viewport"] == [1366, 900] and look["render"]["dpr"] == 1 and look["render"]["ua"]

    monkeypatch.setattr(settings, "visual_devices", "Pixel 7")
    run2, rep = _live_check(tmp_path, "run2", V1)
    by = {p["key"]: p for p in rep["pages"]}
    dev = by["/ [device: Pixel 7]"]
    assert dev["status"] == "new_config" and dev["approved_in"] == ["/"] and rep["counts"]["new_config"] == 1
    assert dev["config"]["device"] == "Pixel 7" and dev["config"]["engine"] == "chromium"
    assert set(load_index("shop")["pages"]) == {"/"}  # (not kept by keep_new_looks)
    cap = json.loads((run2 / dev["capture"]).read_text())["device"]
    assert cap["render"]["device"] == "Pixel 7" and cap["render"]["dpr"] > 1 and "Android" in cap["render"]["ua"]
    assert approve(run2, ["/ [device: Pixel 7]"], approver="Ana Reviewer", reason="phone profile checked") == 1
    stored = load_index("shop")["pages"]["/ [device: Pixel 7]"]
    assert stored["approval"]["was"] == "new_config" and stored["approval"]["configuration"]["device"] == "Pixel 7"
    assert set(stored["widths"]) == {"device"}
    log = (settings.baseline_dir / "shop" / "visual" / "approvals.jsonl").read_text().splitlines()
    assert json.loads(log[-1])["approver"] == "Ana Reviewer"

    _, again = _live_check(tmp_path, "run3", V1)
    assert {p["key"]: p["status"] for p in again["pages"]} == {"/": "same", "/ [device: Pixel 7]": "same"}


def test_a_look_taken_in_another_window_size_is_never_the_same(tmp_path, monkeypatch):
    """The approved look was taken at another window height (planted in the baseline): the same page is reported as
    a different rendering configuration that waits for a person, not as 'the same'."""
    from backend.visual import approve, load_index
    _setup(tmp_path, monkeypatch)
    _live_check(tmp_path, "run1", V1)
    path = settings.baseline_dir / "shop" / "visual" / "index.json"
    index = json.loads(path.read_text())
    index["pages"]["/"]["widths"]["desktop"]["render"]["viewport"] = [1366, 768]
    path.write_text(json.dumps(index))
    run2, rep = _live_check(tmp_path, "run2", V1)
    page = rep["pages"][0]
    assert page["status"] == "config_changed" and rep["counts"]["config_changed"] == 1 and rep["counts"]["same"] == 0
    assert page["config_changed"] == {"desktop": ["window height 768 -> 900 px"]}
    assert approve(run2, None, approver="Ana Reviewer", reason="window size changed on purpose") == 1
    assert load_index("shop")["pages"]["/"]["widths"]["desktop"]["render"]["viewport"] == [1366, 900]
    _, same = _live_check(tmp_path, "run3", V1)
    assert same["pages"][0]["status"] == "same"


def test_an_unavailable_channel_is_reported_as_not_verified(tmp_path, monkeypatch):
    from backend import browsers
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "visual_browsers", "msedge")
    monkeypatch.setattr(browsers, "_channel_installed", lambda ch: False)
    _, rep = _live_check(tmp_path, "run1", V1)
    assert [p["key"] for p in rep["pages"]] == ["/"]
    assert rep["not_verified"] == [{"configuration": "Microsoft Edge",
                                    "reason": "blocked - not verified: Microsoft Edge is not installed on this machine"}]
    assert rep["configurations"][0]["verification"] == "blocked - not verified"


def test_google_chrome_has_its_own_approved_look_when_installed(tmp_path, monkeypatch):
    import pytest

    from backend.browsers import _channel_installed
    from backend.visual import load_index
    if not _channel_installed("chrome"):
        pytest.skip("Google Chrome is not installed on this machine (the channel is then reported as not verified)")
    _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "visual_browsers", "chrome")
    _, rep = _live_check(tmp_path, "run1", V1)
    assert {p["key"]: p["status"] for p in rep["pages"]} == {"/": "new", "/ [chrome]": "new"}
    assert rep["configurations"][0]["label"] == "Google Chrome" and rep["configurations"][0]["verification"] == "compared"
    stored = load_index("shop")["pages"]["/ [chrome]"]["widths"]["desktop"]["render"]
    assert stored["channel"] == "chrome" and stored["engine"] == "chromium" and stored["version"]
    _, same = _live_check(tmp_path, "run2", V1)
    assert {p["key"]: p["status"] for p in same["pages"]} == {"/": "same", "/ [chrome]": "same"}
