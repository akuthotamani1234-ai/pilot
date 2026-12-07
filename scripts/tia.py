"""Test Impact Analysis (L1, audit Part E / H9): the tests a change can affect - and only those.

    python scripts/tia.py                       # changes in the working tree against HEAD (committed or not)
    python scripts/tia.py --base 3bc054c        # changes since a commit (to HEAD, plus the working tree)
    python scripts/tia.py --base A --head B     # the changes of a commit range only
    python scripts/tia.py --files backend/x.py,backend/templates/conftest.py
    python scripts/tia.py --explain             # why each test file was selected
    python scripts/tia.py --run [-- -n 2 -q]    # run the selection with pytest; a cached pass is not run again

How a test file is selected (each rule says it in --explain):
  self        the test file itself changed
  symbol      it imports a changed module (any import form, or the module's dotted name as a string - dynamic
              imports) AND names a changed symbol of it (the functions / classes / constants whose lines changed;
              a change outside any definition changes every symbol of the module)
  indirect    the same through backend modules that use a changed symbol: the symbols of theirs that do become
              changed too, up to --depth steps (default 3), so the selection does not grow into the whole import
              closure (572 of 593 files in the audit)
  template    a file under backend/templates/ changed: tests that read it (they name 'templates' and its file
              name), plus the symbol path of the backend code that loads it
  config      config.py / profiles.py / run_options.py / .env.example changed: the setting names and environment
              keys on the changed lines select the tests that name them
  contract    any other file (JSON truth / schemas / SQL / frontend scripts / HTML): tests and backend code that name
              its file name (readers and writers); the backend code then selects as 'symbol'
Documentation-only changes select nothing (static checks still run). Nothing here imports or runs project code.

Cache (--run): results are kept in .tia_cache.json by (HEAD tree + working-tree diff + selection + environment class);
an identical selection on identical code and environment is reported as a cached pass, with its date, and not run.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".tia_cache.json"
CONFIG_FILES = {"backend/config.py", "backend/profiles.py", "backend/run_options.py", ".env.example"}
DOC_SUFFIXES = {".md", ".txt", ".rst", ".png", ".jpg", ".svg"}
ENV_KEY = re.compile(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]{2,}\b")
CFG_NAME = re.compile(r"^[+-]\s*([a-z_][a-z0-9_]{3,})\s*[:=]")
QUOTED = re.compile(r"[\"']([a-z][a-z0-9_]{3,})[\"']\s*:")
MODULE_STRING = re.compile(r"^(?:backend|tests)(?:\.\w+)+$")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


# ------------------------------------------------------------------ the index

class Module:
    def __init__(self, rel: str):
        self.rel = rel
        self.name = rel[:-3].replace("/", ".").removesuffix(".__init__")
        self.text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        self.defs: dict[str, tuple[int, int]] = {}   # top-level symbol -> (first line, last line)
        self.uses: dict[str, set[str]] = {}          # top-level symbol -> names it uses
        self.names: set[str] = set()                 # every identifier / attribute / imported name in the file
        self.imports: set[str] = set()               # dotted module names imported or named as strings
        try:
            tree = ast.parse(self.text)
        except SyntaxError:
            return
        package = self.name if rel.endswith("__init__.py") else self.name.rpartition(".")[0]
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                self.names.add(node.id)
            elif isinstance(node, ast.Attribute):
                self.names.add(node.attr)
            elif isinstance(node, ast.Import):
                for a in node.names:
                    self.imports.add(a.name)
                    self.names.add(a.name.rpartition(".")[2])
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = package.split(".")[: len(package.split(".")) - (node.level - 1)]
                    base = ".".join(parts + ([base] if base else []))
                self.imports.add(base)
                for a in node.names:
                    self.imports.add(f"{base}.{a.name}")
                    self.names.add(a.name)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and MODULE_STRING.match(node.value):
                self.imports.add(node.value)  # (importlib.import_module("backend.x"), monkeypatch strings)
        for node in tree.body:
            names = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names = [node.name]
            elif isinstance(node, ast.Assign):
                names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names = [node.target.id]
            first = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
            for name in names:
                self.defs[name] = (first, node.end_lineno or node.lineno)
                self.uses[name] = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} | {
                    n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}

    def imports_module(self, module: str) -> bool:
        return any(i == module or i.startswith(module + ".") for i in self.imports)


def index() -> dict[str, Module]:
    files = [p for p in ROOT.glob("backend/**/*.py") if "__pycache__" not in p.parts and "vendor" not in p.parts]
    files += list(ROOT.glob("tests/*.py")) + [ROOT / "main.py", ROOT / "mcp_entry.py"]
    out = {}
    for path in files:
        if path.is_file():
            rel = path.relative_to(ROOT).as_posix()
            out[rel] = Module(rel)
    return out


def is_test(rel: str) -> bool:
    return rel.startswith("tests/test_") and rel.endswith(".py")


# ------------------------------------------------------------------ the change

def _code(lines: list[str]) -> list[str] | None:
    """The code of some source lines without comments and blank lines (None = not plain code: never 'equal')."""
    import io
    import tokenize
    out = []
    for text in lines:
        try:
            toks = list(tokenize.generate_tokens(io.StringIO(text + "\n").readline))
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return None  # (part of a multi-line string or statement: judged as a real change)
        code = [t.string for t in toks if t.type not in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
                                                          tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER)]
        if code:
            out.append(" ".join(code))
    return out


def _source(ref: str | None, rel: str) -> str | None:
    """A file's text at a commit (None = not there / not readable)."""
    try:
        return git("show", f"{ref or 'HEAD'}:{rel}")
    except subprocess.CalledProcessError:
        return None


