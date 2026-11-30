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
