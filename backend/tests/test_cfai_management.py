"""Phase 4C: host AI management, private decision history and seat-order fairness."""

import uuid
from collections import Counter
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update

from app.auctions.models import Auction, AuctionEvent, AuctionLot, AuctionParticipant
from app.cfai.coordinator import _rotation, run_for_auction
from app.cfai.models import CfaiDecision
from app.cfai.personalities import PERSONALITY_ORDER
from app.users.models import User
from tests.conftest import bearer
from tests.test_auctions import create, new_user, present_and_open, setup_running

pytestmark = pytest.mark.usefixtures("imported_dataset")
CONFIDENTIAL = ("max_justified", "valuation", "reason_codes", "personality", "ai_profile")


def _pre_lock(client):
    host = new_user(client, "host")
    state = create(client, host).json()
    aid, code = state["auction"]["id"], state["join_code"]
    player = new_user(client, "pat")
    r = client.post(
        f"/api/v1/auctions/{aid}/join",
        json={"join_code": code, "franchise_code": "MI"},
        headers=bearer(player),
    )
    assert r.status_code == 201, r.text
    assert (
        client.post(
            f"/api/v1/auctions/{aid}/participants/fill-ai", headers=bearer(host)
        ).status_code
        == 200
    )
    return aid, host, player


def _seats(client, aid, token):
    return client.get(f"/api/v1/auctions/{aid}/ai/seats", headers=bearer(token))


def _assign(client, aid, token, seat, personality):
    return client.put(
        f"/api/v1/auctions/{aid}/ai/seats/{seat}/personality",
        json={"personality": personality},
        headers=bearer(token),
    )


def _ai_seat(client, aid, host):
    return next(
        s for s in _seats(client, aid, host).json()["seats"] if s["participant_type"] == "AI"
    )


def _human_seat(client, aid, host):
    return next(
        s for s in _seats(client, aid, host).json()["seats"] if s["participant_type"] == "HUMAN"
    )


# Personality assignment --------------------------------------------------------------------


def test_host_lists_seats_with_default_personalities(client):
    aid, host, _ = _pre_lock(client)
    body = _seats(client, aid, host).json()
    assert body["personalities"] == list(PERSONALITY_ORDER) and body["assignable"] is True
    ai = [s for s in body["seats"] if s["participant_type"] == "AI"]
    humans = [s for s in body["seats"] if s["participant_type"] == "HUMAN"]
    assert len(ai) == 8 and len(humans) == 2
    assert all(s["personality_source"] == "SEAT_DEFAULT" for s in ai)
    assert all(s["personality"] == PERSONALITY_ORDER[(s["seat"] - 1) % 6] for s in ai)
    assert all(s["personality"] is None for s in humans)


@pytest.mark.parametrize("personality", PERSONALITY_ORDER)
def test_every_personality_can_be_assigned(client, db, personality):
    aid, host, _ = _pre_lock(client)
    seat = _ai_seat(client, aid, host)["seat"]
    r = _assign(client, aid, host, seat, personality)
    assert r.status_code == 200, r.text
    assert r.json()["personality"] == personality
    assert r.json()["personality_source"] == "ASSIGNED"
    stored = db.scalar(
        select(AuctionParticipant.ai_profile_code).where(
            AuctionParticipant.auction_id == uuid.UUID(aid), AuctionParticipant.seat_number == seat
        )
    )
    assert stored == personality


def test_clearing_restores_the_seat_default(client):
    aid, host, _ = _pre_lock(client)
    seat = _ai_seat(client, aid, host)["seat"]
    _assign(client, aid, host, seat, "AGGRESSIVE_BIDDER")
    r = _assign(client, aid, host, seat, None)
    assert r.status_code == 200
    assert r.json()["personality"] == PERSONALITY_ORDER[(seat - 1) % 6]
    assert r.json()["personality_source"] == "SEAT_DEFAULT"


def test_invalid_assignments_are_rejected(client):
    aid, host, _ = _pre_lock(client)
    human = _human_seat(client, aid, host)["seat"]
    r = _assign(client, aid, host, human, "STRATEGIC_BUYER")
    assert r.status_code == 422 and r.json()["error"]["code"] == "NOT_AI_SEAT"
    seat = _ai_seat(client, aid, host)["seat"]
    r = _assign(client, aid, host, seat, "NOT_A_PERSONALITY")
    assert r.status_code == 422 and r.json()["error"]["code"] == "UNKNOWN_PERSONALITY"
    assert _assign(client, aid, host, seat, "lowercase").status_code == 422


