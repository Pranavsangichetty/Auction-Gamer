"""Import every model module so Base.metadata is complete for Alembic and tests."""

from app.auth.models import AuthSession
from app.catalog.models import (
    Franchise,
    FranchiseSeason,
    FranchiseSeasonRoster,
    HistoricalAuctionEvent,
    Player,
    PlayerAuctionRecord,
    PlayerIdentityFlag,
    PlayerRelease,
    PlayerSeasonStat,
    PlayerSourceKey,
    Season,
)
from app.db.base import Base
from app.provenance.models import (
    DatasetVersion,
    DataSource,
    ImportRun,
    PublishedFigure,
    SourceConflict,
)
from app.users.models import User

__all__ = [
    "AuthSession",
    "Base",
    "DataSource",
    "DatasetVersion",
    "Franchise",
    "FranchiseSeason",
    "FranchiseSeasonRoster",
    "HistoricalAuctionEvent",
    "ImportRun",
    "Player",
    "PlayerAuctionRecord",
    "PlayerIdentityFlag",
    "PlayerRelease",
    "PlayerSeasonStat",
    "PlayerSourceKey",
    "PublishedFigure",
    "Season",
    "SourceConflict",
    "User",
]
