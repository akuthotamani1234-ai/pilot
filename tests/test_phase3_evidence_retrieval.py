"""Phase 3 acceptance: planners see the discovered evidence a test needs, not a fixed prefix of it.

Every test drives a PRODUCTION entry point (test_design.my_test_cases / ai_flows, the Android session's journeys and
android_design.design_cases, api_testing.tests_for_cases, ios.plan_cases) with controlled fixtures and a RECORDING
adapter in place of the AI (it records the prompts and returns a valid answer). No AI call, no device, no network.

  A  a website of 50 pages: a page found late reaches the planner of the approved case that needs it
  B  a website of 120 pages: the site is analysed in several bounded batches, every page once; a batch limit leaves the
     rest PENDING in the ledger (never a silent prefix)
  C  an Android app of 13 screens: a late screen reaches the journey planner and the design planner
  D  an iOS app of 40 large screens: the prompt's JSON stays valid and the screen a case needs is in it
  E  an API of 200 operations: a late operation reaches the planner and can be planned
  F  a checkout workflow: catalog -> product -> cart -> checkout -> summary -> confirmation are all retrieved
  G  identical evidence is analysed once; the same batch again is not re-asked
  H  the same URL in two states stays two items
  I  an interrupted site analysis resumes: finished batches are reused, the failed one is asked again
  J  role and privacy boundaries: another role's pages are left out with the reason; typed values never reach a prompt
  K  approved test cases reach the planner whole
  L  provider / model independence: the ledger names the model; another model does not reuse an analysis
"""
from __future__ import annotations

import json

import pytest

from backend import evidence
from backend.agents import test_design as td

SECRET = "pw-Phase3-typed-value"


def _page(i, title, *, buttons=(), links=(), auth=False, url=None, headings=None, inputs=()):
    slug = title.lower().replace(" ", "_")
    return {"slug": slug, "url": url or f"http://shop.test/{slug}", "title": title, "auth": auth,
            "headings": headings or [title], "buttons": [{"text": b, "selector": f"#b{i}{n}"}
                                                         for n, b in enumerate(buttons)],
            "inputs": list(inputs), "forms": [],
            "links": [{"text": t, "href": f"http://shop.test/{t.lower().replace(' ', '_')}"} for t in links]}


def _filler(n, start=0):
    return [_page(start + i, f"Article {start + i}", buttons=[f"Read more {start + i}"],
                  headings=[f"Article {start + i} about news"]) for i in range(n)]


def _recording(monkeypatch, answer=None):
    prompts = []

    def ask(prompt, *a, **k):
        prompts.append(prompt)
        return answer(prompt) if callable(answer) else (answer or [])
    monkeypatch.setattr(td, "llm_enabled", lambda: True)
    monkeypatch.setattr(td, "ask_structured", ask)
    return prompts


# ------------------------------------------------------------------ A / K: a late page reaches an approved case

def test_a_k_a_late_page_reaches_the_planner_of_the_approved_case_that_needs_it(monkeypatch, tmp_path):
    pages = _filler(47) + [_page(47, "Gift card balance", buttons=["Check balance"], inputs=[
        {"label": "Card number", "type": "text", "value": SECRET}])] + _filler(2, 48)
    assert pages.index(pages[47]) >= 40  # (the old summary sent pages[:40] - this page was never seen)
    tests = [{"id": "rq_tc_g_1", "tc": "TC-G-1", "text": "Open the gift card balance page and check a card balance. "
              "Expected: the balance is shown."}]
    prompts = _recording(monkeypatch, lambda p: [td.AICase(title="Gift card", steps=["Open gift card balance",
                                                                                     "Check balance"],
                                                           expected="the balance is shown")])
    td.my_test_cases(pages, tests, start=1, run_dir=tmp_path)
    site = prompts[0]
    assert "Gift card balance" in site and "Check balance" in site
    assert tests[0]["text"] in site  # (K: the approved case reaches the planner whole)
    assert SECRET not in "".join(prompts)  # (J: a typed value is never evidence)