def _shapes(text: str | None) -> dict[str, str] | None:
    """{top-level symbol: its code shape} without docstrings (comments are not in the AST); '' = the module-level
    statements. Two versions with the same shapes behave the same. None = no Python source to compare."""
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and body
                and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            node.body = body[1:] or [ast.Pass()]
    out: dict[str, str] = {}
    rest = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = ast.dump(node)
        elif isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) for t in node.targets):
            for t in node.targets:
                out[t.id] = ast.dump(node)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out[node.target.id] = ast.dump(node)
        else:
            rest.append(ast.dump(node))
    out[""] = "\n".join(rest)
    return out


def changes(base: str | None, head: str | None, files: str | None) -> dict[str, set[int] | None]:
    """{file: changed line numbers in the NEW file (None = the whole file / unknown)}."""
    if files:
        return {f.strip(): None for f in files.split(",") if f.strip()}
    if head:
        diff = git("diff", "-U0", "--no-color", f"{base or 'HEAD~1'}", head)
    else:
        diff = git("diff", "-U0", "--no-color", base or "HEAD")
    out: dict[str, set[int] | None] = {}
    current, hunk = None, None

    def close(h):  # (a Python hunk that only rewords comments cannot change behaviour: no test is selected for it)
        same = h and h["file"].endswith(".py") and (c := _code(h["old"])) is not None and c == _code(h["new"])
        if h and not same:
            out[h["file"]].update(h["lines"])

    for line in diff.splitlines():
        if line.startswith("+++ "):
            close(hunk)
            hunk = None
            current = line[6:] if line.startswith("+++ b/") else None
            if current:
                out.setdefault(current, set())
        elif line.startswith("--- ") or line.startswith("diff --git"):
            close(hunk)
            hunk = None
        elif line.startswith("@@") and current:
            close(hunk)
            m = re.search(r"\+(\d+)(?:,(\d+))?", line)
            start, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            hunk = {"file": current, "lines": set(range(start, start + max(count, 1))), "old": [], "new": []}
        elif hunk is not None and line[:1] in "+-":
            hunk["new" if line[0] == "+" else "old"].append(line[1:])
    close(hunk)
    deleted = re.findall(r"^diff --git a/(\S+) b/\S+\ndeleted file", diff, re.M)
    for rel in deleted:
        out[rel] = None
    if not head:  # (new files not yet added)
        for rel in git("ls-files", "--others", "--exclude-standard").splitlines():
            out.setdefault(rel, None)
    return out


