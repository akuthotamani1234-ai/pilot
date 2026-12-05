"""Optional integrations - each one only when it is set in .env; a normal local run needs none of them.

  Slack  SLACK_WEBHOOK_URL: ONE message when a run found significant problems - an application defect at or above
         SLACK_MIN_SEVERITY, or the verdict 'Not Ready': the verdict, the counts, the top defects, where the report is.
  Jira   JIRA_URL + JIRA_EMAIL + JIRA_API_TOKEN + JIRA_PROJECT: one Bug PROPOSAL per application defect at or above
         JIRA_MIN_SEVERITY (at most JIRA_MAX_ISSUES per run): page, feature, test case, severity, confidence, the steps
         to reproduce, expected / actual, the failure class, the next action, the screenshot (path + SHA-256). NOTHING
         is written to Jira by a run: each proposal waits in the write-back approval queue (atlassian/writeback.py) for
         a named reviewer. A problem already proposed or reported is not proposed again (baseline/<site>/jira.json).
  Teams  TEAMS_WEBHOOK_URL (W12): the same message as Slack, as a Teams incoming-webhook card (TEAMS_MIN_SEVERITY).
  E-mail SMTP_HOST + SMTP_FROM + NOTIFY_EMAIL_TO (W12): the same message as plain text through your SMTP server, with
         TLS (STARTTLS, or SMTPS on 465) - a server on this PC only may go without. The password is never logged.
Only APPLICATION DEFECTS are proposed / sent - never a test-script / automation problem, an inconclusive result or a visual
change. Whatever happens (no network, a wrong token), the run is not affected: the outcome is in integrations.json.

Continuous testing: .github/workflows/qpilot.yml runs the tester after a push / a deployment (main.py --exit-code
fails the job when the verdict is 'Not Ready'), and POST /api/hooks/run (WEBHOOK_TOKEN) starts a run in the open UI
from a deploy script (backend/server.py).
"""
import hashlib
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

import requests

from .agents.change_detection import baseline_path
from .config import settings
from .safety import redact
from .state import QAState

SEV = {"critical": 0, "high": 1, "medium": 2, "low": 3}
SEND_CONFIDENCE = ("high", "medium")  # a low-confidence finding is a lead for a person, not an issue for a developer


def _at_least(severity: str, minimum: str) -> bool:
    return SEV.get(severity, 9) <= SEV.get(minimum, 1)


def _url_ok(url: str) -> bool:
    """https only (plain http just to this PC - a test server)."""
    p = urlparse(url)
    return p.scheme == "https" or (p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost"))


def defects(failures: list[dict], minimum: str) -> list[dict]:
    """The application defects worth sending, most severe first."""
    out = [f for f in failures if f.get("category") == "product_defect" and f.get("confidence") in SEND_CONFIDENCE
           and _at_least(f.get("severity", ""), minimum)]
    return sorted(out, key=lambda f: SEV.get(f.get("severity"), 9))


def fingerprint(f: dict) -> str:
    """The same problem in a later run -> the same fingerprint (numbers and addresses left out of its message)."""
    title = (f.get("bug") or {}).get("title") or f.get("test") or ""
    first = (f.get("error") or "").strip().splitlines()[:1]
    error = re.sub(r"\d+", "#", first[0] if first else "")
    path = urlparse(f.get("page_url") or "").path or "/"
    return hashlib.sha1(f"{f.get('category')}|{path}|{title}|{error[:160]}".encode(),
                        usedforsecurity=False).hexdigest()[:16]


def _ci_link() -> str:
    """In GitHub Actions: the page of this workflow run (its report is attached there)."""
    if os.environ.get("GITHUB_RUN_ID") and os.environ.get("GITHUB_REPOSITORY"):
        return (f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ['GITHUB_REPOSITORY']}"
                f"/actions/runs/{os.environ['GITHUB_RUN_ID']}")
    return ""


def _title(f: dict) -> str:
    return (f.get("bug") or {}).get("title") or f.get("explanation") or f.get("test") or "Application defect"


# ------------------------------------------------------------------ Slack

