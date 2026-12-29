"""Simulation Laboratory API. Runs are private to their owner; admins may read any run."""

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.auctions.service import is_admin
from app.auth.dependencies import CurrentPrincipal, DbSession
from app.core.clock import utc_now
from app.core.errors import AppError
from app.simulation import batch as batches
from app.simulation import benchmark, runner
from app.simulation.models import SimulationBatch, SimulationBenchmarkReport, SimulationRun

router = APIRouter(tags=["simulations"])

Code = Annotated[str, Field(pattern="^[A-Z]{2,5}$")]
Personality = Annotated[str, Field(pattern="^[A-Z_]{3,64}$")]


class StartSimulation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    season_year: int = Field(ge=2008, le=2100)
    seed: int = Field(ge=0, le=2**53)
    ruleset_code: str | None = Field(default=None, max_length=64, pattern=r"^[A-Z0-9_]+$")
    ruleset_version: int | None = Field(default=None, ge=1, le=10_000)
    # Required whenever the season's essential rules are not all sourced; always labelled.
    assumption_preset: str | None = Field(default=None, max_length=64)
    rule_overrides: dict[str, Any] = Field(default_factory=dict, max_length=20)
    personalities: dict[Code, Personality] = Field(default_factory=dict, max_length=10)
    lot_limit: int | None = Field(default=None, ge=1, le=2000)


def _view(run: SimulationRun, full: bool) -> dict:
    out = {
        "id": str(run.id),
        "season_year": run.season_year,
        "seed": run.seed,
        "created_at": run.created_at,
        "result_sha256": run.result_sha256,
        "config": run.config,
        "summary": run.summary,
    }
    if full:
        out["results"] = run.results
    return out


@router.post("/simulations", status_code=status.HTTP_201_CREATED)
def start(body: StartSimulation, principal: CurrentPrincipal, db: DbSession):
    inputs = runner.load_inputs(
        db,
        body.season_year,
        body.ruleset_code,
        body.ruleset_version,
        body.assumption_preset,
        body.rule_overrides,
    )
    results = runner.run(inputs, body.seed, body.personalities, body.lot_limit)
    db.rollback()  # loading was read-only; nothing but the run row is written below
    run = SimulationRun(
        owner_user_id=principal.user.id,
        season_year=body.season_year,
        seed=body.seed,
        config={
            "request": body.model_dump(),
            "ruleset": {"code": inputs.ruleset.code, "version": inputs.ruleset.version},
            "effective_rules": inputs.rules.as_json(),
        },
        summary=runner.summary_of(inputs, results),
        results=results,
        result_sha256=runner.result_hash(results),
        created_at=utc_now(),
    )
    db.add(run)
    db.commit()
    return _view(run, full=True)


