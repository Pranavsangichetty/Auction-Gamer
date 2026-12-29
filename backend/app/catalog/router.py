"""Read-only catalogue API under /api/v1.

Every endpoint requires an authenticated user: the dataset is derived from BCCI material
whose terms restrict redistribution, so it is not served anonymously. The data-quality
endpoint additionally requires the admin role. There is no HTTP import endpoint; imports
run only through the server-side operator CLI.
"""

import uuid
from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.auth.dependencies import CurrentPrincipal, DbSession, Principal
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
    Season,
)
from app.catalog.schemas import (
    AuctionOverviewOut,
    AuctionRecordOut,
    AuctionResultOut,
    ConflictOut,
    FigureOut,
    FranchiseDetailOut,
    FranchiseOut,
    FranchiseSeasonOut,
    Page,
    PlayerDetailOut,
    PlayerStatOut,
    PlayerStatsResponse,
    PlayerSummary,
    ReleaseHistoryOut,
    ReleaseOut,
    RosterEntryOut,
    RosterHistoryOut,
    SeasonOut,
    SourceRef,
)
from app.core.errors import AppError
from app.provenance.models import DataSource, ImportRun, PublishedFigure, SourceConflict
from app.seasons.router import registry_entry

router = APIRouter(tags=["catalog"])

PageNumber = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(ge=1, le=100)]
SeasonYear = Annotated[int, Query(ge=2008, le=2100)]


class Role(StrEnum):
    BATTER = "BATTER"
    BOWLER = "BOWLER"
    ALL_ROUNDER = "ALL_ROUNDER"
    WICKETKEEPER = "WICKETKEEPER"


class Capped(StrEnum):
    CAPPED = "CAPPED"
    UNCAPPED = "UNCAPPED"
    ASSOCIATE = "ASSOCIATE"


class Outcome(StrEnum):
    SOLD = "SOLD"
    UNSOLD = "UNSOLD"


class Acquisition(StrEnum):
    RETAINED = "RETAINED"
    TRADE = "TRADE"
    AUCTION = "AUCTION"


class Pool(StrEnum):
    ALL = "all"
    AUCTION = "auction"
    SQUAD = "squad"
    RELEASED = "released"


class Sort(StrEnum):
    NAME = "name"
    PRICE_DESC = "price_desc"
    RESERVE_DESC = "reserve_desc"


def require_admin(principal: CurrentPrincipal) -> Principal:
    if principal.user.role != "admin":
        raise AppError("FORBIDDEN", "Administrator access required", 403)
    return principal


def _not_found(what: str) -> AppError:
    return AppError("NOT_FOUND", f"{what} not found", 404)


def _season_or_404(db: Session, year: int) -> Season:
    season = db.get(Season, year)
    if season is None:
        raise _not_found("Season")
    return season


def _franchise_or_404(db: Session, code: str) -> Franchise:
    franchise = db.scalar(select(Franchise).where(Franchise.code == code.upper()))
    if franchise is None:
        raise _not_found("Franchise")
    return franchise


def _source(src: DataSource) -> SourceRef:
    return SourceRef.model_validate(src)


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _franchise_seasons(db: Session, year: int, franchise_id: uuid.UUID | None = None):
    spend = (
        select(
            PlayerAuctionRecord.buyer_franchise_id.label("fid"),
            func.coalesce(func.sum(PlayerAuctionRecord.final_price_paise), 0).label("spend"),
            func.count().label("bought"),
        )
        .join(HistoricalAuctionEvent, HistoricalAuctionEvent.id == PlayerAuctionRecord.event_id)
        .where(HistoricalAuctionEvent.season_year == year, PlayerAuctionRecord.outcome == "SOLD")
        .group_by(PlayerAuctionRecord.buyer_franchise_id)
        .subquery()
    )
    stmt = (
        select(FranchiseSeason, Franchise, DataSource, spend.c.spend, spend.c.bought)
        .join(Franchise, Franchise.id == FranchiseSeason.franchise_id)
        .join(DataSource, DataSource.id == FranchiseSeason.source_id)
        .outerjoin(spend, spend.c.fid == Franchise.id)
        .where(FranchiseSeason.season_year == year)
        .order_by(Franchise.code)
    )
    if franchise_id is not None:
        stmt = stmt.where(FranchiseSeason.franchise_id == franchise_id)
    out = []
    for fs, fr, src, spent, bought in db.execute(stmt):
        out.append(
            FranchiseSeasonOut(
                franchise=FranchiseOut.model_validate(fr),
                season_year=fs.season_year,
                retained_player_count=fs.retained_player_count,
                retained_overseas_count=fs.retained_overseas_count,
                retained_spend_paise=fs.retained_spend_paise,
                remaining_purse_paise=fs.remaining_purse_paise,
                total_purse_paise=fs.total_purse_paise,
                available_slots=fs.available_slots,
                available_overseas_slots=fs.available_overseas_slots,
                post_auction_purse_paise=fs.post_auction_purse_paise,
                post_auction_squad_size=fs.post_auction_squad_size,
                post_auction_overseas_count=fs.post_auction_overseas_count,
                auction_spend_paise=int(spent or 0),
                players_bought=int(bought or 0),
                verification_status=fs.verification_status,
                notes=fs.notes,
                source=_source(src),
            )
        )
    return out