def slack_message(state: QAState, found: list[dict], minimum: str | None = None) -> str:
    run_dir = Path(state["run_dir"])
    lines = [f"*Qpilot* tested {state.get('url')}: *{state.get('verdict')}*",
             f"{len(found)} application defect(s) at or above '{minimum or settings.slack_min_severity}'"]
    for f in found[:5]:
        lines.append(f"• [{f.get('severity')}] {_title(f)} - {f.get('page_url') or ''}")
    if len(found) > 5:
        lines.append(f"... and {len(found) - 5} more")
    link = _ci_link()
    report = run_dir / "report.html"
    from .finalization import folder_is_linked
    shown = str(report) if folder_is_linked(report) else str(report.resolve())
    lines.append(f"Report: {link}" if link else f"Report: {shown} (on the PC that ran it)")
    return redact("\n".join(lines))


def send_slack(state: QAState, failures: list[dict]) -> dict:
    found = defects(failures, settings.slack_min_severity)
    if not found and state.get("verdict") != "Not Ready":
        return {"sent": False, "why": f"no application defect at or above '{settings.slack_min_severity}'"}
    if not _url_ok(settings.slack_webhook_url):
        return {"sent": False, "why": "SLACK_WEBHOOK_URL must start with https://"}
    r = requests.post(settings.slack_webhook_url, json={"text": slack_message(state, found)}, timeout=20)
    if r.status_code >= 300:
        return {"sent": False, "why": f"Slack answered HTTP {r.status_code}: {redact(r.text[:150])}"}
    return {"sent": True, "defects": len(found)}


# ------------------------------------------------------------------ Teams and e-mail (W12)

def _worth_sending(state: QAState, failures: list[dict], minimum: str) -> list[dict] | None:
    """The defects to tell about, or None when there is nothing to tell (the same rule as Slack)."""
    found = defects(failures, minimum)
    return found if found or state.get("verdict") == "Not Ready" else None


def teams_card(state: QAState, found: list[dict]) -> dict:
    """A Teams incoming-webhook message (MessageCard: accepted by Teams and by Power Automate workflows)."""
    text = slack_message(state, found, settings.teams_min_severity).replace("*", "**")
    return {"@type": "MessageCard", "@context": "https://schema.org/extensions",
            "summary": f"Qpilot: {state.get('verdict')}", "themeColor": "D13438" if found else "FFB900",
            "title": f"Qpilot: {state.get('verdict')}", "text": text.replace("\n", "<br>")}


def send_teams(state: QAState, failures: list[dict]) -> dict:
    found = _worth_sending(state, failures, settings.teams_min_severity)
    if found is None:
        return {"sent": False, "why": f"no application defect at or above '{settings.teams_min_severity}'"}
    if not _url_ok(settings.teams_webhook_url):
        return {"sent": False, "why": "TEAMS_WEBHOOK_URL must start with https://"}
    r = requests.post(settings.teams_webhook_url, json=teams_card(state, found), timeout=20)
    if r.status_code >= 300:
        return {"sent": False, "why": f"Teams answered HTTP {r.status_code}: {redact(r.text[:150])}"}
    return {"sent": True, "defects": len(found)}


def _local_host(host: str) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


def email_message(state: QAState, found: list[dict]):
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["Subject"] = f"Qpilot: {state.get('verdict')} - {urlparse(state.get('url') or '').hostname or 'a website'}"
    msg["From"] = settings.smtp_from
    msg["To"] = ", ".join(a.strip() for a in settings.notify_email_to.split(",") if a.strip())
    msg.set_content(slack_message(state, found, settings.email_min_severity).replace("*", "") +
                    "\n\n(Sent by Qpilot. Nothing in this message is a password or key.)")
    return msg