def test_only_the_host_or_an_admin_may_manage_ai(client, db):
    aid, host, player = _pre_lock(client)
    seat = _ai_seat(client, aid, host)["seat"]
    assert _seats(client, aid, player).status_code == 403
    assert _assign(client, aid, player, seat, "STRATEGIC_BUYER").status_code == 403
    outsider = new_user(client, "out")
    assert _seats(client, aid, outsider).status_code == 404
    assert _assign(client, aid, outsider, seat, "STRATEGIC_BUYER").status_code == 404
    admin = new_user(client, "adm")
    db.execute(update(User).where(User.email == "adm@example.com").values(role="admin"))
    db.commit()
    assert _assign(client, aid, admin, seat, "STRATEGIC_BUYER").status_code == 200
    assert (
        client.get(f"/api/v1/auctions/{aid}/ai/decisions", headers=bearer(admin)).status_code == 200
    )


def test_personalities_are_frozen_at_lock(client):
    aid, host, _ = _pre_lock(client)
    seat = _ai_seat(client, aid, host)["seat"]
    assert _assign(client, aid, host, seat, "BOWLING_SPECIALIST").status_code == 200
    assert client.post(f"/api/v1/auctions/{aid}/lock", headers=bearer(host)).status_code == 200
    r = _assign(client, aid, host, seat, "AGGRESSIVE_BIDDER")
    assert r.status_code == 409 and r.json()["error"]["code"] == "AUCTION_LOCKED"
    body = _seats(client, aid, host).json()
    assert body["assignable"] is False
    assert (
        next(s for s in body["seats"] if s["seat"] == seat)["personality"] == "BOWLING_SPECIALIST"
    )


def test_assigned_personality_drives_live_decisions(client, db):
    aid, host, _ = _pre_lock(client)
    seat = _ai_seat(client, aid, host)["seat"]
    _assign(client, aid, host, seat, "YOUNG_TALENT_HUNTER")
    assert client.post(f"/api/v1/auctions/{aid}/lock", headers=bearer(host)).status_code == 200
    assert client.post(f"/api/v1/auctions/{aid}/start", headers=bearer(host)).status_code == 200
    present_and_open(client, aid, host)
    _settle(db, aid)
    rows = client.get(f"/api/v1/auctions/{aid}/ai/decisions", headers=bearer(host)).json()
    mine = [d for d in rows["decisions"] if d["seat"] == seat]
    assert mine and all(d["personality"] == "YOUNG_TALENT_HUNTER" for d in mine)


# Decision history --------------------------------------------------------------------------


def _settle(db, aid):
    """Run the coordinator until every AI seat has passed on the current state."""
    for _ in range(200):
        db.expire_all()
        lot = db.get(AuctionLot, db.get(Auction, uuid.UUID(aid)).current_lot_id)
        now = lot.opened_at + timedelta(seconds=1)
        if run_for_auction(db, uuid.UUID(aid), now).bid_participant_id is None:
            return
    raise AssertionError("AI bidding did not settle")


def _live_with_decisions(client, db):
    aid, tokens = setup_running(client, {"pat": "MI"})
    present_and_open(client, aid, tokens["host"])
    _settle(db, aid)
    return aid, tokens


def test_decision_history_matches_the_records(client, db):
    aid, tokens = _live_with_decisions(client, db)
    r = client.get(f"/api/v1/auctions/{aid}/ai/decisions?limit=500", headers=bearer(tokens["host"]))
    assert r.status_code == 200
    rows = r.json()["decisions"]
    db.expire_all()
    stored = db.scalars(select(CfaiDecision).where(CfaiDecision.auction_id == uuid.UUID(aid))).all()
    assert len(rows) == len(stored) > 0
    by_id = {str(d.id): d for d in stored}
    lot = db.get(AuctionLot, stored[0].lot_id)
    for row in rows:
        d = by_id[row["id"]]
        assert (row["action"], row["amount_paise"], row["reason_codes"]) == (
            d.action,
            d.amount_paise,
            d.reason_codes,
        )
        assert row["personality"] == d.profile_code and row["player_id"] == str(lot.player_id)
        assert row["max_justified_bid_paise"] == d.max_justified_bid_paise
        assert row["franchise_code"] != "MI" and row["franchise_code"] != "CSK"  # AI seats only
        assert (row["action"] == "BID") == (row["amount_paise"] is not None)
    stamps = [row["decided_at"] for row in rows]
    assert stamps == sorted(stamps, reverse=True)
    page = client.get(
        f"/api/v1/auctions/{aid}/ai/decisions?limit=2", headers=bearer(tokens["host"])
    ).json()["decisions"]
    assert len(page) == 2


