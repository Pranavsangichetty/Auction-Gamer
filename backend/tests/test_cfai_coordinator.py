"""Phase 4B: CFAI personalities and the AI bidding coordinator against PostgreSQL 16."""

import threading
import uuid
from dataclasses import replace
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.auctions import service
from app.auctions.models import (
    Auction,
    AuctionBid,
    AuctionEvent,
    AuctionFranchiseBalance,
    AuctionLot,
    AuctionParticipant,
    AuctionResult,
)
from app.auctions.rules import CRORE, DEFAULT_RULESET, SIMULATION_ASSUMPTIONS_V1
from app.auctions.rules import build_effective_rules as build
from app.cfai import engine as e
from app.cfai import personalities as p
from app.cfai.context import age_on
from app.cfai.coordinator import ACCEPTED, run_for_auction, run_tick
from app.cfai.models import CfaiDecision
from app.core.config import get_settings
from app.db.session import get_session_factory
from tests.test_auctions import bid, present_and_open, setup_running

SIM_RULES = build(DEFAULT_RULESET, SIMULATION_ASSUMPTIONS_V1)
BOWLER = e.PlayerProfile("p", "BOWLER", "CAPPED", False, 2 * CRORE)
SQUAD = e.FranchiseState("f1", 50 * CRORE, 10, 3, ("BATTER",) * 6)
OPEN = e.LotState("BIDDING_OPEN", "BIDDING", None, None)


# Personalities -----------------------------------------------------------------------------


def test_six_distinct_personalities_on_the_approved_baseline():
    assert set(p.PERSONALITIES) == set(p.PERSONALITY_ORDER) and len(p.PERSONALITY_ORDER) == 6
    configs = [c.as_json() | {"code": None} for c in p.PERSONALITIES.values()]
    assert len({repr(c) for c in configs}) == 6
    base = e.DEFAULT_CONFIG
    assert dict(base.capped_bp)["CAPPED"] == 30_000 and dict(base.capped_bp)["UNCAPPED"] == 15_000
    assert (base.role_gap_bp, base.role_surplus_bp, base.max_purse_share_bp) == (
        12_500,
        6_000,
        3_000,
    )
    assert p.PERSONALITIES[p.DATA_DRIVEN_BIDDER].as_json() | {"code": 0} == base.as_json() | {
        "code": 0
    }


def _max(code, player=BOWLER, franchise=SQUAD):
    return e.decide(SIM_RULES, player, franchise, OPEN, p.PERSONALITIES[code])


def test_personality_valuations_follow_their_style():
    strategic, aggressive = _max(p.STRATEGIC_BUYER), _max(p.AGGRESSIVE_BIDDER)
    assert aggressive.max_justified_bid_paise > strategic.max_justified_bid_paise
    assert _max(p.BOWLING_SPECIALIST).valuation_paise > _max(p.DATA_DRIVEN_BIDDER).valuation_paise
    batter = replace(BOWLER, primary_role="BATTER")  # batting already filled
    assert (
        _max(p.BALANCED_FRANCHISE, batter).valuation_paise
        < _max(p.DATA_DRIVEN_BIDDER, batter).valuation_paise
    )
    uncapped = replace(BOWLER, capped_status="UNCAPPED")
    assert (
        _max(p.YOUNG_TALENT_HUNTER, uncapped).valuation_paise
        > _max(p.DATA_DRIVEN_BIDDER, uncapped).valuation_paise
    )


def test_youth_premium_only_with_a_recorded_age():
    young = replace(BOWLER, capped_status="UNCAPPED", age_years=21)
    unknown = replace(young, age_years=None)
    d_young, d_unknown = _max(p.YOUNG_TALENT_HUNTER, young), _max(p.YOUNG_TALENT_HUNTER, unknown)
    assert e.YOUTH_PREMIUM in d_young.reason_codes
    assert e.AGE_UNKNOWN_NO_YOUTH_PREMIUM in d_unknown.reason_codes
    assert d_young.valuation_paise == d_unknown.valuation_paise * 12_500 // 10_000
    older = replace(young, age_years=30)
    assert _max(p.YOUNG_TALENT_HUNTER, older).valuation_paise == d_unknown.valuation_paise
    # Other personalities ignore age entirely.
    assert e.AGE_UNKNOWN_NO_YOUTH_PREMIUM not in _max(p.DATA_DRIVEN_BIDDER, unknown).reason_codes


def test_age_is_computed_never_estimated():
    from datetime import date

    assert age_on(date(2003, 12, 17), date(2025, 12, 16)) == 21
    assert age_on(date(2003, 12, 16), date(2025, 12, 16)) == 22
    assert age_on(None, date(2025, 12, 16)) is None


