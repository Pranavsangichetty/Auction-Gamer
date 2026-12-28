"""Reusable authentication, authorization and request-protection dependencies."""

import ipaddress
import uuid
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.auth import service
from app.auth.tokens import decode_access_token
from app.core.clock import utc_now
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.rate_limit import auth_rate_limiter
from app.db.session import get_db
from app.users.models import User

CSRF_HEADER = "X-AG-CSRF"
DbSession = Annotated[Session, Depends(get_db)]

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    user: User
    session_family_id: uuid.UUID


def _unauthenticated() -> AppError:
    return AppError(
        "NOT_AUTHENTICATED", "Authentication required", 401, {"WWW-Authenticate": "Bearer"}
    )


def get_current_principal(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthenticated()
    claims = decode_access_token(credentials.credentials)
    user = db.get(User, claims.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise _unauthenticated()
    # Revocation takes effect immediately: the token's session family must still be live.
    if not service.is_family_active(db, claims.session_family_id, user.id, utc_now()):
        raise AppError("SESSION_REVOKED", "Session has ended. Sign in again", 401)
    return Principal(user=user, session_family_id=claims.session_family_id)


CurrentPrincipal = Annotated[Principal, Depends(get_current_principal)]


def ensure_owner(owner_id: uuid.UUID | None, principal: Principal) -> None:
    """Object-level authorization. Returns 404 rather than 403 so ids cannot be probed."""
    if owner_id is None or owner_id != principal.user.id:
        raise AppError("NOT_FOUND", "Resource not found", 404)


def require_trusted_origin(request: Request) -> None:
    """CSRF defence for cookie-bearing endpoints: allowlisted Origin plus a custom header.

    The custom header cannot be sent cross-origin without a CORS preflight, which the
    CORS allowlist rejects for untrusted sites.
    """
    settings = get_settings()
    origin = request.headers.get("origin")
    if origin is None:
        referer = request.headers.get("referer")
        if referer:
            parts = urlsplit(referer)
            origin = f"{parts.scheme}://{parts.netloc}"
    if origin is None or origin.rstrip("/") not in settings.trusted_origins:
        raise AppError("UNTRUSTED_ORIGIN", "Request origin is not allowed", 403)
    if request.headers.get(CSRF_HEADER) != "1":
        raise AppError("CSRF_HEADER_MISSING", f"Missing {CSRF_HEADER} header", 403)


def client_ip(request: Request) -> str | None:
    """Peer IP as seen by the server (uvicorn applies trusted proxy headers). None if not an IP."""
    host = request.client.host if request.client else None
    if host is None:
        return None
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return None


def limit_auth_ip(request: Request) -> None:
    settings = get_settings()
    allowed, retry = auth_rate_limiter.hit(
        f"auth-ip:{client_ip(request)}",
        settings.auth_ip_rate_limit_attempts,
        settings.login_rate_limit_window_seconds,
    )
    if not allowed:
        raise AppError(
            "RATE_LIMITED", "Too many attempts. Try again later", 429, {"Retry-After": str(retry)}
        )
