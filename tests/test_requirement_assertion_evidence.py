import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from backend import llm, requirement_tests
from backend.atlassian import automations, bridge


def test_jira_logout_requires_approved_affirmative_action():
    assert bridge._requires_logout({"steps": ["Then sign out"]})
    assert not bridge._requires_logout({"steps": ["Do not sign out"]})
    assert not bridge._requires_logout({"steps": ["Inspect the logout button"]})


def test_missing_field_checks_remain_partial_despite_a_passing_function(tmp_path, monkeypatch):
    file = "test_flows_ai.py"
    folder = tmp_path / "generated_tests"
    folder.mkdir()
    (folder / file).write_text('def test_registration(page):\n    expect(page).to_contain_text("Alias required")\n')
    expected = "The user must provide alias, city and country."
    assert requirement_tests.required_fields(expected) == ["alias", "city", "country"]
    case = {"id": "register", "requirement_test": "signup", "files": [file], "tests": ["test_registration"],
            "approved_expectations": [expected]}
    result = {"file": file, "test": "test_registration", "outcome": "passed",
              "passed_assertions": [{"line": 2, "comparison": "Alias required"}]}
    # Even an incorrect AI citation cannot turn a check of alias into proof of city and country.
    monkeypatch.setattr(llm, "ask_llm", lambda *args, **kwargs: json.dumps([
        {"expectation": n, "condition": label, "checks": ["1"]} for n, label in enumerate(
            ["All fields", "Alias", "City", "Country"], 1)]))
    requirement_tests.audit_assertions([case], [result], tmp_path)
    coverage = case["requirement_coverage"]
    assert coverage["status"] == "partial" and coverage["pytest"] == ["passed"]
    assert [bool(c["assertions"]) for c in coverage["conditions"]] == [True, True, False, False]
    assert not automations.save(None, "", {}, case, tmp_path, {}, "")


def test_duplicate_pending_jira_generation_is_shared_without_caching(monkeypatch):
    entered, release = Event(), Event()
    calls = []
    monkeypatch.setenv("QA_REQUIREMENTS_ONLY", "1")

    @llm._share_pending_call
    def generate(prompt, timeout_s=3):
        calls.append(prompt)
        entered.set()
        assert release.wait(timeout_s)
        return "answer"

    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(generate, "hello")
        assert entered.wait(2)
        # Signal when the second caller is actually waiting on the in-flight future.
        from concurrent.futures import Future
        real = Future.result

        def wait(future, timeout=None):
            release.set()
            return real(future, timeout)

        monkeypatch.setattr(llm.Future, "result", wait)
        b = pool.submit(generate, "hello")
        assert release.wait(2)
        assert a.result() == b.result() == "answer"
    assert calls == ["hello"]
    assert generate("hello") == "answer" and len(calls) == 2


def test_presence_checks_do_not_verify_arithmetic():
    from backend.agents.script_generator import _missing_calculation
    flow = {"id": "invoice", "approved_expectations": ["The total equals subtotal plus tax."]}
    source = "def test_invoice(page):\n    expected = subtotal + tax\n    "
    assert _missing_calculation(source + "assert total is not None", [flow])
    assert _missing_calculation(source + "assert expected is not None", [flow])
    assert not _missing_calculation(source + "assert total == expected", [flow])


def test_empty_condition_map_cannot_be_cached(tmp_path):
    record = {"requirement_coverage": {"status": "complete", "conditions": [], "pytest": ["passed"]}}
    assert not automations.save(None, "", {}, record, tmp_path, {}, "")


def test_login_screen_alone_does_not_prove_session_termination():
    steps = [{"text": s, "ok": True} for s in ["Click Login", "Click Logout", "Open /account"]]
    checks = {str(i): {"expression": "expect(page).to_have_url(url)", "url": "https://example.test" + path,
                       "action_count": i} for i, path in enumerate(["", "/account", "/login", "/login"]) if i}
    assert requirement_tests._verified_session_exit(checks, steps[:2]) == set()
    assert requirement_tests._verified_session_exit(checks, steps) == {"3"}


def test_totals_alone_cannot_prove_items_match_the_previous_screen(tmp_path, monkeypatch):
    folder = tmp_path / "generated_tests"
    folder.mkdir()
    (folder / "test_flows_ai.py").write_text("def test_basket(page):\n    assert total == subtotal + tax\n")
    expected = "The item names and amounts match those in the basket."
    case = {"id": "basket", "requirement_test": "basket", "files": ["test_flows_ai.py"], "tests": ["test_basket"],
            "approved_expectations": [expected]}
    result = {"file": "test_flows_ai.py", "test": "test_basket", "outcome": "passed", "passed_assertions": [
        {"line": 2, "url": "https://example.test/summary", "comparison": "total == subtotal + tax"}]}
    monkeypatch.setattr(llm, "ask_llm", lambda *args, **kwargs: json.dumps([
        {"expectation": i, "condition": condition, "checks": ["1"]} for i, condition in
        enumerate([expected, requirement_tests.CROSS_SURFACE], 1)]))
    requirement_tests.audit_assertions([case], [result], tmp_path)
    assert case["requirement_coverage"]["status"] == "partial"


def test_negative_placeholder_requires_its_own_cited_condition():
    placeholder = ["Do what the criterion forbids or leave out what it requires"]
    text = "Given a blank reference, when the user submits, then a validation message appears."
    case = {"steps": placeholder, "criterion_ids": ["REF#AC-2"], "evidence": [
        {"criterion": "REF#AC-2", "text": text}]}
    assert requirement_tests.cited_negative_steps(case) == [text]
    case["criterion_ids"] = ["REF#AC-1"]
    assert not requirement_tests.cited_negative_steps(case)


