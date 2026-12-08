"""R4: which shared resources a generated test touches, read from its own code (AST), so that only tests that could
disturb each other run one after another and everything else stays parallel.

A test's resources come from the controls it acts on (click / press / tap / check / fill / select_option ...): the
text and selectors in that call are classified by backend/actions.py, the same rules discovery uses:
  - 'test_account' (an action only a signed-in test account may do): the account's own state
    -> group ACCOUNT_STATE_GROUP (the existing group: one after another with one account; with pool accounts the
       template splits it into one group per account, see templates/conftest.py _pool_groups);
  - 'write' (an allowed write: save, send, create ...): data the website shares between tests -> group "writes".
A test whose actions touch both is put in the account group too (its account state is the narrower, leased resource; writes
are then serialized with the other account tests). Tests that only read stay ungrouped and run in parallel.

Nothing here knows a website: the words come from actions.py, the structure from the test's own code."""
from __future__ import annotations

import ast
import re

from .actions import action_risk
from .workflow_context import ACCOUNT_STATE_GROUP

ACTS = {"click", "dblclick", "press", "tap", "check", "uncheck", "set_checked", "select_option", "fill", "type",
        "press_sequentially", "drag_to", "dispatch_event"}
GROUP_OF = {"test_account": ACCOUNT_STATE_GROUP, "write": "writes"}
_GROUP_MARK = re.compile(r"xdist_group")


def _strings(node: ast.AST, bindings: dict[str, ast.AST], depth: int = 0) -> list[str]:
    """String constants in an expression, following simple local names (`add = page.get_by_role(...)`) once."""
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.strip():
            out.append(n.value)
        elif isinstance(n, ast.Name) and n.id in bindings and depth < 2:
            out += _strings(bindings[n.id], bindings, depth + 1)
    return out


def test_resources(fn: ast.FunctionDef) -> set[str]:
    """The resource groups one test function's actions touch (the account group, 'writes'), from its AST."""
    bindings = {t.id: n.value for n in ast.walk(fn) if isinstance(n, ast.Assign)
                for t in n.targets if isinstance(t, ast.Name)}
    found = set()
    for call in ast.walk(fn):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in ACTS):
            continue
        for text in _strings(call.func.value, bindings):
            risk = action_risk(text, text)
            if risk in GROUP_OF:
                found.add(GROUP_OF[risk])
    return found


def group_for(resources: set[str]) -> str | None:
    if ACCOUNT_STATE_GROUP in resources:
        return ACCOUNT_STATE_GROUP
    return "writes" if "writes" in resources else None


def plan(code: str) -> dict[str, dict]:
    """{test name: {"resources": [...], "group": name | None, "declared": bool}} for every test in this code."""
    tree = ast.parse(code)
    out = {}
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test_"):
            declared = any(_GROUP_MARK.search(ast.unparse(d)) for d in fn.decorator_list)
            res = test_resources(fn)
            out[fn.name] = {"resources": sorted(res), "group": group_for(res), "declared": declared}
    return out


def apply(code: str) -> tuple[str, dict[str, dict]]:
    """The code with an xdist_group mark on each test that touches a shared resource and has none yet, and the plan.
    Marks the author (or the built-in generator) already set are kept as they are."""
    try:
        groups = plan(code)
    except SyntaxError:
        return code, {}
    lines = code.splitlines(keepends=True)
    tree = ast.parse(code)
    inserts = []
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name not in groups:
            continue
        g = groups[fn.name]
        if g["declared"] or not g["group"]:
            continue
        first = min([d.lineno for d in fn.decorator_list] + [fn.lineno])
        indent = re.match(r"\s*", lines[first - 1]).group(0)
        inserts.append((first - 1, f'{indent}@pytest.mark.xdist_group("{g["group"]}")  # (R4: it changes '
                                   f'{", ".join(g["resources"])} - one after another)\n'))
    for at, text in sorted(inserts, reverse=True):
        lines.insert(at, text)
    out = "".join(lines)
    if inserts and not re.search(r"^import pytest\b", out, re.M):
        out = "import pytest\n" + out
    return out, groups


def summary(groups_by_file: dict[str, dict[str, dict]]) -> dict:
    """Counts for the report: tests per group, and how many run in parallel."""
    counts: dict[str, int] = {}
    total = 0
    for groups in groups_by_file.values():
        for g in groups.values():
            total += 1
            key = "declared" if g["declared"] else (g["group"] or "parallel")
            counts[key] = counts.get(key, 0) + 1
    return {"tests": total, "groups": counts}
