"""Analytics API (Phase 11D). Read-only views over Snowflake for auctions the caller belongs to.

Membership is checked in PostgreSQL before Snowflake is touched, and a caller who is not the
host or a seated participant gets 404, exactly as the auction endpoints do.

This module deliberately imports nothing from app.analytics at load time, so starting the API
never loads the analytics package or the Snowflake connector (checked by test_analytics). The
settings and reader are dependencies that import lazily, which also lets tests replace them.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auctions.models import Auction, AuctionParticipant
from app.auth.dependencies import CurrentPrincipal, DbSession
from app.core.errors import AppError

router = APIRouter(prefix="/analytics", tags=["analytics"])
TERMINAL = ("COMPLETED", "CANCELLED")


def _dash():
    from app.analytics import dashboard  # noqa: PLC0415  (kept off the startup path)

    return dashboard


def get_settings() -> Any:
    from app.analytics.config import SnowflakeSettings  # noqa: PLC0415

    return SnowflakeSettings()


def get_reader(s: Annotated[Any, Depends(get_settings)]) -> Any:
    return _dash().reader_for(s)


Reader = Annotated[Any, Depends(get_reader)]
Settings = Annotated[Any, Depends(get_settings)]


def _member_auctions(db, principal) -> dict[str, Auction]:
    seated = select(AuctionParticipant.auction_id).where(
        AuctionParticipant.user_id == principal.user.id
    )
    rows = db.scalars(
        select(Auction)
        .where((Auction.host_user_id == principal.user.id) | Auction.id.in_(seated))
        .where(Auction.status.in_(TERMINAL))
        .order_by(Auction.ended_at.desc())
        .limit(200)
    ).all()
    return {str(a.id): a for a in rows}


def _require_member(db, principal, auction_id: uuid.UUID) -> str:
    key = str(auction_id)
    if key not in _member_auctions(db, principal):
        raise AppError("NOT_FOUND", "Resource not found", 404)
    return key


def _not_synced() -> AppError:
    return AppError(
        "ANALYTICS_NOT_SYNCED",
        "This auction has not reached Snowflake yet. Run the analytics sync",
        404,
    )


@router.get("/status")
def status(principal: CurrentPrincipal, s: Settings):
    """Configuration only. Never connects, so it is safe to call on every page load."""
    from app.analytics.config import config_status  # noqa: PLC0415

    st = config_status(s)
    return {
        "state": st.state,
        "cortex": "CONFIGURED" if st.usable and s.cortex_model else "DISABLED",
        "questions": [{"id": q.id, "text": q.text} for q in _dash().QUESTIONS],
    }


@router.get("/auctions")
def auctions(principal: CurrentPrincipal, db: DbSession, reader: Reader):
    mine = _member_auctions(db, principal)
    rows = _dash().list_auctions(reader, list(mine))
    # The auction name is the caller's own free text from PostgreSQL; Snowflake never has it.
    return [
        {
            "auction_id": r["AUCTION_ID"],
            "name": mine[r["AUCTION_ID"]].name,
            "season_year": r["SEASON_YEAR"],
            "mode": r["AUCTION_MODE"],
            "status": r["AUCTION_STATUS"],
            "ended_at": r["ENDED_AT"],
            "lots": r["LOTS"],
            "sold_lots": r["SOLD_LOTS"],
        }
        for r in rows
        if r["AUCTION_ID"] in mine
    ]


@router.get("/auctions/{auction_id}")
def auction_dashboard(
    auction_id: uuid.UUID, principal: CurrentPrincipal, db: DbSession, reader: Reader
):
    key = _require_member(db, principal, auction_id)
    data = _dash().dashboard(reader, key)
    if data["kpis"] is None:
        raise _not_synced()
    return data


class InsightRequest(BaseModel):
    question_id: str = Field(min_length=1, max_length=40, pattern=r"^[a-z_]+$")


@router.post("/auctions/{auction_id}/insights")
def auction_insight(
    auction_id: uuid.UUID,
    body: InsightRequest,
    principal: CurrentPrincipal,
    db: DbSession,
    reader: Reader,
):
    dash = _dash()
    key = _require_member(db, principal, auction_id)
    if body.question_id not in dash.QUESTION_BY_ID:
        raise AppError("UNKNOWN_QUESTION", "Choose one of the listed questions", 422)
    if dash.dashboard(reader, key)["kpis"] is None:
        raise _not_synced()
    return dash.insight(reader, key, body.question_id)