def _season_player_query(year: int):
    roster = (
        select(
            FranchiseSeasonRoster.player_id.label("pid"),
            Franchise.code.label("fcode"),
            FranchiseSeasonRoster.acquisition_type.label("acq"),
        )
        .join(Franchise, Franchise.id == FranchiseSeasonRoster.franchise_id)
        .where(
            FranchiseSeasonRoster.season_year == year, FranchiseSeasonRoster.effective_to.is_(None)
        )
        .subquery()
    )
    rec = (
        select(
            PlayerAuctionRecord.player_id.label("pid"),
            PlayerAuctionRecord.outcome.label("outcome"),
            PlayerAuctionRecord.capped_status.label("capped"),
            PlayerAuctionRecord.reserve_price_paise.label("reserve"),
            PlayerAuctionRecord.final_price_paise.label("final"),
        )
        .join(HistoricalAuctionEvent, HistoricalAuctionEvent.id == PlayerAuctionRecord.event_id)
        .where(HistoricalAuctionEvent.season_year == year)
        .subquery()
    )
    released = (
        select(PlayerRelease.player_id.label("pid"))
        .where(PlayerRelease.season_year == year)
        .distinct()
        .subquery()
    )
    base = (
        select(
            Player,
            roster.c.fcode,
            roster.c.acq,
            rec.c.outcome,
            rec.c.capped,
            rec.c.reserve,
            rec.c.final,
        )
        .outerjoin(roster, roster.c.pid == Player.id)
        .outerjoin(rec, rec.c.pid == Player.id)
        .outerjoin(released, released.c.pid == Player.id)
        .where(or_(roster.c.pid.is_not(None), rec.c.pid.is_not(None), released.c.pid.is_not(None)))
    )
    return base, roster, rec, released


def _summary(row) -> PlayerSummary:
    p, fcode, acq, outcome, capped, reserve, final = row
    return PlayerSummary(
        id=p.id,
        full_name=p.full_name,
        country=p.country,
        is_overseas=p.is_overseas,
        primary_role=p.primary_role,
        is_wicketkeeper=p.is_wicketkeeper,
        capped_status=capped,
        franchise_code=fcode,
        acquisition_type=acq,
        auction_outcome=outcome,
        reserve_price_paise=reserve,
        final_price_paise=final,
        verification_status=p.verification_status,
    )


def _paginate(db: Session, stmt: Select, page: int, page_size: int) -> tuple[list, int]:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    rows = db.execute(stmt.limit(page_size).offset((page - 1) * page_size)).all()
    return rows, total


# Franchises ---------------------------------------------------------------------------


@router.get("/franchises", response_model=list[FranchiseOut])
def list_franchises(_: CurrentPrincipal, db: DbSession, active: bool | None = None):
    stmt = select(Franchise).order_by(Franchise.code)
    if active is not None:
        stmt = stmt.where(Franchise.is_active.is_(active))
    return [FranchiseOut.model_validate(f) for f in db.scalars(stmt)]


