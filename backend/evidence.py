"""Discovered application evidence for the AI planners: a stable inventory, deterministic retrieval and bounded batches.

Every planner used to look at a fixed PREFIX of what discovery found (the web site summary: the first 40 pages; Android:
the first 8 screens; REST: the first 150 operations; iOS: as many whole screens as fit). A requirement about page 53 was
designed without ever seeing page 53. This module replaces those prefixes; it does not replace discovery, the
inventories (page_inventory, registry, inventory.py, api_inventory) or the planners - they hand their evidence in and
take back what a prompt should carry:

  items      one record per discovered page / screen / API operation, built from the existing discovery output:
             a stable id (the same page in the same state gets the same id), its key (URL / screen / METHOD path), its
             STATE (the same URL in another state - a filter applied, logged in, a role - is another item), role,
             functional group, words for retrieval, the links it leads to, a compact payload (what the planner sees;
             labels and structure only - no typed values) and a fingerprint of that payload
  select     the items a prompt should carry for a QUERY (an approved test case, a workflow), within a byte budget:
             relevance first (shared words, rarer words weigh more), then the navigation path from the start that
             reaches each relevant item (catalog -> details -> cart -> checkout), then fair cover of the functional
             groups. Every item left out is returned with WHY (budget / role / duplicate) - never silently dropped
  batches    the whole inventory in bounded groups for site-wide analysis: every distinct item lands in one batch,
             identical evidence once, groups interleaved so no functional area waits behind another; a cap on how
             many batches are analysed leaves the rest PENDING with the reason (never a silent prefix)
  Ledger     what was analysed, per run (run_dir/evidence_ledger.json): item fingerprints, each batch's analysis
             fingerprint (its items + the provider / model + the policy version + the query), its outcome and result,
             the cursor and the stopping reason. A batch whose fingerprint matches a finished one is not analysed again
             (resume, duplicates); anything changed - evidence, requirement, model, policy - makes it stale.

Deterministic: no embeddings, no vector store, no extra AI call. Evidence never leaves its run: the ledger lives in the
run folder (one tenant's run), and role filtering keeps a guest test case from planning on pages only another role saw.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections import Counter, deque
from datetime import UTC, datetime
from pathlib import Path

from .safety import is_link

POLICY_VERSION = "evidence-1"
LEDGER = "evidence_ledger.json"
_WORD = re.compile(r"[a-z0-9]+")
_STOP = set("""the and for with from this that are was were you your our not all any can will has have had into
onto over more less page pages screen screen app home main http https www com html php index button link click
open view show item items""".split())


def _terms(text) -> list[str]:
    raw = re.sub(r"([a-z])([A-Z])", r"\1 \2", str(text or ""))
    return [w for w in _WORD.findall(raw.lower()) if (len(w) > 2 or w.isdigit()) and w not in _STOP]


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:20]


def _item(kind, key, state, payload, *, role="guest", group="other", words="", links=(), order=0) -> dict:
    fp = fingerprint(payload)
    return {"id": f"{kind}:{fingerprint([kind, key, state])[:12]}", "kind": kind, "key": key, "state": state,
            "role": role or "guest", "group": group or "other", "terms": sorted(set(_terms(words))),
            "links": list(dict.fromkeys(links)), "payload": payload, "fingerprint": fp,
            "size": len(json.dumps(payload, default=str)), "order": order}


# ---------------------------------------------------------------- builders (from the existing discovery output)

def web_items(pages: list[dict], summarize) -> list[dict]:
    """pages: the explored pages (app map); summarize(page) -> the planner's compact entry for it. The state of a page
    is what it shows (its controls and headings): the same URL in another state is another item."""
    by_url = {}
    for p in pages:
        by_url.setdefault(p.get("final_url") or p.get("url") or "", p.get("slug"))
    out = []
    for n, p in enumerate(pages):
        entry = summarize(p)
        url = p.get("final_url") or p.get("url") or ""
        state = fingerprint([sorted((b.get("text") or "")[:40] for b in p.get("buttons", []) or []),
                             (p.get("headings") or [])[:5], bool(p.get("auth")), p.get("role") or "",
                             p.get("state") or p.get("slug")])
        words = " ".join([p.get("slug") or "", url, p.get("title") or "", p.get("page_type") or "",
                          " ".join(p.get("headings") or []), " ".join(str(f) for f in p.get("features") or []),
                          " ".join((b.get("text") or "") for b in p.get("buttons", []) or []),
                          " ".join((i.get("label") or i.get("name") or i.get("placeholder") or "")
                                   for i in p.get("inputs", []) or []),
                          " ".join((x.get("text") or "") for x in p.get("links", []) or [])])
        targets = [by_url.get(l.get("href") or "") for l in p.get("links", []) or [] if not l.get("external")]
        out.append(_item("page", url, state, entry, role=p.get("role") or ("authenticated" if p.get("auth") else "guest"),
                         group=p.get("page_type") or _group(words), words=words, links=[t for t in targets if t],
                         order=n) | {"slug": p.get("slug")})
    slug_to_id = {i["slug"]: i["id"] for i in out}
    for i in out:
        i["links"] = [slug_to_id[s] for s in i["links"] if s in slug_to_id and slug_to_id[s] != i["id"]]
    return out


def screen_items(screens: list[dict], summarize, kind="screen") -> list[dict]:
    """Android / iOS screens: summarize(screen) -> the planner's entry. Transitions recorded by discovery link them."""
    out = []
    for n, s in enumerate(screens):
        entry = summarize(s)
        sid = str(s.get("id") or s.get("screen") or n)
        words = json.dumps(entry, default=str)
        links = [str(t.get("to") or t.get("target_screen") or "") for t in s.get("transitions", []) or []]
        out.append(_item(kind, sid, fingerprint(entry), entry, role=s.get("role") or (
            "authenticated" if s.get("authentication_flow_id") or s.get("auth") else "guest"),
            group=s.get("screen_name") or _group(words), words=words, links=[x for x in links if x], order=n)
            | {"screen": sid})
    ids = {i["screen"]: i["id"] for i in out}
    for i in out:
        i["links"] = [ids[x] for x in i["links"] if x in ids]
    # a screen reached by a path from launch: the previous screen on that path leads to it
    for s, i in zip(screens, out):
        path = [str(t.get("screen") or t.get("from") or "") for t in s.get("path") or [] if isinstance(t, dict)]
        for prev in path:
            if prev in ids and ids[prev] != i["id"]:
                src = next(x for x in out if x["id"] == ids[prev])
                if i["id"] not in src["links"]:
                    src["links"].append(i["id"])
    return out


