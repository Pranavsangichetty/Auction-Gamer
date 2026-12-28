"""Authentication domain service: accounts, sessions, rotation and revocation."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.models import AuthSession
from app.auth.passwords import hash_password, needs_rehash, validate_password, verify_password
from app.auth.tokens import hash_refresh_token, new_refresh_token
from app.core.config import get_settings
from app.core.errors import AppError
from app.users.models import User

logger = logging.getLogger(__name__)


def _invalid_credentials() -> AppError:
    return AppError("INVALID_CREDENTIALS", "Invalid email or password", 401)


def _invalid_refresh() -> AppError:
    return AppError("INVALID_REFRESH_TOKEN", "Session is invalid or has ended", 401)


@dataclass(frozen=True)
class IssuedSession:
    refresh_token: str
    session: AuthSession


def normalise_email(email: str) -> str:
    return email.strip().lower()


def register_user(db: Session, email: str, password: str, display_name: str) -> User:
    email = normalise_email(email)
    validate_password(password, email, display_name)
    exists = db.scalar(select(User.id).where(func.lower(User.email) == email))
    if exists is not None:
        raise AppError("EMAIL_ALREADY_REGISTERED", "An account with this email already exists", 409)
    user = User(email=email, display_name=display_name, password_hash=hash_password(password))
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:  # concurrent registration race; the unique index decides
        db.rollback()
        raise AppError(
            "EMAIL_ALREADY_REGISTERED", "An account with this email already exists", 409
        ) from exc
    return user


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(
        select(User).where(
            func.lower(User.email) == normalise_email(email), User.deleted_at.is_(None)
        )
    )
    if not verify_password(user.password_hash if user else None, password):
        raise _invalid_credentials()
    if user is None or not user.is_active:
        raise _invalid_credentials()
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


def start_session(
    db: Session, user: User, now: datetime, user_agent: str | None, ip: str | None
) -> IssuedSession:
    s = get_settings()
    token = new_refresh_token()
    family_expires = now + timedelta(seconds=s.session_max_lifetime_seconds)
    session = AuthSession(
        user_id=user.id,
        family_id=uuid.uuid4(),
        refresh_token_hash=hash_refresh_token(token),
        created_at=now,
        expires_at=min(now + timedelta(seconds=s.refresh_token_ttl_seconds), family_expires),
        family_expires_at=family_expires,
        user_agent=(user_agent or "")[:512] or None,
        ip_address=ip,
        last_used_at=now,
    )
    db.add(session)
    db.flush()
    return IssuedSession(token, session)


def revoke_family(db: Session, family_id: uuid.UUID, reason: str, now: datetime) -> int:
    result = db.execute(
        update(AuthSession)
        .where(AuthSession.family_id == family_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now, revoked_reason=reason)
    )
    return result.rowcount or 0


def revoke_all_for_user(db: Session, user_id: uuid.UUID, reason: str, now: datetime) -> int:
    result = db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now, revoked_reason=reason)
    )
    return result.rowcount or 0


def rotate_refresh_token(
    db: Session, presented: str, now: datetime, user_agent: str | None, ip: str | None
) -> tuple[User, IssuedSession]:
    """Exchange a refresh token for a new one. Reuse of a rotated token revokes the family."""
    current = db.scalar(
        select(AuthSession)
        .where(AuthSession.refresh_token_hash == hash_refresh_token(presented))
        .with_for_update()
    )
    if current is None:
        raise _invalid_refresh()

    if current.revoked_at is not None:
        if current.revoked_reason == "ROTATED":
            revoked = revoke_family(db, current.family_id, "REUSE_DETECTED", now)
            db.commit()
            logger.warning(
                "refresh_token_reuse_detected",
                extra={"fields": {"user_id": str(current.user_id), "family_revoked": revoked}},
            )
            raise AppError(
                "REFRESH_TOKEN_REUSED", "Session ended for security reasons. Sign in again", 401
            )
        raise _invalid_refresh()

    if current.expires_at <= now:
        raise AppError("SESSION_EXPIRED", "Session expired. Sign in again", 401)

    user = db.get(User, current.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        revoke_family(db, current.family_id, "USER_REVOKED", now)
        db.commit()
        raise _invalid_refresh()

    s = get_settings()
    token = new_refresh_token()
    successor = AuthSession(
        user_id=current.user_id,
        family_id=current.family_id,
        refresh_token_hash=hash_refresh_token(token),
        created_at=now,
        expires_at=min(
            now + timedelta(seconds=s.refresh_token_ttl_seconds), current.family_expires_at
        ),
        family_expires_at=current.family_expires_at,
        user_agent=(user_agent or "")[:512] or None,
        ip_address=ip,
        last_used_at=now,
    )
    if successor.expires_at <= now:
        raise AppError("SESSION_EXPIRED", "Session expired. Sign in again", 401)
    db.add(successor)
    db.flush()
    current.revoked_at = now
    current.revoked_reason = "ROTATED"
    current.replaced_by_id = successor.id
    return user, IssuedSession(token, successor)


def find_session_by_token(db: Session, presented: str) -> AuthSession | None:
    return db.scalar(
        select(AuthSession).where(AuthSession.refresh_token_hash == hash_refresh_token(presented))
    )


def is_family_active(db: Session, family_id: uuid.UUID, user_id: uuid.UUID, now: datetime) -> bool:
    return (
        db.scalar(
            select(AuthSession.id).where(
                AuthSession.family_id == family_id,
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
        )
        is not None
    )


def list_active_sessions(db: Session, user_id: uuid.UUID, now: datetime) -> list[AuthSession]:
    """The single unrevoked row of each family is that session's current token."""
    return list(
        db.scalars(
            select(AuthSession)
            .where(
                AuthSession.user_id == user_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
            .order_by(AuthSession.created_at.desc())
        )
    )


def family_owner(db: Session, family_id: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(select(AuthSession.user_id).where(AuthSession.family_id == family_id).limit(1))


def family_started_at(db: Session, family_id: uuid.UUID) -> datetime | None:
    return db.scalar(
        select(func.min(AuthSession.created_at)).where(AuthSession.family_id == family_id)
    )