@pytest.mark.parametrize("code", p.PERSONALITY_ORDER)
def test_no_personality_overrides_legal_limits(code):
    tight = replace(SQUAD, remaining_purse_paise=3 * CRORE)
    assert _max(code, franchise=tight).reason_codes[0] == e.PURSE_RESERVE_PROTECTED
    full = replace(SQUAD, squad_count=25)
    assert _max(code, franchise=full).reason_codes[0] == e.SQUAD_FULL
    overseas = replace(BOWLER, is_overseas=True)
    quota = replace(SQUAD, overseas_count=8)
    assert _max(code, overseas, quota).reason_codes[0] == e.OVERSEAS_LIMIT_REACHED
    d = _max(code)
    assert d.max_justified_bid_paise <= d.details["affordable_paise"]


def test_personality_resolution():
    assert p.personality_for(None, 1).code == p.STRATEGIC_BUYER
    assert p.personality_for(None, 7).code == p.STRATEGIC_BUYER
    assert p.personality_for(p.BOWLING_SPECIALIST, 1).code == p.BOWLING_SPECIALIST
    assert p.personality_for("NOT_A_PROFILE", 1) is None


# Coordinator -------------------------------------------------------------------------------

pytestmark_db = pytest.mark.usefixtures("imported_dataset")


def _now(db, aid):
    db.expire_all()
    lot = db.get(AuctionLot, db.get(Auction, uuid.UUID(aid)).current_lot_id)
    return lot, lot.opened_at + timedelta(seconds=1)


def _decisions(db, aid):
    db.expire_all()
    return db.scalars(
        select(CfaiDecision)
        .where(CfaiDecision.auction_id == uuid.UUID(aid))
        .order_by(CfaiDecision.created_at, CfaiDecision.lot_version)
    ).all()


def _run_until_quiet(db, aid, limit=200):
    for _ in range(limit):
        lot, now = _now(db, aid)
        result = run_for_auction(db, uuid.UUID(aid), now)
        if result.bid_participant_id is None:
            return result
    raise AssertionError("AI bidding did not settle")


@pytestmark_db
def test_only_ai_seats_are_evaluated(client, db):
    aid, tokens = setup_running(client, {"pat": "MI"})
    present_and_open(client, aid, tokens["host"])
    lot, now = _now(db, aid)
    run_for_auction(db, uuid.UUID(aid), now)
    humans = set(
        db.scalars(
            select(AuctionParticipant.id).where(
                AuctionParticipant.auction_id == uuid.UUID(aid),
                AuctionParticipant.participant_type == "HUMAN",
            )
        )
    )
    rows = _decisions(db, aid)
    assert rows and not humans & {r.participant_id for r in rows}
    assert all(r.profile_code in p.PERSONALITIES for r in rows)


@pytestmark_db
def test_ai_bids_when_a_lot_opens_through_the_validator(client, db):
    aid, tokens = setup_running(client)
    opened = present_and_open(client, aid, tokens["host"])
    lot, now = _now(db, aid)
    result = run_for_auction(db, uuid.UUID(aid), now)
    assert result.bid_outcome == ACCEPTED
    accepted = db.scalars(select(AuctionBid).where(AuctionBid.lot_id == lot.id)).all()
    assert len(accepted) == 1 and accepted[0].participant_type == "AI"
    assert accepted[0].amount_paise == opened["next_bid_paise"] == lot.reserve_price_paise
    assert accepted[0].idempotency_key == f"cfai:{lot.id.hex}:{opened['version']}"
    row = next(r for r in _decisions(db, aid) if r.bid_outcome == ACCEPTED)
    assert row.bid_id == accepted[0].id and row.action == e.BID
    assert row.reason_codes[0] == e.WITHIN_MAX_JUSTIFIED_BID
    assert e.RULES_INCLUDE_SIMULATION_ASSUMPTIONS in row.reason_codes


@pytestmark_db
def test_ai_responds_to_a_human_bid_and_respects_its_maximum(client, db):
    aid, tokens = setup_running(client)
    lot = present_and_open(client, aid, tokens["host"])
    assert bid(client, aid, tokens["host"], lot).status_code == 201
    _run_until_quiet(db, aid)
    rows = _decisions(db, aid)
    accepted = [r for r in rows if r.bid_outcome == ACCEPTED]
    assert accepted, "an AI should answer the opening human bid"
    for r in accepted:
        assert r.amount_paise <= r.max_justified_bid_paise
    # When quiet, every AI seat passed on the final state with a stated reason.
    final, _ = _now(db, aid)
    last = [r for r in rows if r.lot_version == final.version]
    assert len(last) == 9 and all(r.action == e.PASS and r.reason_codes for r in last)
    # Bids strictly increase.
    amounts = db.scalars(
        select(AuctionBid.amount_paise)
        .where(AuctionBid.lot_id == final.id)
        .order_by(AuctionBid.sequence)
    ).all()
    assert amounts == sorted(set(amounts))