def test_logout_revisit_must_reach_the_observed_login_screen():
    steps = [{"text": s, "ok": True} for s in ["Click Login", "Click Logout", "Open /private"]]
    checks = {str(i): {"expression": "expect(page).to_have_url(url)", "url": "https://example.test" + path,
                       "action_count": i} for i, path in enumerate(["", "/private", "/login", "/error"]) if i}
    assert not requirement_tests._verified_session_exit(checks, steps)


def test_source_criterion_and_unresolved_negative_intent_are_distinct():
    c = {"criterion_ids": ["REF#AC-2"], "requirement_coverage": {"status": "partial", "conditions": [
        {"expectation": "AC-2: display item", "assertions": [{"line": 2}]},
        {"expectation": "Exercise the approved negative scenario.", "assertions": []}]}}
    requirement_tests.coverage_dimensions(c)
    assert c["requirement_coverage"]["test_intent"] == "partial"
    assert c["requirement_coverage"]["acceptance_criteria"] == {"REF#AC-2": "complete"}


def test_session_script_without_a_post_logout_navigation_requires_repair():
    from backend.agents.script_generator import _missing_workflow_assertion
    flow = {"id": "exit", "approved_expectations": ["The current session must end."]}
    src = ("def test_exit(page):\n    page.goto(start)\n    expect(page).to_have_url(account)\n"
           "    page.get_by_role('button', name='Sign out').click()\n    expect(page).to_have_url(login)\n")
    assert _missing_workflow_assertion(src, [flow])
    assert not _missing_workflow_assertion(src + "    page.goto(account)\n    expect(page).to_have_url(login)\n", [flow])


def test_negative_variant_does_not_prove_an_unasserted_positive_source_criterion():
    case = {"criterion_ids": ["REF#AC-1"], "requirement_coverage": {"status": "complete", "conditions": [
        {"expectation": "Guest is redirected", "assertions": [{"line": 2}]}]}}
    requirement_tests.coverage_dimensions(case)
    assert case["requirement_coverage"]["test_intent"] == "complete"
    assert case["requirement_coverage"]["acceptance_criteria"]["REF#AC-1"] == "unverified"


def test_equality_of_observed_records_can_execute_after_navigation():
    import ast
    code = """def test_records(page):
    before = []
    value = page.locator(field).inner_text()
    before.append(value)
    after = []
    value = page.locator(field).inner_text()
    after.append(value)
    assert len(before) == len(after)
    assert sorted(before) == sorted(after)
"""
    reads = [{"line": 3, "url": "https://example.test/a", "method": "inner_text"},
             {"line": 6, "url": "https://example.test/b", "method": "inner_text"}]
    fn = ast.parse(code).body[0]
    assert requirement_tests._cross_screen_equalities(fn, reads) == {9: [r["url"] for r in reads]}
    assert not requirement_tests._cross_screen_equalities(fn, reads[:1])


def test_full_field_validation_cannot_use_unsigned_substrings():
    import ast
    expected = ["The displayed field must be fully parseable as a finite number."]
    fn = ast.parse(r'def test_field(): return re.search(r"\d+", value)').body[0]
    assert requirement_tests.whole_field_problem(fn, expected)
    assert not requirement_tests.whole_field_problem(fn, ["The label contains a number."])
    fn = ast.parse(r'def test_field(): return re.fullmatch(r"\d+", value)').body[0]
    assert not requirement_tests.whole_field_problem(fn, expected)


def test_unreadable_verifier_response_retries_once_without_repeating_pytest(tmp_path, monkeypatch):
    folder = tmp_path / "generated_tests"
    folder.mkdir()
    file = "test_flows_ai.py"
    (folder / file).write_text('def test_page(page):\n    assert page.title() == "Home"\n')
    case = {"id": "home", "requirement_test": "home", "files": [file], "tests": ["test_page"],
            "approved_expectations": ["Show Home"]}
    result = {"file": file, "test": "test_page", "outcome": "passed",
              "passed_assertions": [{"line": 2, "url": "https://fixture.test/", "comparison": "Home"}]}
    for answers, expected in [(["bad", '[{"expectation":1,"condition":"title","checks":["1"]}]'], "complete"),
                              (["bad", "bad again"], "unverified")]:
        replies = iter(answers)
        monkeypatch.setattr(llm, "ask_llm", lambda *a, replies=replies, **kw: next(replies))
        requirement_tests.audit_assertions([case], [result], tmp_path)
        assert case["requirement_coverage"]["status"] == expected
        assert case["requirement_coverage"]["pytest"] == ["passed"]
        assert list(replies) == []
    def quota(*args, **kwargs):
        raise llm.LLMError("private provider response", diagnostics={"classification": "quota"})
    monkeypatch.setattr(llm, "ask_llm", quota)
    requirement_tests.audit_assertions([case], [result], tmp_path)
    assert "billing" in case["requirement_coverage"]["reason"]
    assert "private" not in case["requirement_coverage"]["reason"]


def test_only_verifier_failure_preserves_previously_validated_automation(monkeypatch):
    marked = []
    monkeypatch.setattr(automations, "mark_stale", lambda db, tenant, cid, reason: marked.append(cid))
    rec = {"automation_source": "reused", "requirement_coverage": {
        "status": "unverified", "pytest": ["passed"], "verification_error": "mapping"}}
    def finish():
        return automations.after_execution(None, "tenant", {}, {"case": rec}, {"case": {"status": "Requires review"}},
                                           {"case": {"id": "case"}}, None)
    assert finish() == {"kept": 0, "stale": 0}
    rec["requirement_coverage"]["pytest"] = ["failed"]
    assert finish() == {"kept": 0, "stale": 1}
    assert marked == ["case"]
