from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.audit import append_audit_event
from app.database import get_db
from app.i18n import pick_lang, t
from app.schemas import (
    LogoutResponse,
    TokenRequest,
    TokenResponse,
    UserCreateRequest,
    UserOut,
)
from app.security import (
    authenticate_user,
    create_access_token,
    create_user,
    get_current_user,
    normalize_roles,
    require_roles,
    revoke_session,
)

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.get("/me", response_model=UserOut)
def current_session(user: dict = Depends(get_current_user)):
    return UserOut(username=user["username"], tenant_id=user["tenant_id"], roles=user["roles"])


@router.post("/token", response_model=TokenResponse)
def issue_token(
    payload: TokenRequest,
    db: Session = Depends(get_db),
    accept_language: str | None = Header(default=None),
):
    lang = pick_lang(accept_language)
    user = authenticate_user(db, payload.username, payload.password)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=t("unauthorized", lang))
    token = create_access_token(db, user)
    append_audit_event(
        "session_created",
        payload={"tenant_id": user.tenant_id, "username": user.username},
    )
    return TokenResponse(access_token=token, message=t("token_issued", lang))


@router.post("/logout", response_model=LogoutResponse)
def logout(
    user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    revoked = revoke_session(db, user["session_id"])
    append_audit_event(
        "session_revoked",
        payload={"tenant_id": user["tenant_id"], "username": user["username"]},
    )
    return LogoutResponse(revoked=revoked)


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_tenant_user(
    payload: UserCreateRequest,
    db: Session = Depends(get_db),
    actor: dict = Depends(require_roles("Admin")),
):
    try:
        created = create_user(
            db,
            username=payload.username,
            password=payload.password,
            tenant_id=actor["tenant_id"],
            roles=payload.roles,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    roles = normalize_roles(payload.roles)
    append_audit_event(
        "tenant_user_created",
        payload={
            "tenant_id": actor["tenant_id"],
            "requested_by": actor["username"],
            "username": created.username,
            "roles": roles,
        },
    )
    return UserOut(username=created.username, tenant_id=created.tenant_id, roles=roles)
