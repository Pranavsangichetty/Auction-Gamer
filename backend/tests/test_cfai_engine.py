"""CFAI core decision engine (Phase 4A)."""

import uuid
from dataclasses import replace

import pytest
from sqlalchemy import func, select

from app.auctions.bidding import BidContext, validate_bid
from app.auctions.models import AuctionBid, AuctionFranchiseBalance
from app.auctions.rules import (
    CRORE,
    DEFAULT_RULESET,
    LAKH,
    SIMULATION_ASSUMPTIONS_V1,
    EffectiveRules,
    build_effective_rules,
)
from app.catalog.models import Franchise
from app.cfai import engine as e
from app.cfai.context import decide_for_franchise
from app.core.clock import utc_now

SIM_RULES = build_effective_rules(DEFAULT_RULESET, SIMULATION_ASSUMPTIONS_V1)
NO_ASSUMPTION_RULES = build_effective_rules(DEFAULT_RULESET, {})

PLAYER = e.PlayerProfile("p1", "BOWLER", "CAPPED", False, 2 * CRORE)
FRANCHISE = e.FranchiseState("f1", 50 * CRORE, 10, 3, ("BATTER",) * 6)
OPEN = e.LotState("BIDDING_OPEN", "BIDDING", None, None)


def lot_at(amount, leader="f2"):
    return e.LotState("BIDDING_OPEN", "BIDDING", amount, leader)


# Valuation ---------------------------------------------------------------------------------


def test_valuation_is_integer_paise_from_reserve_capped_and_role_need():
    value, codes = e.player_valuation(PLAYER, FRANCHISE)
    # 2 cr x 3.0 capped x 1.0 role x 1.25 gap x 1.0 domestic
    assert value == 750 * LAKH and isinstance(value, int)
    assert codes == (e.ROLE_GAP,)


def test_valuation_factors_are_configurable():
    config = replace(e.DEFAULT_CONFIG, overseas_bp=5_000)
    overseas = replace(PLAYER, is_overseas=True)
    assert e.player_valuation(overseas, FRANCHISE, config)[0] == 375 * LAKH
    uncapped = replace(PLAYER, capped_status="UNCAPPED")
    assert e.player_valuation(uncapped, FRANCHISE)[0] == 375 * LAKH


def test_role_gap_and_surplus():
    gaps = e.role_gaps(FRANCHISE, e.DEFAULT_CONFIG)
    assert gaps == {"BATTER": 0, "BOWLER": 6, "ALL_ROUNDER": 4, "WICKETKEEPER": 2}
    batter = replace(PLAYER, primary_role="BATTER")
    value, codes = e.player_valuation(batter, FRANCHISE)
    assert codes == (e.ROLE_SURPLUS,) and value == 360 * LAKH  # x0.6
    # Unknown squad roles are ignored rather than guessed.
    odd = replace(FRANCHISE, squad_roles=(None, "BATTER"))
    assert e.role_gaps(odd, e.DEFAULT_CONFIG)["BATTER"] == 5


# Decisions ---------------------------------------------------------------------------------


def test_opening_bid_is_reserve_and_within_max():
    d = e.decide(SIM_RULES, PLAYER, FRANCHISE, OPEN)
    assert d.action == e.BID and d.amount_paise == 2 * CRORE
    assert d.reason_codes[0] == e.WITHIN_MAX_JUSTIFIED_BID
    assert e.ROLE_GAP in d.reason_codes
    assert e.RULES_INCLUDE_SIMULATION_ASSUMPTIONS in d.reason_codes
    assert "bid_increment_ladder" in d.details["simulation_assumptions"]


