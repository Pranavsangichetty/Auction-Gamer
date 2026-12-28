"""Auction engine integration tests against PostgreSQL 16 (no SQLite anywhere)."""

import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.auctions import lifecycle, service
from app.auctions.bidding import BidContext, BidRejected, max_affordable_bid, validate_bid
from app.auctions.models import (
    Auction,
    AuctionBid,
    AuctionBidRejection,
    AuctionFranchiseBalance,
    AuctionLot,
    AuctionResult,
    AuctionSquadEntry,
)
from app.auctions.rules import (
    CRORE,
    DEFAULT_RULESET,
    LAKH,
    SIMULATION_ASSUMPTIONS_V1,
    build_effective_rules,
    next_bid_amount,
)
from app.catalog.models import Franchise
from app.core.clock import utc_now
from app.core.errors import AppError
from app.db.session import get_engine, get_session_factory
from app.users.models import User
from tests.conftest import bearer, register

PRESET = "IPL_2026_SIM_ASSUMPTIONS_V1"
SIM_RULES = build_effective_rules(DEFAULT_RULESET, SIMULATION_ASSUMPTIONS_V1)

pytestmark = pytest.mark.usefixtures("imported_dataset")


# Helpers ---------------------------------------------------------------------------------------


def new_user(client, name: str) -> str:
    r = register(client, email=f"{name}@example.com", display_name=f"Owner {name}")
    assert r.status_code == 201, r.text
    return r.json()["access_token"]


def create(client, token, host_code: str | None = "CSK", preset: str | None = PRESET, **extra):
    body = {"name": "Test Auction", "rule_mode": "SIMULATION", "assumption_preset": preset, **extra}
    if host_code:
        body["host_franchise_code"] = host_code
    return client.post("/api/v1/auctions", json=body, headers=bearer(token))


def setup_running(client, extra_humans: dict[str, str] | None = None):
    """Host on CSK, optional extra humans {name: franchise}, AI elsewhere, locked and started."""
    host = new_user(client, "host")
    state = create(client, host).json()
    aid, code = state["auction"]["id"], state["join_code"]
    tokens = {"host": host}
    for name, franchise in (extra_humans or {}).items():
        tokens[name] = new_user(client, name)
        r = client.post(
            f"/api/v1/auctions/{aid}/join",
            json={"join_code": code, "franchise_code": franchise},
            headers=bearer(tokens[name]),
        )
        assert r.status_code == 201, r.text
    assert (
        client.post(
            f"/api/v1/auctions/{aid}/participants/fill-ai", headers=bearer(host)
        ).status_code
        == 200
    )
    r = client.post(f"/api/v1/auctions/{aid}/lock", headers=bearer(host))
    assert r.status_code == 200, r.text
    assert client.post(f"/api/v1/auctions/{aid}/start", headers=bearer(host)).status_code == 200
    return aid, tokens


def present_and_open(client, aid, host):
    lot = client.post(f"/api/v1/auctions/{aid}/lots/present", headers=bearer(host)).json()[
        "current_lot"
    ]
    state = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/open", headers=bearer(host)
    ).json()
    return state["current_lot"]


def bid(client, aid, token, lot, amount=None, key=None, version=None):
    state_lot = client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(token)).json()[
        "current_lot"
    ]
    return client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/bids",
        json={
            "amount_paise": amount if amount is not None else state_lot["next_bid_paise"],
            "expected_lot_version": state_lot["version"] if version is None else version,
            "idempotency_key": key or uuid.uuid4().hex,
        },
        headers=bearer(token),
    )


def balance(db, aid, code):
    fid = db.scalar(select(Franchise.id).where(Franchise.code == code))
    db.expire_all()
    return db.scalar(
        select(AuctionFranchiseBalance).where(
            AuctionFranchiseBalance.auction_id == uuid.UUID(aid),
            AuctionFranchiseBalance.franchise_id == fid,
        )
    )


# Rules -----------------------------------------------------------------------------------------


def test_historical_mode_is_blocked_while_essential_rules_are_unconfirmed(client):
    token = new_user(client, "h")
    r = create(client, token, preset=None, rule_mode="HISTORICAL")
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "RULES_UNVERIFIED"
    for key in ("bid_increment_ladder", "lot_open_seconds", "bid_reset_seconds"):
        assert key in body["message"]
    r = create(client, token, preset=PRESET, rule_mode="HISTORICAL")
    assert r.status_code == 422 and r.json()["error"]["code"] == "RULES_UNVERIFIED"


