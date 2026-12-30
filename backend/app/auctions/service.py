"""Auction lifecycle service: the only code that mutates auction state.

Every mutating function locks the auction row (SELECT ... FOR UPDATE) first, so all writes to
one auction are serialised by PostgreSQL. Each function performs one transaction: it validates,
writes state plus an ordered event, and the caller commits. Routers never touch rows directly.
"""

import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auctions import lifecycle
from app.auctions.bidding import BidContext, BidRejected, max_affordable_bid, validate_bid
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
)
from app.auctions.rules import (
    DEFAULT_SEASON,
    PRESET_SEASONS,
    RULESETS,
    SIMULATION_PRESETS,
    EffectiveRules,
    Ruleset,
    build_effective_rules,
    historically_eligible,
    next_bid_amount,
    resolve_ruleset,
    ruleset_verification,
)
from app.catalog.models import (
    Franchise,
    FranchiseSeason,
    FranchiseSeasonRoster,
    HistoricalAuctionEvent,
    Player,
    PlayerAuctionRecord,
    Season,
)
from app.core.errors import AppError
from app.seasons import eligibility
from app.users.models import User

SEATS = 10

# Human seat limits per declared room mode. Every mode has exactly ten franchise seats; the
# rest are AI. Auctions created without a mode (Phase 3 clients) keep their old behaviour and
# get a mode derived from their seats at lock.
ROOM_LIMITS: dict[str, tuple[int, int]] = {
    "SOLO": (1, 1),
    "HYBRID": (2, SEATS - 1),
    "MULTIPLAYER": (SEATS, SEATS),
}


# Helpers ----------------------------------------------------------------------------------


def _not_found() -> AppError:
    return AppError("NOT_FOUND", "Auction not found", 404)


def lock_auction(db: Session, auction_id: uuid.UUID) -> Auction:
    auction = db.scalar(select(Auction).where(Auction.id == auction_id).with_for_update())
    if auction is None:
        raise _not_found()
    return auction


def ruleset_for(auction: Auction, db: Session) -> Ruleset:
    row = db.get(AuctionRuleset, auction.ruleset_id)
    return RULESETS[(row.code, row.version)]


def rules_of(auction: Auction) -> EffectiveRules:
    return EffectiveRules.from_json(auction.effective_rules)


def emit(db: Session, auction: Auction, event_type: str, payload: dict, now: datetime) -> int:
    auction.event_sequence += 1
    auction.version += 1
    db.add(
        AuctionEvent(
            auction_id=auction.id,
            sequence=auction.event_sequence,
            event_type=event_type,
            payload=payload,
            created_at=now,
        )
    )
    return auction.event_sequence


def transition(auction: Auction, target: str) -> None:
    lifecycle.require_transition(auction.status, target)
    auction.status = target


def is_admin(user: User) -> bool:
    return user.role == "admin"


def require_host(auction: Auction, user: User) -> None:
    if auction.host_user_id != user.id and not is_admin(user):
        raise AppError("FORBIDDEN", "Only the auction host can do this", 403)


def participant_for_user(
    db: Session, auction_id: uuid.UUID, user_id: uuid.UUID
) -> AuctionParticipant | None:
    return db.scalar(
        select(AuctionParticipant).where(
            AuctionParticipant.auction_id == auction_id, AuctionParticipant.user_id == user_id
        )
    )


def require_member(db: Session, auction: Auction, user: User) -> AuctionParticipant | None:
    """Host, admin or seated participant. Others get 404 so auction ids cannot be probed."""
    participant = participant_for_user(db, auction.id, user.id)
    if participant is None and auction.host_user_id != user.id and not is_admin(user):
        raise _not_found()
    return participant


def ensure_ruleset_row(db: Session, ruleset: Ruleset) -> AuctionRuleset:
    sha = ruleset.sha256()
    row = db.scalar(select(AuctionRuleset).where(AuctionRuleset.sha256 == sha))
    if row is None:
        row = AuctionRuleset(
            code=ruleset.code,
            version=ruleset.version,
            season_year=ruleset.season,
            title=ruleset.title,
            definition=ruleset.as_json(),
            sha256=sha,
            verification_status=ruleset_verification(ruleset),
            historical_eligible=historically_eligible(ruleset),
        )
        db.add(row)
        db.flush()
    return row


def _franchise_by_code(db: Session, code: str) -> Franchise:
    franchise = db.scalar(select(Franchise).where(Franchise.code == code.upper()))
    if franchise is None:
        raise AppError("UNKNOWN_FRANCHISE", f"Unknown franchise '{code}'", 422)
    return franchise


def _effective(
    ruleset: Ruleset, rule_mode: str, preset: str | None, overrides: dict
) -> EffectiveRules:
    merged: dict = {}
    if preset is not None:
        if preset not in SIMULATION_PRESETS:
            raise AppError("UNKNOWN_PRESET", f"Unknown assumption preset '{preset}'", 422)
        if ruleset.season not in PRESET_SEASONS[preset]:
            raise AppError(
                "PRESET_SEASON_MISMATCH",
                f"Preset '{preset}' was not written for IPL {ruleset.season}",
                422,
            )
        merged.update(SIMULATION_PRESETS[preset])
    merged.update(overrides)
    if rule_mode == "HISTORICAL" and merged:
        raise AppError("RULES_UNVERIFIED", "Historical mode cannot use simulation assumptions", 422)
    rules = build_effective_rules(ruleset, merged)
    if rule_mode == "HISTORICAL":
        unverified = rules.unverified_essential(ruleset)
        if unverified:
            raise AppError(
                "RULES_UNVERIFIED",
                "A historically accurate auction needs every essential rule officially "
                f"confirmed. Unconfirmed: {', '.join(unverified)}",
                422,
            )
    return rules