def operation_items(entries: list[dict]) -> list[dict]:
    """REST operations (each entry: the planner's catalog entry with method and path). Operations on the same
    resource are linked (create -> read -> update -> delete of /pets/{id})."""
    out = []
    for n, e in enumerate(entries):
        key = f"{e.get('method')} {e.get('path')}"
        words = " ".join([str(e.get("path") or "").replace("/", " ").replace("{", " ").replace("}", " "),
                          str(e.get("summary") or ""), str(e.get("operation_id") or ""), str(e.get("method") or "")])
        resource = re.sub(r"/\{[^}]+\}", "", str(e.get("path") or "")).strip("/").split("/")[0] or "root"
        out.append(_item("operation", key, "", e, role="authenticated" if e.get("auth") else "guest",
                         group=resource, words=words, order=n))
    by_group: dict[str, list[str]] = {}
    for i in out:
        by_group.setdefault(i["group"], []).append(i["id"])
    for i in out:
        i["links"] = [x for x in by_group[i["group"]] if x != i["id"]][:8]
    return out


def _group(words: str) -> str:
    text = words.lower()
    for name, rx in (("checkout", r"checkout|payment|order|shipping"), ("cart", r"\bcart\b|basket|bag"),
                     ("account", r"login|log in|sign in|register|account|profile|password"),
                     ("catalog", r"product|catalog|inventory|shop|item|categor"), ("search", r"search|filter|sort"),
                     ("admin", r"admin|settings|manage|dashboard")):
        if re.search(rx, text):
            return name
    return "other"


