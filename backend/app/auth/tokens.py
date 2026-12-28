"""Access JWT issuance and validation plus opaque refresh-token helpers."""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

import jwt

from app.core.config import get_settings
from app.core.errors import AppError

_REQUIRED_CLAIMS = ["exp", "iat", "nbf", "iss", "aud", "sub", "sid", "jti"]


@dataclass(frozen=True)
class AccessClaims:
    user_id: uuid.UUID
    session_family_id: uuid.UUID
    expires_at: int


def create_access_token(
    user_id: uuid.UUID, session_family_id: uuid.UUID, now: datetime
) -> tuple[str, int]:
    s = get_settings()
    ttl = s.access_token_ttl_seconds
    payload = {
        "iss": s.jwt_issuer,
        "aud": s.jwt_audience,
        "sub": str(user_id),
        "sid": str(session_family_id),
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "typ": "access",
    }
    token = jwt.encode(payload, s.jwt_secret.get_secret_value(), algorithm=s.jwt_algorithm)
    return token, ttl


def decode_access_token(token: str) -> AccessClaims:
    s = get_settings()
    try:
        claims = jwt.decode(
            token,
            s.jwt_secret.get_secret_value(),
            algorithms=[s.jwt_algorithm],  # explicit allowlist; never trust the header alg
            audience=s.jwt_audience,
            issuer=s.jwt_issuer,
            options={"require": _REQUIRED_CLAIMS},
            leeway=5,
        )
        if claims.get("typ") != "access":
            raise jwt.InvalidTokenError("wrong token type")
        return AccessClaims(
            user_id=uuid.UUID(claims["sub"]),
            session_family_id=uuid.UUID(claims["sid"]),
            expires_at=int(claims["exp"]),
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(
            "TOKEN_EXPIRED", "Access token expired", 401, {"WWW-Authenticate": "Bearer"}
        ) from exc
    except (jwt.InvalidTokenError, ValueError, KeyError) as exc:
        raise AppError(
            "INVALID_TOKEN", "Invalid access token", 401, {"WWW-Authenticate": "Bearer"}
        ) from exc


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)  # 256 bits of entropy


def hash_refresh_token(token: str) -> str:
    # The token is high-entropy random data, so a fast hash is appropriate (no salt needed).
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