@router.get("/franchises/{code}", response_model=FranchiseDetailOut)
def franchise_detail(
    code: str,
    _: CurrentPrincipal,
    db: DbSession,
    season: SeasonYear | None = None,
):
    if not (2 <= len(code) <= 5 and code.isalpha()):
        raise _not_found("Franchise")
    franchise = _franchise_or_404(db, code)
    seasons = _seasons_with_data(db)
    year = season or (seasons[0] if seasons else None)
    roster, releases = [], []
    if year is not None:
        base, _roster, _rec, _rel = _season_player_query(year)
        rows = db.execute(
            base.add_columns(FranchiseSeasonRoster)
            .join(
                FranchiseSeasonRoster,
                and_(
                    FranchiseSeasonRoster.player_id == Player.id,
                    FranchiseSeasonRoster.season_year == year,
                    FranchiseSeasonRoster.franchise_id == franchise.id,
                ),
            )
            .order_by(
                case((FranchiseSeasonRoster.acquisition_type == "AUCTION", 1), else_=0),
                FranchiseSeasonRoster.contract_amount_paise.desc().nulls_last(),
                Player.full_name,
            )
        ).all()
        for row in rows:
            entry = row[-1]
            roster.append(
                RosterEntryOut(
                    player=_summary(row[:-1]),
                    acquisition_type=entry.acquisition_type,
                    contract_amount_paise=entry.contract_amount_paise,
                    is_overseas=entry.is_overseas,
                    effective_from=entry.effective_from,
                    verification_status=entry.verification_status,
                )
            )
        for rel, player in db.execute(
            select(PlayerRelease, Player)
            .join(Player, Player.id == PlayerRelease.player_id)
            .where(PlayerRelease.franchise_id == franchise.id, PlayerRelease.season_year == year)
            .order_by(PlayerRelease.previous_contract_paise.desc().nulls_last(), Player.full_name)
        ):
            releases.append(
                ReleaseOut(
                    player_id=player.id,
                    full_name=player.full_name,
                    is_overseas=rel.is_overseas,
                    previous_contract_paise=rel.previous_contract_paise,
                    verification_status=rel.verification_status,
                )
            )
    return FranchiseDetailOut(
        franchise=FranchiseOut.model_validate(franchise),
        seasons=[s for y in seasons for s in _franchise_seasons(db, y, franchise.id)],
        roster=roster,
        releases=releases,
        season_year=year,
    )


# Seasons -------------------------------------------------------------------------------


@router.get("/seasons", response_model=list[SeasonOut])
def list_seasons(_: CurrentPrincipal, db: DbSession):
    out = []
    for s in db.scalars(select(Season).order_by(Season.year.desc())):
        count = db.scalar(select(func.count()).where(FranchiseSeason.season_year == s.year)) or 0
        has_auction = db.scalar(
            select(func.count()).where(HistoricalAuctionEvent.season_year == s.year)
        )
        out.append(
            SeasonOut(
                franchise_count=count,
                has_auction=bool(has_auction),
                **registry_entry(db, s),
            )
        )
    return out


@router.get("/seasons/{year}/franchises", response_model=list[FranchiseSeasonOut])
def season_franchises(year: int, _: CurrentPrincipal, db: DbSession):
    _season_or_404(db, year)
    return _franchise_seasons(db, year)


# Players -------------------------------------------------------------------------------


def _player_page(
    db: Session,
    year: int,
    page: int,
    page_size: int,
    q: str | None,
    role: Role | None,
    overseas: bool | None,
    capped: Capped | None,
    franchise: str | None,
    outcome: Outcome | None,
    acquisition: Acquisition | None,
    pool: Pool,
    sort: Sort,
) -> Page[PlayerSummary]:
    _season_or_404(db, year)
    stmt, roster, rec, released = _season_player_query(year)
    if q:
        term = q.strip()[:100]
        stmt = stmt.where(
            or_(
                Player.full_name.ilike(_like(term), escape="\\"),
                Player.normalized_name.ilike(_like(term.lower()), escape="\\"),
            )
        )
    if role:
        stmt = stmt.where(Player.primary_role == role.value)
    if overseas is not None:
        stmt = stmt.where(Player.is_overseas.is_(overseas))
    if capped:
        stmt = stmt.where(rec.c.capped == capped.value)
    if franchise:
        stmt = stmt.where(roster.c.fcode == franchise.upper())
    if outcome:
        stmt = stmt.where(rec.c.outcome == outcome.value)
    if acquisition:
        stmt = stmt.where(roster.c.acq == acquisition.value)
    if pool == Pool.AUCTION:
        stmt = stmt.where(rec.c.pid.is_not(None))
    elif pool == Pool.SQUAD:
        stmt = stmt.where(roster.c.pid.is_not(None))
    elif pool == Pool.RELEASED:
        stmt = stmt.where(released.c.pid.is_not(None))
    if sort == Sort.PRICE_DESC:
        stmt = stmt.order_by(rec.c.final.desc().nulls_last(), Player.full_name, Player.id)
    elif sort == Sort.RESERVE_DESC:
        stmt = stmt.order_by(rec.c.reserve.desc().nulls_last(), Player.full_name, Player.id)
    else:
        stmt = stmt.order_by(Player.full_name, Player.id)
    rows, total = _paginate(db, stmt, page, page_size)
    return Page(items=[_summary(r) for r in rows], total=total, page=page, page_size=page_size)


