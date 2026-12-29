"""Phase 6A: Solo Auction Mode backend foundation."""

import threading
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.auctions.models import (
    Auction,
    AuctionBid,
    AuctionEvent,
    AuctionLot,
    AuctionParticipant,
)
from app.catalog.models import Franchise
from app.cfai.coordinator import ACCEPTED, run_for_auction
from app.cfai.models import CfaiDecision
from app.cfai.personalities import PERSONALITY_ORDER
from tests.conftest import bearer
from tests.test_auctions import PRESET, bid, new_user

pytestmark = pytest.mark.usefixtures("imported_dataset")
CODES = {"CSK", "DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"}


def solo(client, token, franchise="MI", **extra):
    body = {"name": "Solo Test", "franchise_code": franchise, "assumption_preset": PRESET} | extra
    return client.post("/api/v1/auctions/solo", json=body, headers=bearer(token))


def seats(db, aid):
    db.expire_all()
    rows = db.execute(
        select(AuctionParticipant, Franchise.code)
        .join(Franchise, Franchise.id == AuctionParticipant.franchise_id)
        .where(AuctionParticipant.auction_id == uuid.UUID(aid))
        .order_by(AuctionParticipant.seat_number)
    ).all()
    return rows


# Creation ----------------------------------------------------------------------------------


def test_solo_auction_has_one_human_and_nine_ai_seats(client, db):
    token = new_user(client, "solo")
    r = solo(client, token, franchise="rcb")
    assert r.status_code == 201, r.text
    body = r.json()
    aid = body["auction"]["id"]
    rows = seats(db, aid)
    assert len(rows) == 10 and {code for _, code in rows} == CODES
    humans = [(p, c) for p, c in rows if p.participant_type == "HUMAN"]
    assert len(humans) == 1 and humans[0][1] == "RCB"
    assert humans[0][0].user_id is not None
    assert all(p.user_id is None for p, _ in rows if p.participant_type == "AI")
    auction = db.get(Auction, uuid.UUID(aid))
    assert auction.mode == "SOLO" and auction.status == "CONFIGURING"
    ai = [s for s in body["ai_seats"]["seats"] if s["participant_type"] == "AI"]
    assert len(ai) == 9 and all(s["personality"] in PERSONALITY_ORDER for s in ai)
    # Nine seats cover all six personalities under the existing seat default.
    assert {s["personality"] for s in ai} == set(PERSONALITY_ORDER)


def test_explicit_personalities_are_applied(client, db):
    token = new_user(client, "solo")
    chosen = {"CSK": "AGGRESSIVE_BIDDER", "SRH": "BOWLING_SPECIALIST"}
    body = solo(client, token, personalities=chosen).json()
    by_code = {s["franchise_code"]: s for s in body["ai_seats"]["seats"]}
    assert by_code["CSK"]["personality"] == "AGGRESSIVE_BIDDER"
    assert by_code["CSK"]["personality_source"] == "ASSIGNED"
    assert by_code["SRH"]["personality"] == "BOWLING_SPECIALIST"
    assert by_code["DC"]["personality_source"] == "SEAT_DEFAULT"
    assert by_code["MI"]["personality"] is None  # the human seat has none


@pytest.mark.parametrize(
    ("extra", "status", "code"),
    [
        ({"personalities": {"MI": "STRATEGIC_BUYER"}}, 422, "HUMAN_SEAT_HAS_NO_PERSONALITY"),
        ({"personalities": {"CSK": "NOT_REAL"}}, 422, "UNKNOWN_PERSONALITY"),
        ({"personalities": {"XYZ": "STRATEGIC_BUYER"}}, 422, "UNKNOWN_FRANCHISE"),
        ({"franchise_code": "XYZ"}, 422, "UNKNOWN_FRANCHISE"),
        ({"assumption_preset": None}, 422, "RULES_INCOMPLETE"),
        ({"season_year": 2025, "assumption_preset": None}, 409, "SEASON_DATA_INCOMPLETE"),
        ({"season_year": 2099}, 404, "SEASON_NOT_FOUND"),
        ({"rule_mode": "HISTORICAL", "assumption_preset": None}, 422, "RULES_UNVERIFIED"),
        ({"rule_overrides": {"squad_max": 30}}, 422, "RULE_LOCKED"),
    ],
)
def test_invalid_solo_requests_create_nothing(client, db, extra, status, code):
    token = new_user(client, "solo")
    r = solo(client, token, **extra)
    assert r.status_code == status, r.text
    if code:
        assert r.json()["error"]["code"] == code
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Auction)) == 0
    assert db.scalar(select(func.count()).select_from(AuctionParticipant)) == 0