# ---------------------------------------------------------------- rotation across runs (no evidence starvation)

def _rotation(history, ctx: str):
    """Sort key: evidence never analysed (or changed since, or analysed for another model / requirement) first, then
    the least recently analysed - so a run never re-analyses the same unchanged evidence while later evidence waits."""
    if history is None:
        return lambda i: (0, "", i["order"])
    return lambda i: (*history.rank(i, ctx), i["order"])


# ---------------------------------------------------------------- retrieval

def _idf(items) -> dict[str, float]:
    df = Counter(t for i in items for t in i["terms"])
    n = max(1, len(items))
    return {t: math.log(1 + n / c) for t, c in df.items()}


def _paths_to(items, targets: set[str]) -> list[str]:
    """The items on the navigation path from the start (the first item, and every item nothing links to) to each
    target, in path order - the prerequisite states a workflow passes through."""
    by_id = {i["id"]: i for i in items}
    inbound = {x for i in items for x in i["links"]}
    roots = [items[0]["id"]] + [i["id"] for i in items[1:] if i["id"] not in inbound] if items else []
    parent, seen, queue = {}, set(roots), deque(roots)
    while queue:
        cur = queue.popleft()
        for nxt in by_id[cur]["links"]:
            if nxt in by_id and nxt not in seen:
                seen.add(nxt)
                parent[nxt] = cur
                queue.append(nxt)
    out = []
    for t in targets:
        chain, cur = [], t
        while cur in parent:
            cur = parent[cur]
            chain.append(cur)
        out += list(reversed(chain))
    return list(dict.fromkeys(out))


def select(items: list[dict], query: str = "", budget: int = 24000, *, roles: set[str] | None = None,
           must: tuple[str, ...] = (), limit: int | None = None, history=None,
           ctx: str = "") -> tuple[list[dict], list[dict]]:
    """(the items to send, in a stable order; [{'id', 'reason'}] for each item left out). roles: the roles the
    planned test runs as (None = any) - an item only another role saw is left out ('role'). limit: at most this many
    items (a planner whose references are bounded, e.g. Android's S1..S8)."""
    allowed, excluded = [], []
    for i in items:
        if roles is not None and i["role"] not in roles:
            excluded.append({"id": i["id"], "reason": "blocked: role - seen only as " + i["role"]})
        else:
            allowed.append(i)
    seen_fp, unique = set(), []
    for i in allowed:
        if i["fingerprint"] in seen_fp:
            excluded.append({"id": i["id"], "reason": "duplicate: identical evidence already included"})
            continue
        seen_fp.add(i["fingerprint"])
        unique.append(i)
    idf, wanted = _idf(unique), Counter(_terms(query))
    score = {i["id"]: sum(idf.get(t, 0) * min(c, 3) for t, c in wanted.items() if t in set(i["terms"]))
             for i in unique}
    hits = [i["id"] for i in sorted(unique, key=lambda i: (-score[i["id"]], i["order"])) if score[i["id"]] > 0]
    order = list(dict.fromkeys([*must, *_paths_to(unique, set(hits[:12])), *hits]))
    # then fair cover: one item per functional group in turn - evidence not analysed yet first (rotation)
    groups: dict[str, deque] = {}
    for i in sorted(unique, key=_rotation(history, ctx)):
        groups.setdefault(i["group"], deque()).append(i["id"])
    while any(groups.values()):
        for g in list(groups):
            if groups[g]:
                order.append(groups[g].popleft())
    order = list(dict.fromkeys(order))
    by_id = {i["id"]: i for i in unique}
    chosen, used = [], 2
    for iid in order:
        if iid not in by_id:
            continue
        size = by_id[iid]["size"] + 1
        if limit is not None and len(chosen) >= limit and iid not in must:
            excluded.append({"id": iid, "reason": f"budget: at most {limit} item(s) per planning call"})
            continue
        if chosen and used + size > budget and iid not in must:
            excluded.append({"id": iid, "reason": f"budget: the prompt's evidence budget ({budget} bytes) was full"})
            continue
        chosen.append(by_id[iid])
        used += size
    return chosen, excluded