def _seasons_with_data(db: Session) -> list[int]:
    """Seasons with imported franchise records, newest first.

    The registry also holds seasons with no data (2027, for example), so the newest registry
    row is not a safe default for catalogue pages.
    """
    return list(
        db.scalars(
            select(FranchiseSeason.season_year)
            .distinct()
            .order_by(FranchiseSeason.season_year.desc())
        )
    )


def _latest_season(db: Session) -> int:
    seasons = _seasons_with_data(db)
    if not seasons:
        raise _not_found("Season")
    return seasons[0]


@router.get("/players", response_model=Page[PlayerSummary])
def list_players(
    _: CurrentPrincipal,
    db: DbSession,
    season: SeasonYear | None = None,
    page: PageNumber = 1,
    page_size: PageSize = 25,
    q: Annotated[str | None, Query(max_length=100)] = None,
    role: Role | None = None,
    overseas: bool | None = None,
    capped: Capped | None = None,
    franchise: Annotated[str | None, Query(pattern="^[A-Za-z]{2,5}$")] = None,
    outcome: Outcome | None = None,
    acquisition: Acquisition | None = None,
    pool: Pool = Pool.ALL,
    sort: Sort = Sort.NAME,
):
    year = season or _latest_season(db)
    return _player_page(
        db,
        year,
        page,
        page_size,
        q,
        role,
        overseas,
        capped,
        franchise,
        outcome,
        acquisition,
        pool,
        sort,
    )


@router.get("/seasons/{year}/players", response_model=Page[PlayerSummary])
def season_players(
    year: int,
    _: CurrentPrincipal,
    db: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 25,
    q: Annotated[str | None, Query(max_length=100)] = None,
    role: Role | None = None,
    overseas: bool | None = None,
    capped: Capped | None = None,
    franchise: Annotated[str | None, Query(pattern="^[A-Za-z]{2,5}$")] = None,
    outcome: Outcome | None = None,
    acquisition: Acquisition | None = None,
    pool: Pool = Pool.ALL,
    sort: Sort = Sort.NAME,
):
    return _player_page(
        db,
        year,
        page,
        page_size,
        q,
        role,
        overseas,
        capped,
        franchise,
        outcome,
        acquisition,
        pool,
        sort,
    )


def _player_or_404(db: Session, player_id: uuid.UUID) -> Player:
    player = db.get(Player, player_id)
    if player is None:
        raise _not_found("Player")
    return player


DETAIL_FIELDS = (
    "country",
    "is_overseas",
    "date_of_birth",
    "batting_style",
    "bowling_style",
    "primary_role",
    "is_wicketkeeper",
)