def test_decision_history_is_isolated_per_auction_and_role(client, db):
    aid, tokens = _live_with_decisions(client, db)
    assert (
        client.get(
            f"/api/v1/auctions/{aid}/ai/decisions", headers=bearer(tokens["pat"])
        ).status_code
        == 403
    )
    other_host = new_user(client, "other")
    other = create(client, other_host, host_code="RR").json()["auction"]["id"]
    # Another auction's host cannot read this one, and their own history is empty.
    assert (
        client.get(f"/api/v1/auctions/{aid}/ai/decisions", headers=bearer(other_host)).status_code
        == 404
    )
    mine = client.get(f"/api/v1/auctions/{other}/ai/decisions", headers=bearer(other_host))
    assert mine.status_code == 200 and mine.json()["decisions"] == []
    assert client.get(f"/api/v1/auctions/{aid}/ai/decisions").status_code == 401


def test_confidential_fields_never_reach_snapshots_events_or_player_apis(client, db):
    aid, tokens = _live_with_decisions(client, db)
    for token in (tokens["pat"], tokens["host"]):
        for path in ("state", "bids", "results", "events", "readiness"):
            r = client.get(f"/api/v1/auctions/{aid}/{path}", headers=bearer(token))
            assert r.status_code == 200, (path, r.text)
            text = r.text.lower()
            for field in CONFIDENTIAL:
                assert field not in text, (path, field)
    # WebSocket frames are built from snapshots and these event payloads.
    payloads = repr(db.scalars(select(AuctionEvent.payload)).all()).lower()
    for field in CONFIDENTIAL:
        assert field not in payloads


# Seat-order fairness -----------------------------------------------------------------------


def _seats_ns(n):
    return [SimpleNamespace(id=i, seat_number=i) for i in range(1, n + 1)]


def _old_rotation(seats, leader_id):
    """The Phase 4B rule, kept here to demonstrate the bias it had."""
    seats = sorted(seats, key=lambda p: p.seat_number)
    leader = next((p for p in seats if p.id == leader_id), None)
    if leader is None:
        return seats
    i = seats.index(leader)
    return seats[i + 1 :] + seats[: i + 1]


def _tie_winner(order_fn, seats, maximum, ladder=1):
    """Two or more bidders with the same maximum: who ends up holding the lot?"""
    price, leader = None, None
    while True:
        nxt = 0 if price is None else price + ladder
        bidder = next(
            (s for s in order_fn(seats, leader) if s.id != leader and nxt <= maximum), None
        )
        if bidder is None:
            return leader
        price, leader = nxt, bidder.id


def test_old_fixed_order_gave_the_lowest_seat_a_systematic_advantage():
    seats = _seats_ns(2)
    firsts = Counter(_old_rotation(seats, None)[0].id for _ in range(100))
    assert firsts == {1: 100}
    wins = Counter(_tie_winner(_old_rotation, seats, maximum=10) for _ in range(100))
    assert len(wins) == 1  # the same seat wins every tied lot


@pytest.mark.parametrize("n", [2, 3, 6, 9])
def test_opening_order_rotates_evenly_across_lots(n):
    seats = _seats_ns(n)
    firsts = Counter(_rotation(seats, None, lot)[0].id for lot in range(1, 6 * n + 1))
    assert set(firsts.values()) == {6}


def test_tied_lots_are_shared_between_equal_bidders():
    seats = _seats_ns(2)
    wins = Counter(
        _tie_winner(lambda s, leader, lot=lot: _rotation(s, leader, lot), seats, maximum=10)
        for lot in range(1, 101)
    )
    assert wins[1] == wins[2] == 50


def test_rotation_still_starts_after_the_leader():
    seats = _seats_ns(4)
    assert [s.id for s in _rotation(seats, 2, 99)] == [3, 4, 1, 2]
    assert _rotation([], None, 5) == []
