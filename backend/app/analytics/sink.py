"""Where extracted rows go, and how a sync run is driven.

A Sink stores rows idempotently by key and keeps one watermark per dataset. MemorySink backs
tests and dry runs. SnowflakeSink writes to the RAW schema with MERGE, so a repeated or
retried batch never creates duplicates. A run advances a dataset's watermark only after all of
its rows were stored, so a failure part-way simply repeats that dataset next time.
"""

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from sqlalchemy.orm import Session

from app.analytics.config import SnowflakeSettings
from app.analytics.datasets import DATASETS, REFERENCE, Dataset
from app.analytics.extract import extract, record_sha256

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]{0,254}$")


def ident(name: str) -> str:
    """Quote-free identifier check: dataset names are code constants, never user input."""
    if not IDENT.match(name):
        raise ValueError(f"unsafe identifier {name!r}")
    return name.upper()


class Sink(Protocol):
    def watermark(self, ds: Dataset) -> datetime | None: ...
    def merge(self, ds: Dataset, rows: list[dict]) -> int: ...
    def set_watermark(self, ds: Dataset, until: datetime, rows: int) -> None: ...


@dataclass
class MemorySink:
    """In-memory sink with the same merge semantics as Snowflake. For tests and dry runs."""

    tables: dict[str, dict[str, dict]] = field(default_factory=dict)
    marks: dict[str, datetime] = field(default_factory=dict)

    def watermark(self, ds: Dataset) -> datetime | None:
        return self.marks.get(ds.table)

    def merge(self, ds: Dataset, rows: list[dict]) -> int:
        target = self.tables.setdefault(ds.table, {})
        changed = 0
        for r in rows:
            key = str(r[ds.key])
            if target.get(key) != r:
                target[key] = r
                changed += 1
        return changed

    def set_watermark(self, ds: Dataset, until: datetime, rows: int) -> None:
        self.marks[ds.table] = until

    def keys(self, ds: Dataset) -> tuple[int, list[str]]:
        keys = list(self.tables.get(ds.table, {}))
        return len(keys), keys


# Snowflake ----------------------------------------------------------------------------------


def raw_table_ddl(schema: str, ds: Dataset) -> str:
    return (
        f"CREATE TABLE IF NOT EXISTS {ident(schema)}.{ident(ds.table)} ("
        "RECORD_KEY STRING NOT NULL PRIMARY KEY, RECORD VARIANT NOT NULL, "
        "RECORD_SHA256 STRING NOT NULL, SOURCE_TABLE STRING NOT NULL, "
        "SYNCED_AT TIMESTAMP_TZ NOT NULL DEFAULT CURRENT_TIMESTAMP())"
    )


def sync_state_ddl(schema: str) -> str:
    return (
        f"CREATE TABLE IF NOT EXISTS {ident(schema)}.SYNC_STATE ("
        "DATASET STRING NOT NULL PRIMARY KEY, WATERMARK TIMESTAMP_TZ, "
        "LAST_ROWS NUMBER NOT NULL, UPDATED_AT TIMESTAMP_TZ NOT NULL)"
    )


def merge_sql(schema: str, ds: Dataset, n: int) -> str:
    """One MERGE for n rows bound as (key, json, sha) triples. Unchanged rows are not touched."""
    if n < 1:
        raise ValueError("at least one row is required")
    values = ", ".join(["(%s, %s, %s)"] * n)
    return (
        f"MERGE INTO {ident(schema)}.{ident(ds.table)} t USING ("
        "SELECT column1 AS k, PARSE_JSON(column2) AS r, column3 AS h "
        f"FROM VALUES {values}) s ON t.RECORD_KEY = s.k "
        "WHEN MATCHED AND t.RECORD_SHA256 <> s.h THEN UPDATE SET "
        "RECORD = s.r, RECORD_SHA256 = s.h, SYNCED_AT = CURRENT_TIMESTAMP() "
        "WHEN NOT MATCHED THEN INSERT (RECORD_KEY, RECORD, RECORD_SHA256, SOURCE_TABLE) "
        f"VALUES (s.k, s.r, s.h, '{ident(ds.table)}')"
    )


def merge_params(ds: Dataset, rows: list[dict]) -> list:
    params: list = []
    for r in rows:
        params += [str(r[ds.key]), json.dumps(r, sort_keys=True, default=str), record_sha256(r)]
    return params