@router.get("/players/{player_id}", response_model=PlayerDetailOut)
def player_detail(player_id: uuid.UUID, _: CurrentPrincipal, db: DbSession):
    p = _player_or_404(db, player_id)
    buyer = aliased(Franchise)
    records = [
        AuctionRecordOut(
            season_year=ev.season_year,
            event_code=ev.code,
            auction_type=ev.auction_type,
            list_sr_no=r.list_sr_no,
            set_code=r.set_code,
            reserve_price_paise=r.reserve_price_paise,
            capped_status=r.capped_status,
            previous_team_code=r.previous_team_code,
            outcome=r.outcome,
            buyer_franchise_code=code,
            final_price_paise=r.final_price_paise,
            outcome_basis=r.outcome_basis,
            verification_status=r.verification_status,
        )
        for r, ev, code in db.execute(
            select(PlayerAuctionRecord, HistoricalAuctionEvent, buyer.code)
            .join(HistoricalAuctionEvent, HistoricalAuctionEvent.id == PlayerAuctionRecord.event_id)
            .outerjoin(buyer, buyer.id == PlayerAuctionRecord.buyer_franchise_id)
            .where(PlayerAuctionRecord.player_id == p.id)
            .order_by(HistoricalAuctionEvent.held_on.desc())
        )
    ]
    rosters = [
        RosterHistoryOut(
            season_year=r.season_year,
            franchise_code=code,
            acquisition_type=r.acquisition_type,
            contract_amount_paise=r.contract_amount_paise,
            effective_from=r.effective_from,
            verification_status=r.verification_status,
        )
        for r, code in db.execute(
            select(FranchiseSeasonRoster, Franchise.code)
            .join(Franchise, Franchise.id == FranchiseSeasonRoster.franchise_id)
            .where(FranchiseSeasonRoster.player_id == p.id)
            .order_by(FranchiseSeasonRoster.season_year.desc())
        )
    ]
    releases = [
        ReleaseHistoryOut(
            season_year=r.season_year,
            franchise_code=code,
            previous_contract_paise=r.previous_contract_paise,
        )
        for r, code in db.execute(
            select(PlayerRelease, Franchise.code)
            .join(Franchise, Franchise.id == PlayerRelease.franchise_id)
            .where(PlayerRelease.player_id == p.id)
        )
    ]
    keys = [f"{r.season_year}:list:{r.list_sr_no}" for r in records if r.list_sr_no]
    conflicts = (
        [
            ConflictOut.model_validate(c)
            for c in db.scalars(
                select(SourceConflict)
                .where(SourceConflict.entity_key.in_(keys))
                .order_by(SourceConflict.field)
            )
        ]
        if keys
        else []
    )
    other = aliased(Player)
    dupes = [
        {
            "player_id": str(o.id),
            "full_name": o.full_name,
            "reason": f.reason,
            "similarity": f.similarity,
            "status": f.status,
        }
        for f, o in db.execute(
            select(PlayerIdentityFlag, other).join(
                other,
                or_(
                    and_(
                        PlayerIdentityFlag.player_id == p.id,
                        other.id == PlayerIdentityFlag.candidate_player_id,
                    ),
                    and_(
                        PlayerIdentityFlag.candidate_player_id == p.id,
                        other.id == PlayerIdentityFlag.player_id,
                    ),
                ),
            )
        )
    ]
    return PlayerDetailOut(
        id=p.id,
        full_name=p.full_name,
        first_name=p.first_name,
        surname=p.surname,
        country=p.country,
        is_overseas=p.is_overseas,
        date_of_birth=p.date_of_birth,
        batting_style=p.batting_style,
        bowling_style=p.bowling_style,
        primary_role=p.primary_role,
        secondary_role=p.secondary_role,
        is_wicketkeeper=p.is_wicketkeeper,
        state_association=p.state_association,
        ipl_profile_url=(
            f"https://www.iplt20.com/players/{p.ipl_profile_uuid}" if p.ipl_profile_uuid else None
        ),
        profile_image_url=p.profile_image_url,
        verification_status=p.verification_status,
        missing_fields=[f for f in DETAIL_FIELDS if getattr(p, f) is None],
        auction_records=records,
        rosters=rosters,
        releases=releases,
        conflicts=conflicts,
        possible_duplicates=dupes,
    )


@router.get("/players/{player_id}/statistics", response_model=PlayerStatsResponse)
def player_statistics(player_id: uuid.UUID, _: CurrentPrincipal, db: DbSession):
    _player_or_404(db, player_id)
    rows = db.scalars(
        select(PlayerSeasonStat)
        .where(PlayerSeasonStat.player_id == player_id)
        .order_by(PlayerSeasonStat.season_year.desc())
    ).all()
    return PlayerStatsResponse(
        player_id=player_id,
        items=[PlayerStatOut.model_validate(r) for r in rows],
        status="available" if rows else "missing",
        note=(
            "Season statistics are shown only from verified sources."
            if rows
            else "No verified season statistics have been imported yet. Values are missing, "
            "not zero."
        ),
    )


# Auction history ------------------------------------------------------------------------