def test_official_rules_cannot_be_overridden(client):
    token = new_user(client, "o")
    for key, value in [("squad_max", 30), ("overseas_squad_max", 9), ("total_purse", 1)]:
        r = create(client, token, rule_overrides={key: value})
        assert r.status_code == 422 and r.json()["error"]["code"] == "RULE_LOCKED"
    bad = create(client, token, preset=None, rule_overrides={"bid_increment_ladder": [[0, 123]]})
    assert bad.json()["error"]["code"] == "INVALID_RULE_VALUE"


def test_rules_are_labelled_with_source_and_status(client):
    token = new_user(client, "r")
    listing = client.get("/api/v1/auction-rulesets", headers=bearer(token)).json()
    rules = {r["key"]: r for r in listing["rulesets"][0]["rules"]}
    assert rules["squad_max"]["value"] == 25 and rules["squad_max"]["status"] == "OFFICIAL"
    assert rules["squad_min"]["value"] is None and rules["squad_min"]["status"] == "UNCONFIRMED"
    assert rules["bid_increment_ladder"]["value"] is None
    assert all(r["effective_season"] == 2026 for r in rules.values())
    assert listing["simulation_presets"][PRESET]["owner_approved"] is False

    state = create(client, token).json()
    snap = {r["key"]: r for r in state["rules"]}
    assert snap["bid_increment_ladder"]["status"] == "SIMULATION_ASSUMPTION"
    assert snap["bid_increment_ladder"]["officially_confirmed"] is False
    assert snap["squad_max"]["officially_confirmed"] is True
    assert state["auction"]["historically_accurate"] is False


def test_auction_cannot_lock_without_configured_increments(client):
    token = new_user(client, "n")
    aid = create(client, token, preset=None).json()["auction"]["id"]
    client.post(f"/api/v1/auctions/{aid}/participants/fill-ai", headers=bearer(token))
    r = client.post(f"/api/v1/auctions/{aid}/lock", headers=bearer(token))
    assert r.status_code == 409 and "essential_rules_configured" in r.json()["error"]["message"]


def test_increment_ladder():
    assert next_bid_amount(SIM_RULES, None, 30 * LAKH) == 30 * LAKH
    assert next_bid_amount(SIM_RULES, 30 * LAKH, 30 * LAKH) == 35 * LAKH
    assert next_bid_amount(SIM_RULES, 1 * CRORE, 30 * LAKH) == 1 * CRORE + 10 * LAKH
    assert next_bid_amount(SIM_RULES, 2 * CRORE, 2 * CRORE) == 2 * CRORE + 20 * LAKH
    assert next_bid_amount(SIM_RULES, 25 * CRORE, 2 * CRORE) == 25 * CRORE + 25 * LAKH


# Lifecycle -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("current", "target", "ok"),
    [
        ("CREATED", "CONFIGURING", True),
        ("CREATED", "RUNNING", False),
        ("CONFIGURING", "READY", True),
        ("READY", "RUNNING", True),
        ("RUNNING", "PLAYER_PRESENTED", True),
        ("RUNNING", "BIDDING_OPEN", False),
        ("PLAYER_PRESENTED", "BIDDING_OPEN", True),
        ("BIDDING_OPEN", "SOLD", True),
        ("BIDDING_OPEN", "COMPLETED", False),
        ("SOLD", "PLAYER_PRESENTED", True),
        ("UNSOLD", "COMPLETED", True),
        ("COMPLETED", "RUNNING", False),
        ("CANCELLED", "CREATED", False),
    ],
)
def test_transition_table(current, target, ok):
    assert lifecycle.can_transition(current, target) is ok
    if not ok:
        with pytest.raises(AppError):
            lifecycle.require_transition(current, target)


def test_invalid_transitions_rejected_by_api(client):
    token = new_user(client, "t")
    aid = create(client, token).json()["auction"]["id"]
    for path in ("start", "lots/present", "complete", "resume"):
        r = client.post(f"/api/v1/auctions/{aid}/{path}", headers=bearer(token))
        assert r.status_code == 409, path
    assert client.post(f"/api/v1/auctions/{aid}/cancel", headers=bearer(token)).status_code == 200
    assert client.post(f"/api/v1/auctions/{aid}/cancel", headers=bearer(token)).status_code == 409


# Participants ----------------------------------------------------------------------------------


def test_exactly_ten_participants_required(client):
    host = new_user(client, "host")
    aid = create(client, host).json()["auction"]["id"]
    r = client.post(f"/api/v1/auctions/{aid}/lock", headers=bearer(host))
    assert r.status_code == 409 and "1 of 10" in r.json()["error"]["message"]
    client.post(f"/api/v1/auctions/{aid}/participants/fill-ai", headers=bearer(host))
    ready = client.get(f"/api/v1/auctions/{aid}/readiness", headers=bearer(host)).json()
    assert ready["ready"] is True
    state = client.post(f"/api/v1/auctions/{aid}/lock", headers=bearer(host)).json()
    assert len(state["participants"]) == 10
    assert len({p["franchise_code"] for p in state["participants"]}) == 10
    assert state["auction"]["mode"] == "SOLO"


