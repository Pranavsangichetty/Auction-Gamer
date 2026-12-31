"""Read-only extraction from PostgreSQL, one dataset and one batch at a time.

Rows are plain JSON-ready dicts with only the allowlisted columns. Watermarks are timestamps;
a run extracts rows in (since, until], so overlapping or repeated runs only re-send rows the
sink then merges by key. Nothing here writes to PostgreSQL.
"""

import hashlib
import json
import uuid
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Table, select
from sqlalchemy.orm import Session

from app.analytics.datasets import APPEND, AUCTION, REFERENCE, TOURNAMENT, Dataset
from app.db import models as _models  # noqa: F401  (registers every table on Base.metadata)
from app.db.base import Base

TERMINAL = ("COMPLETED", "CANCELLED")


def _json(value):
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def record_sha256(record: dict) -> str:
    return hashlib.sha256(json.dumps(record, sort_keys=True, default=str).encode()).hexdigest()


def table_of(ds: Dataset) -> Table:
    return Base.metadata.tables[ds.table]


def _finalised(db: Session, parent: str, since: datetime | None, until: datetime) -> list:
    t = Base.metadata.tables[parent]
    stmt = select(t.c.id).where(t.c.status.in_(TERMINAL), t.c.ended_at <= until)
    if since is not None:
        stmt = stmt.where(t.c.ended_at > since)
    return list(db.scalars(stmt))


def extract(
    db: Session, ds: Dataset, since: datetime | None, until: datetime, batch_rows: int = 500
) -> Iterator[list[dict]]:
    """Yield batches of rows for one dataset. `since` None means a full backfill."""
    t = table_of(ds)
    stmt = select(*(t.c[c] for c in ds.columns))
    if ds.mode in (AUCTION, TOURNAMENT):
        parent = "auctions" if ds.mode == AUCTION else "tournaments"
        ids = _finalised(db, parent, since, until)
        if not ids:
            return
        link = (
            "id"
            if ds.table == parent
            else ("auction_id" if ds.mode == AUCTION else "tournament_id")
        )
        stmt = stmt.where(t.c[link].in_(ids))
    elif ds.mode == APPEND:
        cursor = t.c[ds.cursor]
        stmt = stmt.where(cursor.is_not(None), cursor <= until)
        if since is not None:
            stmt = stmt.where(cursor > since)
    elif ds.mode != REFERENCE:
        raise ValueError(f"unknown sync mode {ds.mode}")
    stmt = stmt.order_by(t.c[ds.key])
    batch: list[dict] = []
    for row in db.execute(stmt).mappings():
        batch.append({k: _json(v) for k, v in row.items()})
        if len(batch) >= batch_rows:
            yield batch
            batch = []
    if batch:
        yield batch