def _event_or_404(db: Session, year: int) -> HistoricalAuctionEvent:
    event = db.scalar(
        select(HistoricalAuctionEvent)
        .where(HistoricalAuctionEvent.season_year == year)
        .order_by(HistoricalAuctionEvent.held_on.desc())
    )
    if event is None:
        raise _not_found("Auction")
    return event


@router.get("/seasons/{year}/auction/overview", response_model=AuctionOverviewOut)
def auction_overview(year: int, _: CurrentPrincipal, db: DbSession):
    _season_or_404(db, year)
    event = _event_or_404(db, year)
    records = PlayerAuctionRecord
    agg = db.execute(
        select(
            func.count().label("registered"),
            func.count().filter(records.outcome == "SOLD").label("sold"),
            func.count().filter(records.outcome == "UNSOLD").label("unsold"),
            func.coalesce(func.sum(records.final_price_paise), 0).label("spend"),
            func.count()
            .filter(and_(records.outcome == "SOLD", Player.is_overseas.is_(True)))
            .label("os_sold"),
            func.count().filter(Player.is_overseas.is_(True)).label("os_registered"),
            func.count()
            .filter(and_(records.outcome == "SOLD", records.capped_status == "UNCAPPED"))
            .label("uncapped_sold"),
        )
        .join(Player, Player.id == records.player_id)
        .where(records.event_id == event.id)
    ).one()
    computed = {
        "registered_players": agg.registered,
        "registered_overseas": agg.os_registered,
        "registered_indian": agg.registered - agg.os_registered,
        "players_sold": agg.sold,
        "players_unsold": agg.unsold,
        "overseas_sold": agg.os_sold,
        "uncapped_sold": agg.uncapped_sold,
        "total_spend_paise": int(agg.spend),
    }
    figures = [
        FigureOut(
            scope=f.scope,
            metric=f.metric,
            value=f.value,
            unit=f.unit,
            source_code=code,
            source_text=f.source_text,
        )
        for f, code in db.execute(
            select(PublishedFigure, DataSource.code)
            .join(DataSource, DataSource.id == PublishedFigure.source_id)
            .where(PublishedFigure.season_year == year)
            .order_by(PublishedFigure.scope, PublishedFigure.metric)
        )
    ]
    base, _r, rec, _rel = _season_player_query(year)
    top = db.execute(
        base.where(rec.c.outcome == "SOLD").order_by(rec.c.final.desc(), Player.full_name).limit(10)
    ).all()
    conflicts = db.scalars(
        select(SourceConflict)
        .where(SourceConflict.season_year == year, SourceConflict.entity_type != "player")
        .order_by(SourceConflict.status, SourceConflict.entity_type, SourceConflict.entity_key)
    )
    # Only the sources this season's own facts cite; other seasons' documents are not listed.
    used = (
        select(PlayerAuctionRecord.registration_source_id.label("sid"))
        .where(PlayerAuctionRecord.event_id == event.id)
        .union(
            select(PlayerAuctionRecord.outcome_source_id).where(
                PlayerAuctionRecord.event_id == event.id
            ),
            select(PublishedFigure.source_id).where(PublishedFigure.season_year == year),
            select(FranchiseSeason.source_id).where(FranchiseSeason.season_year == year),
            select(FranchiseSeason.post_auction_source_id).where(
                FranchiseSeason.season_year == year
            ),
            select(FranchiseSeasonRoster.source_id).where(
                FranchiseSeasonRoster.season_year == year
            ),
            select(PlayerRelease.source_id).where(PlayerRelease.season_year == year),
            select(HistoricalAuctionEvent.source_id).where(HistoricalAuctionEvent.id == event.id),
            select(Franchise.source_id),
        )
        .subquery()
    )
    sources = db.scalars(
        select(DataSource)
        .where(DataSource.id.in_(select(used.c.sid)))
        .order_by(DataSource.published_on.nulls_last(), DataSource.code)
    )
    return AuctionOverviewOut(
        season_year=year,
        event_code=event.code,
        auction_type=event.auction_type,
        held_on=event.held_on,
        venue=event.venue,
        computed=computed,
        published=figures,
        franchises=_franchise_seasons(db, year),
        top_buys=[_summary(r) for r in top],
        conflicts=[ConflictOut.model_validate(c) for c in conflicts],
        sources=[_source(s) for s in sources],
    )