def test_invalid_participant_allocation(client):
    host, other, third = (
        new_user(client, "host"),
        new_user(client, "other"),
        new_user(client, "third"),
    )
    state = create(client, host).json()
    aid, code = state["auction"]["id"], state["join_code"]
    join = lambda tok, fc, jc=code: client.post(  # noqa: E731
        f"/api/v1/auctions/{aid}/join",
        json={"join_code": jc, "franchise_code": fc},
        headers=bearer(tok),
    )
    assert join(other, "CSK").json()["error"]["code"] == "FRANCHISE_TAKEN"
    assert join(other, "MI").status_code == 201
    assert join(other, "RR").json()["error"]["code"] == "ALREADY_SEATED"
    assert join(third, "RR", "WRONGCODE").status_code == 404
    assert join(third, "XYZ").json()["error"]["code"] == "UNKNOWN_FRANCHISE"
    # Ordinary participants cannot use host controls.
    for path in ("participants/fill-ai", "lock", "start", "cancel"):
        assert (
            client.post(f"/api/v1/auctions/{aid}/{path}", headers=bearer(other)).status_code == 403
        )
    assert (
        "join_code" not in client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(other)).json()
    )


def test_no_human_means_not_ready(client):
    host = new_user(client, "host")
    aid = create(client, host, host_code=None).json()["auction"]["id"]
    client.post(f"/api/v1/auctions/{aid}/participants/fill-ai", headers=bearer(host))
    checks = {
        c["name"]: c
        for c in client.get(f"/api/v1/auctions/{aid}/readiness", headers=bearer(host)).json()[
            "checks"
        ]
    }
    assert checks["exactly_10_participants"]["ok"] is True
    assert checks["at_least_one_human"]["ok"] is False


@pytest.mark.parametrize(
    ("humans", "mode"), [(1, "SOLO"), (2, "HYBRID"), (3, "HYBRID"), (10, "MULTIPLAYER")]
)
def test_every_human_ai_combination(client, humans, mode):
    codes = ["DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"]
    extra = {f"u{i}": codes[i] for i in range(humans - 1)}
    aid, _ = setup_running(client, extra)
    with get_session_factory()() as db:
        auction = db.get(Auction, uuid.UUID(aid))
        types = db.execute(
            text(
                "SELECT participant_type, count(*) FROM auction_participants "
                "WHERE auction_id = :a GROUP BY 1"
            ),
            {"a": aid},
        ).all()
    assert auction.mode == mode
    assert dict(types) == ({"HUMAN": humans, "AI": 10 - humans} if humans < 10 else {"HUMAN": 10})


def test_seats_frozen_after_lock(client):
    aid, tokens = setup_running(client, {"mi": "MI"})
    r = client.delete(f"/api/v1/auctions/{aid}/participants/2", headers=bearer(tokens["mi"]))
    assert r.json()["error"]["code"] == "AUCTION_LOCKED"
    r = client.put(
        f"/api/v1/auctions/{aid}/configuration",
        json={"rule_mode": "SIMULATION", "assumption_preset": PRESET},
        headers=bearer(tokens["host"]),
    )
    assert r.json()["error"]["code"] == "AUCTION_LOCKED"


# Financial setup -------------------------------------------------------------------------------


def test_lock_builds_balances_squads_and_lots_from_verified_data(client, db):
    aid, _ = setup_running(client)
    csk = balance(db, aid, "CSK")
    assert (
        csk.starting_purse_paise == 434 * CRORE // 10
        and csk.remaining_purse_paise == csk.starting_purse_paise
    )
    assert csk.retained_spend_paise == 816 * CRORE // 10 and csk.total_purse_paise == 125 * CRORE
    assert (csk.squad_count, csk.overseas_count) == (16, 4)
    total = db.scalar(
        select(func.sum(AuctionFranchiseBalance.remaining_purse_paise)).where(
            AuctionFranchiseBalance.auction_id == uuid.UUID(aid)
        )
    )
    assert total == 237_550_000_000
    assert db.scalar(select(func.count()).where(AuctionLot.auction_id == uuid.UUID(aid))) == 369
    assert (
        db.scalar(select(func.count()).where(AuctionSquadEntry.auction_id == uuid.UUID(aid))) == 173
    )


