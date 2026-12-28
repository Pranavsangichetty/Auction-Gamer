"""Authentication endpoints under /api/v1/auth."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response, status

from app.auth import service
from app.auth.dependencies import (
    CurrentPrincipal,
    DbSession,
    client_ip,
    ensure_owner,
    limit_auth_ip,
    require_trusted_origin,
)
from app.auth.models import AuthSession
from app.auth.schemas import LoginRequest, RegisterRequest, SessionOut, TokenResponse, UserOut
from app.auth.tokens import create_access_token
from app.core.clock import utc_now
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import auth_rate_limiter
from app.users.models import User

router = APIRouter(prefix="/auth", tags=["auth"])

_COOKIE_ALIAS = get_settings().refresh_cookie_name
RefreshCookie = Annotated[str | None, Cookie(alias=_COOKIE_ALIAS)]
_cookie_protected = [Depends(require_trusted_origin)]


def _set_refresh_cookie(
    response: Response, token: str, expires_at: datetime, now: datetime
) -> None:
    s = get_settings()
    response.set_cookie(
        key=s.refresh_cookie_name,
        value=token,
        max_age=max(0, int((expires_at - now).total_seconds())),
        path=s.refresh_cookie_path,
        secure=s.cookie_secure,
        httponly=True,
        samesite=s.cookie_samesite,
    )


def _clear_refresh_cookie(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(
        key=s.refresh_cookie_name,
        path=s.refresh_cookie_path,
        secure=s.cookie_secure,
        httponly=True,
        samesite=s.cookie_samesite,
    )


def _token_response(
    response: Response, user: User, session: AuthSession, refresh: str, now: datetime
) -> TokenResponse:
    access, ttl = create_access_token(user.id, session.family_id, now)
    _set_refresh_cookie(response, refresh, session.expires_at, now)
    return TokenResponse(access_token=access, expires_in=ttl, user=UserOut.model_validate(user))


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=TokenResponse,
    dependencies=[*_cookie_protected, Depends(limit_auth_ip)],
)
def register(body: RegisterRequest, request: Request, response: Response, db: DbSession):
    now = utc_now()
    user = service.register_user(db, body.email, body.password, body.display_name)
    issued = service.start_session(
        db, user, now, request.headers.get("user-agent"), client_ip(request)
    )
    db.commit()
    return _token_response(response, user, issued.session, issued.refresh_token, now)


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[*_cookie_protected, Depends(limit_auth_ip)],
)
def login(body: LoginRequest, request: Request, response: Response, db: DbSession):
    s = get_settings()
    account_key = f"login-account:{service.normalise_email(body.email)}"
    allowed, retry = auth_rate_limiter.hit(
        account_key, s.login_rate_limit_attempts, s.login_rate_limit_window_seconds
    )
    if not allowed:
        raise AppError(
            "RATE_LIMITED", "Too many attempts. Try again later", 429, {"Retry-After": str(retry)}
        )
    now = utc_now()
    user = service.authenticate(db, body.email, body.password)
    issued = service.start_session(
        db, user, now, request.headers.get("user-agent"), client_ip(request)
    )
    db.commit()
    auth_rate_limiter.reset(account_key)
    return _token_response(response, user, issued.session, issued.refresh_token, now)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[*_cookie_protected, Depends(limit_auth_ip)],
)
def refresh(
    request: Request, response: Response, db: DbSession, refresh_cookie: RefreshCookie = None
):
    if not refresh_cookie:
        raise AppError("INVALID_REFRESH_TOKEN", "Session is invalid or has ended", 401)
    now = utc_now()
    try:
        user, issued = service.rotate_refresh_token(
            db, refresh_cookie, now, request.headers.get("user-agent"), client_ip(request)
        )
    except AppError as exc:
        db.rollback()
        exc.headers = {**(exc.headers or {}), "Set-Cookie": _expired_cookie_header()}
        raise
    db.commit()
    return _token_response(response, user, issued.session, issued.refresh_token, now)


def _expired_cookie_header() -> str:
    probe = Response()
    _clear_refresh_cookie(probe)
    return probe.headers["set-cookie"]


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=_cookie_protected)
def logout(response: Response, db: DbSession, refresh_cookie: RefreshCookie = None):
    """Ends the current session. Idempotent: always clears the cookie."""
    if refresh_cookie:
        session = service.find_session_by_token(db, refresh_cookie)
        if session is not None:
            service.revoke_family(db, session.family_id, "LOGOUT", utc_now())
            db.commit()
    _clear_refresh_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(principal: CurrentPrincipal, response: Response, db: DbSession):
    service.revoke_all_for_user(db, principal.user.id, "LOGOUT_ALL", utc_now())
    db.commit()
    _clear_refresh_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(principal: CurrentPrincipal, db: DbSession):
    rows = service.list_active_sessions(db, principal.user.id, utc_now())
    return [
        SessionOut(
            id=row.family_id,
            created_at=service.family_started_at(db, row.family_id) or row.created_at,
            last_used_at=row.last_used_at,
            expires_at=row.expires_at,
            user_agent=row.user_agent,
            ip_address=str(row.ip_address) if row.ip_address else None,
            is_current=row.family_id == principal.session_family_id,
        )
        for row in rows
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_session(session_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    ensure_owner(service.family_owner(db, session_id), principal)
    service.revoke_family(db, session_id, "USER_REVOKED", utc_now())
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
