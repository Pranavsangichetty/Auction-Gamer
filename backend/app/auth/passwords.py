"""Argon2id password hashing and password policy."""

from functools import lru_cache

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import get_settings
from app.core.errors import AppError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

# Small local blocklist of very common passwords that meet the length rule.
_COMMON_PASSWORDS = {
    "password1234",
    "password12345",
    "123456789012",
    "qwertyuiopas",
    "iloveyou1234",
    "letmein12345",
    "welcome12345",
    "administrator",
    "passwordpassword",
    "aaaaaaaaaaaa",
}


@lru_cache
def get_password_hasher() -> PasswordHasher:
    s = get_settings()
    return PasswordHasher(
        time_cost=s.argon2_time_cost,
        memory_cost=s.argon2_memory_cost_kib,
        parallelism=s.argon2_parallelism,
        type=Type.ID,
    )


@lru_cache
def _dummy_hash() -> str:
    # Verified against when an account does not exist so response timing stays similar.
    return get_password_hasher().hash("dummy-password-for-timing-equalisation")


def validate_password(password: str, email: str, display_name: str) -> None:
    """Length-first policy (NIST SP 800-63B style): no composition rules, block weak choices."""
    problems: list[str] = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append(f"must be at most {MAX_PASSWORD_LENGTH} characters")
    if not password.strip():
        problems.append("must not be blank")
    lowered = password.lower()
    if lowered in _COMMON_PASSWORDS or len(set(password)) < 4:
        problems.append("is too common or repetitive")
    local_part = email.split("@", 1)[0].lower()
    if len(local_part) >= 4 and local_part in lowered:
        problems.append("must not contain your email name")
    if len(display_name) >= 4 and display_name.lower() in lowered:
        problems.append("must not contain your display name")
    if problems:
        raise AppError("WEAK_PASSWORD", "Password " + "; ".join(problems), 422)


def hash_password(password: str) -> str:
    return get_password_hasher().hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return get_password_hasher().verify(password_hash or _dummy_hash(), password) and (
            password_hash is not None
        )
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return get_password_hasher().check_needs_rehash(password_hash)