@pytestmark_db
def test_same_state_cannot_be_decided_or_bid_twice(client, db):
    aid, tokens = setup_running(client)
    present_and_open(client, aid, tokens["host"])
    lot, now = _now(db, aid)
    version = lot.version
    run_for_auction(db, uuid.UUID(aid), now)
    first = next(r for r in _decisions(db, aid) if r.bid_outcome == ACCEPTED)
    # A duplicate decision row for the same seat, lot and version is refused by the database.
    db.add(
        CfaiDecision(
            auction_id=first.auction_id,
            lot_id=first.lot_id,
            participant_id=first.participant_id,
            lot_version=version,
            profile_code="X",
            action="PASS",
            max_justified_bid_paise=0,
            valuation_paise=0,
            reason_codes=[],
            details={},
            created_at=now,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()
    # Replaying the same AI bid key is idempotent: no second bid.
    seat = db.get(AuctionParticipant, first.participant_id)
    key = f"cfai:{lot.id.hex}:{version}"
    out = service.submit_bid(
        db, uuid.UUID(aid), None, lot.id, first.amount_paise, version, key, now,
        participant_override=seat,
    )  # fmt: skip
    assert out.replayed
    db.rollback()
    assert db.scalar(select(func.count()).select_from(AuctionBid)) == 1


@pytestmark_db
def test_concurrent_coordinators_never_double_bid(client, db):
    aid, tokens = setup_running(client)
    present_and_open(client, aid, tokens["host"])
    _, now = _now(db, aid)
    barrier, errors = threading.Barrier(4), []

    def worker():
        session = get_session_factory()()
        try:
            barrier.wait()
            for _ in range(5):
                run_tick(session, now)
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors
    rows = _decisions(db, aid)
    keys = [(r.participant_id, r.lot_id, r.lot_version) for r in rows]
    assert len(keys) == len(set(keys))
    per_version = {}
    for r in rows:
        if r.bid_outcome == ACCEPTED:
            per_version[r.lot_version] = per_version.get(r.lot_version, 0) + 1
    assert per_version and all(n == 1 for n in per_version.values())
    seqs = db.scalars(select(AuctionBid.sequence).order_by(AuctionBid.sequence)).all()
    assert seqs == list(range(1, len(seqs) + 1))


@pytestmark_db
def test_human_and_ai_lots_settle_and_balances_stay_consistent(client, db):
    aid, tokens = setup_running(client)
    for _ in range(2):
        present_and_open(client, aid, tokens["host"])
        _run_until_quiet(db, aid)
        lot, _ = _now(db, aid)
        assert service.resolve_expired(db, lot.deadline_at + timedelta(seconds=1)) == [
            uuid.UUID(aid)
        ]
        db.expire_all()
        result = db.scalar(select(AuctionResult).where(AuctionResult.lot_id == lot.id))
        assert result.outcome == "SOLD" and result.franchise_id == lot.leading_franchise_id
        winner = db.scalar(
            select(AuctionFranchiseBalance).where(
                AuctionFranchiseBalance.auction_id == uuid.UUID(aid),
                AuctionFranchiseBalance.franchise_id == result.franchise_id,
            )
        )
        assert winner.remaining_purse_paise == winner.starting_purse_paise - winner.spent_paise
        assert winner.remaining_purse_paise >= 0
    # Nothing is decided while no lot is open.
    _, now = _now(db, aid)
    assert run_tick(db, now) == []


@pytestmark_db
def test_closed_or_expired_lot_gets_no_ai_decision(client, db):
    aid, tokens = setup_running(client)
    present_and_open(client, aid, tokens["host"])
    lot, _ = _now(db, aid)
    result = run_for_auction(db, uuid.UUID(aid), lot.deadline_at)
    assert result.decisions == 0 and _decisions(db, aid) == []


@pytestmark_db
def test_clock_tick_runs_ai_only_when_enabled(client, db, monkeypatch):
    from app.auctions import realtime

    aid, tokens = setup_running(client)
    present_and_open(client, aid, tokens["host"])
    monkeypatch.setattr(get_settings(), "cfai_autobid_enabled", False)
    realtime.clock_tick()
    assert db.scalar(select(func.count()).select_from(AuctionBid)) == 0
    monkeypatch.setattr(get_settings(), "cfai_autobid_enabled", True)
    assert uuid.UUID(aid) in realtime.clock_tick()
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(AuctionBid)) == 1


@pytestmark_db
def test_ai_reasoning_is_never_published_to_clients(client, db):
    aid, tokens = setup_running(client)
    present_and_open(client, aid, tokens["host"])
    _run_until_quiet(db, aid)
    payloads = repr(db.scalars(select(AuctionEvent.payload)).all())
    for secret in ("max_justified", "valuation", "reason_codes", "cfai"):
        assert secret not in payloads