def _require_historical_data(db: Session, year: int) -> None:
    """Historical mode also needs source-backed season data, never just verified rules."""
    season = db.get(Season, year)
    blockers = eligibility.historical_data_blockers(season, eligibility.season_data(db, year))
    if blockers:
        raise AppError(
            "HISTORICAL_DATA_UNVERIFIED",
            "Historical mode needs source-backed season data: "
            + "; ".join(b.detail for b in blockers),
            422,
        )


def _seat_payload(db: Session, p: AuctionParticipant) -> dict:
    franchise = db.get(Franchise, p.franchise_id)
    name = db.get(User, p.user_id).display_name if p.user_id else None
    return {
        "seat": p.seat_number,
        "franchise_code": franchise.code,
        "participant_type": p.participant_type,
        "display_name": name,
    }


# Creation and configuration -------------------------------------------------------------------


def create_auction(
    db: Session,
    host: User,
    name: str,
    rule_mode: str,
    preset: str | None,
    overrides: dict,
    host_franchise_code: str | None,
    now: datetime,
    season_year: int | None = None,
    ruleset_code: str | None = None,
    ruleset_version: int | None = None,
    room_mode: str | None = None,
) -> Auction:
    """Create an auction bound to exactly one season, ruleset version and historical event.

    A request without a season keeps its Phase 3 meaning: IPL 2026. A room_mode of HYBRID or
    MULTIPLAYER declares the room's seat rules up front; the host must take a seat.
    """
    if room_mode is not None and room_mode not in ROOM_LIMITS:
        raise AppError("UNKNOWN_ROOM_MODE", f"Unknown room mode {room_mode}", 422)
    if room_mode is not None and not host_franchise_code:
        raise AppError("HOST_SEAT_REQUIRED", "The host must choose a franchise for this room", 422)
    year = DEFAULT_SEASON if season_year is None else season_year
    if db.get(Season, year) is None:
        raise AppError("SEASON_NOT_FOUND", f"IPL {year} is not in the season registry", 404)
    ruleset = resolve_ruleset(year, ruleset_code, ruleset_version)
    rules = _effective(ruleset, rule_mode, preset, overrides)
    if rule_mode == "HISTORICAL":
        _require_historical_data(db, year)
    event = db.scalar(
        select(HistoricalAuctionEvent).where(HistoricalAuctionEvent.season_year == year)
    )
    if event is None:
        raise AppError(
            "SEASON_DATA_UNAVAILABLE",
            f"IPL {year} has no imported auction list, so it has no player pool. "
            "No players are invented to fill it.",
            409,
        )
    season_row = db.get(Season, year)
    data = eligibility.season_data(db, year)
    gaps = eligibility.data_blockers(season_row, data) + eligibility.unfillable_rule_blockers(
        ruleset
    )
    if gaps:
        raise AppError(
            "SEASON_DATA_INCOMPLETE",
            f"IPL {year} cannot run an auction yet: " + "; ".join(b.detail for b in gaps),
            409,
        )
    if room_mode is not None and rules.missing_essential(ruleset):
        # A declared room must be playable as created, as Solo already requires.
        raise AppError(
            "RULES_INCOMPLETE",
            "Select a simulation assumption preset or supply rule_overrides for: "
            + ", ".join(rules.missing_essential(ruleset)),
            422,
        )
    row = ensure_ruleset_row(db, ruleset)
    auction = Auction(
        name=name,
        season_year=year,
        historical_event_id=event.id,
        ruleset_id=row.id,
        rule_mode=rule_mode,
        assumption_preset=preset,
        effective_rules=rules.as_json(),
        status="CREATED",
        host_user_id=host.id,
        join_code=secrets.token_hex(4).upper(),
        event_sequence=0,
        version=0,
        current_round=1,
        mode=room_mode,
    )
    db.add(auction)
    db.flush()
    emit(
        db,
        auction,
        "auction.created",
        {
            "name": name,
            "rule_mode": rule_mode,
            "season_year": year,
            "ruleset": {"code": ruleset.code, "version": ruleset.version},
            "room_mode": room_mode,
        },
        now,
    )
    if host_franchise_code:
        _seat(db, auction, host, _franchise_by_code(db, host_franchise_code), now)
    return auction


def configure(
    db: Session,
    auction_id: uuid.UUID,
    actor: User,
    rule_mode: str,
    preset: str | None,
    overrides: dict,
    now: datetime,
) -> Auction:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    if auction.status not in lifecycle.PRE_LOCK:
        raise AppError("AUCTION_LOCKED", "Rules are frozen once the auction is locked", 409)
    rules = _effective(ruleset_for(auction, db), rule_mode, preset, overrides)
    if rule_mode == "HISTORICAL":
        _require_historical_data(db, auction.season_year)
    auction.rule_mode, auction.assumption_preset = rule_mode, preset
    auction.effective_rules = rules.as_json()
    if auction.status == "CREATED":
        transition(auction, "CONFIGURING")
    emit(
        db,
        auction,
        "auction.configured",
        {"rule_mode": rule_mode, "preset": preset, "overrides": rules.overrides},
        now,
    )
    return auction


def _in_season(db: Session, franchise_id: uuid.UUID, year: int) -> bool:
    return (
        db.scalar(
            select(FranchiseSeason.id).where(
                FranchiseSeason.franchise_id == franchise_id, FranchiseSeason.season_year == year
            )
        )
        is not None
    )


