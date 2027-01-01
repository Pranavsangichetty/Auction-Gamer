"""Phase 11A: the Snowflake analytics foundation, tested without a Snowflake account."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.analytics import cli
from app.analytics.config import SnowflakeSettings, config_status
from app.analytics.datasets import BY_TABLE, DATASETS, FORBIDDEN_COLUMNS, FORBIDDEN_TABLES
from app.analytics.extract import extract, record_sha256, table_of
from app.analytics.sink import MemorySink, ident, merge_params, merge_sql, raw_table_ddl, run_sync
from tests.conftest import bearer
from tests.test_final_results import played
from tests.test_live_rooms import running

BACKEND = Path(__file__).resolve().parents[1]
FUTURE = datetime(2100, 1, 1, tzinfo=UTC)
FULL = {
    "enabled": True,
    "account": "acct",
    "user": "svc",
    "role": "AG_LOADER",
    "warehouse": "AG_WH",
    "database": "AUCTION_GAMER",
    "password": "not-a-real-password",
}


def settings(**over) -> SnowflakeSettings:
    # _env_file=None keeps a developer's real backend/.env out of these tests.
    return SnowflakeSettings(_env_file=None, **(FULL | over))


# Export contract ----------------------------------------------------------------------------


def test_no_sensitive_table_or_column_is_ever_exported():
    tables = {d.table for d in DATASETS}
    assert not tables & FORBIDDEN_TABLES
    for d in DATASETS:
        assert not set(d.columns) & FORBIDDEN_COLUMNS, d.table
        assert d.key in d.columns


def test_every_exported_column_exists_in_the_schema():
    for d in DATASETS:
        columns = set(table_of(d).columns.keys())
        assert set(d.columns) <= columns, (d.table, set(d.columns) - columns)
        if d.cursor:
            assert d.cursor in d.columns


# Configuration --------------------------------------------------------------------------------


def test_integration_is_disabled_by_default(monkeypatch):
    for k in list(os.environ):
        if k.startswith("SNOWFLAKE_"):
            monkeypatch.delenv(k)
    assert config_status(SnowflakeSettings(_env_file=None)).state == "DISABLED"


def test_enabled_but_incomplete_configuration_is_reported():
    st = config_status(settings(account=None, password=None))
    assert st.state == "MISCONFIGURED" and not st.usable
    assert "SNOWFLAKE_ACCOUNT" in st.missing
    assert any("PRIVATE_KEY_PATH or SNOWFLAKE_PASSWORD" in m for m in st.missing)
    st = config_status(settings(password=None, private_key_path=Path("does/not/exist.p8")))
    assert any("file not found" in m for m in st.missing)


def test_complete_configuration_is_configured_but_not_connected():
    assert config_status(settings()).state == "CONFIGURED"


def test_check_does_not_connect_when_disabled(monkeypatch):
    def boom(_):
        raise AssertionError("must not connect")

    monkeypatch.setattr(cli, "connect", boom)
    assert cli.check_connection(settings(enabled=False))["state"] == "DISABLED"
    assert cli.check_connection(settings(user=None))["state"] == "MISCONFIGURED"


def test_check_reports_missing_driver_and_unreachable_account(monkeypatch):
    def no_driver(_):
        raise ImportError("snowflake")

    monkeypatch.setattr(cli, "connect", no_driver)
    assert cli.check_connection(settings())["state"] == "DRIVER_MISSING"

    def unreachable(_):
        raise OSError("connection refused not-a-real-password")

    monkeypatch.setattr(cli, "connect", unreachable)
    result = cli.check_connection(settings())
    assert result == {"state": "UNAVAILABLE", "error": "OSError"}
    assert "not-a-real-password" not in json.dumps(result)


def test_check_reports_a_working_connection(monkeypatch):
    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql):
            self.sql = sql

        def fetchone(self):
            return ("9.1.0", "AG_LOADER", "AG_WH")

    class Conn:
        closed = False

        def cursor(self):
            return Cursor()

        def close(self):
            Conn.closed = True

    monkeypatch.setattr(cli, "connect", lambda _: Conn())
    assert cli.check_connection(settings()) == {
        "state": "CONNECTED",
        "version": "9.1.0",
        "role": "AG_LOADER",
        "warehouse": "AG_WH",
    }
    assert Conn.closed


def test_cli_status_exit_codes(monkeypatch, capsys):
    for k in list(os.environ):
        if k.startswith("SNOWFLAKE_"):
            monkeypatch.delenv(k)
    monkeypatch.setattr(cli, "SnowflakeSettings", lambda: SnowflakeSettings(_env_file=None))
    assert cli.main(["status"]) == 2
    assert json.loads(capsys.readouterr().out)["state"] == "DISABLED"
    assert cli.main(["check"]) == 2
    assert cli.main(["sync"]) == 2


# SQL generation -------------------------------------------------------------------------------


def test_identifiers_are_validated_and_merge_is_keyed():
    assert ident("auction_bids") == "AUCTION_BIDS"
    for bad in ("x; DROP TABLE y", "a.b", "1abc", "a-b", ""):
        with pytest.raises(ValueError):
            ident(bad)
    ds = BY_TABLE["auction_results"]
    sql = merge_sql("RAW", ds, 2)
    assert sql.startswith("MERGE INTO RAW.AUCTION_RESULTS t USING")
    assert sql.count("(%s, %s, %s)") == 2 and "t.RECORD_SHA256 <> s.h" in sql
    assert "CREATE TABLE IF NOT EXISTS RAW.AUCTION_RESULTS" in raw_table_ddl("RAW", ds)
    rows = [{"id": "a", "x": 1}, {"id": "b", "x": 2}]
    params = merge_params(ds, rows)
    assert params[0] == "a" and json.loads(params[1]) == rows[0]
    assert params[2] == record_sha256(rows[0]) and len(params) == 6
    with pytest.raises(ValueError):
        merge_sql("RAW", ds, 0)


# Extraction and sync against the real PostgreSQL test database --------------------------------


@pytest.mark.usefixtures("imported_dataset")
def test_sync_exports_only_finalised_auctions_and_is_idempotent(client, db):
    done, tokens, *_ = played(client, "HYBRID", 2)
    live, _, _ = running(client, "HYBRID", humans=2)
    sink = MemorySink()
    first = {r.table: r for r in run_sync(db, sink, FUTURE)}
    assert all(r.error is None for r in first.values())
    exported = set(sink.tables["auctions"])
    assert done in exported and live not in exported
    assert {r["auction_id"] for r in sink.tables["auction_results"].values()} <= exported
    assert sink.tables["auction_results"], "the completed auction's results are exported"
    # Human participation is exported only as a type, never as a person.
    seats = [r for r in sink.tables["auction_participants"].values() if r["auction_id"] == done]
    assert {s["participant_type"] for s in seats} == {"HUMAN", "AI"}
    assert all("user_id" not in s for s in seats)
    dumped = json.dumps(sink.tables)
    assert "@example.com" not in dumped and "argon2" not in dumped
    # Reference data is exported in full.
    assert len(sink.tables["franchises"]) >= 10 and sink.tables["players"]
    # A second run with no new data changes nothing.
    second = run_sync(db, sink, FUTURE)
    assert sum(r.changed for r in second) == 0


@pytest.mark.usefixtures("imported_dataset")
def test_incremental_sync_picks_up_newly_finalised_auctions_only(client, db):
    sink = MemorySink()
    cutoff = datetime.now(UTC)
    run_sync(db, sink, cutoff)
    before = set(sink.tables.get("auctions", {}))
    new, tokens, *_ = played(client, "HYBRID", 2)
    tid = client.post(f"/api/v1/auctions/{new}/tournament", headers=bearer(tokens[0])).json()[
        "tournament"
    ]["id"]
    client.post(f"/api/v1/tournaments/{tid}/cancel", headers=bearer(tokens[0]))
    results = {r.table: r for r in run_sync(db, sink, FUTURE)}
    assert set(sink.tables["auctions"]) - before == {new}
    assert results["auctions"].rows == 1, "only the newly finalised auction is extracted"
    assert tid in sink.tables["tournaments"] and len(sink.tables["tournament_franchises"]) >= 10


@pytest.mark.usefixtures("imported_dataset")
def test_a_failing_dataset_keeps_its_watermark_and_others_continue(db):
    class Flaky(MemorySink):
        calls = 0

        def merge(self, ds, rows):
            if ds.table == "players":
                Flaky.calls += 1
                raise ConnectionError("snowflake down")
            return super().merge(ds, rows)

    sink = Flaky()
    sleeps = []
    results = {r.table: r for r in run_sync(db, sink, FUTURE, retries=2, sleep=sleeps.append)}
    assert results["players"].error == "ConnectionError"
    assert "players" not in sink.marks
    assert Flaky.calls == 3 and sleeps == [1, 2]  # two retries with backoff
    assert results["franchises"].error is None and "franchises" in sink.marks


@pytest.mark.usefixtures("imported_dataset")
def test_extract_batches_and_respects_the_window(db):
    ds = BY_TABLE["players"]
    batches = list(extract(db, ds, None, FUTURE, batch_rows=100))
    assert batches and all(len(b) <= 100 for b in batches)
    assert set(batches[0][0]) == set(ds.columns)
    sim = BY_TABLE["simulation_runs"]
    assert list(extract(db, sim, FUTURE - timedelta(days=1), FUTURE)) == []


# The game never depends on Snowflake -----------------------------------------------------------


def test_the_api_starts_and_serves_without_snowflake_and_never_imports_it():
    env = os.environ | {"SNOWFLAKE_ENABLED": "true", "SNOWFLAKE_ACCOUNT": ""}
    code = (
        "import sys; from fastapi.testclient import TestClient; import app.main as m; "
        "r = TestClient(m.app).get('/api/v1/health'); "
        "print(r.status_code, 'app.analytics' in sys.modules, 'snowflake' in sys.modules)"
    )
    out = subprocess.run(  # noqa: S603  (fixed argv: this interpreter and a constant script)
        [sys.executable, "-c", code],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.split()[-3:] == ["200", "False", "False"]


# Phase 11B: reconciliation and the least-privilege loader ---------------------------------------


def test_reconciliation_detects_duplicates_missing_and_extra_keys():
    from app.analytics.reconcile import compare

    ok = compare("t", {"a", "b"}, ["a", "b"])
    assert ok.ok and (ok.source_rows, ok.target_rows) == (2, 2)
    bad = compare("t", {"a", "b", "c"}, ["a", "a", "d"])
    assert not bad.ok
    assert (bad.duplicates, bad.missing, bad.extra) == (1, 2, 1)


@pytest.mark.usefixtures("imported_dataset")
def test_reconcile_after_a_memory_sync_matches_postgres(client, db):
    from app.analytics.reconcile import reconcile

    played(client, "HYBRID", 2)
    sink = MemorySink()
    run_sync(db, sink, FUTURE)
    checks = reconcile(db, sink, FUTURE)
    assert len(checks) == len(DATASETS) and all(c.ok for c in checks)
    # Removing a stored row is reported as missing, never silently accepted.
    sink.tables["players"].pop(next(iter(sink.tables["players"])))
    players = next(c for c in reconcile(db, sink, FUTURE) if c.table == "players")
    assert players.missing == 1 and not players.ok


def test_loader_never_creates_schemas_and_only_creates_raw_tables():
    from app.analytics.sink import SnowflakeSink

    executed = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def execute(self, sql, params=None):
            executed.append(sql)

    class Conn:
        def cursor(self):
            return Cursor()

    SnowflakeSink(Conn(), "RAW").ensure_schema()
    assert executed[0] == "USE SCHEMA RAW"
    assert not any("CREATE SCHEMA" in s for s in executed)
    assert (
        sum(s.startswith("CREATE TABLE IF NOT EXISTS RAW.") for s in executed) == len(DATASETS) + 1
    )
