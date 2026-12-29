"""Test configuration. Tests run against a dedicated PostgreSQL database, never the dev one."""

import os
from pathlib import Path

# Configure the environment before any application module reads settings.
from app.core.config import Settings, get_settings

_base = Settings()  # type: ignore[call-arg]
_test_url = os.environ.get("TEST_DATABASE_URL") or (
    _base.test_database_url.get_secret_value() if _base.test_database_url else None
)
if not _test_url:
    raise RuntimeError("TEST_DATABASE_URL must be set to run the test suite")
if _test_url == _base.database_url.get_secret_value():
    raise RuntimeError("TEST_DATABASE_URL must differ from DATABASE_URL")

os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATABASE_URL": _test_url,
        "ALLOWED_HOSTS": "testserver,localhost",
        "TRUSTED_ORIGINS": "http://localhost:3000",
        "CORS_ALLOWED_ORIGINS": "http://localhost:3000",
        "COOKIE_SECURE": "true",
        # Cheaper Argon2 parameters keep the suite fast; production defaults are tested separately.
        "ARGON2_TIME_COST": "1",
        "ARGON2_MEMORY_COST_KIB": "8192",
        # Tests drive the auction clock explicitly through the service.
        "AUCTION_CLOCK_ENABLED": "false",
    }
)
get_settings.cache_clear()

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402
from app.core.rate_limit import auth_rate_limiter  # noqa: E402
from app.db.session import get_engine, get_session_factory  # noqa: E402
from app.main import create_app  # noqa: E402

ORIGIN_HEADERS = {"Origin": "http://localhost:3000", "X-AG-CSRF": "1"}
STRONG_PASSWORD = "Gavel-Strike-Paddle-42"
DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "ipl_2026"
DATA_DIR_2025 = Path(__file__).resolve().parents[2] / "data" / "ipl_2025"


def _alembic_config() -> Config:
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.attributes["database_url"] = _test_url
    return cfg


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Exercise the real migration path: downgrade to base then upgrade to head."""
    cfg = _alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield
    get_engine().dispose()


@pytest.fixture(autouse=True)
def clean_state():
    with get_engine().begin() as conn:
        # Accepted bids are immutable by trigger; only test cleanup may bypass it.
        conn.execute(text("ALTER TABLE auction_bids DISABLE TRIGGER auction_bids_no_truncate"))
        conn.execute(text("UPDATE auctions SET current_lot_id = NULL"))
        conn.execute(
            text(
                "TRUNCATE auction_events, auction_results, auction_bid_rejections, auction_bids, "
                "auction_squad_entries, auction_franchise_balances, auction_lots, "
                "auction_participants, "
                "auctions, auth_sessions, users RESTART IDENTITY CASCADE"
            )
        )
        conn.execute(text("ALTER TABLE auction_bids ENABLE TRIGGER auction_bids_no_truncate"))
    auth_rate_limiter.clear()
    yield


@pytest.fixture(scope="session")
def imported_dataset(migrated_database):
    """Import the committed official datasets once per test session: 2026, then 2025.

    Two real seasons make every test run against a multi-season database, so a query that
    forgets its season shows up as a failure instead of passing by accident.
    """
    from app.data_import.importers.ipl_2025 import run_import as run_import_2025
    from app.data_import.importers.ipl_2026 import run_import

    session = get_session_factory()()
    try:
        report = run_import(session, DATA_DIR)
        assert report.status == "succeeded", report.errors
        report_2025 = run_import_2025(session, DATA_DIR_2025)
        assert report_2025.status == "succeeded", report_2025.errors
    finally:
        session.close()
    return report


@pytest.fixture
def client():
    with TestClient(create_app(), base_url="https://testserver") as c:
        yield c


@pytest.fixture
def db():
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def register(
    client: TestClient,
    email: str = "owner@example.com",
    password: str = STRONG_PASSWORD,
    display_name: str = "Franchise Owner",
):
    return client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "display_name": display_name},
        headers=ORIGIN_HEADERS,
    )


def login(client: TestClient, email: str = "owner@example.com", password: str = STRONG_PASSWORD):
    return client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}, headers=ORIGIN_HEADERS
    )


def refresh_with(client: TestClient, token: str | None):
    """Send an explicit refresh cookie, bypassing the client cookie jar."""
    client.cookies.clear()
    headers = dict(ORIGIN_HEADERS)
    if token:
        headers["Cookie"] = f"ag_refresh={token}"
    return client.post("/api/v1/auth/refresh", headers=headers)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
