from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import SessionToken, User

ROLE_ALIASES = {
    "admin": "Admin",
    "reviewer": "Reviewer",
    "reader": "Viewer",
    "viewer": "Viewer",
    "approver": "Approver",
    "auditor": "Auditor",
}
ALLOWED_ROLES = {"Admin", "Reviewer", "Approver", "Viewer", "Auditor"}
PASSWORD_ITERATIONS = 310_000


def normalize_role(role: str) -> str:
    return ROLE_ALIASES.get(role.lower(), role)


def normalize_roles(roles: list[str]) -> list[str]:
    seen = set()
    out: list[str] = []
    for role in roles:
        normalized = normalize_role(role)
        if normalized in seen:
            continue
        seen.add(normalized)
        out.append(normalized)
    return out


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    if len(password) < 12:
        raise ValueError("Password must be at least 12 characters")
    if len(password) > 256:
        raise ValueError("Password must be at most 256 characters")
    salt_value = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_value, PASSWORD_ITERATIONS)
    return (
        "pbkdf2_sha256$"
        + str(PASSWORD_ITERATIONS)
        + "$"
        + base64.urlsafe_b64encode(salt_value).decode("ascii")
        + "$"
        + base64.urlsafe_b64encode(digest).decode("ascii")
    )


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, iterations, salt_text, digest_text = stored_hash.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_text.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_text.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
        return hmac.compare_digest(actual, expected)
    except (TypeError, ValueError):
        return False


def create_user(
    db: Session,
    *,
    username: str,
    password: str,
    tenant_id: str,
    roles: list[str],
) -> User:
    clean_name = username.strip()
    if not clean_name or len(clean_name) > 128:
        raise ValueError("Invalid username")
    if db.query(User).filter(User.username == clean_name).first():
        raise ValueError("Username already exists")
    normalized = normalize_roles(roles)
    if not normalized or not set(normalized).issubset(ALLOWED_ROLES):
        raise ValueError("Invalid role")
    user = User(
        username=clean_name,
        password_hash=hash_password(password),
        tenant_id=tenant_id,
        roles_json=json.dumps(normalized),
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def ensure_bootstrap_users(db: Session) -> int:
    if len(settings.bootstrap_users_json.encode("utf-8")) > 65536:
        raise ValueError("INVOICEMIND_BOOTSTRAP_USERS_JSON must be at most 64 KiB")
    try:
        entries = json.loads(settings.bootstrap_users_json)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("INVOICEMIND_BOOTSTRAP_USERS_JSON must be valid JSON") from exc
    if not isinstance(entries, list) or len(entries) > 100:
        raise ValueError("INVOICEMIND_BOOTSTRAP_USERS_JSON must be a list of at most 100 users")
    created = 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Each bootstrap user must be an object")
        username = entry.get("username")
        password = entry.get("password")
        tenant_id = entry.get("tenant_id", settings.default_tenant_id)
        roles = entry.get("roles")
        if not isinstance(username, str) or not isinstance(password, str) or not isinstance(tenant_id, str):
            raise ValueError("Bootstrap user username, password, and tenant_id must be strings")
        if not isinstance(roles, list) or not all(isinstance(role, str) for role in roles):
            raise ValueError("Bootstrap user roles must be a list of strings")
        if db.query(User).filter(User.username == username.strip()).first():
            continue
        create_user(db, username=username, password=password, tenant_id=tenant_id, roles=roles)
        created += 1
    return created


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    user = db.query(User).filter(User.username == username.strip()).first()
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        return None
    return user


def create_access_token(db: Session, user: User) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.token_exp_minutes)
    session_id = secrets.token_urlsafe(32)
    db.add(SessionToken(id=session_id, user_id=user.id, expires_at=expires_at))
    db.commit()
    payload = {
        "sub": user.username,
        "sid": session_id,
        "exp": expires_at.isoformat(),
    }
    encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    signature = hmac.new(settings.jwt_secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def _decode_token(token: str) -> dict[str, Any]:
    try:
        encoded, signature = token.split(".", 1)
        expected = hmac.new(settings.jwt_secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("invalid signature")
        payload = json.loads(base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8"))
        expires_at = datetime.fromisoformat(payload["exp"])
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) >= expires_at:
            raise ValueError("expired")
        if not isinstance(payload.get("sid"), str) or not isinstance(payload.get("sub"), str):
            raise ValueError("invalid claims")
        return payload
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    payload = _decode_token(authorization.split(" ", 1)[1].strip())
    session = db.query(SessionToken).filter(SessionToken.id == payload["sid"]).first()
    if not session or session.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is not active")
    user = db.query(User).filter(User.id == session.user_id, User.is_active.is_(True)).first()
    if not user or user.username != payload["sub"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is not active")
    session_expiry = session.expires_at
    if session_expiry.tzinfo is None:
        session_expiry = session_expiry.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) >= session_expiry:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session is expired")
    return {
        "username": user.username,
        "user_id": user.id,
        "roles": normalize_roles(json.loads(user.roles_json)),
        "tenant_id": user.tenant_id,
        "mfa_verified": False,
        "session_id": session.id,
    }


def revoke_session(db: Session, session_id: str) -> bool:
    session = db.query(SessionToken).filter(SessionToken.id == session_id).first()
    if not session or session.revoked_at is not None:
        return False
    session.revoked_at = datetime.now(timezone.utc)
    db.commit()
    return True


def require_roles(*required: str, require_mfa: bool = False):
    required_roles = {normalize_role(role) for role in required}

    def dependency(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        roles = set(normalize_roles(user.get("roles", [])))
        if required_roles and not roles.intersection(required_roles):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
        if require_mfa and not bool(user.get("mfa_verified")):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="MFA required")
        return user

    return dependency
