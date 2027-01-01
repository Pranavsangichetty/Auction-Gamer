"""Compare PostgreSQL with the RAW copy: counts, duplicates and missing or extra keys."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.analytics.datasets import DATASETS, Dataset
from app.analytics.extract import extract


@dataclass
class Reconciliation:
    table: str
    source_rows: int
    target_rows: int
    duplicates: int
    missing: int  # in PostgreSQL but not in Snowflake
    extra: int  # in Snowflake but no longer eligible in PostgreSQL

    @property
    def ok(self) -> bool:
        return self.source_rows == self.target_rows and not (
            self.duplicates or self.missing or self.extra
        )


def source_keys(db: Session, ds: Dataset, until: datetime) -> set[str]:
    """Every key the exporter would send for a full backfill up to `until`."""
    return {str(r[ds.key]) for batch in extract(db, ds, None, until, 5000) for r in batch}


def compare(table: str, source: set[str], target: list[str]) -> Reconciliation:
    unique = set(target)
    return Reconciliation(
        table,
        len(source),
        len(target),
        len(target) - len(unique),
        len(source - unique),
        len(unique - source),
    )


def reconcile(db: Session, sink, until: datetime, datasets=DATASETS) -> list[Reconciliation]:
    out = []
    for ds in datasets:
        _, keys = sink.keys(ds)
        out.append(compare(ds.table, source_keys(db, ds, until), keys))
    return out