# ------------------------------------------------------------------ B / G / I: bounded batches over the whole site

def _site_cases(prompt):
    return [td.AICase(title="Open a page", steps=["Open the page", "See its heading"], expected="the heading")]


def test_b_a_large_site_is_analysed_in_bounded_batches_every_page_once(monkeypatch, tmp_path):
    pages = _filler(120)
    monkeypatch.setattr(td, "_evidence_budget", lambda items, *a: 6000)
    prompts = _recording(monkeypatch, _site_cases)
    td.ai_flows(pages, run_dir=tmp_path)
    assert len(prompts) > 1
    mentions = {p["slug"]: sum(f'"page": "{p["slug"]}"' in prompt for prompt in prompts) for p in pages}
    analysed = [s for s, n in mentions.items() if n]
    assert all(n <= 1 for n in mentions.values())  # (no page twice)
    ledger = json.loads((tmp_path / evidence.LEDGER).read_text())["scopes"]["web.site"]
    pending = [x for x in ledger["items"].values() if x["status"] == "pending"]
    assert len(analysed) + len(pending) == 120  # (every page analysed or recorded as pending - none silently cut)
    assert all("batch(es) was reached" in x["reason"] for x in pending) and ledger["stop_reason"]


def test_b_without_a_batch_limit_every_page_is_analysed(monkeypatch, tmp_path):
    monkeypatch.setenv("QPILOT_EVIDENCE_MAX_BATCHES", "100")
    monkeypatch.setattr(td, "_evidence_budget", lambda items, *a: 6000)
    pages = _filler(120)
    prompts = _recording(monkeypatch, _site_cases)
    td.ai_flows(pages, run_dir=tmp_path)
    assert all(sum(f'"page": "{p["slug"]}"' in prompt for prompt in prompts) == 1 for p in pages)


def test_g_identical_evidence_once_and_the_same_batch_is_not_asked_again(monkeypatch, tmp_path):
    pages = _filler(5)
    twin = dict(pages[2], slug=pages[2]["slug"])  # (the same page recorded twice by discovery)
    prompts = _recording(monkeypatch, _site_cases)
    td.ai_flows(pages + [twin], run_dir=tmp_path)
    assert len(prompts) == 1 and prompts[0].count(f'"page": "{pages[2]["slug"]}"') == 1
    td.ai_flows(pages + [twin], run_dir=tmp_path)  # (the same run, the same evidence and model: reused)
    assert len(prompts) == 1


def test_i_an_interrupted_site_analysis_resumes_from_the_remaining_batches(monkeypatch, tmp_path):
    monkeypatch.setenv("QPILOT_EVIDENCE_MAX_BATCHES", "100")
    monkeypatch.setattr(td, "_evidence_budget", lambda items, *a: 6000)
    pages = _filler(60)
    calls = {"n": 0}

    def flaky(prompt):
        calls["n"] += 1
        if calls["n"] == 2:
            raise td.LLMError("openai timed out after 90s.", diagnostics={"classification": "timeout"})
        return _site_cases(prompt)
    prompts = _recording(monkeypatch, flaky)
    first = td.ai_flows(pages, run_dir=tmp_path)
    batches = len(prompts)
    assert batches >= 3 and first  # (the finished batches are kept)
    ledger = json.loads((tmp_path / evidence.LEDGER).read_text())["scopes"]["web.site"]
    assert [b["outcome"] for b in ledger["batches"].values()].count("failed") == 1
    second = _recording(monkeypatch, _site_cases)
    td.ai_flows(pages, run_dir=tmp_path)
    assert len(second) == 1  # (only the batch that failed is asked again)
    ledger = json.loads((tmp_path / evidence.LEDGER).read_text())["scopes"]["web.site"]
    assert all(b["outcome"] == "analysed" for b in ledger["batches"].values() if b["outcome"] != "failed")
    assert sum(b["outcome"] == "analysed" for b in ledger["batches"].values()) == batches


# ------------------------------------------------------------------ F / H: workflows and states