def _seat(
    db: Session, auction: Auction, user: User | None, franchise: Franchise, now: datetime
) -> AuctionParticipant:
    taken = db.scalars(
        select(AuctionParticipant).where(AuctionParticipant.auction_id == auction.id)
    ).all()
    if len(taken) >= SEATS:
        raise AppError("AUCTION_FULL", "All 10 seats are taken", 409)
    if any(p.franchise_id == franchise.id for p in taken):
        raise AppError("FRANCHISE_TAKEN", f"{franchise.code} already has a participant", 409)
    if user is not None and any(p.user_id == user.id for p in taken):
        raise AppError("ALREADY_SEATED", "You already hold a seat in this auction", 409)
    if user is None and auction.mode == "MULTIPLAYER":
        raise AppError("AI_NOT_ALLOWED", "A Multiplayer room has ten human franchises only", 409)
    if user is not None and auction.mode in ROOM_LIMITS:
        humans = sum(p.participant_type == "HUMAN" for p in taken)
        high = ROOM_LIMITS[auction.mode][1]
        if humans >= high:
            raise AppError(
                "HUMAN_SEATS_FULL",
                f"A {auction.mode.title()} room allows at most {high} humans",
                409,
            )
    if not _in_season(db, franchise.id, auction.season_year):
        raise AppError(
            "FRANCHISE_NOT_IN_SEASON",
            f"{franchise.code} has no IPL {auction.season_year} season record",
            422,
        )
    seat = min(set(range(1, SEATS + 1)) - {p.seat_number for p in taken})
    participant = AuctionParticipant(
        auction_id=auction.id,
        season_year=auction.season_year,
        seat_number=seat,
        franchise_id=franchise.id,
        participant_type="HUMAN" if user else "AI",
        user_id=user.id if user else None,
        ai_profile_code=None,
        joined_at=now,
    )
    db.add(participant)
    db.flush()
    if auction.status == "CREATED":
        transition(auction, "CONFIGURING")
    emit(db, auction, "participant.joined", _seat_payload(db, participant), now)
    return participant


def _require_not_solo(auction: Auction) -> None:
    """A Solo auction's seats are fixed at creation: one human host and nine AI franchises."""
    if auction.mode == "SOLO":
        raise AppError("SOLO_SEATS_FIXED", "Seats in a Solo auction cannot change", 409)


def room_preview(db: Session, join_code: str) -> dict:
    """What a user holding a room code may see before joining: no names and no balances.

    Only declared Hybrid and Multiplayer rooms are found this way; Solo auctions and Phase 3
    auctions are never exposed. A code shared by two open rooms is refused rather than guessed.
    """
    code = join_code.strip().upper()
    rooms = db.scalars(
        select(Auction).where(
            Auction.join_code == code, Auction.mode.in_(("HYBRID", "MULTIPLAYER"))
        )
    ).all()
    if not rooms:
        raise AppError("ROOM_NOT_FOUND", "No room matches that code", 404)
    if len(rooms) > 1:
        raise AppError("ROOM_CODE_AMBIGUOUS", "That code matches more than one room", 409)
    auction = rooms[0]
    taken = {
        fid: kind
        for fid, kind in db.execute(
            select(AuctionParticipant.franchise_id, AuctionParticipant.participant_type).where(
                AuctionParticipant.auction_id == auction.id
            )
        )
    }
    franchises = db.execute(
        select(Franchise.id, Franchise.code, Franchise.name)
        .join(FranchiseSeason, FranchiseSeason.franchise_id == Franchise.id)
        .where(Franchise.is_active.is_(True), FranchiseSeason.season_year == auction.season_year)
        .order_by(Franchise.code)
    ).all()
    humans = sum(kind == "HUMAN" for kind in taken.values())
    low, high = ROOM_LIMITS[auction.mode]
    return {
        "auction_id": str(auction.id),
        "name": auction.name,
        "season_year": auction.season_year,
        "mode": auction.mode,
        "status": auction.status,
        "rule_mode": auction.rule_mode,
        "joinable": auction.status in lifecycle.PRE_LOCK and humans < high,
        "humans": humans,
        "min_humans": low,
        "max_humans": high,
        "seats": [
            {"franchise_code": c, "franchise_name": n, "occupied_by": taken.get(fid)}
            for fid, c, n in franchises
        ],
    }


def join(
    db: Session,
    auction_id: uuid.UUID,
    user: User,
    join_code: str,
    franchise_code: str,
    now: datetime,
) -> AuctionParticipant:
    auction = lock_auction(db, auction_id)
    if not hmac.compare_digest(auction.join_code.encode(), join_code.strip().upper().encode()):
        raise _not_found()  # wrong code looks the same as a missing auction
    if auction.status not in lifecycle.PRE_LOCK:
        raise AppError("AUCTION_LOCKED", "Seats are locked", 409)
    _require_not_solo(auction)
    return _seat(db, auction, user, _franchise_by_code(db, franchise_code), now)


def host_take_seat(
    db: Session, auction_id: uuid.UUID, host: User, franchise_code: str, now: datetime
) -> AuctionParticipant:
    auction = lock_auction(db, auction_id)
    require_host(auction, host)
    if auction.status not in lifecycle.PRE_LOCK:
        raise AppError("AUCTION_LOCKED", "Seats are locked", 409)
    _require_not_solo(auction)
    return _seat(db, auction, host, _franchise_by_code(db, franchise_code), now)


def fill_with_ai(
    db: Session, auction_id: uuid.UUID, actor: User, now: datetime
) -> list[AuctionParticipant]:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    if auction.status not in lifecycle.PRE_LOCK:
        raise AppError("AUCTION_LOCKED", "Seats are locked", 409)
    if auction.mode == "MULTIPLAYER":
        raise AppError("AI_NOT_ALLOWED", "A Multiplayer room has ten human franchises only", 409)
    taken = set(
        db.scalars(
            select(AuctionParticipant.franchise_id).where(
                AuctionParticipant.auction_id == auction.id
            )
        )
    )
    if auction.mode == "HYBRID":
        humans = db.scalar(
            select(func.count()).where(
                AuctionParticipant.auction_id == auction.id,
                AuctionParticipant.participant_type == "HUMAN",
            )
        )
        low = ROOM_LIMITS["HYBRID"][0]
        if humans < low:
            # Filling now would close the room before the minimum number of humans joined.
            raise AppError("NOT_ENOUGH_HUMANS", f"A Hybrid room needs at least {low} humans", 409)
    added = []
    # Only franchises that took part in this auction's season can be seated.
    for franchise in db.scalars(
        select(Franchise)
        .join(FranchiseSeason, FranchiseSeason.franchise_id == Franchise.id)
        .where(Franchise.is_active.is_(True), FranchiseSeason.season_year == auction.season_year)
        .order_by(Franchise.code)
    ):
        if franchise.id not in taken:
            added.append(_seat(db, auction, None, franchise, now))
    return added


