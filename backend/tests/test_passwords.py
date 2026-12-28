"""Password hashing and password policy."""

import pytest
from argon2 import PasswordHasher

from app.auth.passwords import hash_password, needs_rehash, validate_password, verify_password
from app.core.config import Settings
from app.core.errors import AppError


def test_hash_is_argon2id_and_not_plaintext():
    h = hash_password("Gavel-Strike-Paddle-42")
    assert h.startswith("$argon2id$")
    assert "Gavel-Strike-Paddle-42" not in h


def test_hashes_are_salted():
    assert hash_password("Gavel-Strike-Paddle-42") != hash_password("Gavel-Strike-Paddle-42")


def test_verify_accepts_correct_and_rejects_wrong_password():
    h = hash_password("Gavel-Strike-Paddle-42")
    assert verify_password(h, "Gavel-Strike-Paddle-42") is True
    assert verify_password(h, "gavel-strike-paddle-42") is False
    assert verify_password(None, "anything-at-all") is False
    assert verify_password("not-a-hash", "anything-at-all") is False


def test_weaker_parameters_trigger_rehash():
    old = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash("x" * 12)
    stronger = PasswordHasher(time_cost=2, memory_cost=16384, parallelism=1)
    assert stronger.check_needs_rehash(old)
    assert needs_rehash(hash_password("Gavel-Strike-Paddle-42")) is False


def test_production_defaults_are_strong():
    fields = Settings.model_fields
    assert fields["argon2_time_cost"].default >= 2
    assert fields["argon2_memory_cost_kib"].default >= 19456  # OWASP minimum for Argon2id


@pytest.mark.parametrize(
    ("password", "fragment"),
    [
        ("short", "at least 12"),
        ("password1234", "too common"),
        ("aaaaaaaaaaaaaaa", "too common"),
        ("ownerowner-secret", "email name"),
        ("x" * 129, "at most 128"),
    ],
)
def test_policy_rejects_weak_passwords(password, fragment):
    with pytest.raises(AppError) as exc:
        validate_password(password, "ownerowner@example.com", "Player")
    assert exc.value.code == "WEAK_PASSWORD"
    assert fragment in exc.value.message


def test_policy_accepts_long_passphrase():
    validate_password("Gavel-Strike-Paddle-42", "owner@example.com", "Franchise Owner")