def changed_lines_text(base: str | None, head: str | None, rel: str) -> list[str]:
    try:
        args = ["diff", "-U0", "--no-color", base or "HEAD"] + ([head] if head else []) + ["--", rel]
        return [line for line in git(*args).splitlines() if line[:1] in "+-" and line[:3] not in ("+++", "---")]
    except subprocess.CalledProcessError:
        return []


# ------------------------------------------------------------------ the selection

def select(base=None, head=None, files=None, depth=3) -> dict:
    mods = index()
    tests = {rel for rel in mods if is_test(rel)}
    changed = changes(base, head, files)
    why: dict[str, list[str]] = {}
    unchanged: list[str] = []  # (changed files whose code is the same: only comments / docstrings were edited)

    def pick(rel: str, reason: str) -> None:
        if rel in tests:
            why.setdefault(rel, [])
            if reason not in why[rel]:
                why[rel].append(reason)

    frontier: dict[str, set[str]] = {}  # backend module rel -> changed symbols
    for rel, lines in changed.items():
        if is_test(rel):
            pick(rel, "self: the test file changed")
            continue
        suffix = Path(rel).suffix
        if rel in CONFIG_FILES:
            text = "\n".join(changed_lines_text(base, head, rel)) if not files else (ROOT / rel).read_text(
                encoding="utf-8", errors="replace") if (ROOT / rel).is_file() else ""
            keys = set(ENV_KEY.findall(text)) | {m.group(1) for ln in text.splitlines() if (m := CFG_NAME.match(ln))}
            keys |= set(QUOTED.findall(text))
            for t in tests:
                hit = sorted(k for k in keys if k in mods[t].text)
                if hit:
                    pick(t, f"config: names {', '.join(hit[:4])}")
            if not rel.endswith(".py"):
                continue
        if rel.startswith("backend/templates/"):
            name = Path(rel).name
            for t in tests:
                if name in mods[t].text and "templates" in mods[t].text:
                    pick(t, f"template: reads {rel}")
            for m in mods.values():  # (the backend code that loads the template)
                if not is_test(m.rel) and m.rel != rel and name in m.text and "templates" in m.text:
                    frontier.setdefault(m.rel, set()).update(
                        s for s, (a, b) in m.defs.items()
                        if name in "\n".join(m.text.splitlines()[a - 1:b]) or "templates" in
                        "\n".join(m.text.splitlines()[a - 1:b]))
            continue
        if suffix in DOC_SUFFIXES:
            continue
        if suffix != ".py" or rel not in mods:
            name = Path(rel).name
            for m in mods.values():
                if name in m.text:
                    if is_test(m.rel):
                        pick(m.rel, f"contract: names {name}")
                    elif m.rel != rel:
                        frontier.setdefault(m.rel, set()).update(
                            s for s, (a, b) in m.defs.items() if name in "\n".join(m.text.splitlines()[a - 1:b]))
            continue
        mod = mods[rel]
        if lines is None:
            syms = set(mod.defs)
        else:
            syms = {s for s, (a, b) in mod.defs.items() if lines & set(range(a, b + 1))}
            inside = set().union(*[set(range(a, b + 1)) for a, b in mod.defs.values()]) if mod.defs else set()
            module_level = bool(lines - inside - {0})  # (imports, statements outside definitions)
            before, after = _shapes(_source(base, rel)), _shapes(_source(head, rel) if head else mod.text)
            if before is not None and after is not None:  # (only what really changed: not comments / docstrings)
                syms = {s for s in syms if before.get(s) != after.get(s)}
                module_level = module_level and before.get("") != after.get("")
                if not syms and not module_level:
                    unchanged.append(rel)
                    continue
            if module_level:
                syms = set(mod.defs) | {"*"}
        frontier.setdefault(rel, set()).update(syms or {"*"})

    seen: dict[str, set[str]] = {}
    step = 0
    while frontier and step <= depth:
        nxt: dict[str, set[str]] = {}
        for rel, syms in frontier.items():
            done = seen.setdefault(rel, set())
            syms = syms - done
            if not syms:
                continue
            done |= syms
            mod = mods.get(rel)
            if mod is None:
                continue
            names = (set(mod.defs) if "*" in syms else syms) - {"*"}
            grew = True  # (inside the module: a symbol that uses a changed one is changed too)
            while grew and names:
                more = {s for s, u in mod.uses.items() if s not in names and u & names}
                grew = bool(more)
                names |= more
            for m in mods.values():
                if m.rel == rel or not m.imports_module(mod.name):
                    continue
                used = names & m.names if names else set()
                if "*" in syms and not used:
                    used = {"*"}  # (a module-level change reaches every importer)
                if not used:
                    continue
                if is_test(m.rel):
                    kind = "symbol" if step == 0 else "indirect"
                    pick(m.rel, f"{kind}: uses {mod.name}.{sorted(used)[0]}" + (f" (+{len(used) - 1})" if len(used) > 1
                                                                                     else ""))
                elif step < depth:
                    hit = {s for s, u in m.uses.items() if u & used} if "*" not in used else set(m.defs)
                    if hit:
                        nxt.setdefault(m.rel, set()).update(hit)
        frontier = nxt
        step += 1
    return {"changed": sorted(changed), "selected": sorted(why), "why": why, "suite": len(tests),
            "share": round(len(why) / max(1, len(tests)), 3), "comment_only": sorted(unchanged)}


