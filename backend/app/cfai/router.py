"""Host-only AI management endpoints. See app.cfai.management for the authorization rules."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app.auth.dependencies import CurrentPrincipal, DbSession
from app.cfai import management

router = APIRouter(tags=["cfai"])


class AssignPersonality(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # None restores the seat's default personality.
    personality: str | None = Field(max_length=64, pattern=r"^[A-Z_]+$")


@router.get("/auctions/{auction_id}/ai/seats")
def ai_seats(auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession):
    return management.list_ai_seats(db, auction_id, principal.user)


@router.put("/auctions/{auction_id}/ai/seats/{seat}/personality")
def assign(
    auction_id: uuid.UUID,
    seat: Annotated[int, Path(ge=1, le=10)],
    body: AssignPersonality,
    principal: CurrentPrincipal,
    db: DbSession,
):
    result = management.assign_personality(db, auction_id, principal.user, seat, body.personality)
    db.commit()  # private setting: no auction event, nothing for clients to refresh
    return result


@router.get("/auctions/{auction_id}/ai/decisions")
def decisions(
    auction_id: uuid.UUID,
    principal: CurrentPrincipal,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    before: datetime | None = None,
):
    return management.decision_history(db, auction_id, principal.user, limit, before)
