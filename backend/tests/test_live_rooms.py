"""Phase 8C: several humans bidding live in Hybrid and Multiplayer rooms on the existing engine."""

import threading
import uuid

import pytest
from sqlalchemy import select

from app.auctions.models import AuctionBid, AuctionEvent, AuctionParticipant
from app.catalog.models import Franchise
from app.cfai.coordinator import run_for_auction
from app.cfai.models import CfaiDecision
from tests.conftest import bearer
from tests.test_auctions import bid, new_user, present_and_open
from tests.test_cfai_coordinator import _now
from tests.test_rooms import join, open_room, post

pytestmark = pytest.mark.usefixtures("imported_dataset")


def running(client, mode, humans):
    aid, code, tokens = open_room(client, mode, humans=humans)
    assert post(client, aid, "lock", tokens[0]).status_code == 200
    assert post(client, aid, "start", tokens[0]).status_code == 200
    return aid, code, tokens


def bids_by_franchise(db, aid):
    db.expire_all()
    return [
        (code, b.participant_type)
        for b, code in db.execute(
            select(AuctionBid, Franchise.code)
            .join(AuctionParticipant, AuctionParticipant.id == AuctionBid.participant_id)
            .join(Franchise, Franchise.id == AuctionParticipant.franchise_id)
            .where(AuctionBid.auction_id == uuid.UUID(aid))
            .order_by(AuctionBid.sequence)
        )
    ]


def state(client, aid, token):
    return client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(token)).json()


def test_two_humans_bid_and_every_member_sees_the_same_lead(client, db):
    aid, _, (host, guest) = running(client, "HYBRID", humans=2)
    lot = present_and_open(client, aid, host)
    assert bid(client, aid, guest, lot).status_code == 201
    assert bid(client, aid, host, lot).status_code == 201
    assert bids_by_franchise(db, aid) == [("DC", "HUMAN"), ("CSK", "HUMAN")]
    seen = [state(client, aid, t)["current_lot"] for t in (host, guest)]
    assert seen[0]["leading_franchise_code"] == seen[1]["leading_franchise_code"] == "CSK"
    assert seen[0]["current_bid_paise"] == seen[1]["current_bid_paise"]
    assert seen[0]["version"] == seen[1]["version"]
    # Each human is identified as themself and nobody else.
    you = [state(client, aid, t)["you"]["franchise_code"] for t in (host, guest)]
    assert you == ["CSK", "DC"]


def test_a_human_cannot_bid_for_another_franchise(client, db):
    aid, _, (host, guest) = running(client, "HYBRID", humans=2)
    lot = present_and_open(client, aid, host)
    current = state(client, aid, guest)["current_lot"]
    body = {
        "amount_paise": current["next_bid_paise"],
        "expected_lot_version": current["version"],
        "idempotency_key": uuid.uuid4().hex,
        "franchise_code": "CSK",  # the API has no way to name another seat
    }
    r = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/bids", json=body, headers=bearer(guest)
    )
    assert r.status_code == 422
    stranger = new_user(client, "stranger")
    body.pop("franchise_code")
    r = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/bids", json=body, headers=bearer(stranger)
    )
    assert r.status_code in (403, 404)
    assert bids_by_franchise(db, aid) == []


def test_concurrent_human_bids_on_one_version_accept_exactly_one(client, db):
    aid, _, tokens = running(client, "MULTIPLAYER", humans=10)
    lot = present_and_open(client, aid, tokens[0])
    current = state(client, aid, tokens[0])["current_lot"]
    results = []

    def go(t):
        results.append(
            bid(client, aid, t, lot, amount=current["next_bid_paise"], version=current["version"])
        )

    threads = [threading.Thread(target=go, args=(t,)) for t in tokens[1:6]]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    codes = sorted(r.status_code for r in results)
    assert codes.count(201) == 1 and len(codes) == 5
    assert all(c == 409 for c in codes if c != 201)
    assert len(bids_by_franchise(db, aid)) == 1


