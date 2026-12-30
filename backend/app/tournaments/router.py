"""Tournament API (Phase 9C).

Creation, lifecycle and result recording require the auction host or an admin. Reads require
membership of the tournament's auction; anyone else gets 404, so a tournament's existence is
never revealed. Every mutation commits once.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.auth.dependencies import CurrentPrincipal, DbSession
from app.core.clock import utc_now
from app.tournaments import service

router = APIRouter(tags=["tournaments"])


class CreateTournament(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=3, max_length=80)


class RecordResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["WIN", "NO_RESULT", "CANCELLED"]
    winner_code: str | None = Field(default=None, pattern="^[A-Z]{2,5}$")
    home_runs: int | None = Field(default=None, ge=0, le=500)
    home_balls: int | None = Field(default=None, ge=1, le=120)
    away_runs: int | None = Field(default=None, ge=0, le=500)
    away_balls: int | None = Field(default=None, ge=1, le=120)
    summary: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _winner_only_for_win(self) -> "RecordResult":
        if self.outcome == "WIN" and not self.winner_code:
            raise ValueError("a win needs winner_code")
        return self


def _detail(db, tournament_id: uuid.UUID, principal) -> dict:
    t = service.get_for_member(db, tournament_id, principal.user)
    return service.detail(db, t, principal.user)


@router.post("/auctions/{auction_id}/tournament", status_code=status.HTTP_201_CREATED)
def create_tournament(
    auction_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    response: Response,
    body: CreateTournament | None = None,
):
    """Idempotent: a repeated request returns the auction's existing tournament with 200."""
    name = body.name if body else None
    t, created = service.create(db, auction_id, principal.user, name, utc_now())
    db.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
    return _detail(db, t.id, principal)


@router.get("/auctions/{auction_id}/tournament")
def auction_tournament(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    t = service.for_auction(db, auction_id, principal.user)
    return service.detail(db, t, principal.user)


@router.get("/tournaments/{tournament_id}")
def tournament_detail(tournament_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    return _detail(db, tournament_id, principal)


def _control(name: str):
    action = getattr(service, name)

    def endpoint(tournament_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
        action(db, tournament_id, principal.user, utc_now())
        db.commit()
        return _detail(db, tournament_id, principal)

    endpoint.__name__ = f"tournament_{name}"
    return endpoint


for _path, _name in [
    ("ready", "make_ready"),
    ("start", "start"),
    ("complete", "complete"),
    ("cancel", "cancel"),
]:
    router.add_api_route(
        f"/tournaments/{{tournament_id}}/{_path}", _control(_name), methods=["POST"]
    )


@router.post("/tournaments/{tournament_id}/fixtures/{fixture_id}/result")
def record_result(
    tournament_id: uuid.UUID,
    fixture_id: uuid.UUID,
    body: RecordResult,
    principal: CurrentPrincipal,
    db: DbSession,
):
    _, new = service.record_result(
        db,
        tournament_id,
        fixture_id,
        principal.user,
        service.ResultInput(
            body.outcome,
            body.winner_code,
            body.home_runs,
            body.home_balls,
            body.away_runs,
            body.away_balls,
            body.summary,
        ),
        utc_now(),
    )
    if new:
        db.commit()
    return _detail(db, tournament_id, principal) | {"recorded": new}