def test_max_justified_bid_is_min_of_valuation_share_and_affordable():
    d = e.decide(SIM_RULES, PLAYER, FRANCHISE, OPEN)
    affordable = 50 * CRORE - (18 - 11) * 30 * LAKH
    assert d.details["affordable_paise"] == affordable
    assert d.details["protected_reserve_paise"] == 7 * 30 * LAKH
    assert d.max_justified_bid_paise == min(750 * LAKH, affordable * 3_000 // 10_000)


def test_walk_away_when_next_bid_exceeds_valuation():
    # 7.25 cr + 25 lakh = 7.5 cr equals the valuation: still a bid.
    assert e.decide(SIM_RULES, PLAYER, FRANCHISE, lot_at(725 * LAKH)).action == e.BID
    d = e.decide(SIM_RULES, PLAYER, FRANCHISE, lot_at(750 * LAKH))
    assert d.action == e.PASS and d.reason_codes[0] == e.PRICE_EXCEEDS_VALUATION
    assert d.max_justified_bid_paise == 750 * LAKH


def test_walk_away_on_purse_share_cap():
    poor = replace(FRANCHISE, remaining_purse_paise=10 * CRORE)
    d = e.decide(SIM_RULES, PLAYER, poor, lot_at(4 * CRORE))
    assert d.action == e.PASS and d.reason_codes[0] == e.PRICE_EXCEEDS_PURSE_SHARE


def test_purse_reserve_is_protected():
    # 3 cr purse, 7 open minimum slots after this one => 2.1 cr reserved.
    tight = replace(FRANCHISE, remaining_purse_paise=3 * CRORE)
    d = e.decide(SIM_RULES, PLAYER, tight, OPEN)
    assert d.action == e.PASS and d.reason_codes[0] == e.PURSE_RESERVE_PROTECTED


def test_never_bids_beyond_remaining_purse():
    broke = replace(FRANCHISE, remaining_purse_paise=1 * CRORE)
    d = e.decide(SIM_RULES, PLAYER, broke, OPEN)
    assert d.action == e.PASS and d.reason_codes[0] == e.PURSE_INSUFFICIENT


def test_squad_and_overseas_limits():
    full = replace(FRANCHISE, squad_count=25)
    assert e.decide(SIM_RULES, PLAYER, full, OPEN).reason_codes[0] == e.SQUAD_FULL
    overseas = replace(PLAYER, is_overseas=True)
    capped_out = replace(FRANCHISE, overseas_count=8)
    d = e.decide(SIM_RULES, overseas, capped_out, OPEN)
    assert d.action == e.PASS and d.reason_codes[0] == e.OVERSEAS_LIMIT_REACHED
    # A domestic player is still allowed with a full overseas quota.
    assert e.decide(SIM_RULES, PLAYER, capped_out, OPEN).action == e.BID


@pytest.mark.parametrize(
    ("lot", "code"),
    [
        (e.LotState("PAUSED", "BIDDING", None, None), e.AUCTION_NOT_ACCEPTING_BIDS),
        (e.LotState("BIDDING_OPEN", "PRESENTED", None, None), e.LOT_NOT_OPEN),
        (lot_at(3 * CRORE, leader="f1"), e.ALREADY_LEADING),
    ],
)
def test_lot_state_passes(lot, code):
    d = e.decide(SIM_RULES, PLAYER, FRANCHISE, lot)
    assert d.action == e.PASS and d.reason_codes[0] == code


# Missing or incomplete data ----------------------------------------------------------------


def test_unconfirmed_rules_are_not_silently_assumed():
    d = e.decide(NO_ASSUMPTION_RULES, PLAYER, FRANCHISE, OPEN)
    assert d.action == e.PASS and d.reason_codes[0] == e.RULE_MISSING
    assert d.details["missing_rules"] == ["bid_increment_ladder"]
    assert e.RULES_INCLUDE_SIMULATION_ASSUMPTIONS not in d.reason_codes


def test_reserve_rule_absent_is_reported_not_invented():
    rules = build_effective_rules(
        DEFAULT_RULESET, {"bid_increment_ladder": [[0, 5 * LAKH]], "jump_bids_allowed": False}
    )
    d = e.decide(rules, PLAYER, FRANCHISE, OPEN)
    assert d.action == e.BID and e.RESERVE_RULE_NOT_CONFIGURED in d.reason_codes
    assert d.details["protected_reserve_paise"] == 0


def test_season_without_rules_passes_safely():
    empty = EffectiveRules(values={}, status={})
    d = e.decide(empty, PLAYER, FRANCHISE, OPEN)
    assert d.action == e.PASS and d.reason_codes == (e.RULE_MISSING,)
    assert d.details["missing_rules"] == list(e.REQUIRED_RULES)


def test_overspend_rule_must_be_enforced():
    values = dict(SIM_RULES.values, no_overspend=False)
    d = e.decide(EffectiveRules(values, SIM_RULES.status), PLAYER, FRANCHISE, OPEN)
    assert d.action == e.PASS and d.reason_codes[0] == e.OVERSPEND_RULE_NOT_ENFORCED


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"primary_role": None}, e.PLAYER_ROLE_UNKNOWN),
        ({"capped_status": None}, e.PLAYER_CAPPED_STATUS_UNKNOWN),
        ({"is_overseas": None}, e.PLAYER_OVERSEAS_STATUS_UNKNOWN),
        ({"reserve_price_paise": None}, e.RESERVE_PRICE_INVALID),
        ({"reserve_price_paise": 0}, e.RESERVE_PRICE_INVALID),
    ],
)
def test_incomplete_player_data_passes(change, code):
    d = e.decide(SIM_RULES, replace(PLAYER, **change), FRANCHISE, OPEN)
    assert d.action == e.PASS and code in d.reason_codes and d.amount_paise is None