def remove_participant(
    db: Session, auction_id: uuid.UUID, actor: User, seat: int, now: datetime
) -> None:
    auction = lock_auction(db, auction_id)
    participant = db.scalar(
        select(AuctionParticipant).where(
            AuctionParticipant.auction_id == auction.id, AuctionParticipant.seat_number == seat
        )
    )
    if participant is None:
        raise AppError("NOT_FOUND", "Seat not found", 404)
    if participant.user_id != actor.id:
        require_host(auction, actor)
    if auction.status not in lifecycle.PRE_LOCK:
        raise AppError("AUCTION_LOCKED", "Seats cannot change after the auction locks", 409)
    _require_not_solo(auction)
    payload = _seat_payload(db, participant)
    db.delete(participant)
    db.flush()
    emit(db, auction, "participant.left", payload, now)


# Readiness, lock and start ---------------------------------------------------------------------


@dataclass
class ReadinessCheck:
    name: str
    ok: bool
    detail: str


def readiness(db: Session, auction: Auction) -> list[ReadinessCheck]:
    ruleset = ruleset_for(auction, db)
    rules = rules_of(auction)
    parts = db.scalars(
        select(AuctionParticipant).where(AuctionParticipant.auction_id == auction.id)
    ).all()
    humans = sum(p.participant_type == "HUMAN" for p in parts)
    franchise_ids = {p.franchise_id for p in parts}
    seasons = {
        fs.franchise_id: fs
        for fs in db.scalars(
            select(FranchiseSeason).where(FranchiseSeason.season_year == auction.season_year)
        )
    }
    missing_season = [
        p.seat_number
        for p in parts
        if p.franchise_id not in seasons or seasons[p.franchise_id].remaining_purse_paise is None
    ]
    lot_pool = (
        db.scalar(
            select(func.count()).where(PlayerAuctionRecord.event_id == auction.historical_event_id)
        )
        or 0
    )
    missing_rules = rules.missing_essential(ruleset)
    unverified = rules.unverified_essential(ruleset)
    checks = [
        ReadinessCheck(
            "exactly_10_participants", len(parts) == SEATS, f"{len(parts)} of {SEATS} seats filled"
        ),
        ReadinessCheck(
            "10_distinct_franchises",
            len(franchise_ids) == SEATS == len(parts),
            f"{len(franchise_ids)} distinct franchises",
        ),
        ReadinessCheck("at_least_one_human", humans >= 1, f"{humans} human participants"),
        ReadinessCheck(
            "franchise_season_records",
            not missing_season,
            "all seats have a verified purse"
            if not missing_season
            else f"seats without a season record: {missing_season}",
        ),
        ReadinessCheck(
            "player_pool_available", lot_pool > 0, f"{lot_pool} players on the auction list"
        ),
        ReadinessCheck(
            "essential_rules_configured",
            not missing_rules,
            "all set" if not missing_rules else f"missing values: {', '.join(missing_rules)}",
        ),
        ReadinessCheck(
            "rule_mode_consistent",
            auction.rule_mode == "SIMULATION" or not unverified,
            "SIMULATION: assumptions are labelled"
            if auction.rule_mode == "SIMULATION"
            else (
                "all essential rules official"
                if not unverified
                else f"unconfirmed: {', '.join(unverified)}"
            ),
        ),
    ]
    if auction.mode in ROOM_LIMITS:
        low, high = ROOM_LIMITS[auction.mode]
        ai = len(parts) - humans
        ok = low <= humans <= high and (auction.mode != "MULTIPLAYER" or ai == 0)
        checks.append(
            ReadinessCheck(
                "room_mode_seats",
                ok,
                f"{auction.mode}: {humans} humans (needs {low}"
                + (f" to {high}" if high != low else "")
                + f") and {ai} AI",
            )
        )
    return checks