def send_email(state: QAState, failures: list[dict]) -> dict:
    import smtplib
    import ssl
    found = _worth_sending(state, failures, settings.email_min_severity)
    if found is None:
        return {"sent": False, "why": f"no application defect at or above '{settings.email_min_severity}'"}
    host, port = settings.smtp_host.strip(), settings.smtp_port
    to = [a.strip() for a in settings.notify_email_to.split(",") if a.strip()]
    if not (host and settings.smtp_from and to):
        return {"sent": False, "why": "SMTP_HOST, SMTP_FROM and NOTIFY_EMAIL_TO are all needed"}
    if any(not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", a) for a in to + [settings.smtp_from]):
        return {"sent": False, "why": "NOTIFY_EMAIL_TO / SMTP_FROM must be plain e-mail addresses"}
    msg = email_message(state, found)
    context = ssl.create_default_context()
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
        with server:
            server.ehlo()
            if port != 465:
                if server.has_extn("starttls"):
                    server.starttls(context=context)
                    server.ehlo()
                elif not _local_host(host):  # (never a password or a report over plain text to another machine)
                    return {"sent": False, "why": f"{host} offers no STARTTLS: not sent without encryption"}
            if settings.smtp_user:
                if not (port == 465 or server.sock.__class__.__name__ == "SSLSocket" or _local_host(host)):
                    return {"sent": False, "why": "not signing in without encryption"}
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        detail = redact(str(e).replace(settings.smtp_password, "***") if settings.smtp_password else str(e))
        return {"sent": False, "why": f"{type(e).__name__}: {detail[:150]}"}
    return {"sent": True, "defects": len(found), "to": len(to)}


# ------------------------------------------------------------------ Jira

def issue_text(f: dict, state: QAState) -> tuple[str, str]:
    """(summary, description) of one defect - plain text (Jira's wiki markup)."""
    bug = f.get("bug") or {}
    steps = bug.get("steps") or []
    summary = f"[{f.get('severity')}] {_title(f)}"[:240]
    parts = [
        f"*Found by Qpilot* on {state.get('url')} (run {state.get('run_id')})",
        f"*Issue ID:* {fingerprint(f)}",
        f"*Page:* {f.get('page_url') or '-'}",
        f"*Feature:* {bug.get('feature') or '-'}",
        f"*Test case:* {f.get('tc_id') or '-'} ({f.get('test') or '-'})",
        f"*Severity:* {f.get('severity')} · *Confidence:* {f.get('confidence')} · "
        f"*Classification:* {f.get('category_name') or f.get('category')}",
        "*Steps to reproduce:*" + ("".join(f"\n# {s}" for s in steps) if steps else " see the page and the test case"),
        f"*Expected:* {bug.get('expected') or '-'}",
        f"*Actual:* {{noformat}}{bug.get('actual') or f.get('error') or '-'}{{noformat}}",
        f"*Why it is a defect:* {f.get('explanation') or '-'}",
        f"*Next action:* {f.get('next_action') or '-'}",
        "*Evidence:* " + (", ".join(str(x) for x in f.get("evidence") or []) or "-")
        + " (screenshot attached; the trace / video are in the run folder)",
    ]
    link = _ci_link()
    if link:
        parts.append(f"*Run:* {link}")
    return redact(summary), redact("\n".join(parts))


def _shot_evidence(run_dir: Path, f: dict) -> dict:
    """The failure screenshot as evidence: its run-relative path and SHA-256 (never a file outside the run)."""
    from .agents.change_detection import relative_path_is_linked
    name = str(f.get("screenshot") or "")
    shot = run_dir / name if name else None
    if not shot or relative_path_is_linked(run_dir, name) or not shot.is_file() or shot.is_symlink():
        return {}
    return {"screenshot": name, "screenshot_sha256": hashlib.sha256(shot.read_bytes()).hexdigest()}


def create_jira_issues(state: QAState, failures: list[dict], db_path=None) -> dict:
    """PROPOSE-ONLY (decision of 5 December 2026). One Bug proposal per application defect at or above
    JIRA_MIN_SEVERITY goes to the write-back approval queue (backend/atlassian/writeback.py). NOTHING is sent to Jira
    here, whatever credentials are set: a named reviewer approves the proposal in the Studio (Jira > Write-back), and
    the write-back send() then needs QPILOT_JIRA_WRITEBACK=1, write-back switched on for a connection and a separate
    write token. A defect already proposed or reported (baseline/<site>/jira.json: fingerprint -> proposal / issue) is
    not proposed again."""
    if not _url_ok(settings.jira_url):
        return {"proposed": [], "why": "JIRA_URL must start with https://"}
    from .atlassian import store, writeback
    from .my_tests import baseline_is_linked
    found = defects(failures, settings.jira_min_severity)
    known_file = baseline_path(state["site_key"]) / "jira.json"
    if baseline_is_linked(known_file):
        known = {}
    else:
        try:
            known = json.loads(known_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
    tenant = (os.environ.get("QPILOT_TENANT_ID") or "local").strip() or "local"
    run_dir = Path(state["run_dir"])
    proposed, already, errors = [], [], []
    db = store.connect(db_path)
    try:
        jira_conns = [c for c in store.list_connections(db, tenant) if getattr(c.product, "value", c.product) == "jira"]
        # (no Jira connection in the Studio yet: the proposal waits under "jira-env" - it can be approved, never sent
        # until write-back is set up for a real connection)
        conn_id = jira_conns[0].id if jira_conns else "jira-env"
        for f in found:
            fp = fingerprint(f)
            if fp in known:
                already.append(known[fp])
                continue
            if len(proposed) >= settings.jira_max_issues:
                break
            summary, text = issue_text(f, state)
            evidence = {"run_id": state.get("run_id", ""), "fingerprint": fp, "test": f.get("test", ""),
                        "test_case": f.get("tc_id", ""), "page_url": f.get("page_url", ""),
                        "severity": f.get("severity", ""), "failed_check": redact(str(f.get("error") or ""))[:500],
                        "evidence": [str(e) for e in f.get("evidence") or []][:10], **_shot_evidence(run_dir, f)}
            try:
                w, _new = writeback.propose_run_defect(
                    db, tenant, connection_id=conn_id, project=settings.jira_project, summary=summary,
                    description=text, issue_type=settings.jira_issue_type,
                    links_to=str(f.get("requirement_id") or ""), evidence=evidence)
            except ValueError as error:
                errors.append(redact(str(error))[:200])
                continue
            known[fp] = w["id"]
            proposed.append(w["id"])
    finally:
        db.close()
    if proposed and not baseline_is_linked(known_file):
        known_file.parent.mkdir(parents=True, exist_ok=True)
        if not known_file.is_symlink() and not known_file.parent.is_symlink():
            known_file.write_text(json.dumps(known, indent=1), encoding="utf-8")
    return {"proposed": proposed, "already_reported": already, "errors": errors, "defects": len(found),
            "sent": [], "note": "proposals only: a named reviewer approves each one before anything is sent to Jira"}


# ------------------------------------------------------------------ the last stage of a run

def configured() -> dict:
    from .privacy import runtime_mode
    if runtime_mode() == "local":
        return {"slack": False, "teams": False, "email": False, "jira": False}
    return {"slack": bool(settings.slack_webhook_url), "teams": bool(settings.teams_webhook_url),
            "email": bool(settings.smtp_host and settings.notify_email_to),
            "jira": all((settings.jira_url, settings.jira_email, settings.jira_api_token, settings.jira_project))}


def integrations_agent(state: QAState) -> QAState:
    pdf_note = []
    if settings.report_pdf:  # (W12: a local file - not an integration; also in local privacy mode)
        from .report_pdf import export
        got = export(Path(state["run_dir"]))
        pdf_note = [f"PDF report: {got['path']}" if got.get("ok") else f"PDF report not written: {got['why']}"]
        print(f"  [report] {pdf_note[0]}", flush=True)
    on = configured()
    if not any(on.values()):
        return {"log": state.get("log", []) + pdf_note}
    failures = state.get("failures", [])
    out = {}
    for name, send in (("slack", send_slack), ("teams", send_teams), ("email", send_email),
                       ("jira", create_jira_issues)):
        if not on[name]:
            continue
        try:
            out[name] = send(state, failures)
        except Exception as e:  # (no network, a wrong address: the run itself is finished and stays as it is)
            out[name] = {"error": redact(str(e).splitlines()[0][:200]) if str(e) else type(e).__name__}
    from .finalization import write_text_unless_linked
    write_text_unless_linked(Path(state["run_dir"]), "integrations.json", json.dumps(out, indent=1))
    notes = []
    for name, label in (("slack", "Slack"), ("teams", "Teams"), ("email", "E-mail")):
        if name in out:
            notes.append(f"{label}: message sent" if out[name].get("sent") else
                         f"{label}: not sent ({out[name].get('why') or out[name].get('error')})")
    if "jira" in out:
        j = out["jira"]
        notes.append(f"Jira: {len(j.get('proposed', []))} defect proposal(s) waiting for approval (nothing sent)"
                     + (f", {len(j['already_reported'])} already proposed or reported"
                        if j.get("already_reported") else "")
                     + (f" - errors: {'; '.join(j['errors'][:2])}" if j.get("errors") else "")
                     + (f" - {j['error']}" if j.get("error") else "") + (f" - {j['why']}" if j.get("why") else ""))
    for n in notes:
        print(f"  [integrations] {n}", flush=True)
    return {"log": state.get("log", []) + pdf_note + notes}
