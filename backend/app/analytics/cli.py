"""Snowflake analytics commands. The only entry point to the integration.

    uv run python -m app.analytics.cli status    # configuration only, never connects
    uv run python -m app.analytics.cli plan      # datasets and columns that would be exported
    uv run python -m app.analytics.cli dry-run   # extract into memory and report counts
    uv run python -m app.analytics.cli check     # connect to Snowflake and run one query
    uv run python -m app.analytics.cli sync      # incremental sync to the RAW schema
    uv run python -m app.analytics.cli sync --backfill   # ignore watermarks and resend everything
    uv run python -m app.analytics.cli reconcile  # compare PostgreSQL with the RAW copy

Exit codes: 0 success, 1 failure, 2 disabled or misconfigured.
"""

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta

from app.analytics.config import SnowflakeSettings, config_status
from app.analytics.datasets import DATASETS
from app.analytics.sink import MemorySink, SnowflakeSink, connect, run_sync

# Commits can land shortly after the timestamp they record, so a sync stops this far behind now.
SAFETY_LAG = timedelta(minutes=5)


class _Backfill(MemorySink):
    """Wraps a sink so every watermark reads as None: a full, idempotent resend."""

    def __init__(self, inner) -> None:
        super().__init__()
        self.inner = inner

    def watermark(self, ds):
        return None

    def merge(self, ds, rows):
        return self.inner.merge(ds, rows)

    def set_watermark(self, ds, until, rows):
        self.inner.set_watermark(ds, until, rows)


def check_connection(s: SnowflakeSettings) -> dict:
    """Real connectivity test. Reports what failed without echoing credentials."""
    status = config_status(s)
    if not status.usable:
        return {"state": status.state, "missing": list(status.missing)}
    try:
        conn = connect(s)
    except ImportError:
        return {"state": "DRIVER_MISSING", "hint": "uv pip install snowflake-connector-python"}
    except Exception as err:
        return {"state": "UNAVAILABLE", "error": type(err).__name__}
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT CURRENT_VERSION(), CURRENT_ROLE(), CURRENT_WAREHOUSE()")
            version, role, warehouse = cur.fetchone()
        return {"state": "CONNECTED", "version": version, "role": role, "warehouse": warehouse}
    except Exception as err:
        return {"state": "UNAVAILABLE", "error": type(err).__name__}
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.analytics.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "plan", "dry-run", "check", "reconcile"):
        sub.add_parser(name)
    sync = sub.add_parser("sync")
    sync.add_argument("--backfill", action="store_true")
    args = parser.parse_args(argv)
    settings = SnowflakeSettings()

    if args.command == "status":
        st = config_status(settings)
        print(json.dumps({"state": st.state, "missing": list(st.missing)}))
        return 0 if st.usable else 2
    if args.command == "plan":
        for ds in DATASETS:
            print(f"{ds.table:<32} {ds.mode:<10} {' '.join(ds.columns)}")
        return 0
    if args.command == "check":
        result = check_connection(settings)
        print(json.dumps(result))
        return (
            0
            if result["state"] == "CONNECTED"
            else (2 if result["state"] in ("DISABLED", "MISCONFIGURED") else 1)
        )

    from app.db.session import get_session_factory  # PostgreSQL is needed from here on

    until = datetime.now(UTC) - SAFETY_LAG
    with get_session_factory()() as db:
        if args.command == "dry-run":
            results = run_sync(db, MemorySink(), until, batch_rows=settings.batch_rows)
        else:
            status = config_status(settings)
            if not status.usable:
                print(json.dumps({"state": status.state, "missing": list(status.missing)}))
                return 2
            conn = connect(settings)
            try:
                sink = SnowflakeSink(conn, settings.raw_schema)
                if args.command == "reconcile":
                    from app.analytics.reconcile import reconcile

                    checks = reconcile(db, sink, until)
                    for c in checks:
                        print(json.dumps(c.__dict__ | {"ok": c.ok}))
                    db.rollback()
                    return 0 if all(c.ok for c in checks) else 1
                sink.ensure_schema()
                results = run_sync(
                    db,
                    _Backfill(sink) if args.backfill else sink,
                    until,
                    batch_rows=settings.batch_rows,
                )
            finally:
                conn.close()
        db.rollback()  # read-only: nothing to commit
    for r in results:
        print(json.dumps(r.__dict__))
    return 1 if any(r.error for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