def test_max_affordable_bid_reserves_purse_for_minimum_squad():
    # 12 players, minimum 18: after this purchase 5 slots must stay fundable at 30 lakh each.
    assert max_affordable_bid(SIM_RULES, 10 * CRORE, 12) == 10 * CRORE - 5 * 30 * LAKH
    assert max_affordable_bid(SIM_RULES, 2 * CRORE, 20) == 2 * CRORE


# Bidding ---------------------------------------------------------------------------------------


def test_bid_flow_and_validation(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    assert lot["status"] == "BIDDING" and lot["next_bid_paise"] == lot["reserve_price_paise"]

    wrong = bid(client, aid, t["mi"], lot, amount=lot["reserve_price_paise"] + 1)
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "BID_NOT_NEXT_INCREMENT"
    ok = bid(client, aid, t["mi"], lot)
    assert ok.status_code == 201 and ok.json()["bid"]["sequence"] == 1
    again = bid(client, aid, t["mi"], lot)
    assert again.json()["error"]["code"] == "ALREADY_LEADING"
    stale = bid(client, aid, t["host"], lot, version=0)
    assert stale.json()["error"]["code"] == "STALE_STATE"
    lower = bid(client, aid, t["host"], lot, amount=lot["reserve_price_paise"])
    assert lower.json()["error"]["code"] == "BID_NOT_HIGHER"
    raised = bid(client, aid, t["host"], lot)
    assert raised.status_code == 201
    assert raised.json()["lot"]["current_bid_paise"] == lot["reserve_price_paise"] + 20 * LAKH

    outsider = new_user(client, "outsider")
    r = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/bids",
        json={"amount_paise": 1, "expected_lot_version": 0, "idempotency_key": "abcdefgh"},
        headers=bearer(outsider),
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "NOT_PARTICIPANT"
    reasons = set(db.scalars(select(AuctionBidRejection.reason_code)))
    assert {"BID_NOT_NEXT_INCREMENT", "ALREADY_LEADING", "STALE_STATE", "BID_NOT_HIGHER"} <= reasons


def test_rejected_bids_do_not_change_financial_state(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    before = (
        balance(db, aid, "MI").remaining_purse_paise,
        balance(db, aid, "CSK").remaining_purse_paise,
    )
    for _ in range(3):
        assert bid(client, aid, t["mi"], lot, amount=7).status_code == 422
    db.expire_all()
    row = db.get(AuctionLot, uuid.UUID(lot["lot_id"]))
    assert row.bid_count == 0 and row.current_bid_paise is None
    assert (
        balance(db, aid, "MI").remaining_purse_paise,
        balance(db, aid, "CSK").remaining_purse_paise,
    ) == before
    assert db.scalar(select(func.count()).select_from(AuctionBid)) == 0
    assert db.scalar(select(func.count()).select_from(AuctionBidRejection)) == 3


def test_purse_limit_prevents_overspend(client):
    # MI has the smallest verified purse (2.75 crore); the first lot reserves at 2 crore.
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    amounts = []
    for who in ("mi", "host", "mi", "host"):
        r = bid(client, aid, t[who], lot)
        assert r.status_code == 201, r.text
        amounts.append(r.json()["bid"]["amount_paise"])
    assert amounts == [2 * CRORE, 22 * CRORE // 10, 24 * CRORE // 10, 26 * CRORE // 10]
    over = bid(client, aid, t["mi"], lot)  # 2.8 crore > 2.75 crore available
    assert over.status_code == 409 and over.json()["error"]["code"] == "INSUFFICIENT_PURSE"


def test_overseas_limit_and_sold_processing(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])  # lot 1: overseas player, reserve 2 crore
    assert lot["is_overseas"] is True
    assert bid(client, aid, t["mi"], lot).status_code == 201
    sold = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/sell", headers=bearer(t["host"])
    )
    assert sold.status_code == 200 and sold.json()["auction"]["status"] == "SOLD"

    mi = balance(db, aid, "MI")
    assert (
        mi.spent_paise == 2 * CRORE and mi.remaining_purse_paise == 275 * CRORE // 100 - 2 * CRORE
    )
    assert (mi.squad_count, mi.overseas_count) == (21, 8)
    result = db.scalar(
        select(AuctionResult).where(AuctionResult.lot_id == uuid.UUID(lot["lot_id"]))
    )
    assert result.outcome == "SOLD" and result.price_paise == 2 * CRORE and result.winning_bid_id
    entry = db.scalar(
        select(AuctionSquadEntry).where(AuctionSquadEntry.lot_id == uuid.UUID(lot["lot_id"]))
    )
    assert entry.source == "AUCTION" and entry.franchise_id == mi.franchise_id

    again = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/sell", headers=bearer(t["host"])
    )
    assert again.status_code == 409  # cannot be sold twice

    lot2 = present_and_open(client, aid, t["host"])  # another overseas player
    r = bid(client, aid, t["mi"], lot2)
    assert r.json()["error"]["code"] == "OVERSEAS_LIMIT_REACHED"

    events = [
        e["event_type"]
        for e in client.get(f"/api/v1/auctions/{aid}/events", headers=bearer(t["mi"])).json()
    ]
    i = events.index("lot.sold")
    assert events[i : i + 3] == ["lot.sold", "purse.updated", "squad.updated"]