@router.get("/simulations")
def mine(
    principal: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    runs = db.scalars(
        select(SimulationRun)
        .where(SimulationRun.owner_user_id == principal.user.id)
        .order_by(SimulationRun.created_at.desc())
        .limit(limit)
    ).all()
    return {"simulations": [_view(r, full=False) for r in runs]}


@router.get("/simulations/{simulation_id}")
def one(simulation_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    run = db.get(SimulationRun, simulation_id)
    if run is None or (run.owner_user_id != principal.user.id and not is_admin(principal.user)):
        raise AppError("NOT_FOUND", "Simulation not found", 404)
    return _view(run, full=True)


# Batches -----------------------------------------------------------------------------------


class StartBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # The client's key for this submission; resending it returns the same batch.
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    season_year: int = Field(ge=2008, le=2100)
    # Parsed up to 100 so an oversized batch gets a clear BATCH_TOO_LARGE, not a schema error.
    seeds: list[Annotated[int, Field(ge=0, le=2**53)]] = Field(min_length=1, max_length=100)
    ruleset_code: str | None = Field(default=None, max_length=64, pattern=r"^[A-Z0-9_]+$")
    ruleset_version: int | None = Field(default=None, ge=1, le=10_000)
    assumption_preset: str | None = Field(default=None, max_length=64)
    rule_overrides: dict[str, Any] = Field(default_factory=dict, max_length=20)
    personalities: dict[Code, Personality] = Field(default_factory=dict, max_length=10)
    lot_limit: int | None = Field(default=None, ge=1, le=2000)
    # SEEDED (Phase 5B default) or BALANCED_ROTATION (Phase 5C): every franchise plays every
    # personality once per 6 runs. Balanced batches need a multiple of 6 seeds.
    assignment_mode: Literal["SEEDED", "BALANCED_ROTATION"] = "SEEDED"


def _batch_view(db, b: SimulationBatch, replayed: bool = False) -> dict:
    runs = db.execute(
        select(
            SimulationRun.id,
            SimulationRun.batch_index,
            SimulationRun.seed,
            SimulationRun.result_sha256,
        )
        .where(SimulationRun.batch_id == b.id)
        .order_by(SimulationRun.batch_index)
    ).all()
    return {
        "id": str(b.id),
        "replayed": replayed,
        "status": b.status,
        "season_year": b.season_year,
        "seeds": b.seeds,
        "requested_runs": b.requested_runs,
        "completed_runs": b.completed_runs,
        "failed_runs": b.failed_runs,
        "pending_runs": b.pending_runs,
        "failures": b.failures,
        "created_at": b.created_at,
        "finished_at": b.finished_at,
        "config": b.config,
        "runs": [
            {
                "id": str(r.id),
                "batch_index": r.batch_index,
                "seed": r.seed,
                "result_sha256": r.result_sha256,
            }
            for r in runs
        ],
        "aggregate": b.aggregate,
    }


@router.post("/simulation-batches", status_code=status.HTTP_201_CREATED)
def start_batch(body: StartBatch, response: Response, principal: CurrentPrincipal, db: DbSession):
    request = body.model_dump(exclude={"idempotency_key"})
    if body.assignment_mode == batches.SEEDED:
        # Omitted so Phase 5B requests keep their stored hash and idempotent replay.
        request.pop("assignment_mode")
    elif body.personalities:
        raise AppError(
            "ASSIGNMENT_CONFLICT", "Balanced rotation assigns every personality itself", 422
        )
    elif len(body.seeds) % batches.CYCLE:
        raise AppError(
            "BALANCED_ROTATION_NEEDS_FULL_CYCLES",
            f"Balanced rotation needs a multiple of {batches.CYCLE} seeds",
            422,
        )
    owner = principal.user.id
    found = batches.existing(db, owner, body.idempotency_key, batches.request_hash(request))
    if found is not None:
        response.status_code = status.HTTP_200_OK
        return _batch_view(db, found, replayed=True)
    inputs = runner.load_inputs(
        db,
        body.season_year,
        body.ruleset_code,
        body.ruleset_version,
        body.assumption_preset,
        body.rule_overrides,
    )
    batches.check_limits(body.seeds, body.lot_limit, len(inputs.lots))
    runner.run(inputs, body.seeds[0], body.personalities, lot_limit=0)  # validates assignments
    db.rollback()  # loading was read-only
    batch, created = batches.create(db, owner, body.idempotency_key, request, inputs, utc_now())
    if not created:
        response.status_code = status.HTTP_200_OK
        return _batch_view(db, batch, replayed=True)
    batch = batches.execute(db, batch, inputs, request, utc_now)
    return _batch_view(db, batch)


@router.get("/simulation-batches")
def my_batches(
    principal: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    rows = db.scalars(
        select(SimulationBatch)
        .where(SimulationBatch.owner_user_id == principal.user.id)
        .order_by(SimulationBatch.created_at.desc())
        .limit(limit)
    ).all()
    return {
        "batches": [
            {
                "id": str(b.id),
                "status": b.status,
                "requested_runs": b.requested_runs,
                "completed_runs": b.completed_runs,
                "failed_runs": b.failed_runs,
                "pending_runs": b.pending_runs,
                "created_at": b.created_at,
            }
            for b in rows
        ]
    }


@router.get("/simulation-batches/{batch_id}")
def one_batch(batch_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    b = db.get(SimulationBatch, batch_id)
    if b is None or (b.owner_user_id != principal.user.id and not is_admin(principal.user)):
        raise AppError("NOT_FOUND", "Simulation batch not found", 404)
    return _batch_view(db, b)


# Combined benchmark reports (Phase 5D) ----------------------------------------------------


class CreateBenchmark(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Bounds are checked in benchmark.load_batches for a clear error code.
    batch_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)


def _report_view(r: SimulationBenchmarkReport) -> dict:
    return {
        "id": str(r.id),
        "batch_ids": r.batch_ids,
        "created_at": r.created_at,
        "compatibility_sha256": r.compatibility_sha256,
        "report_sha256": r.report_sha256,
        "report": r.report,
    }


@router.post("/simulation-benchmarks", status_code=status.HTTP_201_CREATED)
def create_benchmark(body: CreateBenchmark, principal: CurrentPrincipal, db: DbSession):
    selected = benchmark.load_batches(db, body.batch_ids, principal.user)
    report = benchmark.build(db, selected)
    db.rollback()  # building is read-only; only the report row is written below
    row = SimulationBenchmarkReport(
        owner_user_id=principal.user.id,
        batch_ids=[str(b.id) for b in selected],
        compatibility_sha256=benchmark.report_hash(report["compatibility"]),
        report=report,
        report_sha256=benchmark.report_hash(report),
        created_at=utc_now(),
    )
    db.add(row)
    db.commit()
    return _report_view(row)


@router.get("/simulation-benchmarks")
def my_benchmarks(
    principal: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    rows = db.scalars(
        select(SimulationBenchmarkReport)
        .where(SimulationBenchmarkReport.owner_user_id == principal.user.id)
        .order_by(SimulationBenchmarkReport.created_at.desc())
        .limit(limit)
    ).all()
    return {
        "benchmarks": [
            {
                "id": str(r.id),
                "batch_ids": r.batch_ids,
                "created_at": r.created_at,
                "cycles_used": r.report["cycles_used"],
                "sufficient_for_intervals": r.report["sufficient_for_intervals"],
            }
            for r in rows
        ]
    }


@router.get("/simulation-benchmarks/{report_id}")
def one_benchmark(report_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    r = db.get(SimulationBenchmarkReport, report_id)
    if r is None or (r.owner_user_id != principal.user.id and not is_admin(principal.user)):
        raise AppError("NOT_FOUND", "Benchmark report not found", 404)
    return _report_view(r)