def batches(items: list[dict], budget: int = 24000, max_batches: int | None = None, history=None,
            ctx: str = "") -> tuple[list[list[dict]], list[dict]]:
    """Every distinct item in exactly one bounded batch, functional groups interleaved. Returns (batches to analyse,
    [{'id', 'reason'}] for duplicates and for the batches past max_batches - pending, never silently dropped).
    The batches are formed in discovery order (so the same evidence always forms the same batches: a resumed run
    reuses what it finished); the HISTORY only decides which batches go first - those with evidence not analysed
    yet, then the least recently analysed - so consecutive runs reach the later evidence of a large application."""
    seen_fp, unique, skipped = set(), [], []
    for i in items:
        if i["fingerprint"] in seen_fp:
            skipped.append({"id": i["id"], "reason": "duplicate: identical evidence is analysed once"})
            continue
        seen_fp.add(i["fingerprint"])
        unique.append(i)
    groups: dict[str, deque] = {}
    for i in unique:
        groups.setdefault(i["group"], deque()).append(i)
    fair = []
    while any(groups.values()):
        for g in list(groups):
            if groups[g]:
                fair.append(groups[g].popleft())
    out, cur, used = [], [], 2
    for i in fair:
        if cur and used + i["size"] + 1 > budget:
            out.append(cur)
            cur, used = [], 2
        cur.append(i)
        used += i["size"] + 1
    if cur:
        out.append(cur)
    if history is not None:
        rank = _rotation(history, ctx)
        order = sorted(range(len(out)), key=lambda n: (min(rank(i)[0] for i in out[n]),
                                                       min(rank(i)[1] for i in out[n]), n))
        out = [out[n] for n in order]
    if max_batches is not None and len(out) > max_batches:
        for b in out[max_batches:]:
            skipped += [{"id": i["id"], "reason": f"pending: the analysis limit of {max_batches} batch(es) was reached"}
                        for i in b]
        out = out[:max_batches]
    return out, skipped


def payloads(items: list[dict]) -> list:
    return [i["payload"] for i in items]


# ---------------------------------------------------------------- ledger (resume, duplicates, staleness)

STATUSES = ("analysed", "pending", "skipped", "blocked")


def _status_of(reason: str) -> str:
    return ("blocked" if reason.startswith("blocked") else "skipped" if reason.startswith("duplicate") else "pending")


class _Lock:
    """A cross-process lock file (no extra dependency; works on macOS, Linux and Windows): concurrent workers never
    write the same history at once. A lock older than 60 s (a crashed worker) is taken over."""

    def __init__(self, path: Path):
        self.path = Path(str(path) + ".lock")

    def __enter__(self):
        deadline = time.monotonic() + 20
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 60:
                        self.path.unlink()
                        continue
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise TimeoutError(f"evidence lock busy: {self.path.name}") from None
                time.sleep(0.02)

    def __exit__(self, *exc):
        try:
            self.path.unlink()
        except OSError:
            pass


def _write(path: Path, data) -> None:
    """Atomic: a reader sees the old file or the new one, never half of one."""
    if is_link(path) or is_link(path.parent):
        return
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    tmp.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


