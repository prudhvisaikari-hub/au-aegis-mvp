"""Role-based authentication for admin surfaces (IPO analyst, Security operator).

Customer chat, voice, banners, and health endpoints remain public ('customer' role).
Credentials are read from environment variables; dev fallbacks are only used when unset.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from fastapi import Depends, HTTPException, Request
from .logging_cfg import logger

_RUNTIME_SECRET = secrets.token_hex(32)


def _secret() -> bytes:
    return (os.getenv("AUTH_SECRET") or _RUNTIME_SECRET).encode("utf-8")


def _users() -> dict[str, dict]:
    analyst_pw = os.getenv("AUTH_ANALYST_PASSWORD") or ""
    security_pw = os.getenv("AUTH_SECURITY_PASSWORD") or ""
    if not analyst_pw or not security_pw:
        logger.warning("AUTH_ANALYST_PASSWORD or AUTH_SECURITY_PASSWORD unset; using demo dev credentials.")
    return {
        (os.getenv("AUTH_ANALYST_USER") or "analyst"): {
            "password": analyst_pw or "aegis-analyst-demo",
            "role": "analyst",
        },
        (os.getenv("AUTH_SECURITY_USER") or "security"): {
            "password": security_pw or "aegis-security-demo",
            "role": "security",
        },
    }


def verify_credentials(username: str, password: str) -> str | None:
    """Verify username and password using constant-time comparison; return role or None."""
    users = _users()
    rec = users.get(username)
    if not rec:
        return None
    if hmac.compare_digest(password.encode("utf-8"), rec["password"].encode("utf-8")):
        return rec["role"]
    return None


def issue_token(username: str, role: str, ttl_seconds: int = 8 * 3600) -> str:
    payload = json.dumps({"sub": username, "role": role, "exp": int(time.time()) + ttl_seconds}, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    sig = base64.urlsafe_b64encode(hmac.new(_secret(), b64.encode("ascii"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
    return f"{b64}.{sig}"


def verify_token(token: str) -> dict | None:
    try:
        b64, sig = token.split(".", 1)
        expected = base64.urlsafe_b64encode(hmac.new(_secret(), b64.encode("ascii"), hashlib.sha256).digest()).decode("ascii").rstrip("=")
        if not hmac.compare_digest(sig, expected):
            return None
        padded = b64 + "=" * (-len(b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return data
    except Exception:
        return None


def _extract_user(request: Request) -> dict | None:
    auth_hdr = request.headers.get("Authorization") or ""
    if auth_hdr.startswith("Bearer "):
        return verify_token(auth_hdr[7:].strip())
    if auth_hdr.startswith("Basic "):
        try:
            raw = base64.b64decode(auth_hdr[6:].strip()).decode("utf-8")
            user, pw = raw.split(":", 1)
            role = verify_credentials(user, pw)
            if role:
                return {"sub": user, "role": role}
        except Exception:
            return None
    qtok = request.query_params.get("token")
    if qtok:
        return verify_token(qtok)
    return None


def require_role(*allowed_roles: str):
    """FastAPI dependency enforcing authenticated role access."""
    def _dep(request: Request):
        if os.getenv("AUTH_DISABLED", "").lower() == "true":
            return {"sub": "dev", "role": allowed_roles[0] if allowed_roles else "analyst"}
        user = _extract_user(request)
        if not user:
            raise HTTPException(401, "Authentication required for this admin resource.")
        if allowed_roles and user.get("role") not in allowed_roles:
            raise HTTPException(403, f"Role '{user.get('role')}' is not authorized for this resource.")
        return user

    return _dep