def test_double_sale_blocked_by_database(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    bid(client, aid, t["mi"], lot)
    client.post(f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/sell", headers=bearer(t["host"]))
    entry = db.scalar(
        select(AuctionSquadEntry).where(AuctionSquadEntry.lot_id == uuid.UUID(lot["lot_id"]))
    )
    csk = balance(db, aid, "CSK")
    db.add(
        AuctionSquadEntry(
            auction_id=entry.auction_id,
            franchise_id=csk.franchise_id,
            player_id=entry.player_id,
            source="AUCTION",
            price_paise=1,
            is_overseas=True,
            lot_id=entry.lot_id,
            created_at=utc_now(),
        )
    )
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_unsold_and_withdrawn_processing(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    assert (
        client.post(
            f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/sell", headers=bearer(t["host"])
        ).json()["error"]["code"]
        == "NO_BIDS"
    )
    before = balance(db, aid, "MI").remaining_purse_paise
    r = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/unsold", headers=bearer(t["host"])
    )
    assert r.json()["auction"]["status"] == "UNSOLD"
    assert balance(db, aid, "MI").remaining_purse_paise == before
    assert (
        db.scalar(
            select(AuctionResult.outcome).where(AuctionResult.lot_id == uuid.UUID(lot["lot_id"]))
        )
        == "UNSOLD"
    )

    lot2 = present_and_open(client, aid, t["host"])
    bid(client, aid, t["mi"], lot2)
    has_bids = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot2['lot_id']}/unsold", headers=bearer(t["host"])
    )
    assert has_bids.json()["error"]["code"] == "HAS_BIDS"
    assert (
        client.post(
            f"/api/v1/auctions/{aid}/lots/{lot2['lot_id']}/withdraw", headers=bearer(t["host"])
        ).json()["error"]["code"]
        == "CANNOT_WITHDRAW"
    )

    queued = db.scalar(
        select(AuctionLot).where(
            AuctionLot.auction_id == uuid.UUID(aid), AuctionLot.lot_number == 10
        )
    )
    r = client.post(f"/api/v1/auctions/{aid}/lots/{queued.id}/withdraw", headers=bearer(t["host"]))
    assert r.status_code == 200
    db.expire_all()
    assert db.get(AuctionLot, queued.id).status == "WITHDRAWN"
    assert (
        db.scalar(select(AuctionResult.outcome).where(AuctionResult.lot_id == queued.id))
        == "WITHDRAWN"
    )


def test_unsold_players_return_only_when_rules_allow(client, db):
    aid, t = setup_running(client)
    lot = present_and_open(client, aid, t["host"])
    client.post(f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/unsold", headers=bearer(t["host"]))
    early = client.post(f"/api/v1/auctions/{aid}/rounds/next", headers=bearer(t["host"]))
    assert early.json()["error"]["code"] == "ROUND_IN_PROGRESS"
    with get_engine().begin() as conn:  # shortcut: resolve the rest of round 1 as withdrawn
        conn.execute(
            text(
                "UPDATE auction_lots SET status = 'WITHDRAWN' "
                "WHERE auction_id = :a AND status = 'QUEUED'"
            ),
            {"a": aid},
        )
    r = client.post(f"/api/v1/auctions/{aid}/rounds/next", headers=bearer(t["host"]))
    assert r.status_code == 200 and r.json()["auction"]["round"] == 2
    again = present_and_open(client, aid, t["host"])
    assert again["player_id"] == lot["player_id"] and again["round"] == 2
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "UPDATE auctions SET effective_rules = jsonb_set(effective_rules, "
                "'{values,unsold_rerun_allowed}', 'false') WHERE id = :a"
            ),
            {"a": aid},
        )
    client.post(f"/api/v1/auctions/{aid}/lots/{again['lot_id']}/unsold", headers=bearer(t["host"]))
    denied = client.post(f"/api/v1/auctions/{aid}/rounds/next", headers=bearer(t["host"]))
    assert denied.json()["error"]["code"] == "RULE_DISALLOWS"