def test_invalid_franchise_state_passes():
    bad = replace(FRANCHISE, overseas_count=11)
    assert e.FRANCHISE_STATE_INVALID in e.decide(SIM_RULES, PLAYER, bad, OPEN).reason_codes


# Determinism and agreement with the bid validator ------------------------------------------


def test_decisions_are_deterministic():
    runs = {repr(e.decide(SIM_RULES, PLAYER, FRANCHISE, lot_at(5 * CRORE)).as_json())}
    for _ in range(50):
        runs.add(repr(e.decide(SIM_RULES, PLAYER, FRANCHISE, lot_at(5 * CRORE)).as_json()))
    assert len(runs) == 1


def test_every_bid_decision_passes_the_authoritative_validator():
    """Walk a lot upward: each AI BID must be accepted by validate_bid, then it walks away."""
    now = utc_now()
    current, bids = None, 0
    while True:
        d = e.decide(SIM_RULES, PLAYER, FRANCHISE, lot_at(current, leader="f2"))
        if d.action == e.PASS:
            break
        ctx = BidContext(
            "BIDDING_OPEN", "L", "L", "BIDDING", 1, now.replace(year=now.year + 1), False,
            PLAYER.reserve_price_paise, current, "f2", "f1", FRANCHISE.squad_count,
            FRANCHISE.overseas_count, FRANCHISE.remaining_purse_paise, d.amount_paise, 1, now,
        )  # fmt: skip
        assert validate_bid(SIM_RULES, ctx) == d.amount_paise <= d.max_justified_bid_paise
        current, bids = d.amount_paise, bids + 1
    assert bids > 0 and d.reason_codes[0] == e.PRICE_EXCEEDS_VALUATION


# Integration with a real auction -----------------------------------------------------------


@pytest.mark.usefixtures("imported_dataset")
def test_decision_from_live_auction_state_is_read_only(client, db):
    from tests.test_auctions import present_and_open, setup_running

    aid, tokens = setup_running(client)
    lot = present_and_open(client, aid, tokens["host"])
    fid = db.scalar(select(Franchise.id).where(Franchise.code == "MI"))
    before = db.scalar(
        select(AuctionFranchiseBalance.remaining_purse_paise).where(
            AuctionFranchiseBalance.auction_id == uuid.UUID(aid),
            AuctionFranchiseBalance.franchise_id == fid,
        )
    )
    first = decide_for_franchise(db, uuid.UUID(aid), fid)
    second = decide_for_franchise(db, uuid.UUID(aid), fid)
    assert first == second
    assert first.action in (e.BID, e.PASS) and first.reason_codes
    if first.action == e.BID:
        assert first.amount_paise == lot["next_bid_paise"]
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(AuctionBid)) == 0
    assert (
        db.scalar(
            select(AuctionFranchiseBalance.remaining_purse_paise).where(
                AuctionFranchiseBalance.auction_id == uuid.UUID(aid),
                AuctionFranchiseBalance.franchise_id == fid,
            )
        )
        == before
    )