def test_multiplayer_never_produces_ai_decisions_or_bids(client, db):
    aid, _, tokens = running(client, "MULTIPLAYER", humans=10)
    present_and_open(client, aid, tokens[0])
    _, now = _now(db, aid)
    result = run_for_auction(db, uuid.UUID(aid), now)
    assert result.bid_participant_id is None
    db.expire_all()
    assert (
        db.scalars(select(CfaiDecision).where(CfaiDecision.auction_id == uuid.UUID(aid))).all()
        == []
    )
    assert bids_by_franchise(db, aid) == []
    seats = db.scalars(
        select(AuctionParticipant).where(AuctionParticipant.auction_id == uuid.UUID(aid))
    ).all()
    assert len(seats) == 10 and all(p.participant_type == "HUMAN" for p in seats)


def test_hybrid_ai_answers_the_latest_human_bid_for_ai_seats_only(client, db):
    aid, _, (host, guest) = running(client, "HYBRID", humans=2)
    lot = present_and_open(client, aid, host)
    assert bid(client, aid, guest, lot).status_code == 201
    human_bid = state(client, aid, host)["current_lot"]["current_bid_paise"]
    _, now = _now(db, aid)
    run_for_auction(db, uuid.UUID(aid), now)
    db.commit()
    rows = bids_by_franchise(db, aid)
    assert rows[0] == ("DC", "HUMAN")
    ai_rows = rows[1:]
    assert ai_rows and all(kind == "AI" and code not in ("CSK", "DC") for code, kind in ai_rows)
    db.expire_all()
    amounts = db.scalars(
        select(AuctionBid.amount_paise)
        .where(AuctionBid.auction_id == uuid.UUID(aid))
        .order_by(AuctionBid.sequence)
    ).all()
    assert amounts[1] > human_bid  # the AI priced from the human's accepted bid
    humans = set(
        db.scalars(
            select(AuctionParticipant.id).where(
                AuctionParticipant.auction_id == uuid.UUID(aid),
                AuctionParticipant.participant_type == "HUMAN",
            )
        )
    )
    decided = set(
        db.scalars(
            select(CfaiDecision.participant_id).where(CfaiDecision.auction_id == uuid.UUID(aid))
        )
    )
    assert decided and not decided & humans


def test_pause_blocks_bids_for_everyone_and_resume_restores_them(client, db):
    aid, _, (host, guest) = running(client, "HYBRID", humans=2)
    lot = present_and_open(client, aid, host)
    assert post(client, aid, "pause", guest).status_code == 403  # host only
    assert post(client, aid, "pause", host).status_code == 200
    assert state(client, aid, guest)["auction"]["status"] == "PAUSED"
    assert bid(client, aid, guest, lot).status_code == 409
    assert post(client, aid, "resume", host).status_code == 200
    assert state(client, aid, guest)["auction"]["status"] == "BIDDING_OPEN"
    assert bid(client, aid, guest, lot).status_code == 201


def test_guests_cannot_run_the_auction_and_an_ended_auction_takes_no_bids(client, db):
    aid, _, (host, guest) = running(client, "HYBRID", humans=2)
    for path in ("lots/present", "complete", "cancel"):
        assert post(client, aid, path, guest).status_code == 403, path
    lot = present_and_open(client, aid, host)
    assert post(client, aid, "cancel", host).status_code == 200
    r = bid(client, aid, guest, lot)
    assert r.status_code == 409
    assert bids_by_franchise(db, aid) == []


def test_human_seats_cannot_be_taken_or_released_after_lock(client, db):
    aid, code, tokens = running(client, "MULTIPLAYER", humans=10)
    before = db.scalars(
        select(AuctionParticipant.user_id).where(AuctionParticipant.auction_id == uuid.UUID(aid))
    ).all()
    intruder = new_user(client, "intruder")
    assert join(client, aid, code, intruder, "MI").json()["error"]["code"] == "AUCTION_LOCKED"
    seat = state(client, aid, tokens[1])["you"]["seat"]
    r = client.delete(f"/api/v1/auctions/{aid}/participants/{seat}", headers=bearer(tokens[0]))
    assert r.status_code == 409
    db.expire_all()
    after = db.scalars(
        select(AuctionParticipant.user_id).where(AuctionParticipant.auction_id == uuid.UUID(aid))
    ).all()
    assert sorted(map(str, after)) == sorted(map(str, before)) and None not in after
    # No event says a seat changed hands.
    kinds = db.scalars(
        select(AuctionEvent.event_type).where(AuctionEvent.auction_id == uuid.UUID(aid))
    ).all()
    assert "participant.left" not in kinds
