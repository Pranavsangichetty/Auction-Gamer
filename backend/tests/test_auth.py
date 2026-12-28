"""End-to-end authentication tests against PostgreSQL."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select

from app.auth.models import AuthSession
from app.auth.tokens import create_access_token, hash_refresh_token
from app.core.config import get_settings
from tests.conftest import (
    ORIGIN_HEADERS,
    STRONG_PASSWORD,
    bearer,
    login,
    refresh_with,
    register,
)

COOKIE = "ag_refresh"


def _set_cookie(resp) -> str:
    return resp.headers["set-cookie"]


# Registration -------------------------------------------------------------------------------


def test_register_creates_account_and_session(client, db):
    r = register(client)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "owner@example.com"
    assert "password" not in str(body)

    raw = r.cookies.get(COOKIE)
    header = _set_cookie(r).lower()
    assert raw
    assert "httponly" in header
    assert "secure" in header
    assert "samesite=strict" in header
    assert "path=/api/v1/auth" in header

    rows = db.scalars(select(AuthSession)).all()
    assert len(rows) == 1
    assert rows[0].refresh_token_hash == hash_refresh_token(raw)
    assert rows[0].refresh_token_hash != raw  # only the hash is stored


def test_duplicate_registration_is_rejected_case_insensitively(client):
    assert register(client).status_code == 201
    r = register(client, email="OWNER@Example.com")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "EMAIL_ALREADY_REGISTERED"


def test_registration_rejects_weak_password(client):
    r = register(client, password="short")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "WEAK_PASSWORD"


def test_registration_rejects_unknown_fields(client):
    r = client.post(
        "/api/v1/auth/register",
        json={
            "email": "a@example.com",
            "password": STRONG_PASSWORD,
            "display_name": "Abc",
            "is_admin": True,
        },
        headers=ORIGIN_HEADERS,
    )
    assert r.status_code == 422


# Login --------------------------------------------------------------------------------------


def test_login_success(client):
    register(client)
    r = login(client)
    assert r.status_code == 200
    assert r.json()["access_token"]
    assert r.cookies.get(COOKIE)


def test_login_failures_are_generic(client):
    register(client)
    wrong = login(client, password="Wrong-Password-123")
    unknown = login(client, email="nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_login_rate_limited_per_account(client):
    register(client)
    limit = get_settings().login_rate_limit_attempts
    for _ in range(limit):
        assert login(client, password="Wrong-Password-123").status_code == 401
    r = login(client)  # even the correct password is blocked while limited
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"
    assert int(r.headers["Retry-After"]) > 0


# Access tokens and protected endpoints ------------------------------------------------------


def test_protected_endpoint_requires_token(client):
    r = client.get("/api/v1/users/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "NOT_AUTHENTICATED"
    assert r.headers["WWW-Authenticate"] == "Bearer"


def test_valid_access_token_grants_access(client):
    token = register(client).json()["access_token"]
    r = client.get("/api/v1/users/me", headers=bearer(token))
    assert r.status_code == 200
    assert r.json()["email"] == "owner@example.com"
    assert r.headers["Cache-Control"] == "no-store"


def test_access_token_claims(client):
    token = register(client).json()["access_token"]
    claims = jwt.decode(token, options={"verify_signature": False})
    s = get_settings()
    assert claims["iss"] == s.jwt_issuer and claims["aud"] == s.jwt_audience
    assert claims["exp"] - claims["iat"] == s.access_token_ttl_seconds <= 900
    assert {"sub", "sid", "jti", "nbf"} <= claims.keys()


def test_tampered_token_rejected(client):
    token = register(client).json()["access_token"]
    head, payload, sig = token.split(".")
    bad = f"{head}.{payload}.{sig[:-2]}{'AA' if sig[-2:] != 'AA' else 'BB'}"
    r = client.get("/api/v1/users/me", headers=bearer(bad))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_TOKEN"


def test_expired_token_rejected(client):
    body = register(client).json()
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    old, _ = create_access_token(
        uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"]), datetime.now(UTC) - timedelta(hours=2)
    )
    r = client.get("/api/v1/users/me", headers=bearer(old))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_token_signed_with_other_key_or_alg_none_rejected(client):
    body = register(client).json()
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    forged = jwt.encode(claims, "x" * 40, algorithm="HS256")
    unsigned = jwt.encode(claims, None, algorithm="none")
    for token in (forged, unsigned):
        assert client.get("/api/v1/users/me", headers=bearer(token)).status_code == 401


def test_wrong_audience_rejected(client):
    body = register(client).json()
    claims = jwt.decode(body["access_token"], options={"verify_signature": False})
    claims["aud"] = "someone-else"
    s = get_settings()
    token = jwt.encode(claims, s.jwt_secret.get_secret_value(), algorithm="HS256")
    assert client.get("/api/v1/users/me", headers=bearer(token)).status_code == 401


# Refresh rotation and reuse detection --------------------------------------------------------


def test_refresh_rotates_token(client, db):
    first = register(client).cookies.get(COOKIE)
    r = refresh_with(client, first)
    assert r.status_code == 200, r.text
    second = r.cookies.get(COOKIE)
    assert second and second != first
    assert (
        client.get("/api/v1/users/me", headers=bearer(r.json()["access_token"])).status_code == 200
    )

    old = db.scalar(
        select(AuthSession).where(AuthSession.refresh_token_hash == hash_refresh_token(first))
    )
    new = db.scalar(
        select(AuthSession).where(AuthSession.refresh_token_hash == hash_refresh_token(second))
    )
    assert old.revoked_reason == "ROTATED" and old.replaced_by_id == new.id
    assert new.family_id == old.family_id and new.revoked_at is None


def test_refresh_without_cookie_rejected(client):
    r = refresh_with(client, None)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"


def test_refresh_with_unknown_token_rejected(client):
    assert refresh_with(client, "not-a-real-token").status_code == 401


def test_refresh_token_reuse_revokes_whole_family(client, db):
    reg = register(client)
    first = reg.cookies.get(COOKIE)
    rotated = refresh_with(client, first)
    second = rotated.cookies.get(COOKIE)
    access = rotated.json()["access_token"]

    replay = refresh_with(client, first)  # attacker replays the stolen, already-rotated token
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "REFRESH_TOKEN_REUSED"
    assert "max-age=0" in _set_cookie(replay).lower()

    # The legitimate successor and its access token are now dead as well.
    assert refresh_with(client, second).status_code == 401
    me = client.get("/api/v1/users/me", headers=bearer(access))
    assert me.status_code == 401
    assert me.json()["error"]["code"] == "SESSION_REVOKED"

    reasons = {row.revoked_reason for row in db.scalars(select(AuthSession))}
    assert reasons == {"ROTATED", "REUSE_DETECTED"}


# Logout and session invalidation -------------------------------------------------------------


def test_logout_revokes_session_and_clears_cookie(client):
    reg = register(client)
    access, raw = reg.json()["access_token"], reg.cookies.get(COOKIE)
    client.cookies.clear()
    r = client.post("/api/v1/auth/logout", headers={**ORIGIN_HEADERS, "Cookie": f"{COOKIE}={raw}"})
    assert r.status_code == 204
    assert "max-age=0" in _set_cookie(r).lower()
    assert refresh_with(client, raw).status_code == 401
    me = client.get("/api/v1/users/me", headers=bearer(access))
    assert me.status_code == 401 and me.json()["error"]["code"] == "SESSION_REVOKED"


def test_logout_is_idempotent_without_cookie(client):
    client.cookies.clear()
    assert client.post("/api/v1/auth/logout", headers=ORIGIN_HEADERS).status_code == 204


def test_logout_only_ends_current_session(client):
    register(client)
    a = login(client)
    b = login(client)
    client.cookies.clear()
    client.post(
        "/api/v1/auth/logout",
        headers={**ORIGIN_HEADERS, "Cookie": f"{COOKIE}={a.cookies.get(COOKIE)}"},
    )
    assert (
        client.get("/api/v1/users/me", headers=bearer(a.json()["access_token"])).status_code == 401
    )
    assert (
        client.get("/api/v1/users/me", headers=bearer(b.json()["access_token"])).status_code == 200
    )


def test_logout_all_revokes_every_session(client):
    register(client)
    a, b = login(client), login(client)
    r = client.post("/api/v1/auth/logout-all", headers=bearer(a.json()["access_token"]))
    assert r.status_code == 204
    for s in (a, b):
        assert (
            client.get("/api/v1/users/me", headers=bearer(s.json()["access_token"])).status_code
            == 401
        )
        assert refresh_with(client, s.cookies.get(COOKIE)).status_code == 401


def test_list_sessions_marks_current(client):
    register(client)
    a = login(client)
    r = client.get("/api/v1/auth/sessions", headers=bearer(a.json()["access_token"]))
    assert r.status_code == 200
    sessions = r.json()
    assert len(sessions) == 2
    assert sum(s["is_current"] for s in sessions) == 1


def test_user_can_revoke_own_session(client):
    register(client)
    a, b = login(client), login(client)
    b_sid = jwt.decode(b.json()["access_token"], options={"verify_signature": False})["sid"]
    r = client.delete(f"/api/v1/auth/sessions/{b_sid}", headers=bearer(a.json()["access_token"]))
    assert r.status_code == 204
    assert (
        client.get("/api/v1/users/me", headers=bearer(b.json()["access_token"])).status_code == 401
    )


def test_user_cannot_revoke_another_users_session(client):
    victim = register(client, email="victim@example.com").json()
    attacker = register(client, email="attacker@example.com").json()
    victim_sid = jwt.decode(victim["access_token"], options={"verify_signature": False})["sid"]
    r = client.delete(
        f"/api/v1/auth/sessions/{victim_sid}", headers=bearer(attacker["access_token"])
    )
    assert r.status_code == 404  # no confirmation that the id exists
    assert client.get("/api/v1/users/me", headers=bearer(victim["access_token"])).status_code == 200


# CSRF and CORS -------------------------------------------------------------------------------


def test_cookie_endpoints_require_trusted_origin_and_csrf_header(client):
    register(client)
    body = {"email": "owner@example.com", "password": STRONG_PASSWORD}
    no_origin = client.post("/api/v1/auth/login", json=body, headers={"X-AG-CSRF": "1"})
    evil = client.post(
        "/api/v1/auth/login",
        json=body,
        headers={"Origin": "https://evil.example", "X-AG-CSRF": "1"},
    )
    no_header = client.post(
        "/api/v1/auth/login", json=body, headers={"Origin": "http://localhost:3000"}
    )
    assert no_origin.status_code == evil.status_code == no_header.status_code == 403
    assert evil.json()["error"]["code"] == "UNTRUSTED_ORIGIN"
    assert no_header.json()["error"]["code"] == "CSRF_HEADER_MISSING"


def test_cors_preflight_only_allows_listed_origin(client):
    pre = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-ag-csrf"}
    good = client.options("/api/v1/auth/login", headers={**pre, "Origin": "http://localhost:3000"})
    bad = client.options("/api/v1/auth/login", headers={**pre, "Origin": "https://evil.example"})
    assert good.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert good.headers.get("access-control-allow-credentials") == "true"
    assert "access-control-allow-origin" not in bad.headers