def lock(db: Session, auction_id: uuid.UUID, actor: User, now: datetime) -> Auction:
    """Freeze seats and rules, then build balances, carry-over squads and lots atomically."""
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    lifecycle.require_transition(auction.status, "READY")
    if auction.mode == "HYBRID":
        # Vacant Hybrid seats are filled with AI only now, when the host locks the room.
        # This runs in the lock transaction, so a failed lock leaves no AI seats behind.
        fill_with_ai(db, auction_id, actor, now)
    failed = [c for c in readiness(db, auction) if not c.ok]
    if failed:
        raise AppError("NOT_READY", "; ".join(f"{c.name}: {c.detail}" for c in failed), 409)
    rules = rules_of(auction)

    parts = db.scalars(
        select(AuctionParticipant).where(AuctionParticipant.auction_id == auction.id)
    ).all()
    for p in parts:
        fs = db.scalar(
            select(FranchiseSeason).where(
                FranchiseSeason.franchise_id == p.franchise_id,
                FranchiseSeason.season_year == auction.season_year,
            )
        )
        roster = db.scalars(
            select(FranchiseSeasonRoster).where(
                FranchiseSeasonRoster.franchise_id == p.franchise_id,
                FranchiseSeasonRoster.season_year == auction.season_year,
                FranchiseSeasonRoster.acquisition_type.in_(("RETAINED", "TRADE")),
                FranchiseSeasonRoster.effective_to.is_(None),
            )
        ).all()
        if len(roster) != fs.retained_player_count:
            raise AppError(
                "DATA_INCONSISTENT", "Retained roster does not match the season record", 409
            )
        overseas = sum(1 for r in roster if r.is_overseas)
        if len(roster) > rules.get("squad_max") or overseas > rules.get("overseas_squad_max"):
            raise AppError("DATA_INCONSISTENT", "Carry-over squad already breaches a limit", 409)
        db.add(
            AuctionFranchiseBalance(
                auction_id=auction.id,
                season_year=auction.season_year,
                franchise_id=p.franchise_id,
                franchise_season_id=fs.id,
                total_purse_paise=fs.total_purse_paise or 0,
                retained_spend_paise=fs.retained_spend_paise or 0,
                starting_purse_paise=fs.remaining_purse_paise,
                spent_paise=0,
                remaining_purse_paise=fs.remaining_purse_paise,
                retained_count=len(roster),
                squad_count=len(roster),
                overseas_count=overseas,
            )
        )
        for r in roster:
            db.add(
                AuctionSquadEntry(
                    auction_id=auction.id,
                    franchise_id=p.franchise_id,
                    player_id=r.player_id,
                    source="CARRY_OVER",
                    price_paise=r.contract_amount_paise,
                    is_overseas=bool(r.is_overseas),
                    created_at=now,
                )
            )

    records = db.execute(
        select(PlayerAuctionRecord, Player.is_overseas)
        .join(Player, Player.id == PlayerAuctionRecord.player_id)
        .where(PlayerAuctionRecord.event_id == auction.historical_event_id)
        .order_by(PlayerAuctionRecord.list_sr_no)
    ).all()
    for number, (rec, overseas) in enumerate(records, start=1):
        if overseas is None:
            raise AppError("DATA_INCONSISTENT", "A lot player has unknown overseas status", 409)
        db.add(
            AuctionLot(
                auction_id=auction.id,
                historical_event_id=auction.historical_event_id,
                lot_number=number,
                round=1,
                player_id=rec.player_id,
                player_auction_record_id=rec.id,
                reserve_price_paise=rec.reserve_price_paise,
                is_overseas=overseas,
                status="QUEUED",
                bid_count=0,
                version=0,
            )
        )
    humans = sum(p.participant_type == "HUMAN" for p in parts)
    if auction.mode is None:  # Phase 3 auctions: derive the mode from the seats
        auction.mode = "SOLO" if humans == 1 else ("MULTIPLAYER" if humans == SEATS else "HYBRID")
    auction.locked_at = now
    transition(auction, "READY")
    emit(db, auction, "auction.locked", {"mode": auction.mode, "lots": len(records)}, now)
    return auction


def start(db: Session, auction_id: uuid.UUID, actor: User, now: datetime) -> Auction:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    transition(auction, "RUNNING")
    auction.started_at = now
    emit(db, auction, "auction.started", {}, now)
    return auction


# Lots ------------------------------------------------------------------------------------------


def _lot_payload(db: Session, lot: AuctionLot, rules: EffectiveRules) -> dict:
    player = db.get(Player, lot.player_id)
    leader = db.get(Franchise, lot.leading_franchise_id) if lot.leading_franchise_id else None
    return {
        "lot_id": str(lot.id),
        "lot_number": lot.lot_number,
        "round": lot.round,
        "player_id": str(player.id),
        "player_name": player.full_name,
        "country": player.country,
        "is_overseas": lot.is_overseas,
        "role": player.primary_role,
        "status": lot.status,
        "reserve_price_paise": lot.reserve_price_paise,
        "current_bid_paise": lot.current_bid_paise,
        "leading_franchise_code": leader.code if leader else None,
        "next_bid_paise": next_bid_amount(rules, lot.current_bid_paise, lot.reserve_price_paise)
        if rules.get("bid_increment_ladder")
        else None,
        "bid_count": lot.bid_count,
        "version": lot.version,
        "deadline_at": lot.deadline_at.isoformat() if lot.deadline_at else None,
    }


def _current_lot(db: Session, auction: Auction, lot_id: uuid.UUID | None = None) -> AuctionLot:
    if auction.current_lot_id is None or (lot_id is not None and lot_id != auction.current_lot_id):
        raise AppError("LOT_NOT_CURRENT", "That player is not the current lot", 409)
    return db.scalar(
        select(AuctionLot).where(AuctionLot.id == auction.current_lot_id).with_for_update()
    )


def present_next(
    db: Session, auction_id: uuid.UUID, actor: User, now: datetime, lot_id: uuid.UUID | None = None
) -> AuctionLot:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    lifecycle.require_transition(auction.status, "PLAYER_PRESENTED")
    query = select(AuctionLot).where(
        AuctionLot.auction_id == auction.id,
        AuctionLot.status == "QUEUED",
        AuctionLot.round == auction.current_round,
    )
    if lot_id is not None:
        query = query.where(AuctionLot.id == lot_id)
    lot = db.scalar(query.order_by(AuctionLot.lot_number).limit(1).with_for_update())
    if lot is None:
        raise AppError("NO_LOTS_REMAINING", "No queued player is available in this round", 409)
    lot.status, lot.presented_at = "PRESENTED", now
    lot.version += 1
    auction.current_lot_id = lot.id
    transition(auction, "PLAYER_PRESENTED")
    db.flush()
    emit(db, auction, "lot.presented", _lot_payload(db, lot, rules_of(auction)), now)
    return lot


def open_bidding(
    db: Session, auction_id: uuid.UUID, actor: User, lot_id: uuid.UUID, now: datetime
) -> AuctionLot:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    lot = _current_lot(db, auction, lot_id)
    transition(auction, "BIDDING_OPEN")
    rules = rules_of(auction)
    lot.status, lot.opened_at = "BIDDING", now
    lot.deadline_at = now + timedelta(seconds=rules.get("lot_open_seconds"))
    lot.version += 1
    emit(db, auction, "bidding.opened", _lot_payload(db, lot, rules), now)
    return lot


