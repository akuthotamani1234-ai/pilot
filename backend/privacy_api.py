"""Studio-only privacy controls (AI processing location and cloud consent). No MCP."""
from fastapi import HTTPException

from .privacy import PrivacyPolicy, public_policy, save_policy


def register_privacy_api(app, jobs, lock, busy_rechecks=lambda: False):
    @app.get("/api/settings/privacy")
    def get_privacy():
        return public_policy()

    @app.put("/api/settings/privacy")
    def set_privacy(body: PrivacyPolicy):
        with lock:
            if any(job.get("status") == "running" for job in jobs.values()) or busy_rechecks():
                raise HTTPException(409, "Privacy is locked while a test or re-check is running. Stop it or wait.")
            save_policy(body)
        return public_policy(body)