def test_simulation_assumptions_stay_labelled(client):
    token = new_user(client, "solo")
    body = solo(client, token).json()
    assert body["auction"]["rule_mode"] == "SIMULATION"
    assert "SIMULATION_ASSUMPTION" in repr(body)


def test_solo_requires_authentication(client):
    r = client.post("/api/v1/auctions/solo", json={"name": "Solo", "franchise_code": "MI"})
    assert r.status_code == 401


# Seats are fixed ---------------------------------------------------------------------------


def test_solo_seats_cannot_change(client):
    host = new_user(client, "solo")
    body = solo(client, host).json()
    aid, code = body["auction"]["id"], body["join_code"]
    other = new_user(client, "guest")
    r = client.post(
        f"/api/v1/auctions/{aid}/join",
        json={"join_code": code, "franchise_code": "CSK"},
        headers=bearer(other),
    )
    assert r.status_code == 409
    ai_seat = next(s for s in body["ai_seats"]["seats"] if s["participant_type"] == "AI")
    r = client.delete(
        f"/api/v1/auctions/{aid}/participants/{ai_seat['seat']}", headers=bearer(host)
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "SOLO_SEATS_FIXED"
    r = client.post(
        f"/api/v1/auctions/{aid}/participants/host-seat",
        json={"franchise_code": "CSK"},
        headers=bearer(host),
    )
    assert r.status_code == 409


def test_only_the_host_controls_a_solo_auction(client):
    host = new_user(client, "solo")
    aid = solo(client, host).json()["auction"]["id"]
    stranger = new_user(client, "x")
    assert client.post(f"/api/v1/auctions/{aid}/lock", headers=bearer(stranger)).status_code == 403
    assert (
        client.get(f"/api/v1/auctions/{aid}/ai/seats", headers=bearer(stranger)).status_code == 404
    )
    assert client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(stranger)).status_code == 404


# Lifecycle and bidding ---------------------------------------------------------------------


def _running(client, db):
    host = new_user(client, "solo")
    aid = solo(client, host).json()["auction"]["id"]
    ready = client.get(f"/api/v1/auctions/{aid}/readiness", headers=bearer(host)).json()
    assert ready["ready"] is True
    r = client.post(f"/api/v1/auctions/{aid}/lock", headers=bearer(host))
    assert r.status_code == 200 and r.json()["auction"]["mode"] == "SOLO"
    assert client.post(f"/api/v1/auctions/{aid}/start", headers=bearer(host)).status_code == 200
    lot = client.post(f"/api/v1/auctions/{aid}/lots/present", headers=bearer(host)).json()[
        "current_lot"
    ]
    lot = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/open", headers=bearer(host)
    ).json()["current_lot"]
    return aid, host, lot


def _settle(db, aid):
    for _ in range(200):
        db.expire_all()
        lot = db.get(AuctionLot, db.get(Auction, uuid.UUID(aid)).current_lot_id)
        if (
            run_for_auction(
                db, uuid.UUID(aid), lot.opened_at + timedelta(seconds=1)
            ).bid_participant_id
            is None
        ):
            return lot
    raise AssertionError("AI bidding did not settle")


