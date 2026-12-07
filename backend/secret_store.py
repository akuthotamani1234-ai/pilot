"""Local storage for a test account the tester created (only when you allowed it for that run).

  accounts/<site>.json  ->  user name in plain text, password protection depends on the platform.
  Windows: DPAPI (CryptProtectData) - only your Windows user on this PC can decrypt it; copying the file to
  another PC or user is useless. Other systems: no OS encryption available without extra packages, so the file is
  made readable by your user only (chmod 600) and the report says so.
Project accounts explicitly saved in Studio use the separate Atlassian credential store.
"""
import base64
import json
import os
import sys
from pathlib import Path

from .safety import is_link

ACCOUNTS = Path("accounts")
_ENTROPY = b"agentic-qa test account v1"


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.c_void_p)]

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    src = ctypes.create_string_buffer(data, len(data))
    ent = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    blob_in = Blob(len(data), ctypes.cast(src, ctypes.c_void_p))
    blob_ent = Blob(len(_ENTROPY), ctypes.cast(ent, ctypes.c_void_p))
    blob_out = Blob()
    ui_forbidden = 0x1
    if not fn(ctypes.byref(blob_in), None, ctypes.byref(blob_ent), None, None, ui_forbidden, ctypes.byref(blob_out)):
        raise OSError("Windows could not " + ("encrypt" if protect else "decrypt") + " the saved test account")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def protect(text: str) -> tuple[str, str]:
    """-> (stored value, method)."""
    if sys.platform == "win32":
        return base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode("ascii"), "dpapi"
    return text, "plain-600"


def unprotect(value: str, method: str) -> str:
    if method == "dpapi":
        return _dpapi(base64.b64decode(value), False).decode("utf-8")
    return value


def _account_path(folder: Path, site_key: str) -> Path | None:
    key = str(site_key or "")
    if not key or key in {".", ".."} or "/" in key or "\\" in key or key != Path(key).name:
        return None
    from .finalization import folder_is_linked
    folder = Path(folder)
    if folder_is_linked(folder):
        return None
    dest = folder / f"{key}.json"
    if is_link(dest):
        return None
    return dest


def save_account(site_key: str, account: dict, folder: Path = ACCOUNTS) -> Path | None:
    """Save a created test account. Use platform-specific password protection."""
    dest = _account_path(folder, site_key)
    if dest is None:
        return None
    from .finalization import folder_is_linked
    if folder_is_linked(folder):
        return None
    if not folder.exists():
        folder.mkdir(exist_ok=True)
    if folder_is_linked(folder) or is_link(dest):
        return None
    secret, method = protect(account["password"])
    data = {k: v for k, v in account.items() if k != "password"}
    data.update(secret=secret, protection=method)
    dest.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if method != "dpapi":
        try:
            os.chmod(dest, 0o600)
        except OSError:
            pass
    return dest


def load_account(site_key: str, folder: Path = ACCOUNTS) -> dict | None:
    """The saved account with its password decrypted (in memory only), or None."""
    f = _account_path(folder, site_key)
    if f is None:
        return None
    try:
        a = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        if a.get("secret"):
            a["password"] = unprotect(a.pop("secret"), a.pop("protection", "dpapi"))
        elif a.get("password"):  # legacy record: use the current platform protection
            save_account(site_key, a, folder)
    except (OSError, ValueError):
        return None  # made by another Windows user / PC: can't be used
    return a if a.get("username") and a.get("password") else None
