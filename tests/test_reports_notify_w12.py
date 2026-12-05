"""W12: report.pdf, Teams and e-mail notifications, GitLab CI / Jenkins templates - against LOCAL mock servers only
(a Teams-like webhook on 127.0.0.1 and a minimal SMTP server on 127.0.0.1). Nothing is sent outside this machine."""
from __future__ import annotations

import json
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from backend import integrations as ig
from backend.config import settings

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "Sup3r-Secret-pw-77"
DEFECT = {"category": "product_defect", "confidence": "high", "severity": "high", "test": "test_cart",
          "page_url": "http://shop.local/cart", "bug": {"title": f"Cart total is wrong (login {PASSWORD})"}}


class Hook:
    """A Teams-like incoming webhook on 127.0.0.1 that records each JSON body (status: what it answers)."""

    def __init__(self, status=200):
        self.bodies, self.status = [], status

    def __enter__(self):
        hook = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                hook.bodies.append(json.loads(self.rfile.read(n) or b"null"))
                self.send_response(hook.status)
                self.end_headers()
                self.wfile.write(b"1" if hook.status < 300 else b"bad card")

            def log_message(self, *a):
                pass
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/webhook"
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


class Smtp:
    """A minimal SMTP server on 127.0.0.1 (EHLO, MAIL, RCPT, DATA, QUIT; no STARTTLS, no AUTH)."""

    def __init__(self):
        self.mails, self.lines = [], []

    def __enter__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(2)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()
        return self

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            f = conn.makefile("rb")
            conn.sendall(b"220 mock ESMTP\r\n")
            data, in_data = [], False
            for raw in f:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if in_data:
                    if line == ".":
                        self.mails.append("\n".join(data))
                        data, in_data = [], False
                        conn.sendall(b"250 queued\r\n")
                    else:
                        data.append(line)
                    continue
                self.lines.append(line)
                cmd = line[:4].upper()
                if cmd == "EHLO":
                    conn.sendall(b"250-mock\r\n250 8BITMIME\r\n")
                elif cmd == "DATA":
                    in_data = True
                    conn.sendall(b"354 go\r\n")
                elif cmd == "QUIT":
                    conn.sendall(b"221 bye\r\n")
                    break
                else:
                    conn.sendall(b"250 ok\r\n")
            conn.close()

    def __exit__(self, *a):
        self.sock.close()