def test_solo_lifecycle_with_human_and_ai_bids(client, db):
    aid, host, lot = _running(client, db)
    r = bid(client, aid, host, lot)
    assert r.status_code == 201, r.text
    final = _settle(db, aid)
    db.expire_all()
    rows = db.scalars(
        select(AuctionBid).where(AuctionBid.lot_id == final.id).order_by(AuctionBid.sequence)
    ).all()
    assert rows[0].participant_type == "HUMAN"
    human = db.scalar(
        select(AuctionParticipant).where(
            AuctionParticipant.auction_id == uuid.UUID(aid),
            AuctionParticipant.participant_type == "HUMAN",
        )
    )
    # Every AI bid came from an AI seat; the human seat never gets an AI decision or AI bid.
    assert all(b.participant_id != human.id for b in rows if b.participant_type == "AI")
    decided = set(
        db.scalars(
            select(CfaiDecision.participant_id).where(CfaiDecision.auction_id == uuid.UUID(aid))
        )
    )
    assert human.id not in decided and len(decided) == 9
    accepted = db.scalars(select(CfaiDecision).where(CfaiDecision.bid_outcome == ACCEPTED)).all()
    assert all(d.amount_paise <= d.max_justified_bid_paise for d in accepted)


def test_human_bids_only_for_their_own_franchise(client, db):
    aid, host, lot = _running(client, db)
    r = bid(client, aid, host, lot)
    assert r.status_code == 201
    db.expire_all()
    placed = db.scalar(select(AuctionBid).where(AuctionBid.participant_type == "HUMAN"))
    mi = db.scalar(select(Franchise.id).where(Franchise.code == "MI"))
    assert placed.franchise_id == mi
    # A non-member cannot bid at all.
    stranger = new_user(client, "x")
    r = client.post(
        f"/api/v1/auctions/{aid}/lots/{lot['lot_id']}/bids",
        json={
            "amount_paise": 10**10,
            "expected_lot_version": 0,
            "idempotency_key": uuid.uuid4().hex,
        },
        headers=bearer(stranger),
    )
    assert r.status_code in (403, 404)


def test_ai_reasoning_stays_private_in_solo(client, db):
    aid, host, lot = _running(client, db)
    _settle(db, aid)
    state = client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(host)).text.lower()
    payloads = repr(db.scalars(select(AuctionEvent.payload)).all()).lower()
    for secret in ("max_justified", "valuation", "reason_codes"):
        assert secret not in state and secret not in payloads


# Concurrency -------------------------------------------------------------------------------


def test_live_auction_and_simulation_reads_are_never_cached(client):
    """Phase 6C: browsers once reused bid history for up to 60 s from a private cache."""
    host = new_user(client, "cache")
    aid = solo(client, host).json()["auction"]["id"]
    for path in (
        f"/api/v1/auctions/{aid}/state",
        f"/api/v1/auctions/{aid}/bids",
        f"/api/v1/auctions/{aid}/events",
        f"/api/v1/auctions/{aid}/results",
        "/api/v1/auctions",
        "/api/v1/simulations",
        "/api/v1/simulation-batches",
        "/api/v1/simulation-benchmarks",
    ):
        r = client.get(path, headers=bearer(host))
        assert r.status_code == 200, (path, r.text)
        assert r.headers["Cache-Control"] == "no-store", path
    # Unauthenticated reads are refused and are not cacheable either.
    r = client.get(f"/api/v1/auctions/{aid}/bids")
    assert r.status_code == 401 and r.headers["Cache-Control"] == "no-store"
    # Static catalogue data keeps its existing private caching.
    assert (
        client.get("/api/v1/seasons", headers=bearer(host))
        .headers["Cache-Control"]
        .startswith("private")
    )


# Concurrency -------------------------------------------------------------------------------


def test_concurrent_solo_creations_stay_independent(client, db):
    token = new_user(client, "solo")
    from tests.conftest import ORIGIN_HEADERS  # noqa: F401  (same client headers as other tests)

    results, errors = [], []

    def create():
        try:
            results.append(solo(client, token))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=create) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not errors and all(r.status_code == 201 for r in results)
    ids = {r.json()["auction"]["id"] for r in results}
    assert len(ids) == 3
    for aid in ids:
        rows = seats(db, aid)
        assert len(rows) == 10 and {c for _, c in rows} == CODES
        assert sum(p.participant_type == "HUMAN" for p, _ in rows) == 1