def _read(path: Path, default):
    if not path.is_file() or is_link(path):
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def context(*parts) -> str:
    """The analysis context an item was analysed under: the policy, the selected provider and model, and what was
    asked (the requirements / approved cases). Any change -> the evidence is due again (stale analysis never reused)."""
    from .llm import current_config
    cfg = current_config()
    return fingerprint([POLICY_VERSION, getattr(cfg, "llm_provider", ""), getattr(cfg, "llm_model", ""), *parts])


class History:
    """What was analysed for ONE application, tenant, role and privacy mode, across runs - so consecutive runs rotate
    through a large inventory instead of re-analysing the same first evidence. Only ids, fingerprints, the analysis
    context hash, a status and a time are kept: no page text, no URL, no value, no credential.
    Folder: QPILOT_EVIDENCE_HISTORY_DIR (default <inventory folder>/evidence; inventory/ is git-ignored)."""

    def __init__(self, app: str, *, role: str = "guest", tenant: str | None = None, privacy: str | None = None,
                 folder=None):
        if tenant is None:
            tenant = os.environ.get("QPILOT_TENANT_ID", "")
        if privacy is None:
            try:
                from .privacy import load_policy
                privacy = load_policy().mode
            except Exception:
                privacy = ""
        root = Path(folder or os.environ.get("QPILOT_EVIDENCE_HISTORY_DIR")
                    or Path(os.environ.get("QPILOT_INVENTORY_DIR")
                            or Path(__file__).resolve().parent.parent / "inventory") / "evidence")
        self.key = fingerprint([str(app or "").lower(), tenant or "", role or "guest", privacy or ""])
        self.path = root / f"{self.key}.json"
        self.entries = _read(self.path, {}).get("items", {})

    def rank(self, item: dict, ctx: str) -> tuple:
        e = self.entries.get(item["id"]) or {}
        fresh = e.get("status") == "analysed" and e.get("fingerprint") == item["fingerprint"] and e.get("ctx") == ctx
        return (1, e.get("at", "")) if fresh else (0, "")

    def update(self, items: list[dict], status: str, ctx: str = "", reason: str = "") -> None:
        if not items:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        if is_link(self.path.parent):
            return
        at = datetime.now(UTC).isoformat()
        with _Lock(self.path):
            data = _read(self.path, {})  # (merge with what other workers wrote meanwhile)
            entries = data.get("items", {}) if isinstance(data, dict) else {}
            for i in items:
                old = entries.get(i["id"]) or {}
                if status != "analysed" and old.get("status") == "analysed" and old.get("fingerprint") == i[
                        "fingerprint"] and old.get("ctx") == ctx:
                    continue  # (a later pending note never undoes a validated analysis of the same evidence)
                entries[i["id"]] = {"fingerprint": i["fingerprint"], "ctx": ctx, "status": status, "at": at,
                                    **({"reason": reason[:120]} if reason and status != "analysed" else {})}
            _write(self.path, {"version": POLICY_VERSION, "items": entries})
        self.entries = entries

    def outstanding(self) -> list[str]:
        return [k for k, e in self.entries.items() if e.get("status") != "analysed"]


