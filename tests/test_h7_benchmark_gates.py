"""(Phase 1 - R0-c / H7 / B-fx) The accuracy benchmark's gates, its AI modes, and the known-truth manifests.

No browser and no AI: the gate arithmetic, the regression comparison and the truth manifests are checked on synthetic
run folders, and the two new fixtures (ModalShop, CrmApp) are checked over plain HTTP with their bugs off and on.
"""
import http.cookiejar
import json
import re
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, build_opener

import pytest

from backend import accuracy
from tests import accuracy_benchmark as bench

ROOT = Path(__file__).resolve().parent.parent
TRUTHS = ["demo_store_truth.json", "classic_shop_truth.json", "truth/big_store.json", "truth/admin_portal.json",
          "truth/travel_site.json", "truth/modal_shop.json", "truth/crm_app.json"]


# --- the known-truth manifests --------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", TRUTHS)
def test_every_truth_manifest_is_consistent(name):
    t = json.loads((ROOT / "tests" / name).read_text(encoding="utf-8"))
    ids = [f["id"] for f in t["features"]]
    assert len(ids) == len(set(ids)), "feature ids must be unique"
    for f in t["features"]:
        re.compile(f["detect"])
        re.compile(f["test"])
        assert f.get("expect", "verified") in ("verified", "blocked", "unsupported", "needs_login")
        if f.get("bug"):
            assert f["bug"] in t["bugs"], f"{f['id']} names an unknown bug"
    for b in t.get("bugs", {}).values():
        re.compile(b["signature"])
    assert set(t.get("bugs", {})) <= {f.get("bug") for f in t["features"]}, "every planted bug has a feature"
    for s in t.get("states", []):
        re.compile(s["detect"])
    for w in t.get("workflows", []):
        assert w["steps"] and set(w["steps"]) <= set(ids), f"workflow {w['id']} names unknown features"
    assert t.get("states") and t.get("workflows"), "R0-c: every benchmark site declares its states and workflows"


def test_every_benchmark_site_resolves_to_a_fixture_and_its_truth():
    for site in bench.SITES:
        shop, account, truth_name = bench._site(site)
        assert callable(shop) and (ROOT / "tests" / truth_name).is_file()
        assert account == () or len(account) == 2


# --- hash routes (a single-page app's pages) -------------------------------------------------------------------------
def test_hash_routes_are_pages_and_other_fragments_are_not():
    assert accuracy._path("http://h/#/cart") == "/#/cart"
    assert accuracy._path("http://h/#/product/7") == "/#/product/7"
    assert accuracy._path("http://h/#reviews") == "/"
    assert accuracy._matches("/#/product/{id}", "/#/product/7")
    assert not accuracy._matches("/#/product/{id}", "/#/cart")
    assert not accuracy._matches("/", "/#/cart")
    assert accuracy._matches("/", "/")


# --- states and workflows measured on a synthetic run ----------------------------------------------------------------
TRUTH = {
    "pages": [{"path": "/"}, {"path": "/#/cart"}],
    "states": [{"id": "modal.login", "page": "/", "detect": "log in"},
               {"id": "cart.total", "page": "/#/cart", "detect": "total"},
               {"id": "never.seen", "page": "/", "detect": "wishlist"}],
    "workflows": [{"id": "buy", "steps": ["login", "total"]}, {"id": "half", "steps": ["login", "remove"]}],
    "features": [{"id": "login", "page": "/", "anywhere": True, "detect": "log in", "test": "log in", "bug": "X1"},
                 {"id": "total", "page": "/#/cart", "detect": "total", "test": "total"},
                 {"id": "remove", "page": "/#/cart", "detect": "delete", "test": "delete"}],
    "bugs": {"X1": {"what": "a wrong password logs in", "signature": "wrong password accepted"}},
}


