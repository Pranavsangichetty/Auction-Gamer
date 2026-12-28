"""Health endpoints and database connectivity."""

from sqlalchemy import text

from app.db.session import get_engine


def test_liveness(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
    assert r.headers["X-Request-ID"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_readiness_reports_database_ok(client):
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}


def test_database_is_postgresql_16_with_schema():
    with get_engine().connect() as conn:
        version = conn.execute(text("SHOW server_version")).scalar_one()
        tables = set(
            conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            ).scalars()
        )
    assert version.startswith("16.")
    assert {"users", "auth_sessions", "alembic_version"} <= tables


def test_unknown_route_uses_error_contract(client):
    r = client.get("/api/v1/does-not-exist")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_untrusted_host_rejected(client):
    r = client.get("/api/v1/health", headers={"Host": "evil.example"})
    assert r.status_code == 400