CHAIN = ["Catalog", "Product details", "Cart", "Checkout", "Order summary", "Confirmation"]


def _shop():
    home = _page(0, "Home", buttons=["Shop now"], links=["Catalog"])
    chain = [_page(i + 1, name, buttons=[f"{name} action"],
                   links=[CHAIN[i + 1]] if i + 1 < len(CHAIN) else [], headings=[name])
             for i, name in enumerate(CHAIN)]
    chain[-1]["headings"] = ["Thank you for your order"]
    return [home] + _filler(70, 100) + chain


def test_f_a_checkout_requirement_retrieves_every_state_of_its_workflow(monkeypatch):
    monkeypatch.setenv("QPILOT_EVIDENCE_BUDGET", "48000")  # (Phase 6: otherwise the selected model's own room)
    pages = _shop()
    summary = json.loads(td._site_summary(pages, "Complete the checkout and see the order confirmation"))
    titles = [p["title"] for p in summary]
    assert all(name in titles for name in ["Home", *CHAIN])  # (prerequisite and destination states)
    first = max(titles.index(name) for name in ["Home", *CHAIN])
    assert first < 12  # (ahead of the unrelated pages, not found by luck at the end)


def test_h_the_same_url_in_two_states_stays_two_items():
    a = _page(1, "Results", buttons=["Sort by price"], url="http://shop.test/search?q=x")
    b = _page(2, "Results", buttons=["Clear filters", "Sort by price"], url="http://shop.test/search?q=x")
    items = td._site_items([a, b])
    assert len({i["id"] for i in items}) == 2 and items[0]["key"] == items[1]["key"]
    assert [i["state"] for i in items][0] != [i["state"] for i in items][1]


# ------------------------------------------------------------------ J: roles

def test_j_another_roles_pages_are_left_out_with_the_reason():
    pages = [_page(1, "Home"), _page(2, "Admin users", auth=True, buttons=["Delete user"])]
    items = td._site_items(pages)
    chosen, left = evidence.select(items, "admin users", roles={"guest"})
    assert [i["key"] for i in chosen] == ["http://shop.test/home"]
    assert left == [{"id": items[1]["id"], "reason": "blocked: role - seen only as authenticated"}]


# ------------------------------------------------------------------ C: Android beyond the first 8 screens

def _android_screens(n):
    from backend.android import extract_screen
    from backend.android_design import normalize_screens
    from tests.test_android_real_tester import PACKAGE, FakeApp
    base = extract_screen(FakeApp("shop").xml(), PACKAGE, "emulator-5554", ".Main")
    out = []
    for i in range(n):
        s = json.loads(json.dumps(base))
        s["screen_name"] = f"Screen {i}" if i != n - 1 else "Loyalty rewards"
        s["id"] = f"scr{i}"
        out.append(s)
    return normalize_screens(out)


def test_c_a_late_android_screen_reaches_the_journey_planner(tmp_path):
    from pydantic import TypeAdapter

    from backend import requirement_tests as rt
    from tests.test_android_real_tester import FakeApp, _session
    session, _ = _session(FakeApp("shop"), tmp_path)
    session.screens = session.device.screens = _android_screens(13)
    session.device.config["requirement_tests"] = rt.android_handoff([{
        "tc": "TC-L-1", "title": "Open loyalty rewards", "text": "Open the loyalty rewards screen.",
        "expectations": ["The loyalty rewards screen is shown"]}])
    prompts = []

    def ask(prompt, shape):
        prompts.append(prompt)
        return TypeAdapter(shape).validate_python({"journeys": []})
    session.yours_first(ask, "")
    assert '"Loyalty rewards"' in prompts[0]  # (the 13th screen - the old planner saw screens[:8])
    assert prompts[0].count('"screen": "S') <= 8  # (still bounded per call)