def test_validator_squad_capacity_branch():
    base = dict(
        auction_status="BIDDING_OPEN",
        current_lot_id=1,
        lot_id=1,
        lot_status="BIDDING",
        lot_version=3,
        lot_deadline=utc_now() + timedelta(seconds=10),
        lot_is_overseas=False,
        reserve_paise=30 * LAKH,
        current_bid_paise=None,
        leading_franchise_id=None,
        bidder_franchise_id="X",
        squad_count=25,
        overseas_count=0,
        remaining_purse_paise=5 * CRORE,
        amount_paise=30 * LAKH,
        expected_lot_version=3,
        now=utc_now(),
    )
    with pytest.raises(BidRejected) as exc:
        validate_bid(SIM_RULES, BidContext(**base))
    assert exc.value.code == "SQUAD_FULL"
    base.update(squad_count=24)
    assert validate_bid(SIM_RULES, BidContext(**base)) == 30 * LAKH


# Clock, pause and resume -----------------------------------------------------------------------


def test_server_clock_closes_lots_and_rejects_late_bids(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    bid(client, aid, t["mi"], lot)
    db.expire_all()
    deadline = db.get(AuctionLot, uuid.UUID(lot["lot_id"])).deadline_at
    late = deadline + timedelta(seconds=1)
    host = db.scalar(select(User).where(User.email == "host@example.com"))
    with pytest.raises(BidRejected) as exc:
        state = client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(t["host"])).json()[
            "current_lot"
        ]
        service.submit_bid(
            db,
            uuid.UUID(aid),
            host,
            uuid.UUID(lot["lot_id"]),
            state["next_bid_paise"],
            state["version"],
            uuid.uuid4().hex,
            late,
        )
    assert exc.value.code == "BIDDING_CLOSED"
    with get_session_factory()() as s:
        assert service.resolve_expired(s, deadline - timedelta(seconds=1)) == []
        assert service.resolve_expired(s, late) == [uuid.UUID(aid)]
        assert service.resolve_expired(s, late) == []  # idempotent
    state = client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(t["host"])).json()
    assert state["auction"]["status"] == "SOLD"
    assert balance(db, aid, "MI").spent_paise == lot["reserve_price_paise"]


def test_pause_freezes_clock_and_bidding(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    paused = client.post(f"/api/v1/auctions/{aid}/pause", headers=bearer(t["host"])).json()
    assert (
        paused["auction"]["status"] == "PAUSED"
        and paused["auction"]["paused_from"] == "BIDDING_OPEN"
    )
    assert bid(client, aid, t["mi"], lot).json()["error"]["code"] == "AUCTION_NOT_ACCEPTING_BIDS"
    with get_session_factory()() as s:
        assert service.resolve_expired(s, utc_now() + timedelta(hours=1)) == []
    resumed = client.post(f"/api/v1/auctions/{aid}/resume", headers=bearer(t["host"])).json()
    assert resumed["auction"]["status"] == "BIDDING_OPEN"
    assert resumed["current_lot"]["deadline_at"] is not None
    assert bid(client, aid, t["mi"], lot).status_code == 201


# Concurrency and idempotency --------------------------------------------------------------------


def test_concurrent_bids_accept_exactly_one(client, db):
    codes = ["DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"]
    aid, tokens = setup_running(client, {f"u{i}": codes[i] for i in range(9)})
    lot = present_and_open(client, aid, tokens["host"])
    users = list(db.scalars(select(User)))
    state = client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(tokens["host"])).json()[
        "current_lot"
    ]
    barrier = threading.Barrier(len(users))
    outcomes: list[str] = []
    lock = threading.Lock()

    def attempt(user):
        with get_session_factory()() as s:
            barrier.wait()
            try:
                service.submit_bid(
                    s,
                    uuid.UUID(aid),
                    user,
                    uuid.UUID(lot["lot_id"]),
                    state["next_bid_paise"],
                    state["version"],
                    uuid.uuid4().hex,
                    utc_now(),
                )
                s.commit()
                code = "ACCEPTED"
            except BidRejected as exc:
                code = exc.code
        with lock:
            outcomes.append(code)

    threads = [threading.Thread(target=attempt, args=(u,)) for u in users]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert outcomes.count("ACCEPTED") == 1
    assert set(outcomes) - {"ACCEPTED"} == {"STALE_STATE"}
    db.expire_all()
    row = db.get(AuctionLot, uuid.UUID(lot["lot_id"]))
    assert row.bid_count == 1 and row.version == state["version"] + 1
    assert db.scalar(select(func.count()).select_from(AuctionBid)) == 1