class Ledger:
    """run_dir/evidence_ledger.json - per scope ('web.site', 'web.cases', 'android.cases' ...)."""

    def __init__(self, run_dir):
        self.path = Path(run_dir) / LEDGER if run_dir else None
        self.data = {"policy": POLICY_VERSION, "scopes": {}}
        if self.path and self.path.is_file() and not is_link(self.path):
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and loaded.get("policy") == POLICY_VERSION:
                    self.data = loaded
            except (OSError, ValueError):
                pass

    def scope(self, name: str) -> dict:
        return self.data["scopes"].setdefault(name, {"items": {}, "batches": {}, "cursor": 0, "stop_reason": ""})

    @staticmethod
    def analysis_key(items: list[dict], query: str = "") -> str:
        from .llm import current_config
        cfg = current_config()
        return fingerprint([POLICY_VERSION, [i["fingerprint"] for i in items], query,
                            getattr(cfg, "llm_provider", ""), getattr(cfg, "llm_model", "")])

    def done(self, scope: str, key: str):
        """The stored result of a finished analysis with this exact key (else None)."""
        b = self.scope(scope)["batches"].get(key)
        return b["result"] if b and b.get("outcome") == "analysed" else None

    def record(self, scope: str, key: str, items: list[dict], outcome: str, result=None, reason: str = "") -> None:
        """outcome 'analysed' = a VALIDATED result came back for these items; anything else leaves them pending
        (an AI request that failed, timed out or returned incomplete output never marks evidence analysed)."""
        from .llm import current_config
        cfg = current_config()

        def change(s):
            s["batches"][key] = {"items": [i["id"] for i in items], "outcome": outcome, "reason": reason[:300],
                                 "provider": getattr(cfg, "llm_provider", ""), "model": getattr(cfg, "llm_model", ""),
                                 "result": result if outcome == "analysed" else None}
            for i in items:
                s["items"][i["id"]] = {"fingerprint": i["fingerprint"], "key": i["key"], "group": i["group"],
                                       "status": "analysed" if outcome == "analysed" else "pending",
                                       **({} if outcome == "analysed" else
                                          {"reason": f"analysis {outcome}: {reason}"[:200]})}
            s["cursor"] = len([b for b in s["batches"].values() if b["outcome"] == "analysed"])
        self._change(scope, change)

    def account(self, scope: str, items: list[dict], included: list[dict], left: list[dict]) -> None:
        """Every discovered item of this scope gets a status now: the ones sent to the planner stay PENDING until a
        validated result comes back (record), the ones left out get theirs (pending / skipped / blocked)."""
        sent = {i["id"] for i in included}
        why = {x["id"]: x["reason"] for x in left}

        def change(s):
            for i in items:
                cur = s["items"].get(i["id"]) or {}
                if cur.get("status") == "analysed" and cur.get("fingerprint") == i["fingerprint"]:
                    continue
                reason = ("included in an analysis request; awaiting a validated result" if i["id"] in sent else
                          why.get(i["id"], "pending: not yet selected for analysis"))
                s["items"][i["id"]] = {"fingerprint": i["fingerprint"], "key": i["key"], "group": i["group"],
                                       "status": "pending" if i["id"] in sent else _status_of(reason),
                                       "reason": reason[:200]}
        self._change(scope, change)

    def note(self, scope: str, skipped: list[dict], items_by_id: dict | None = None, stop_reason: str = "") -> None:
        def change(s):
            for x in skipped:
                i = (items_by_id or {}).get(x["id"]) or {}
                s["items"].setdefault(x["id"], {"fingerprint": i.get("fingerprint", ""), "key": i.get("key", ""),
                                                "group": i.get("group", "")}).update(status=_status_of(x["reason"]),
                                                                                     reason=x["reason"])
            if stop_reason:
                s["stop_reason"] = stop_reason[:300]
        self._change(scope, change)

    def _change(self, scope: str, change) -> None:
        if not self.path or not self.path.parent.is_dir() or is_link(self.path.parent):
            change(self.scope(scope))
            return
        with _Lock(self.path):  # (re-read under the lock: another worker of this run may have written meanwhile)
            loaded = _read(self.path, None)
            if isinstance(loaded, dict) and loaded.get("policy") == POLICY_VERSION:
                self.data = loaded
            change(self.scope(scope))
            _write(self.path, self.data)

    def statuses(self, scope: str) -> dict[str, str]:
        return {k: v.get("status", "") for k, v in self.scope(scope)["items"].items()}

    def save(self) -> None:
        if self.path and self.path.parent.is_dir() and not is_link(self.path.parent):
            with _Lock(self.path):
                _write(self.path, self.data)