def test_c_a_late_android_screen_reaches_the_design_planner(tmp_path, monkeypatch):
    from backend import android_design, llm
    from tests.test_android_pipeline import _state
    state = _state(tmp_path)
    state.update(screens=_android_screens(13), actions=[])
    state["config"]["requirements"] = "Check the loyalty rewards screen"
    prompts = []
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm, "ask_structured", lambda prompt, shape, **k: prompts.append(prompt) or [])
    android_design.design_cases(state)
    assert prompts and '"Loyalty rewards"' in prompts[0]
    ledger = json.loads((tmp_path / evidence.LEDGER).read_text())["scopes"]["android.design"]
    assert len([x for x in ledger["items"].values() if x["status"] == "pending"]) == 13 - 8


# ------------------------------------------------------------------ D: iOS valid JSON, relevant late screens

def test_d_ios_prompts_stay_valid_json_and_carry_the_screen_a_case_needs():
    from backend import ios
    screens = [{"id": f"S{i}", "path": [], "controls": [
        {"type": "Button", "name": f"control{i}_{j}" * 6, "label": "x" * 40, "value": ""} for j in range(60)]}
        for i in range(40)]
    screens[37]["controls"][0].update(name="redeemVoucher", label="Redeem voucher")
    seen = []

    def ask(prompt, shape, **k):
        seen.append(prompt)
        return []
    ios.plan_cases([{"id": "TC-V-1", "title": "Redeem a voucher", "steps": ["Redeem a voucher"],
                     "expectations": ["The voucher is redeemed"]}], [], ask=ask, screens=screens)
    part = seen[0].split("can be checked with by=css '#id'):\n", 1)[1].split("\nTEST CASES:", 1)[0]
    body = part.split("\n(also discovered", 1)[0]
    kept = json.loads(body)  # (valid JSON)
    assert any(s["screen"] == "S37" for s in kept)  # (the screen with the voucher control, found late)
    assert "more screen(s)" in part


# ------------------------------------------------------------------ E: REST beyond the first 150 operations

def test_e_a_late_operation_reaches_the_planner_and_can_be_planned():
    from backend import api_testing
    ops = [{"method": "GET", "path": f"/things{i}", "summary": f"List things {i}", "params": [],
            "responses": {"200": {}}} for i in range(199)]
    ops.append({"method": "POST", "path": "/refunds", "summary": "Create a refund for an order", "params": [],
                "responses": {"201": {}}})
    seen = []

    def ask(prompt, shape, **k):
        seen.append(prompt)
        return [api_testing._Plan(case="TC-R-9", tests=[{"name": "refund", "method": "POST", "path": "/refunds",
                                                         "expect_status": [201], "status_proves": [1]}])]
    planned, why = api_testing.tests_for_cases(
        [{"id": "TC-R-9", "title": "Refund an order", "expectations": ["A refund is created"]}], ops, ask=ask)
    assert '"/refunds"' in seen[0]  # (the 200th operation - the old catalog held ops[:150])
    assert [t.path for t in planned] == ["/refunds"] and not why


# ------------------------------------------------------------------ L: provider / model independence

def test_l_the_ledger_names_the_model_and_another_model_does_not_reuse_its_analysis(monkeypatch, tmp_path):
    from dataclasses import replace

    from backend import llm
    pages = _filler(4)
    prompts = _recording(monkeypatch, _site_cases)
    with llm.request_scope(replace(llm.settings, llm_provider="ollama", llm_model="model-one")):
        td.ai_flows(pages, run_dir=tmp_path)
        td.ai_flows(pages, run_dir=tmp_path)
    assert len(prompts) == 1
    with llm.request_scope(replace(llm.settings, llm_provider="ollama", llm_model="model-two")):
        td.ai_flows(pages, run_dir=tmp_path)
    assert len(prompts) == 2  # (another model: its own analysis, never the other model's)
    batches = json.loads((tmp_path / evidence.LEDGER).read_text())["scopes"]["web.site"]["batches"].values()
    assert {(b["provider"], b["model"]) for b in batches} == {("ollama", "model-one"), ("ollama", "model-two")}