@dataclass
class BidOutcome:
    bid: AuctionBid
    replayed: bool
    lot: AuctionLot


def _reject(
    db: Session,
    auction_id: uuid.UUID,
    lot_id,
    participant_id,
    user_id,
    amount,
    key: str | None,
    exc: BidRejected,
    now: datetime,
) -> None:
    """Record a rejection in its own transaction after rolling back the attempt."""
    db.rollback()
    db.add(
        AuctionBidRejection(
            auction_id=auction_id,
            lot_id=lot_id,
            participant_id=participant_id,
            user_id=user_id,
            amount_paise=amount,
            reason_code=exc.code,
            message=exc.message,
            idempotency_key=key,
            created_at=now,
        )
    )
    try:
        db.commit()
    except Exception:  # a concurrent duplicate already logged this key
        db.rollback()


def submit_bid(
    db: Session,
    auction_id: uuid.UUID,
    user: User,
    lot_id: uuid.UUID,
    amount: int,
    expected_lot_version: int,
    idempotency_key: str,
    now: datetime,
    participant_override: AuctionParticipant | None = None,
) -> BidOutcome:
    """Validate and record one bid atomically. The caller commits on success."""
    auction = lock_auction(db, auction_id)
    participant = participant_override or participant_for_user(db, auction.id, user.id)
    if participant is None:
        raise AppError("NOT_PARTICIPANT", "You do not hold a seat in this auction", 403)

    previous = db.scalar(
        select(AuctionBid).where(
            AuctionBid.participant_id == participant.id,
            AuctionBid.idempotency_key == idempotency_key,
        )
    )
    if previous is not None:
        if previous.lot_id != lot_id or previous.amount_paise != amount:
            raise AppError("IDEMPOTENCY_KEY_REUSED", "This key was used for a different bid", 422)
        return BidOutcome(previous, True, db.get(AuctionLot, previous.lot_id))
    earlier = db.scalar(
        select(AuctionBidRejection).where(
            AuctionBidRejection.participant_id == participant.id,
            AuctionBidRejection.idempotency_key == idempotency_key,
        )
    )
    if earlier is not None:
        raise BidRejected(earlier.reason_code, earlier.message)

    lot = db.scalar(
        select(AuctionLot)
        .where(AuctionLot.id == lot_id, AuctionLot.auction_id == auction.id)
        .with_for_update()
    )
    balance = db.scalar(
        select(AuctionFranchiseBalance)
        .where(
            AuctionFranchiseBalance.auction_id == auction.id,
            AuctionFranchiseBalance.franchise_id == participant.franchise_id,
        )
        .with_for_update()
    )
    rules = rules_of(auction)
    try:
        if lot is None:
            raise BidRejected("LOT_NOT_OPEN", "Unknown lot")
        if balance is None:
            raise BidRejected("AUCTION_NOT_ACCEPTING_BIDS", "The auction has not been locked")
        validate_bid(
            rules,
            BidContext(
                auction_status=auction.status,
                current_lot_id=auction.current_lot_id,
                lot_id=lot.id,
                lot_status=lot.status,
                lot_version=lot.version,
                lot_deadline=lot.deadline_at,
                lot_is_overseas=lot.is_overseas,
                reserve_paise=lot.reserve_price_paise,
                current_bid_paise=lot.current_bid_paise,
                leading_franchise_id=lot.leading_franchise_id,
                bidder_franchise_id=participant.franchise_id,
                squad_count=balance.squad_count,
                overseas_count=balance.overseas_count,
                remaining_purse_paise=balance.remaining_purse_paise,
                amount_paise=amount,
                expected_lot_version=expected_lot_version,
                now=now,
            ),
        )
    except BidRejected as exc:
        _reject(
            db,
            auction.id,
            lot.id if lot else None,
            participant.id,
            user.id if user else None,
            amount,
            idempotency_key,
            exc,
            now,
        )
        raise

    bid = AuctionBid(
        auction_id=auction.id,
        lot_id=lot.id,
        player_id=lot.player_id,
        franchise_id=participant.franchise_id,
        participant_id=participant.id,
        participant_type=participant.participant_type,
        user_id=participant.user_id,
        amount_paise=amount,
        sequence=lot.bid_count + 1,
        idempotency_key=idempotency_key,
        created_at=now,
    )
    db.add(bid)
    lot.bid_count += 1
    lot.current_bid_paise = amount
    lot.leading_franchise_id = participant.franchise_id
    lot.leading_participant_id = participant.id
    lot.version += 1
    reset = now + timedelta(seconds=rules.get("bid_reset_seconds"))
    lot.deadline_at = max(lot.deadline_at, reset)
    db.flush()
    franchise = db.get(Franchise, participant.franchise_id)
    emit(
        db,
        auction,
        "bid.accepted",
        {
            **_lot_payload(db, lot, rules),
            "bid_sequence": bid.sequence,
            "amount_paise": amount,
            "franchise_code": franchise.code,
            "participant_type": participant.participant_type,
        },
        now,
    )
    return BidOutcome(bid, False, lot)