def connect(s: SnowflakeSettings):
    """Open a Snowflake connection. The driver is imported only here, never at app startup."""
    import snowflake.connector  # noqa: PLC0415  (optional dependency)

    kw = {
        "account": s.account,
        "user": s.user,
        "role": s.role,
        "warehouse": s.warehouse,
        "database": s.database,
        "login_timeout": s.login_timeout_seconds,
        "network_timeout": s.network_timeout_seconds,
        "application": "AuctionGamerAnalytics",
    }
    if s.private_key_path is not None:
        kw["private_key_file"] = str(s.private_key_path)
        if s.private_key_passphrase is not None:
            kw["private_key_file_pwd"] = s.private_key_passphrase.get_secret_value()
    else:
        kw["password"] = s.password.get_secret_value()
    return snowflake.connector.connect(**kw)


class SnowflakeSink:
    """MERGE-based RAW loader. Not yet exercised against a live account (see Phase 11A)."""

    def __init__(self, conn, schema: str) -> None:
        self.conn, self.schema = conn, schema

    def ensure_schema(self) -> None:
        """Create the RAW tables if missing. The schema itself is provisioned by an admin, so the
        least-privilege loader role needs only USAGE and CREATE TABLE on it."""
        with self.conn.cursor() as cur:
            cur.execute(f"USE SCHEMA {ident(self.schema)}")
            cur.execute(sync_state_ddl(self.schema))
            for ds in DATASETS:
                cur.execute(raw_table_ddl(self.schema, ds))

    def keys(self, ds: Dataset) -> tuple[int, list[str]]:
        """(row count, every RECORD_KEY) in the RAW table, for reconciliation."""
        with self.conn.cursor() as cur:
            cur.execute(f"SELECT RECORD_KEY FROM {ident(self.schema)}.{ident(ds.table)}")
            keys = [r[0] for r in cur.fetchall()]
        return len(keys), keys

    def watermark(self, ds: Dataset) -> datetime | None:
        with self.conn.cursor() as cur:
            cur.execute(
                f"SELECT WATERMARK FROM {ident(self.schema)}.SYNC_STATE WHERE DATASET = %s",
                (ds.table,),
            )
            row = cur.fetchone()
        return row[0] if row else None

    def merge(self, ds: Dataset, rows: list[dict]) -> int:
        with self.conn.cursor() as cur:
            cur.execute(merge_sql(self.schema, ds, len(rows)), merge_params(ds, rows))
            return cur.rowcount or 0

    def set_watermark(self, ds: Dataset, until: datetime, rows: int) -> None:
        with self.conn.cursor() as cur:
            cur.execute(
                f"MERGE INTO {ident(self.schema)}.SYNC_STATE t USING (SELECT %s AS d, %s AS w, "
                "%s AS n) s ON t.DATASET = s.d WHEN MATCHED THEN UPDATE SET WATERMARK = s.w, "
                "LAST_ROWS = s.n, UPDATED_AT = CURRENT_TIMESTAMP() WHEN NOT MATCHED THEN "
                "INSERT (DATASET, WATERMARK, LAST_ROWS, UPDATED_AT) "
                "VALUES (s.d, s.w, s.n, CURRENT_TIMESTAMP())",
                (ds.table, until.isoformat(), rows),
            )


# Running a sync -----------------------------------------------------------------------------


@dataclass
class DatasetResult:
    table: str
    rows: int = 0
    changed: int = 0
    error: str | None = None


def run_sync(
    db: Session,
    sink: Sink,
    until: datetime,
    datasets: tuple[Dataset, ...] = DATASETS,
    batch_rows: int = 500,
    retries: int = 2,
    sleep: Callable[[float], None] = time.sleep,
) -> list[DatasetResult]:
    """Sync every dataset; one failing dataset does not stop the others."""
    out = []
    for ds in datasets:
        res = DatasetResult(ds.table)
        try:
            since = None if ds.mode == REFERENCE else sink.watermark(ds)
            for batch in extract(db, ds, since, until, batch_rows):
                for attempt in range(retries + 1):
                    try:
                        res.changed += sink.merge(ds, batch)
                        break
                    except Exception:
                        if attempt == retries:
                            raise
                        sleep(2**attempt)
                res.rows += len(batch)
            sink.set_watermark(ds, until, res.rows)
        except Exception as err:  # reported per dataset; the watermark stays where it was
            res.error = type(err).__name__
        out.append(res)
    return out