def test_duplicate_submissions_are_idempotent(client, db):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    first = bid(client, aid, t["mi"], lot, key="dup-key-0001")
    assert first.status_code == 201 and first.json()["replayed"] is False
    state = client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(t["mi"])).json()[
        "current_lot"
    ]
    replay = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/bids",
        headers=bearer(t["mi"]),
        json={
            "amount_paise": first.json()["bid"]["amount_paise"],
            "expected_lot_version": 0,
            "idempotency_key": "dup-key-0001",
        },
    )
    assert replay.status_code == 201 and replay.json()["replayed"] is True
    assert replay.json()["bid"]["id"] == first.json()["bid"]["id"]
    misuse = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/bids",
        headers=bearer(t["mi"]),
        json={
            "amount_paise": state["next_bid_paise"],
            "expected_lot_version": state["version"],
            "idempotency_key": "dup-key-0001",
        },
    )
    assert misuse.status_code == 422 and misuse.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert db.scalar(select(func.count()).select_from(AuctionBid)) == 1

    # Concurrent replays of one key from the same participant produce one bid.
    lot_state = client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(t["host"])).json()[
        "current_lot"
    ]
    host = db.scalar(select(User).where(User.email == "host@example.com"))
    ids, barrier = [], threading.Barrier(5)

    def replay_same():
        with get_session_factory()() as s:
            barrier.wait()
            out = service.submit_bid(
                s,
                uuid.UUID(aid),
                host,
                uuid.UUID(lot["lot_id"]),
                lot_state["next_bid_paise"],
                lot_state["version"],
                "host-key-123",
                utc_now(),
            )
            s.commit()
            ids.append(out.bid.id)

    threads = [threading.Thread(target=replay_same) for _ in range(5)]
    [th.start() for th in threads]
    [th.join() for th in threads]
    assert len(set(ids)) == 1
    assert db.scalar(select(func.count()).select_from(AuctionBid)) == 2


def test_accepted_bids_are_immutable(client):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    bid(client, aid, t["mi"], lot)
    for statement in ("UPDATE auction_bids SET amount_paise = 1", "DELETE FROM auction_bids"):
        with pytest.raises(DBAPIError) as exc, get_engine().begin() as conn:
            conn.execute(text(statement))
        assert "immutable" in str(exc.value)


def test_failed_settlement_rolls_back_everything(client, db, monkeypatch):
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    bid(client, aid, t["mi"], lot)
    before = balance(db, aid, "MI")
    snapshot = (before.spent_paise, before.squad_count, before.overseas_count)
    real_emit = service.emit

    def failing_emit(session, auction, event_type, payload, now):
        if event_type == "squad.updated":
            raise RuntimeError("simulated crash mid-settlement")
        return real_emit(session, auction, event_type, payload, now)

    monkeypatch.setattr(service, "emit", failing_emit)
    host = db.scalar(select(User).where(User.email == "host@example.com"))
    with get_session_factory()() as s:
        with pytest.raises(RuntimeError):
            service.hammer(s, uuid.UUID(aid), host, uuid.UUID(lot["lot_id"]), "sold", utc_now())
        s.rollback()
    after = balance(db, aid, "MI")
    assert (after.spent_paise, after.squad_count, after.overseas_count) == snapshot
    assert db.scalar(select(func.count()).select_from(AuctionResult)) == 0
    assert db.get(AuctionLot, uuid.UUID(lot["lot_id"])).status == "BIDDING"


# Completion and results ------------------------------------------------------------------------


def test_completion_requires_finished_queue(client, db):
    aid, t = setup_running(client)
    assert (
        client.post(f"/api/v1/auctions/{aid}/complete", headers=bearer(t["host"])).json()["error"][
            "code"
        ]
        == "AUCTION_NOT_FINISHED"
    )
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE auction_lots SET status = 'WITHDRAWN' WHERE auction_id = :a"), {"a": aid}
        )
    done = client.post(f"/api/v1/auctions/{aid}/complete", headers=bearer(t["host"]))
    assert done.status_code == 200 and done.json()["auction"]["status"] == "COMPLETED"
    assert (
        client.post(f"/api/v1/auctions/{aid}/lots/present", headers=bearer(t["host"])).status_code
        == 409
    )
    results = client.get(f"/api/v1/auctions/{aid}/results", headers=bearer(t["host"])).json()
    assert len(results["franchises"]) == 10
    assert sum(len(f["squad"]) for f in results["franchises"]) == 173


# Authorization ---------------------------------------------------------------------------------


def test_auction_endpoints_require_authentication(client):
    fake = uuid.uuid4()
    for method, path in [
        ("get", "/api/v1/auctions"),
        ("post", "/api/v1/auctions"),
        ("get", f"/api/v1/auctions/{fake}/state"),
        ("post", f"/api/v1/auctions/{fake}/start"),
        ("get", "/api/v1/auction-rulesets"),
        ("post", f"/api/v1/auctions/{fake}/ws-ticket"),
    ]:
        assert getattr(client, method)(path).status_code == 401, path


