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
    assert "1 page(s) could not be opened in firefox" in rep["browsers"]["firefox"]
    assert [p["key"] for p in rep["pages"]] == ["/"]


def test_mask_and_engine_settings_are_read_safely(monkeypatch):
    from backend.visual import extra_engines, mask_selectors
    monkeypatch.setattr(settings, "visual_mask", " #a ,, .b\n.c ")
    assert mask_selectors() == "#a, .b, .c"
    monkeypatch.setattr(settings, "visual_browsers", "Firefox, webkit, chromium, nonsense, firefox")
    assert extra_engines() == ["firefox", "webkit"]
