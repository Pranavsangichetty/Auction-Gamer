"""Configuration validation guards."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings

# Explicit values override anything in the developer's local .env file.
BASE = {
    "database_url": "postgresql+psycopg://u:p@localhost/db",
    "jwt_secret": "s" * 40,
    "cors_allowed_origins": "",
    "trusted_origins": "",
}


def make(**overrides: object) -> Settings:
    return Settings(**{**BASE, **overrides})


def test_short_jwt_secret_rejected():
    with pytest.raises(ValidationError):
        make(jwt_secret="too-short")


def test_wildcard_cors_rejected():
    with pytest.raises(ValidationError):
        make(cors_allowed_origins="*")


def test_production_requires_secure_cookie_and_https_origins():
    with pytest.raises(ValidationError):
        make(environment="production", cookie_secure=False, trusted_origins="https://a.b")
    with pytest.raises(ValidationError):
        make(environment="production", trusted_origins="http://a.b")
    with pytest.raises(ValidationError):
        make(environment="production", trusted_origins="")
    ok = make(environment="production", trusted_origins="https://play.example.com")
    assert ok.trusted_origins == ["https://play.example.com"]


def test_csv_origins_are_parsed_and_normalised():
    s = make(cors_allowed_origins="http://localhost:3000/, http://127.0.0.1:3000")
    assert s.cors_allowed_origins == ["http://localhost:3000", "http://127.0.0.1:3000"]
