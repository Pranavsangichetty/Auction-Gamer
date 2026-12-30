"""Import every model module so Base.metadata is complete for Alembic and tests."""

from app.auctions.models import (
    Auction,
    AuctionBid,
    AuctionBidRejection,
    AuctionEvent,
    AuctionFranchiseBalance,
    AuctionLot,
    AuctionParticipant,
    AuctionResult,
    AuctionRuleset,
    AuctionSquadEntry,
    WsTicketUse,
)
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
from app.cfai.models import CfaiDecision
from app.db.base import Base
from app.provenance.models import (
    DatasetVersion,
    DataSource,
    ImportRun,
    PublishedFigure,
    SourceConflict,
)
from app.simulation.models import SimulationBatch, SimulationBenchmarkReport, SimulationRun
from app.tournaments.models import Tournament, TournamentFixture, TournamentFranchise
from app.users.models import User

__all__ = [
    "Auction",
    "AuctionBid",
    "AuctionBidRejection",
    "AuctionEvent",
    "AuctionFranchiseBalance",
    "AuctionLot",
    "AuctionParticipant",
    "AuctionResult",
    "AuctionRuleset",
    "AuctionSquadEntry",
    "WsTicketUse",
    "AuthSession",
    "CfaiDecision",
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
    "SimulationBatch",
    "SimulationBenchmarkReport",
    "SimulationRun",
    "SourceConflict",
    "Tournament",
    "TournamentFixture",
    "TournamentFranchise",
    "User",
]