def _run(tmp: Path, cases: list, failures=(), summary=None, crawl=None) -> Path:
    app_map = [{"url": "http://h/", "title": "Shop", "buttons": [{"text": "Log in"}]},
               {"url": "http://h/#/cart", "title": "Cart", "headings": ["Total"], "buttons": [{"text": "Delete"}]}]
    for name, data in (("app_map", app_map), ("test_cases", cases), ("failures", list(failures)),
                       ("crawl", crawl or {}), ("summary", summary or {}), ("results", [])):
        (tmp / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    return tmp


def _case(i, title, status, url="http://h/", actual=""):
    return {"tc_id": f"TC-{i}", "title": title, "url": url, "execution_status": status, "oracle": "assert",
            "actual_result": actual}


def test_states_recall_and_workflow_completion(tmp_path):
    cases = [_case(1, "log in with the account", "Passed"), _case(2, "the cart total adds up", "Passed", "http://h/#/cart"),
             _case(3, "delete removes the line", "Failed", "http://h/#/cart", "the line is still there")]
    m = accuracy.measure(_run(tmp_path, cases), TRUTH)
    assert m["truth"]["states"]["found"] == 2 and m["truth"]["states"]["recall"] == round(2 / 3, 3)
    w = {r["id"]: r for r in m["truth"]["workflows"]["rows"]}
    assert w["buy"]["completed"] and not w["half"]["completed"] and w["half"]["reached"] == 2
    assert m["truth"]["workflows"]["completion"] == 0.5


def test_a_failure_for_another_reason_is_no_catch_of_the_planted_bug(tmp_path):
    other = [_case(1, "log in with a wrong password", "Failed", actual="the login opener must reveal the user field")]
    m = accuracy.measure(_run(tmp_path, other), TRUTH, bugs=True)
    assert m["truth"]["bugs"]["caught"] == [] and m["truth"]["bugs"]["not_tested"] == ["X1"]
    own = [_case(1, "log in with a wrong password", "Failed", actual="the wrong password accepted")]
    assert accuracy.measure(_run(tmp_path, own), TRUTH, bugs=True)["truth"]["bugs"]["caught"] == ["X1"]


def test_workflow_completion_is_not_claimed_on_the_buggy_run(tmp_path):
    m = accuracy.measure(_run(tmp_path, [_case(1, "log in", "Passed")]), TRUTH, bugs=True)
    assert m["truth"]["workflows"]["completion"] is None


# --- run quality: script validity and coverage honesty ---------------------------------------------------------------
def test_run_quality_counts_script_failures_and_checks_the_reported_denominator(tmp_path):
    cases = [_case(1, "a", "Passed"), _case(2, "b", "Failed"), _case(3, "c", "Failed"), _case(4, "d", "Blocked")]
    crawl = {"not_visited_count": 1, "sampled_out": {"total": 3, "listing": 3, "pattern": 0, "urls": []}}
    run = _run(tmp_path, cases, failures=[{"tc_id": "TC-2", "category": "locator"},
                                          {"tc_id": "TC-3", "category": "product_defect"}],
               summary={"pages_discovered": 6, "run_limits": [{"key": "product_sample"}]}, crawl=crawl)
    q = accuracy.run_quality(run)
    assert q["script_validity"] == {"executed": 3, "failed_for_script_reasons": 1, "rate": 0.333,
                                    "categories": {"locator": 1, "product_defect": 1}}
    assert q["coverage_honesty"]["crawl_discovered"] == 6 and q["coverage_honesty"]["exact"]
    assert q["coverage_honesty"]["limits_block"]
    (run / "summary.json").write_text(json.dumps({"pages_discovered": 2}), encoding="utf-8")  # (sampling hidden)
    assert not accuracy.run_quality(run)["coverage_honesty"]["exact"]


# --- the gates and the regression comparison --------------------------------------------------------------------------
def _result(tmp_path) -> dict:
    clean_cases = [_case(1, "log in with the account", "Passed"),
                   _case(2, "the cart total adds up", "Passed", "http://h/#/cart"),
                   _case(3, "delete removes the line", "Passed", "http://h/#/cart")]
    (tmp_path / "c").mkdir()
    (tmp_path / "b").mkdir()
    clean = accuracy.measure(_run(tmp_path / "c", clean_cases, summary={"pages_discovered": 2}), TRUTH)
    clean["run_quality"] = accuracy.run_quality(tmp_path / "c")
    clean["execution_seconds"] = 100.0
    clean["cost"] = {"available": True, "cost_usd": 0}
    buggy_cases = [_case(1, "log in with a wrong password", "Failed", actual="the wrong password accepted")]
    buggy = accuracy.measure(_run(tmp_path / "b", buggy_cases), TRUTH, bugs=True)
    return {"clean": clean, "buggy": buggy}


def test_gates_of_one_site(tmp_path):
    g = accuracy.gates(_result(tmp_path))
    assert g["feature_recall"] == 1.0 and g["features_verified"] == 1.0 and g["page_recall"] == 1.0
    assert g["workflow_completion"] == 1.0 and g["false_defects"] == 0 and g["script_invalid_rate"] == 0.0
    assert g["planted_bug_recall"] == 1.0 and g["false_passes"] == 0 and g["assertion_correctness"] == 1.0
    assert g["coverage_honesty_exact"] is True and g["execution_seconds"] == 100.0 and g["ai_cost_usd"] == 0
    assert g["healing_accuracy"] is None  # (not measured in Phase 1: never invented)


def test_compare_reports_each_drop_and_holds_otherwise():
    base = {"modal": {"feature_recall": 0.8, "false_defects": 1, "execution_seconds": 100, "ai_cost_usd": 0,
                      "coverage_honesty_exact": True, "healing_accuracy": None}}
    assert accuracy.compare(base, {"modal": dict(base["modal"], execution_seconds=119)}) == []
    worse = dict(base["modal"], feature_recall=0.7, false_defects=2, execution_seconds=130, ai_cost_usd=0.5,
                 coverage_honesty_exact=False)
    problems = accuracy.compare(base, {"modal": worse})
    assert len(problems) == 5 and any("feature_recall fell" in p for p in problems)
    assert accuracy.compare(base, {"crm": worse}) == []  # (a site not measured now is not judged)
    assert accuracy.compare(base, {"modal": dict(base["modal"], healing_accuracy=0.1)}) == []
    slower = dict(base["modal"], execution_seconds=500)
    assert accuracy.compare(base, {"modal": slower}, skip=("execution_seconds",)) == []  # (other hardware)
    assert accuracy.compare(base, {"modal": dict(base["modal"], ai_cost_usd=0.02)})  # ($0 baseline: new spend fails)


def test_the_gate_command_judges_a_result_file(tmp_path, monkeypatch, capsys):
    base = tmp_path / "baselines.json"
    base.write_text(json.dumps({"gates": {"travel": {"feature_recall": 0.5}}}), encoding="utf-8")
    res = tmp_path / "now.json"
    res.write_text(json.dumps({"sites": {"travel": {"gates": {"feature_recall": 0.4}}}}), encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["bench", "--gate", str(base), "--result", str(res)])
    with pytest.raises(SystemExit) as out:
        bench.main()
    assert out.value.code == 1 and "feature_recall fell" in capsys.readouterr().out


def test_the_committed_baselines_name_only_known_sites_and_gates():
    path = ROOT / "tests" / "benchmarks" / "baselines.json"
    if not path.is_file():
        pytest.skip("no baselines recorded yet")
    data = json.loads(path.read_text(encoding="utf-8"))
    known = set(accuracy.HIGHER) | set(accuracy.LOWER) | set(accuracy.RATIO) | {"coverage_honesty_exact"}
    assert set(data["gates"]) <= set(bench.SITES)
    for site, g in data["gates"].items():
        assert set(g) <= known | {"error"}, site
    assert data.get("ai_mode") == "deterministic"


# --- the AI modes ---------------------------------------------------------------------------------------------------
def test_ai_modes(tmp_path, monkeypatch):
    assert bench.ai_env("deterministic", None, None)["LLM_PROVIDER"] == "none"
    with pytest.raises(SystemExit, match="--replay"):
        bench.ai_env("recorded", None, None)
    env = bench.ai_env("recorded", str(tmp_path), None)
    assert env["LLM_PROVIDER"] == "replay" and env["QPILOT_AI_REPLAY_DIR"] == str(tmp_path.resolve())
    with pytest.raises(SystemExit, match="approval"):
        bench.ai_env("live", None, "no-such-approval-id")


# --- the two new fixtures (plain HTTP, no browser) ------------------------------------------------------------------
def test_modal_shop_bugs_are_off_by_default_and_planted_on_request():
    from tests.modal_shop import PASSWORD, USERNAME, ModalShop
    for bugs in (False, True):
        shop = ModalShop(bugs=bugs).start()
        try:
            o = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
            get = lambda p, o=o, shop=shop: json.load(o.open(shop.url + p))  # noqa: E731
            post = lambda p, b, o=o, shop=shop: o.open(shop.url + p, json.dumps(b).encode())  # noqa: E731
            laptops = [p["id"] for p in get("/api/products?cat=laptop")["items"]]
            assert (2 in laptops) is bugs  # (M1)
            assert (get("/api/product/1")["price"] != 360) is bugs  # (M2)
            post("/api/cart/add", {"id": 4})
            line = get("/api/cart")["items"][0]["line"]
            post("/api/cart/delete", {"line": line})
            assert bool(get("/api/cart")["items"]) is bugs  # (M4)
            try:
                post("/api/login", {"username": USERNAME, "password": PASSWORD + "x"})
                wrong_ok = True
            except Exception:
                wrong_ok = False
            assert wrong_ok is bugs  # (M5)
            assert "Modal" in o.open(shop.url + "/").read().decode()
            assert "POST /api/order" not in bench._visited(shop)
        finally:
            shop.stop()


def test_crm_app_bugs_are_off_by_default_and_planted_on_request():
    from tests.crm_app import EMAIL, PASSWORD, CrmApp
    for bugs in (False, True):
        crm = CrmApp(bugs=bugs).start()
        try:
            o = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
            post = lambda p, f, o=o, crm=crm: o.open(crm.url + p, urlencode(f).encode())  # noqa: E731
            post("/login", {"email": EMAIL, "password": PASSWORD})
            page = o.open(crm.url + "/contacts?q=acme").read().decode()
            assert ("Ada Brooks" in page) is not bugs  # (C1: case-sensitive search)
            lost = o.open(crm.url + "/contacts?status=Lost").read().decode()
            assert ("Ada Brooks" in lost) is bugs  # (C2)
            post("/contacts/2/edit", {"name": "Ben Carter", "phone": "555-9999", "status": "Lead"})
            assert (crm.contacts[2]["phone"] == "555-9999") is not bugs  # (C3)
            try:
                post("/contacts/new", {"name": "", "status": "Lead"})
                empty_ok = True
            except Exception:
                empty_ok = False
            assert empty_ok is bugs  # (C4)
            post("/contacts/3/notes", {"note": "called back"})
            assert ("called back" in crm.contacts[3]["notes"]) is not bugs  # (C6)
            for path in ("/admin/users",):
                with pytest.raises(Exception, match="403"):
                    o.open(crm.url + path)
            with pytest.raises(Exception, match="403"):
                post("/contacts/1/delete", {})
            assert 1 in crm.contacts
        finally:
            crm.stop()


def test_the_benchmark_never_measures_the_owners_dotenv(tmp_path, monkeypatch):
    """The baselines must be reproducible in CI: the installation's .env stays out and items per listing is the
    Standard profile's value, written explicitly (a site's own environment may still set it)."""
    from backend.profiles import DEFAULT_PRODUCT_SAMPLE
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw["env"])
        (tmp_path / "runs" / "r1").mkdir(parents=True)
        return type("R", (), {"returncode": 0, "stdout": ""})()

    monkeypatch.setattr(bench.subprocess, "run", fake_run)
    monkeypatch.setenv("SWARM_SAMPLE", "17")  # (as if loaded from an owner's .env)
    store = type("S", (), {"url": "http://127.0.0.1:1"})()
    bench.run_agent(store, tmp_path, {}, ())
    assert seen["QPILOT_IGNORE_DOTENV"] == "1"
    assert seen["SWARM_SAMPLE"] == str(DEFAULT_PRODUCT_SAMPLE) and seen["LLM_PROVIDER"] == "none"
