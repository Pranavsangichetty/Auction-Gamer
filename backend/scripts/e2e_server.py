"""Start the API for the browser end-to-end test against the isolated TEST database.

Never touches the development database: DATABASE_URL is replaced by TEST_DATABASE_URL before
any application module reads settings, and the process refuses to start if they are equal.
The database is migrated to head and the committed IPL 2026 dataset is imported (idempotent,
the same data the pytest suite uses), so the test never depends on live IPL sources.

Usage (from backend/): python -m scripts.e2e_server --port 8100 --origin http://localhost:3100
"""

import argparse
import os
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--origin", default="http://localhost:3100")
    args = parser.parse_args()

    from app.core.config import Settings, get_settings

    base = Settings()  # type: ignore[call-arg]
    test_url = os.environ.get("TEST_DATABASE_URL") or (
        base.test_database_url.get_secret_value() if base.test_database_url else None
    )
    if not test_url or test_url == base.database_url.get_secret_value():
        raise SystemExit("TEST_DATABASE_URL must be set and differ from DATABASE_URL")
    os.environ.update(
        {
            "DATABASE_URL": test_url,
            "TRUSTED_ORIGINS": args.origin,
            "CORS_ALLOWED_ORIGINS": args.origin,
            "ALLOWED_HOSTS": "127.0.0.1,localhost",
            "AUCTION_CLOCK_ENABLED": "true",
            "CFAI_AUTOBID_ENABLED": "true",
        }
    )
    get_settings.cache_clear()

    from alembic.config import Config

    from alembic import command

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.attributes["database_url"] = test_url
    command.upgrade(cfg, "head")

    from app.data_import.importers.ipl_2026 import run_import
    from app.db.session import get_session_factory

    data = Path(__file__).resolve().parents[2] / "data" / "ipl_2026"
    with get_session_factory()() as session:
        report = run_import(session, data)
        if report.status != "succeeded":
            raise SystemExit(f"IPL 2026 import failed: {report.errors}")

    import uvicorn

    print(f"E2E_API_READY port={args.port}", flush=True)
    uvicorn.run("app.main:app", host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