def _sell(
    db: Session, auction: Auction, lot: AuctionLot, decided_by: str, now: datetime
) -> AuctionResult:
    rules = rules_of(auction)
    balance = db.scalar(
        select(AuctionFranchiseBalance)
        .where(
            AuctionFranchiseBalance.auction_id == auction.id,
            AuctionFranchiseBalance.franchise_id == lot.leading_franchise_id,
        )
        .with_for_update()
    )
    price = lot.current_bid_paise
    # Re-check every financial and squad rule at settlement time.
    if price > balance.remaining_purse_paise:
        raise AppError("SETTLEMENT_FAILED", "Winning franchise cannot afford the bid", 409)
    if balance.squad_count >= rules.get("squad_max"):
        raise AppError("SETTLEMENT_FAILED", "Winning franchise squad is full", 409)
    if lot.is_overseas and balance.overseas_count >= rules.get("overseas_squad_max"):
        raise AppError("SETTLEMENT_FAILED", "Winning franchise overseas quota is full", 409)
    winning = db.scalar(
        select(AuctionBid)
        .where(AuctionBid.lot_id == lot.id)
        .order_by(AuctionBid.sequence.desc())
        .limit(1)
    )
    balance.spent_paise += price
    balance.remaining_purse_paise -= price
    balance.squad_count += 1
    if lot.is_overseas:
        balance.overseas_count += 1
    db.add(
        AuctionSquadEntry(
            auction_id=auction.id,
            franchise_id=lot.leading_franchise_id,
            player_id=lot.player_id,
            source="AUCTION",
            price_paise=price,
            is_overseas=lot.is_overseas,
            lot_id=lot.id,
            created_at=now,
        )
    )
    result = AuctionResult(
        auction_id=auction.id,
        lot_id=lot.id,
        player_id=lot.player_id,
        outcome="SOLD",
        franchise_id=lot.leading_franchise_id,
        price_paise=price,
        winning_bid_id=winning.id,
        decided_by=decided_by,
        created_at=now,
    )
    db.add(result)
    lot.status, lot.closed_at = "SOLD", now
    lot.version += 1
    transition(auction, "SOLD")
    db.flush()
    franchise = db.get(Franchise, lot.leading_franchise_id)
    payload = _lot_payload(db, lot, rules)
    emit(
        db,
        auction,
        "lot.sold",
        {
            **payload,
            "franchise_code": franchise.code,
            "price_paise": price,
            "decided_by": decided_by,
        },
        now,
    )
    emit(
        db,
        auction,
        "purse.updated",
        {
            "franchise_code": franchise.code,
            "spent_paise": balance.spent_paise,
            "remaining_purse_paise": balance.remaining_purse_paise,
            "max_affordable_bid_paise": max_affordable_bid(
                rules, balance.remaining_purse_paise, balance.squad_count
            ),
        },
        now,
    )
    emit(
        db,
        auction,
        "squad.updated",
        {
            "franchise_code": franchise.code,
            "squad_count": balance.squad_count,
            "overseas_count": balance.overseas_count,
            "player_id": str(lot.player_id),
        },
        now,
    )
    return result


def _unsold(
    db: Session, auction: Auction, lot: AuctionLot, decided_by: str, now: datetime
) -> AuctionResult:
    result = AuctionResult(
        auction_id=auction.id,
        lot_id=lot.id,
        player_id=lot.player_id,
        outcome="UNSOLD",
        decided_by=decided_by,
        created_at=now,
    )
    db.add(result)
    lot.status, lot.closed_at = "UNSOLD", now
    lot.version += 1
    transition(auction, "UNSOLD")
    db.flush()
    emit(
        db,
        auction,
        "lot.unsold",
        {**_lot_payload(db, lot, rules_of(auction)), "decided_by": decided_by},
        now,
    )
    return result


def hammer(
    db: Session,
    auction_id: uuid.UUID,
    actor: User | None,
    lot_id: uuid.UUID | None,
    decision: str,
    now: datetime,
) -> AuctionResult:
    """Close the current lot. decision: 'auto' (clock), 'sold' or 'unsold' (host)."""
    auction = lock_auction(db, auction_id)
    if actor is not None:
        require_host(auction, actor)
    if auction.status != "BIDDING_OPEN":
        raise AppError("LOT_NOT_OPEN", "No lot is open for bidding", 409)
    lot = _current_lot(db, auction, lot_id)
    decided_by = "CLOCK" if actor is None else "HOST"
    if decision == "auto":
        if lot.deadline_at is None or now < lot.deadline_at:
            raise AppError("CLOCK_RUNNING", "The bidding clock has not expired", 409)
        decision = "sold" if lot.leading_franchise_id else "unsold"
    if decision == "sold":
        if lot.leading_franchise_id is None:
            raise AppError("NO_BIDS", "Cannot sell a player with no bids", 409)
        return _sell(db, auction, lot, decided_by, now)
    if lot.leading_franchise_id is not None:
        raise AppError(
            "HAS_BIDS", "A player with a valid bid must be sold to the highest bidder", 409
        )
    return _unsold(db, auction, lot, decided_by, now)


def withdraw(
    db: Session, auction_id: uuid.UUID, actor: User, lot_id: uuid.UUID, now: datetime
) -> AuctionResult:
    """Withdrawn differs from unsold: the player did not take part. Only before any bid."""
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    if auction.status not in lifecycle.LIVE and auction.status != "READY":
        raise AppError("INVALID_TRANSITION", "Players can be withdrawn only in a live auction", 409)
    lot = db.scalar(
        select(AuctionLot)
        .where(AuctionLot.id == lot_id, AuctionLot.auction_id == auction.id)
        .with_for_update()
    )
    if lot is None:
        raise AppError("NOT_FOUND", "Lot not found", 404)
    if lot.status not in ("QUEUED", "PRESENTED") and not (
        lot.status == "BIDDING" and lot.bid_count == 0
    ):
        raise AppError("CANNOT_WITHDRAW", "Only a player without bids can be withdrawn", 409)
    was_current = auction.current_lot_id == lot.id
    lot.status, lot.closed_at = "WITHDRAWN", now
    lot.version += 1
    result = AuctionResult(
        auction_id=auction.id,
        lot_id=lot.id,
        player_id=lot.player_id,
        outcome="WITHDRAWN",
        decided_by="HOST",
        created_at=now,
    )
    db.add(result)
    if was_current:
        auction.current_lot_id = None
        # Documented exception to the transition table: withdrawing the current lot (no bids)
        # removes it from the floor and returns the auction to RUNNING from either
        # PLAYER_PRESENTED or BIDDING_OPEN.
        auction.status = "RUNNING"
    db.flush()
    emit(db, auction, "lot.withdrawn", _lot_payload(db, lot, rules_of(auction)), now)
    return result