def test_l_a_changed_page_invalidates_its_analysis(monkeypatch, tmp_path):
    pages = _filler(4)
    prompts = _recording(monkeypatch, _site_cases)
    td.ai_flows(pages, run_dir=tmp_path)
    pages[1]["buttons"].append({"text": "New button", "selector": "#new"})
    td.ai_flows(pages, run_dir=tmp_path)
    assert len(prompts) == 2  # (stale analysis is never reused as current)


@pytest.mark.parametrize("n", [0, 1])
def test_select_and_batches_handle_empty_and_tiny_inventories(n):
    items = td._site_items(_filler(n))
    chosen, left = evidence.select(items, "anything")
    groups, skipped = evidence.batches(items)
    assert len(chosen) == n and not left and sum(map(len, groups)) == n and not skipped


# ================================================================== rotation and accounting (approved Phase 3 fixes)

def _web_run(monkeypatch, tmp_path, pages, name, answer=_site_cases, batches=1):
    monkeypatch.setenv("QPILOT_EVIDENCE_MAX_BATCHES", str(batches))
    monkeypatch.setattr(td, "_evidence_budget", lambda items, *a: 6000)
    prompts = _recording(monkeypatch, answer)
    run = tmp_path / name
    run.mkdir()
    try:
        td.ai_flows(pages, run_dir=run)
    except td.LLMError:
        pass
    sent = {p["slug"] for p in pages if any(f'"page": "{p["slug"]}"' in x for x in prompts)}
    return run, prompts, sent


def _statuses(run, scope):
    return evidence.Ledger(run).statuses(scope)


def test_r1_consecutive_runs_reach_later_evidence_without_reanalysing_the_first(monkeypatch, tmp_path):
    pages = _filler(60)
    reached, rounds = set(), []
    for n in range(12):
        _run, _p, sent = _web_run(monkeypatch, tmp_path, pages, f"run{n}")
        assert sent and not (sent & reached) or len(reached) == len(pages)  # (each run takes evidence not seen yet)
        reached |= sent
        rounds.append(len(sent))
        if len(reached) == len(pages):
            break
    assert len(reached) == 60 and len(rounds) < 12  # (no permanent starvation: every page is reached)


def test_r2_r3_a_failed_request_leaves_evidence_pending_and_the_next_run_takes_it_first(monkeypatch, tmp_path):
    pages = _filler(30)

    def down(prompt):
        raise td.LLMError("openai is temporarily unavailable (HTTP 503).",
                          diagnostics={"classification": "temporary", "http_status": 503})
    run, _p, sent = _web_run(monkeypatch, tmp_path, pages, "failed", answer=down)
    statuses = _statuses(run, "web.site")
    assert sent and statuses and set(statuses.values()) == {"pending"}  # (nothing marked analysed)
    history = td._web_history(pages)
    assert history.outstanding() and not [k for k, e in history.entries.items() if e["status"] == "analysed"]
    _run, _p, again = _web_run(monkeypatch, tmp_path, pages, "retry")
    assert again == sent  # (the outstanding evidence is taken first by the next run)


def test_r2_an_interrupted_run_preserves_its_outstanding_evidence_in_the_ledger(monkeypatch, tmp_path):
    pages = _filler(60)
    calls = {"n": 0}

    def second_fails(prompt):
        calls["n"] += 1
        if calls["n"] == 2:
            raise td.LLMError("openai timed out after 90s.", diagnostics={"classification": "timeout"})
        return _site_cases(prompt)
    run, prompts, _sent = _web_run(monkeypatch, tmp_path, pages, "interrupted", answer=second_fails, batches=100)
    statuses = _statuses(run, "web.site")
    items = td._site_items(pages)
    assert set(statuses) == {i["id"] for i in items}  # (every page accounted for)
    pending = [k for k, v in statuses.items() if v == "pending"]
    assert pending and len(pending) < len(items)  # (the failed batch's pages stay pending, the others analysed)


