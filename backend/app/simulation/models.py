"""Simulation runs and batches, stored apart from every real auction table."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class SimulationBatch(Base):
    __tablename__ = "simulation_batches"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id", "idempotency_key", name="uq_simulation_batches_owner_key"
        ),
        CheckConstraint("status IN ('RUNNING', 'COMPLETED', 'PARTIAL', 'FAILED')", name="status"),
        CheckConstraint("completed_runs + failed_runs <= requested_runs", name="counts"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    # SHA-256 of the canonical request: a reused key with a different request is refused.
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    season_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    seeds: Mapped[list] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False)
    requested_runs: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    completed_runs: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    failed_runs: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    failures: Mapped[list] = mapped_column(JSONB, nullable=False)
    aggregate: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def pending_runs(self) -> int:
        return self.requested_runs - self.completed_runs - self.failed_runs


class SimulationBenchmarkReport(Base):
    """A combined report over finished balanced batches. Batches are referenced, never copied."""

    __tablename__ = "simulation_benchmark_reports"
    __table_args__ = (
        Index("ix_simulation_benchmark_reports_owner_created", "owner_user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    batch_ids: Mapped[list] = mapped_column(JSONB, nullable=False)
    compatibility_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    report: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # Equal batch selections always produce an equal report and hash.
    report_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SimulationRun(Base):
    __tablename__ = "simulation_runs"
    __table_args__ = (
        Index("ix_simulation_runs_owner_created", "owner_user_id", "created_at"),
        UniqueConstraint("batch_id", "batch_index", name="uq_simulation_runs_batch_slot"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    season_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    seed: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Inputs as requested plus the resolved ruleset and the effective rule values and statuses.
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False)
    results: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # SHA-256 of the canonical results: equal inputs and seed give an equal hash.
    result_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Set only for runs created by a batch; single runs leave both null.
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("simulation_batches.id", ondelete="CASCADE"), nullable=True
    )
    batch_index: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
