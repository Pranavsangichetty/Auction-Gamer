"""Simulation Laboratory API. Runs are private to their owner; admins may read any run."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.auctions.service import is_admin
from app.auth.dependencies import CurrentPrincipal, DbSession
from app.core.clock import utc_now
from app.core.errors import AppError
from app.simulation import runner
from app.simulation.models import SimulationRun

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