def test_r4_changed_evidence_becomes_eligible_again(monkeypatch, tmp_path):
    pages = _filler(20)
    _web_run(monkeypatch, tmp_path, pages, "first", batches=100)
    pages[17] = dict(pages[17], buttons=pages[17]["buttons"] + [{"text": "Brand new action", "selector": "#n"}])
    _run, _p, sent = _web_run(monkeypatch, tmp_path, pages, "after_change", batches=1)
    assert pages[17]["slug"] in sent  # (the changed page is due again, ahead of unchanged ones)


def test_r5_histories_are_isolated_by_application_tenant_role_and_privacy(tmp_path):
    item = td._site_items(_filler(1))[0]
    base = evidence.History("web:shop.test", role="guest", tenant="t1", privacy="cloud", folder=tmp_path)
    base.update([item], "analysed", "ctx")
    for other in ({"app": "web:other.test"}, {"tenant": "t2"}, {"role": "account"}, {"privacy": "local"}):
        kw = {"app": "web:shop.test", "role": "guest", "tenant": "t1", "privacy": "cloud", **other}
        h = evidence.History(kw.pop("app"), folder=tmp_path, **kw)
        assert h.path != base.path and h.rank(item, "ctx") == (0, "")  # (never sees another's analysis)
    assert evidence.History("web:shop.test", role="guest", tenant="t1", privacy="cloud",
                            folder=tmp_path).rank(item, "ctx")[0] == 1


def test_r6_every_discovered_id_gets_an_accurate_status(monkeypatch, tmp_path):
    pages = _filler(40) + [_page(99, "Admin settings", auth=True)]
    items = td._site_items(pages)
    run = tmp_path / "run"
    run.mkdir()
    _recording(monkeypatch, _site_cases)
    monkeypatch.setattr(td, "_evidence_budget", lambda items, *a: 4000)
    td._site_selection(pages, "news article", run, "web.cases")
    statuses = _statuses(run, "web.cases")
    assert set(statuses) == {i["id"] for i in items}  # (every id, none missing)
    assert set(statuses.values()) <= set(evidence.STATUSES)
    twin = dict(items[3], id="page:same-evidence-elsewhere")  # (identical evidence under another id)
    items = items + [twin]
    chosen, left = evidence.select(items, "news", roles={"guest"})
    ledger = evidence.Ledger(run)
    ledger.account("web.roles", items, chosen, left)
    roles = ledger.statuses("web.roles")
    admin = next(i["id"] for i in items if i["key"].endswith("admin_settings"))
    assert roles[admin] == "blocked"  # (role-restricted evidence is blocked, not pending)
    assert roles[twin["id"]] == "skipped"  # (the duplicate)
    assert "analysed" not in roles.values()  # (included in a request is NOT analysed until a validated answer)


def test_r8_large_android_ios_and_rest_inventories_rotate_to_every_item(tmp_path, monkeypatch):
    # Android: consecutive sessions on the same app plan on every screen eventually
    from tests.test_android_real_tester import FakeApp, _session
    screens = _android_screens(30)
    seen = set()
    for n in range(10):
        session, _ = _session(FakeApp("shop"), tmp_path / f"a{n}")
        session.screens = session.device.screens = screens
        planned, chosen = session.planning_screens("", ctx="generic", scope="android.generic")
        session.history().update(chosen, "analysed", "generic")
        seen |= {s["screen_name"] for s in planned}
    assert len(seen) == 30
    # iOS: consecutive planning calls cover every screen
    from backend import ios
    monkeypatch.setenv("QPILOT_EVIDENCE_BUDGET", "30000")
    ios_screens = [{"id": f"S{i}", "path": [], "controls": [
        {"type": "Button", "name": f"c{i}_{j}" * 6, "label": "x" * 40, "value": ""} for j in range(40)]}
        for i in range(30)]
    covered = set()
    for _ in range(15):
        ev = ios._ScreenEvidence(ios_screens, "", app="com.shop", run_dir=None, scope="ios.scenarios", ctx="s")
        ev.done(True)
        covered |= {i["key"] for i in ev.chosen}
    assert covered == {f"S{i}" for i in range(30)}
    # REST: the same generic case planned repeatedly reaches every operation
    from backend import api_testing
    ops = [{"method": "GET", "path": f"/things{i}", "summary": f"thing {i}", "params": [],
            "responses": {"200": {"description": "x" * 400}}} for i in range(400)]
    monkeypatch.setenv("QPILOT_EVIDENCE_BUDGET", "40000")  # (~80 of the 400 operations per call)
    sent_ops = set()
    for _ in range(12):
        def ask(prompt, shape, **k):
            sent_ops.update(o["path"] for o in json.loads(prompt.split("OPERATIONS:\n", 1)[1].split(
                "\n\nTEST CASES:", 1)[0]))
            return []
        api_testing.tests_for_cases([{"id": "TC-X-1", "title": "smoke"}], ops, ask=ask, app="api.shop.test")
    assert len(sent_ops) == 400