# Pause, rounds, completion -----------------------------------------------------------------------


def pause(db: Session, auction_id: uuid.UUID, actor: User, now: datetime) -> Auction:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    if auction.status not in lifecycle.LIVE:
        raise AppError("INVALID_TRANSITION", f"Cannot pause from {auction.status}", 409)
    if auction.status == "BIDDING_OPEN":
        lot = _current_lot(db, auction)
        lot.paused_remaining_ms = max(0, int((lot.deadline_at - now).total_seconds() * 1000))
        lot.deadline_at = None
        lot.version += 1
    auction.paused_from = auction.status
    auction.status = "PAUSED"
    emit(db, auction, "auction.paused", {"paused_from": auction.paused_from}, now)
    return auction


def resume(db: Session, auction_id: uuid.UUID, actor: User, now: datetime) -> Auction:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    if auction.status != "PAUSED":
        raise AppError("INVALID_TRANSITION", "Auction is not paused", 409)
    target = auction.paused_from
    if target == "BIDDING_OPEN":
        lot = _current_lot(db, auction)
        lot.deadline_at = now + timedelta(milliseconds=lot.paused_remaining_ms or 0)
        lot.paused_remaining_ms = None
        lot.version += 1
    auction.status, auction.paused_from = target, None
    emit(db, auction, "auction.resumed", {"status": target}, now)
    return auction


def _queued(db: Session, auction: Auction) -> int:
    return (
        db.scalar(
            select(func.count()).where(
                AuctionLot.auction_id == auction.id,
                AuctionLot.status.in_(("QUEUED", "PRESENTED", "BIDDING")),
            )
        )
        or 0
    )


def start_next_round(db: Session, auction_id: uuid.UUID, actor: User, now: datetime) -> int:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    if auction.status not in ("RUNNING", "SOLD", "UNSOLD"):
        raise AppError("INVALID_TRANSITION", "A new round starts between lots", 409)
    if not rules_of(auction).get("unsold_rerun_allowed"):
        raise AppError(
            "RULE_DISALLOWS", "This ruleset does not allow unsold players to return", 409
        )
    if _queued(db, auction):
        raise AppError("ROUND_IN_PROGRESS", "Finish the current round first", 409)
    unsold = db.scalars(
        select(AuctionLot).where(
            AuctionLot.auction_id == auction.id,
            AuctionLot.round == auction.current_round,
            AuctionLot.status == "UNSOLD",
        )
    ).all()
    if not unsold:
        raise AppError("NO_UNSOLD_PLAYERS", "There are no unsold players to re-present", 409)
    next_number = (
        db.scalar(
            select(func.max(AuctionLot.lot_number)).where(AuctionLot.auction_id == auction.id)
        )
        or 0
    ) + 1
    auction.current_round += 1
    for offset, old in enumerate(unsold):
        db.add(
            AuctionLot(
                auction_id=auction.id,
                historical_event_id=old.historical_event_id,
                lot_number=next_number + offset,
                round=auction.current_round,
                player_id=old.player_id,
                player_auction_record_id=old.player_auction_record_id,
                reserve_price_paise=old.reserve_price_paise,
                is_overseas=old.is_overseas,
                status="QUEUED",
                bid_count=0,
                version=0,
            )
        )
    auction.current_lot_id = None
    if auction.status != "RUNNING":
        transition(auction, "RUNNING")
    emit(db, auction, "round.started", {"round": auction.current_round, "lots": len(unsold)}, now)
    return len(unsold)


def complete(db: Session, auction_id: uuid.UUID, actor: User, now: datetime) -> Auction:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    lifecycle.require_transition(auction.status, "COMPLETED")
    rules = rules_of(auction)
    balances = db.scalars(
        select(AuctionFranchiseBalance).where(AuctionFranchiseBalance.auction_id == auction.id)
    ).all()
    all_full = all(b.squad_count >= rules.get("squad_max") for b in balances)
    if _queued(db, auction) and not all_full:
        raise AppError("AUCTION_NOT_FINISHED", "Players remain to be presented", 409)
    squad_min = rules.get("squad_min")
    short = sorted(
        db.get(Franchise, b.franchise_id).code
        for b in balances
        if squad_min and b.squad_count < squad_min
    )
    auction.current_lot_id = None
    auction.ended_at = now
    transition(auction, "COMPLETED")
    emit(db, auction, "auction.completed", {"below_squad_minimum": short}, now)
    return auction


def cancel(db: Session, auction_id: uuid.UUID, actor: User, now: datetime) -> Auction:
    auction = lock_auction(db, auction_id)
    require_host(auction, actor)
    transition(auction, "CANCELLED")
    auction.ended_at, auction.paused_from = now, None
    emit(db, auction, "auction.cancelled", {}, now)
    return auction


def resolve_expired(db: Session, now: datetime) -> list[uuid.UUID]:
    """Server clock: close every lot whose deadline has passed. Safe to run concurrently."""
    due = db.scalars(
        select(Auction.id)
        .join(AuctionLot, AuctionLot.id == Auction.current_lot_id)
        .where(Auction.status == "BIDDING_OPEN", AuctionLot.deadline_at <= now)
    ).all()
    db.rollback()
    closed = []
    for auction_id in due:
        try:
            hammer(db, auction_id, None, None, "auto", now)
            db.commit()
            closed.append(auction_id)
        except AppError:
            db.rollback()  # another worker or the host closed it first
    return closed
