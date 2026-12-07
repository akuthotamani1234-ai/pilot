"""Cleanup adapters for the local test fixtures (moved out of backend/data_lifecycle.py by R0-d).

The engine never picks these by the target's address: a run uses one only when its configuration names it
(QPILOT_CLEANUP_ADAPTER / ADMIN_PORTAL_URL) and the adapter is registered - importing this module registers
'admin_portal'. The drills and tests import the adapters from here.
"""
from __future__ import annotations

from backend.data_lifecycle import register_cleanup_adapter


def _login_landing(url: str) -> bool:
    """A sign-in page is not proof that a record was removed."""
    from urllib.parse import urlsplit

    path = urlsplit(url or "").path.lower()
    return any(part in path for part in ("/login", "/signin", "/sign-in"))


def _admin_delete_confirmed(code: int, url: str) -> bool:
    """True when the response is the delete itself or the fixture's deleted=1 landing."""
    from urllib.parse import urlsplit

    if _login_landing(url) or int(code) not in {200, 302, 303}:
        return False
    parsed = urlsplit(url or "")
    if "deleted=1" in (parsed.query or ""):
        return True
    return parsed.path.rstrip("/").endswith("/delete")


def admin_portal_delete(base_url: str):
    """Adapter: POST /users/<id>/delete on the local AdminPortal fixture."""
    import urllib.error
    import urllib.request
    from urllib.parse import urljoin

    root = (base_url or "").rstrip("/") + "/"

    def remote_delete(record: dict) -> dict:
        user_id = (
            record.get("remote_id")
            or record.get("id")
            or (record.get("meta") or {}).get("user_id")
            or ""
        )
        tag = str(record.get("tag") or "")
        if not str(user_id).strip():
            # Prefer numeric suffix from tags like user:12
            for part in reversed(tag.replace("/", ":").split(":")):
                if part.isdigit():
                    user_id = part
                    break
        if not str(user_id).strip():
            if record.get("source") == "synthetic":
                return {"deleted": True, "proof": f"synthetic_unused:{tag}"}
            return {"deleted": False, "reason": f"no AdminPortal user id for {tag}"}
        url = urljoin(root, f"users/{user_id}/delete")
        if not url.startswith(("http://127.0.0.1:", "http://localhost:")):
            return {"deleted": False, "reason": "AdminPortal adapter only allows localhost URLs"}
        req = urllib.request.Request(url, data=b"", method="POST")  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
                code = int(getattr(resp, "status", None) or resp.getcode())
                final = resp.geturl()
                if _admin_delete_confirmed(code, final):
                    return {"deleted": True, "proof": f"admin_portal:deleted:{user_id}:{code}"}
                return {
                    "deleted": False,
                    "reason": f"admin_portal HTTP {code} did not confirm delete for user {user_id}",
                }
        except urllib.error.HTTPError as exc:
            location = exc.headers.get("Location") if exc.headers else ""
            landed = urljoin(url, location) if location else ""
            if location and _admin_delete_confirmed(exc.code, landed):
                return {"deleted": True, "proof": f"admin_portal:deleted:{user_id}:{exc.code}"}
            return {"deleted": False, "reason": f"admin_portal HTTP {exc.code} for user {user_id}"}
        except Exception as exc:
            return {"deleted": False, "reason": f"admin_portal delete failed: {exc}"}

    return remote_delete


def demo_store_cart_delete(base_url: str, sid_cookie: str):
    """Adapter: POST /cart/remove on the local DemoStore fixture (session cookie)."""
    import urllib.error
    import urllib.parse
    import urllib.request
    from urllib.parse import urljoin

    root = (base_url or "").rstrip("/") + "/"
    cookie = (sid_cookie or "").strip()

    def remote_delete(record: dict) -> dict:
        tag = str(record.get("tag") or "")
        if record.get("source") == "synthetic":
            return {"deleted": True, "proof": f"synthetic_unused:{tag}"}
        line = record.get("line")
        if line is None:
            line = record.get("remote_id") or record.get("id")
        if line is None:
            for part in reversed(tag.replace("/", ":").split(":")):
                if part.isdigit():
                    line = part
                    break
        if line is None or str(line).strip() == "":
            return {"deleted": False, "reason": f"no DemoStore cart line for {tag}"}
        if not root.startswith(("http://127.0.0.1:", "http://localhost:")):
            return {"deleted": False, "reason": "DemoStore adapter only allows localhost URLs"}
        if not cookie.startswith("sid="):
            return {"deleted": False, "reason": "DemoStore cart delete needs sid cookie"}
        url = urljoin(root, "cart/remove")
        body = urllib.parse.urlencode({"line": str(int(line))}).encode()
        req = urllib.request.Request(  # noqa: S310
            url,
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cookie": cookie,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310
                code = int(getattr(resp, "status", None) or resp.getcode())
                raw = resp.read().decode("utf-8", errors="replace")
                final = resp.geturl()
                if (
                    code == 200
                    and not _login_landing(final)
                    and "Removed from your cart" in raw
                ):
                    return {"deleted": True, "proof": f"demo_store:cart_removed:{line}:{code}:{raw[:80]}"}
                return {
                    "deleted": False,
                    "reason": f"demo_store HTTP {code} did not confirm cart line {line} was removed",
                }
        except urllib.error.HTTPError as exc:
            return {"deleted": False, "reason": f"demo_store HTTP {exc.code} for cart line {line}"}
        except Exception as exc:
            return {"deleted": False, "reason": f"demo_store cart remove failed: {exc}"}

    return remote_delete


register_cleanup_adapter("admin_portal", admin_portal_delete)