# ------------------------------------------------------------------ cache + run

def environment_class() -> str:
    try:
        from importlib.metadata import version
        pw = version("playwright")
    except Exception:
        pw = "-"
    return f"{platform.system()}-{platform.machine()}-py{sys.version_info.major}.{sys.version_info.minor}-pw{pw}"


def cache_key(selected: list[str]) -> str:
    tree = git("rev-parse", "HEAD^{tree}").strip()
    work = hashlib.sha256(git("diff", "HEAD", "--binary").encode()).hexdigest()
    untracked = hashlib.sha256("".join(
        (ROOT / f).read_bytes().hex()[:4096] + f for f in sorted(git("ls-files", "--others", "--exclude-standard")
                                                                .splitlines()) if (ROOT / f).is_file()).encode()).hexdigest()
    selection = hashlib.sha256("\n".join(selected).encode()).hexdigest()
    return hashlib.sha256(f"{tree}|{work}|{untracked}|{selection}|{environment_class()}".encode()).hexdigest()[:32]


def load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.is_file() and not CACHE.is_symlink() else {}
    except (OSError, ValueError):
        return {}


def run(selected: list[str], pytest_args: list[str], force: bool) -> int:
    if not selected:
        print("tia: nothing to run (no test can be affected by this change)")
        return 0
    key = cache_key(selected)
    cache = load_cache()
    hit = cache.get(key)
    if hit and hit.get("result") == "passed" and not force:
        print(f"tia: cached PASS from {hit['date']} ({len(selected)} file(s), environment {hit['environment']}) - "
              "the code, the selection and the environment are unchanged; not run again (--force to run)")
        return 0
    started = time.time()
    code = subprocess.call([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *pytest_args, *selected],
                           cwd=ROOT)
    cache[key] = {"result": "passed" if code == 0 else f"failed ({code})", "date": time.strftime("%Y-%m-%d %H:%M:%S"),
                  "files": len(selected), "seconds": round(time.time() - started, 1),
                  "environment": environment_class()}
    if not CACHE.is_symlink():
        CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    return code


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    extra = argv[argv.index("--") + 1:] if "--" in argv else []
    argv = argv[: argv.index("--")] if "--" in argv else argv
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base")
    ap.add_argument("--head")
    ap.add_argument("--files")
    ap.add_argument("--depth", type=int, default=3)
    ap.add_argument("--explain", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    out = select(a.base, a.head, a.files, a.depth)
    if a.json:
        print(json.dumps(out, indent=1))
    else:
        for rel in out["selected"]:
            print(rel + (f"    # {'; '.join(out['why'][rel][:2])}" if a.explain else ""))
        print(f"# {len(out['selected'])} of {out['suite']} test files ({out['share']:.1%}) for "
              f"{len(out['changed'])} changed file(s)", file=sys.stderr)
    if a.run:
        return run(out["selected"], extra or ["-q"], a.force)
    return 0


if __name__ == "__main__":
    os.chdir(ROOT)
    sys.exit(main())