@router.get("/seasons/{year}/auction/results", response_model=Page[AuctionResultOut])
def auction_results(
    year: int,
    _: CurrentPrincipal,
    db: DbSession,
    page: PageNumber = 1,
    page_size: PageSize = 25,
    outcome: Outcome | None = None,
    franchise: Annotated[str | None, Query(pattern="^[A-Za-z]{2,5}$")] = None,
    overseas: bool | None = None,
    role: Role | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
):
    _season_or_404(db, year)
    event = _event_or_404(db, year)
    buyer = aliased(Franchise)
    stmt = (
        select(PlayerAuctionRecord, Player, buyer.code)
        .join(Player, Player.id == PlayerAuctionRecord.player_id)
        .outerjoin(buyer, buyer.id == PlayerAuctionRecord.buyer_franchise_id)
        .where(PlayerAuctionRecord.event_id == event.id)
    )
    if outcome:
        stmt = stmt.where(PlayerAuctionRecord.outcome == outcome.value)
    if franchise:
        stmt = stmt.where(buyer.code == franchise.upper())
    if overseas is not None:
        stmt = stmt.where(Player.is_overseas.is_(overseas))
    if role:
        stmt = stmt.where(Player.primary_role == role.value)
    if q:
        stmt = stmt.where(Player.full_name.ilike(_like(q.strip()[:100]), escape="\\"))
    stmt = stmt.order_by(
        PlayerAuctionRecord.final_price_paise.desc().nulls_last(),
        PlayerAuctionRecord.list_sr_no,
    )
    rows, total = _paginate(db, stmt, page, page_size)
    items = []
    for rec, p, code in rows:
        summary = PlayerSummary(
            id=p.id,
            full_name=p.full_name,
            country=p.country,
            is_overseas=p.is_overseas,
            primary_role=p.primary_role,
            is_wicketkeeper=p.is_wicketkeeper,
            capped_status=rec.capped_status,
            franchise_code=code,
            acquisition_type=None,
            auction_outcome=rec.outcome,
            reserve_price_paise=rec.reserve_price_paise,
            final_price_paise=rec.final_price_paise,
            verification_status=p.verification_status,
        )
        items.append(
            AuctionResultOut(
                player=summary,
                list_sr_no=rec.list_sr_no,
                set_code=rec.set_code,
                outcome=rec.outcome,
                buyer_franchise_code=code,
                reserve_price_paise=rec.reserve_price_paise,
                final_price_paise=rec.final_price_paise,
                verification_status=rec.verification_status,
            )
        )
    return Page(items=items, total=total, page=page, page_size=page_size)


# Administration --------------------------------------------------------------------------


@router.get("/admin/data-quality")
def data_quality(
    _: Annotated[Principal, Depends(require_admin)],
    db: DbSession,
    season: SeasonYear | None = None,
):
    """All seasons by default; ?season= narrows conflicts to one season."""
    a, b = aliased(Player), aliased(Player)
    conflict_stmt = select(SourceConflict).order_by(
        SourceConflict.season_year.desc(), SourceConflict.status, SourceConflict.entity_key
    )
    if season is not None:
        conflict_stmt = conflict_stmt.where(SourceConflict.season_year == season)
    return {
        "conflicts": [
            ConflictOut.model_validate(c).model_dump() for c in db.scalars(conflict_stmt)
        ],
        "identity_flags": [
            {
                "player": pa.full_name,
                "player_id": str(pa.id),
                "candidate": pb.full_name,
                "candidate_id": str(pb.id),
                "reason": f.reason,
                "similarity": f.similarity,
                "status": f.status,
            }
            for f, pa, pb in db.execute(
                select(PlayerIdentityFlag, a, b)
                .join(a, a.id == PlayerIdentityFlag.player_id)
                .join(b, b.id == PlayerIdentityFlag.candidate_player_id)
                .order_by(PlayerIdentityFlag.similarity.desc())
            )
        ],
        "import_runs": [
            {
                "status": r.status,
                "dry_run": r.dry_run,
                "manifest_sha256": r.manifest_sha256,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "errors": r.errors,
            }
            for r in db.scalars(select(ImportRun).order_by(ImportRun.started_at.desc()).limit(20))
        ],
    }