def test_non_members_cannot_see_or_control(client):
    aid, t = setup_running(client, {"mi": "MI"})
    stranger = new_user(client, "stranger")
    for path in ("state", "bids", "results", "events", "readiness"):
        assert (
            client.get(f"/api/v1/auctions/{aid}/{path}", headers=bearer(stranger)).status_code
            == 404
        )
    assert client.post(f"/api/v1/auctions/{aid}/pause", headers=bearer(stranger)).status_code == 403
    assert client.post(f"/api/v1/auctions/{aid}/pause", headers=bearer(t["mi"])).status_code == 403
    assert (
        client.get(f"/api/v1/auctions/{aid}/bid-rejections", headers=bearer(t["mi"])).status_code
        == 403
    )
    assert (
        client.post(f"/api/v1/auctions/{aid}/ws-ticket", headers=bearer(stranger)).status_code
        == 404
    )


# WebSockets ------------------------------------------------------------------------------------


def ws_url(client, aid, token):
    ticket = client.post(f"/api/v1/auctions/{aid}/ws-ticket", headers=bearer(token)).json()[
        "ticket"
    ]
    return f"/api/v1/auctions/{aid}/ws?ticket={ticket}"


def test_websocket_snapshot_live_events_and_resync(client):
    aid, t = setup_running(client, {"mi": "MI"})
    with client.websocket_connect(ws_url(client, aid, t["mi"])) as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot" and first["state"]["auction"]["status"] == "RUNNING"
        seq = first["sequence"]
        lot = present_and_open(client, aid, t["host"])
        bid(client, aid, t["mi"], lot)
        seen = []
        while "bid.accepted" not in seen:
            msg = ws.receive_json()
            assert msg["type"] == "event" and msg["sequence"] > seq
            seq = msg["sequence"]
            seen.append(msg["event_type"])
        assert seen == ["lot.presented", "bidding.opened", "bid.accepted"]

        ws.send_json({"type": "resync", "after": first["sequence"]})  # reconnect-style replay
        replay = [ws.receive_json()["event_type"] for _ in range(3)]
        assert replay == ["lot.presented", "bidding.opened", "bid.accepted"]
        ws.send_json({"type": "resync"})
        snap = ws.receive_json()
        assert snap["type"] == "snapshot" and snap["state"]["current_lot"]["bid_count"] == 1


def test_websocket_rejects_bad_tickets_and_origins(client):
    from starlette.websockets import WebSocketDisconnect

    aid, t = setup_running(client, {"mi": "MI"})
    for url in (f"/api/v1/auctions/{aid}/ws", f"/api/v1/auctions/{aid}/ws?ticket=garbage"):
        with pytest.raises(WebSocketDisconnect) as exc, client.websocket_connect(url) as ws:
            ws.receive_json()
        assert exc.value.code == 4401
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(
            ws_url(client, aid, t["mi"]), headers={"Origin": "https://evil.example"}
        ) as ws,
    ):
        ws.receive_json()
    assert exc.value.code == 4403
    other = setup_second_auction(client)
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(ws_url(client, aid, t["mi"]).replace(aid, other)) as ws,
    ):
        ws.receive_json()
    assert exc.value.code == 4401
    # A revoked session cannot open a socket even with a fresh-looking ticket.
    url = ws_url(client, aid, t["mi"])
    client.post("/api/v1/auth/logout-all", headers=bearer(t["mi"]))
    with pytest.raises(WebSocketDisconnect) as exc, client.websocket_connect(url) as ws:
        ws.receive_json()
    assert exc.value.code == 4401


def setup_second_auction(client) -> str:
    token = new_user(client, "second")
    return create(client, token, host_code="RR").json()["auction"]["id"]


# Regression ------------------------------------------------------------------------------------


def test_auctions_do_not_modify_phase2_catalogue(client, db):
    tables = [
        "players",
        "player_auction_records",
        "franchise_season_rosters",
        "franchise_seasons",
        "franchises",
    ]

    # Table names are fixed constants above, never user input.
    def fingerprint():
        with get_engine().connect() as conn:
            return {
                t: conn.execute(
                    text(f"SELECT md5(string_agg(t::text, ',' ORDER BY t::text)) FROM {t} t")  # noqa: S608
                ).scalar()
                for t in tables
            }

    before = fingerprint()
    aid, t = setup_running(client, {"mi": "MI"})
    lot = present_and_open(client, aid, t["host"])
    bid(client, aid, t["mi"], lot)
    client.post(f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/sell", headers=bearer(t["host"]))
    assert fingerprint() == before