@pytest.fixture
def run_state(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_PASSWORD", PASSWORD)
    (tmp_path / "report.html").write_text("<html><body><h1>Report</h1></body></html>")
    return {"run_dir": str(tmp_path), "url": "http://shop.local/", "verdict": "Not Ready"}


def test_teams_gets_one_card_with_the_defects_and_no_secret(run_state, monkeypatch):
    with Hook() as hook:
        monkeypatch.setattr(settings, "teams_webhook_url", hook.url)
        assert ig.send_teams(run_state, [DEFECT]) == {"sent": True, "defects": 1}
    (card,) = hook.bodies
    assert card["@type"] == "MessageCard" and card["title"] == "Qpilot: Not Ready"
    assert "Cart total is wrong" in card["text"] and PASSWORD not in json.dumps(card)


def test_teams_says_why_it_did_not_send(run_state, monkeypatch):
    ready = dict(run_state, verdict="Ready")
    monkeypatch.setattr(settings, "teams_webhook_url", "http://example.com/hook")
    assert "at or above" in ig.send_teams(ready, [])["why"]               # nothing to tell
    assert "https" in ig.send_teams(run_state, [DEFECT])["why"]           # plain http to another machine: refused
    with Hook(status=400) as hook:
        monkeypatch.setattr(settings, "teams_webhook_url", hook.url)
        got = ig.send_teams(run_state, [DEFECT])
    assert got["sent"] is False and "HTTP 400" in got["why"]


def test_email_goes_through_the_smtp_server_without_any_secret(run_state, monkeypatch):
    with Smtp() as smtp:
        for k, v in {"smtp_host": "127.0.0.1", "smtp_port": smtp.port, "smtp_from": "qa@example.com",
                     "notify_email_to": "dev@example.com, lead@example.com", "smtp_user": "",
                     "smtp_password": ""}.items():
            monkeypatch.setattr(settings, k, v)
        got = ig.send_email(run_state, [DEFECT])
    assert got == {"sent": True, "defects": 1, "to": 2}, got
    (mail,) = smtp.mails
    assert "Subject: Qpilot: Not Ready - shop.local" in mail and "To: dev@example.com, lead@example.com" in mail
    assert "Cart total is wrong" in mail and PASSWORD not in mail
    assert any(line.upper().startswith("RCPT TO:<LEAD@EXAMPLE.COM>") for line in smtp.lines)


def test_email_is_never_sent_unencrypted_to_another_machine(run_state, monkeypatch):
    with Smtp() as smtp:
        for k, v in {"smtp_host": "127.0.0.1", "smtp_port": smtp.port, "smtp_from": "qa@example.com",
                     "notify_email_to": "dev@example.com", "smtp_user": "", "smtp_password": ""}.items():
            monkeypatch.setattr(settings, k, v)
        monkeypatch.setattr(ig, "_local_host", lambda host: False)  # (as if the server were another machine)
        got = ig.send_email(run_state, [DEFECT])
    assert got["sent"] is False and "no STARTTLS" in got["why"] and not smtp.mails


@pytest.mark.parametrize("field, value, why", [
    ("notify_email_to", "", "all needed"), ("notify_email_to", "dev@example.com\nBcc: x@evil.test", "plain e-mail"),
    ("smtp_from", "qa", "plain e-mail")])
def test_email_settings_are_checked_before_anything_is_sent(run_state, monkeypatch, field, value, why):
    for k, v in {"smtp_host": "127.0.0.1", "smtp_port": 1, "smtp_from": "qa@example.com",
                 "notify_email_to": "dev@example.com"}.items():
        monkeypatch.setattr(settings, k, v)
    monkeypatch.setattr(settings, field, value)
    assert why in ig.send_email(run_state, [DEFECT])["why"]


def test_a_failed_smtp_login_never_shows_the_password(run_state, monkeypatch):
    with Smtp() as smtp:
        for k, v in {"smtp_host": "127.0.0.1", "smtp_port": smtp.port, "smtp_from": "qa@example.com",
                     "notify_email_to": "dev@example.com", "smtp_user": "qa", "smtp_password": "Smtp-pw-9911"}.items():
            monkeypatch.setattr(settings, k, v)
        got = ig.send_email(run_state, [DEFECT])  # (the mock offers no AUTH: the login fails)
    assert got["sent"] is False and "Smtp-pw-9911" not in json.dumps(got)


def test_new_secrets_are_redacted_and_kept_from_generated_tests(monkeypatch):
    from backend.safety import clean_env, redact
    monkeypatch.setenv("SMTP_PASSWORD", "Smtp-pw-9911")
    monkeypatch.setenv("TEAMS_WEBHOOK_URL", "https://example.webhook.office.com/x/secret-path")
    assert "Smtp-pw-9911" not in redact("login failed for Smtp-pw-9911")
    assert "secret-path" not in redact("posting to https://example.webhook.office.com/x/secret-path")
    env = clean_env({"SMTP_PASSWORD": "a", "TEAMS_WEBHOOK_URL": "b", "API_WEBHOOK_SECRET": "c", "PATH": "/bin"})
    assert env == {"PATH": "/bin"}


def test_the_last_stage_sends_teams_and_email_and_records_the_outcome(run_state, monkeypatch):
    with Hook() as hook, Smtp() as smtp:
        for k, v in {"teams_webhook_url": hook.url, "smtp_host": "127.0.0.1", "smtp_port": smtp.port,
                     "smtp_from": "qa@example.com", "notify_email_to": "dev@example.com", "smtp_user": "",
                     "slack_webhook_url": "", "jira_url": ""}.items():
            monkeypatch.setattr(settings, k, v)
        monkeypatch.setattr("backend.privacy.runtime_mode", lambda: "cloud")
        out = ig.integrations_agent(dict(run_state, failures=[DEFECT], log=[]))
    saved = json.loads((Path(run_state["run_dir"]) / "integrations.json").read_text())
    assert saved["teams"]["sent"] and saved["email"]["sent"] and "slack" not in saved
    assert "Teams: message sent" in out["log"] and "E-mail: message sent" in out["log"]


def test_local_privacy_mode_sends_nothing(run_state, monkeypatch):
    monkeypatch.setattr(settings, "teams_webhook_url", "https://example.com/hook")
    monkeypatch.setattr("backend.privacy.runtime_mode", lambda: "local")
    assert ig.configured() == {"slack": False, "teams": False, "email": False, "jira": False}


def test_pdf_is_made_from_the_report_and_reads_nothing_outside_the_run(tmp_path):
    from backend.report_pdf import export
    run = tmp_path / "run1"
    run.mkdir()
    (run / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (run / "report.html").write_text(
        "<html><body><h1>Qpilot report</h1><p id=v>Verdict: Ready</p><img src='shot.png'>"
        "<img src='https://example.com/tracker.png'><img src='../outside.png'>"
        "<script>document.getElementById('v').textContent += ' (rendered)'</script></body></html>")
    (tmp_path / "outside.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    got = export(run)
    assert got["ok"], got
    pdf = (run / "report.pdf").read_bytes()
    assert pdf.startswith(b"%PDF") and got["bytes"] > 1000
    assert got["refused_requests"] >= 2  # (the website and the file outside the run folder)


def test_pdf_is_not_made_for_a_linked_run_or_without_a_report(tmp_path):
    from backend.report_pdf import export
    assert "no report.html" in export(tmp_path)["why"]
    real = tmp_path / "real"
    real.mkdir()
    (real / "report.html").write_text("<p>x</p>")
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    assert export(link)["ok"] is False and not (real / "report.pdf").exists()


def test_the_studio_downloads_the_pdf(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import server
    run = tmp_path / "shop.local_20261205_101010"
    run.mkdir()
    (run / "report.html").write_text("<h1>Report</h1>")
    monkeypatch.setattr(server, "RUNS", tmp_path)
    client = TestClient(server.app, base_url="http://127.0.0.1")
    r = client.get(f"/api/report/{run.name}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert "qpilot_report_shop.local.pdf" in r.headers["content-disposition"]
    assert client.get(f"/api/report/{run.name}").json()["report_pdf"] == f"/api/report/{run.name}/pdf"


def _playwright_version():
    return re.search(r"^playwright==([\d.]+)", (ROOT / "requirements.txt").read_text(), re.M).group(1)


def test_gitlab_template_runs_the_tester_and_keeps_the_report_without_secrets():
    text = (ROOT / "ci" / "gitlab-ci.yml").read_text()
    job = yaml.safe_load(text)["qpilot"]
    assert any("main.py" in s and "--exit-code" in s for s in job["script"])
    assert "runs/*/report.html" in job["artifacts"]["paths"] and job["artifacts"]["when"] == "always"
    assert job["image"].endswith(f"v{_playwright_version()}-noble")
    assert not re.search(r"sk-[A-Za-z0-9]|password\s*[:=]\s*\S|https://[^ ]*webhook[^ ]*/", text, re.I)


def test_jenkins_template_binds_credentials_and_archives_the_report():
    text = (ROOT / "ci" / "Jenkinsfile").read_text()
    assert "withCredentials" in text and "credentialsId: 'qpilot-test-password'" in text
    assert 'main.py "$QA_URL" --no-open --exit-code' in text and "archiveArtifacts" in text
    assert f"python:v{_playwright_version()}-noble" in text
    assert text.count("{") == text.count("}")  # (balanced blocks)
    assert not re.search(r"sk-[A-Za-z0-9]|password\s*=\s*'", text, re.I)