def test_r13_concurrent_workers_never_corrupt_the_history(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    items = td._site_items(_filler(60))

    def write(chunk):
        evidence.History("web:shop.test", folder=tmp_path, tenant="t", privacy="cloud").update(chunk, "analysed", "c")
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(write, [items[i:i + 5] for i in range(0, 60, 5)]))
    final = evidence.History("web:shop.test", folder=tmp_path, tenant="t", privacy="cloud")
    assert len(final.entries) == 60 and all(e["status"] == "analysed" for e in final.entries.values())
    assert not list(tmp_path.glob("*.lock")) and not list(tmp_path.glob(".*.tmp"))


def test_r14_the_history_holds_no_content_url_or_credential(monkeypatch, tmp_path):
    pages = [_page(1, "Login", inputs=[{"label": "Password", "type": "password", "value": SECRET}],
                   url="http://shop.test/login?token=abc123secret")] + _filler(3)
    _web_run(monkeypatch, tmp_path, pages, "run", batches=100)
    text = "".join(p.read_text() for p in td._web_history(pages).path.parent.glob("*.json"))
    for forbidden in (SECRET, "abc123secret", "shop.test/login", "Password", "Login"):
        assert forbidden not in text


def test_r7_approved_cases_are_designed_before_the_optional_site_analysis(monkeypatch, tmp_path):
    """The production design agent (hybrid): the approved cases get their AI time first; the site-wide analysis comes
    after and continues the numbering (no case id reused)."""
    from backend import requirement_tests as rt
    order = []

    def cases(pages, tests, start, run_dir=None):
        order.append(("approved" if tests and tests[0].get("tc") else "own", start, len(tests)))
        return [{"id": f"ai_flow_{start + n}", "kind": "flow", "my_test": t["id"], "title": t["id"],
                 "steps": ["a", "b"], "expected": "x", "page": "home", "url": "http://shop.test/", "pages": ["home"],
                 "files": ["test_flows_ai.py"], "tests": [f"test_ai_flow_{start + n}"]} for n, t in enumerate(tests)]
    monkeypatch.setattr(td, "llm_enabled", lambda: True)
    monkeypatch.setattr(td, "my_test_cases", cases)
    monkeypatch.setattr(td, "ai_flows", lambda pages, run_dir=None, start=1: order.append(("site", start)) or [])
    monkeypatch.setenv(rt.ENV, json.dumps([{"id": f"rq_tc_a_{i}", "text": f"Open the shop {i}", "tc": f"TC-A-{i}",
                                            "requirement": "A"} for i in (1, 2)]))
    monkeypatch.delenv(rt.ENV + "_FILE", raising=False)
    page = {"slug": "home", "url": "http://shop.test/", "title": "Shop", "auth": False, "inputs": [], "buttons": [],
            "links": [], "forms": [], "headings": ["Shop"]}
    out = td.test_design_agent({"app_map": [page], "run_dir": str(tmp_path), "site_key": "shop.test", "crawl": {},
                                "log": []})
    assert order[0] == ("approved", 1, 2) and order[-1] == ("site", 3)  # (approved first; the site after, ids 3+)
    assert {c.get("requirement_test") for c in out["test_cases"]} >= {"TC-A-1", "TC-A-2"}  # (both kept)
