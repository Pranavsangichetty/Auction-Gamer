"""Phase 8A: Hybrid and Multiplayer room foundation on the existing auction engine."""

import threading
import uuid

import pytest
from sqlalchemy import func, select

from app.auctions.models import Auction, AuctionEvent, AuctionParticipant
from app.catalog.models import Franchise
from app.cfai.coordinator import run_for_auction
from app.cfai.models import CfaiDecision
from app.cfai.personalities import PERSONALITIES
from tests.conftest import bearer
from tests.test_auctions import PRESET, bid, new_user, present_and_open
from tests.test_solo_auction import solo

pytestmark = pytest.mark.usefixtures("imported_dataset")
CODES = ["CSK", "DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"]


def room(client, token, mode, host_code="CSK", **extra):
    body = {
        "name": f"{mode.title()} Room",
        "rule_mode": "SIMULATION",
        "assumption_preset": PRESET,
        "room_mode": mode,
        **extra,
    }
    if host_code:
        body["host_franchise_code"] = host_code
    return client.post("/api/v1/auctions", json=body, headers=bearer(token))


def join(client, aid, code, token, franchise):
    return client.post(
        f"/api/v1/auctions/{aid}/join",
        json={"join_code": code, "franchise_code": franchise},
        headers=bearer(token),
    )


def open_room(client, mode, humans=1):
    """Host on CSK plus humans-1 joiners on the next franchises. Returns (aid, code, tokens)."""
    host = new_user(client, f"host{uuid.uuid4().hex[:6]}")
    state = room(client, host, mode).json()
    aid, code = state["auction"]["id"], state["join_code"]
    tokens = [host]
    for franchise in CODES[1:humans]:
        t = new_user(client, f"p{uuid.uuid4().hex[:8]}")
        r = join(client, aid, code, t, franchise)
        assert r.status_code == 201, r.text
        tokens.append(t)
    return aid, code, tokens


def seats(db, aid):
    db.expire_all()
    return db.execute(
        select(AuctionParticipant, Franchise.code)
        .join(Franchise, Franchise.id == AuctionParticipant.franchise_id)
        .where(AuctionParticipant.auction_id == uuid.UUID(aid))
        .order_by(AuctionParticipant.seat_number)
    ).all()


def sequence(db, aid):
    db.expire_all()
    return db.get(Auction, uuid.UUID(aid)).event_sequence


def post(client, aid, path, token):
    return client.post(f"/api/v1/auctions/{aid}/{path}", headers=bearer(token))


# Creation ----------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["HYBRID", "MULTIPLAYER"])
def test_room_is_created_with_only_the_host_seated(client, db, mode):
    token = new_user(client, "host")
    r = room(client, token, mode)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["auction"]["mode"] == mode and body["auction"]["status"] == "CONFIGURING"
    rows = seats(db, body["auction"]["id"])
    assert [(p.participant_type, c) for p, c in rows] == [("HUMAN", "CSK")]
    assert body["join_code"]  # the host can share it
    checks = {c["name"]: c for c in body["readiness"]}
    assert checks["room_mode_seats"]["ok"] is False


@pytest.mark.parametrize(
    ("extra", "status", "code"),
    [
        ({"host_code": None}, 422, "HOST_SEAT_REQUIRED"),
        ({"assumption_preset": None}, 422, "RULES_INCOMPLETE"),
        ({"room_mode": "SOLO"}, 422, None),  # Solo rooms use POST /auctions/solo
        ({"season_year": 2025, "assumption_preset": None}, 409, "SEASON_DATA_INCOMPLETE"),
        ({"season_year": 2099}, 404, "SEASON_NOT_FOUND"),
        ({"host_code": "XYZ"}, 422, "UNKNOWN_FRANCHISE"),
    ],
)
def test_invalid_room_requests_create_nothing(client, db, extra, status, code):
    token = new_user(client, "host")
    host_code = extra.pop("host_code", "CSK")
    mode = extra.pop("room_mode", "HYBRID")
    r = room(client, token, mode, host_code=host_code, **extra)
    assert r.status_code == status, r.text
    if code:
        assert r.json()["error"]["code"] == code
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(Auction)) == 0
    assert db.scalar(select(func.count()).select_from(AuctionParticipant)) == 0


# Hybrid ----------------------------------------------------------------------------------


def test_hybrid_needs_two_humans_and_a_failed_lock_adds_no_ai(client, db):
    aid, _, (host,) = open_room(client, "HYBRID", humans=1)
    before = sequence(db, aid)
    for path in ("lock", "participants/fill-ai"):
        r = post(client, aid, path, host)
        assert r.status_code == 409 and r.json()["error"]["code"] == "NOT_ENOUGH_HUMANS", r.text
    assert len(seats(db, aid)) == 1 and sequence(db, aid) == before
    assert db.get(Auction, uuid.UUID(aid)).status == "CONFIGURING"


def test_hybrid_lock_fills_every_vacant_seat_with_ai(client, db):
    aid, code, tokens = open_room(client, "HYBRID", humans=3)
    humans_before = {(p.user_id, c) for p, c in seats(db, aid)}
    r = post(client, aid, "lock", tokens[0])
    assert r.status_code == 200, r.text
    assert r.json()["auction"]["status"] == "READY" and r.json()["auction"]["mode"] == "HYBRID"
    rows = seats(db, aid)
    assert len(rows) == 10 and sorted(c for _, c in rows) == CODES
    humans = {(p.user_id, c) for p, c in rows if p.participant_type == "HUMAN"}
    ai = [p for p, _ in rows if p.participant_type == "AI"]
    assert humans == humans_before and len(ai) == 7  # AI never took a human seat
    assert all(p.user_id is None for p in ai)
    # Every AI seat keeps a CFAI personality; human seats have none.
    view = client.get(f"/api/v1/auctions/{aid}/ai/seats", headers=bearer(tokens[0])).json()
    for s in view["seats"]:
        if s["participant_type"] == "AI":
            assert s["personality"] in PERSONALITIES
        else:
            assert s["personality"] is None
    # Joining after lock is rejected and changes nothing.
    late = new_user(client, "late")
    before = sequence(db, aid)
    r = join(client, aid, code, late, "MI")
    assert r.status_code == 409 and r.json()["error"]["code"] == "AUCTION_LOCKED"
    assert sequence(db, aid) == before


def test_hybrid_allows_at_most_nine_humans(client, db):
    aid, code, tokens = open_room(client, "HYBRID", humans=9)
    tenth = new_user(client, "tenth")
    before = sequence(db, aid)
    r = join(client, aid, code, tenth, "SRH")
    assert r.status_code == 409 and r.json()["error"]["code"] == "HUMAN_SEATS_FULL", r.text
    assert sequence(db, aid) == before
    assert post(client, aid, "lock", tokens[0]).status_code == 200
    rows = seats(db, aid)
    assert sum(p.participant_type == "AI" for p, _ in rows) == 1
    assert [c for p, c in rows if p.participant_type == "AI"] == ["SRH"]


def test_hybrid_runs_through_the_existing_lifecycle_and_cfai(client, db):
    aid, _, tokens = open_room(client, "HYBRID", humans=2)
    host, guest = tokens
    assert post(client, aid, "lock", host).status_code == 200
    assert post(client, aid, "start", host).status_code == 200
    lot = present_and_open(client, aid, host)
    r = bid(client, aid, guest, lot)
    assert r.status_code == 201, r.text
    # CFAI evaluates only AI seats and never bids for a human franchise.
    from tests.test_cfai_coordinator import _now

    _, now = _now(db, aid)
    run_for_auction(db, uuid.UUID(aid), now)
    human_ids = {p.id for p, _ in seats(db, aid) if p.participant_type == "HUMAN"}
    decided = set(
        db.scalars(
            select(CfaiDecision.participant_id).where(CfaiDecision.auction_id == uuid.UUID(aid))
        )
    )
    assert decided and not decided & human_ids


# Multiplayer -----------------------------------------------------------------------------


def test_multiplayer_never_adds_ai_and_needs_ten_humans(client, db):
    aid, code, tokens = open_room(client, "MULTIPLAYER", humans=9)
    before = sequence(db, aid)
    r = post(client, aid, "participants/fill-ai", tokens[0])
    assert r.status_code == 409 and r.json()["error"]["code"] == "AI_NOT_ALLOWED"
    r = post(client, aid, "lock", tokens[0])
    assert r.status_code == 409 and r.json()["error"]["code"] == "NOT_READY"
    assert "room_mode_seats" in r.json()["error"]["message"]
    assert sequence(db, aid) == before and len(seats(db, aid)) == 9
    last = new_user(client, "last")
    assert join(client, aid, code, last, "SRH").status_code == 201
    r = post(client, aid, "lock", tokens[0])
    assert r.status_code == 200, r.text
    rows = seats(db, aid)
    assert len(rows) == 10 and all(p.participant_type == "HUMAN" for p, _ in rows)
    assert len({p.user_id for p, _ in rows}) == 10
    assert post(client, aid, "start", tokens[0]).status_code == 200


# Seat claims -------------------------------------------------------------------------------


def test_duplicate_user_and_duplicate_franchise_are_rejected_without_changes(client, db):
    aid, code, (host, guest) = open_room(client, "HYBRID", humans=2)
    before = sequence(db, aid)
    r = join(client, aid, code, guest, "GT")
    assert r.status_code == 409 and r.json()["error"]["code"] == "ALREADY_SEATED"
    other = new_user(client, "other")
    r = join(client, aid, code, other, "DC")  # DC is held by the guest
    assert r.status_code == 409 and r.json()["error"]["code"] == "FRANCHISE_TAKEN"
    assert sequence(db, aid) == before and len(seats(db, aid)) == 2


def test_concurrent_claims_on_one_franchise_seat_exactly_one(client, db):
    aid, code, _ = open_room(client, "HYBRID", humans=1)
    tokens = [new_user(client, f"race{i}") for i in range(6)]
    results = []

    def claim(t):
        results.append(join(client, aid, code, t, "KKR"))

    threads = [threading.Thread(target=claim, args=(t,)) for t in tokens]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    codes = sorted(r.status_code for r in results)
    assert codes == [201] + [409] * 5, [r.text for r in results]
    assert {r.json()["error"]["code"] for r in results if r.status_code == 409} == {
        "FRANCHISE_TAKEN"
    }
    kkr = [p for p, c in seats(db, aid) if c == "KKR"]
    assert len(kkr) == 1 and kkr[0].participant_type == "HUMAN"


def test_one_user_racing_for_two_franchises_gets_one_seat(client, db):
    aid, code, _ = open_room(client, "HYBRID", humans=1)
    token = new_user(client, "greedy")
    results = []
    threads = [
        threading.Thread(target=lambda f=f: results.append(join(client, aid, code, token, f)))
        for f in ("MI", "RR", "LSG", "GT")
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert sorted(r.status_code for r in results) == [201, 409, 409, 409]
    rows = seats(db, aid)
    assert len(rows) == 2 and len({p.user_id for p, _ in rows}) == 2


def test_unauthorised_seat_and_host_operations_are_rejected(client, db):
    aid, code, (host, guest) = open_room(client, "HYBRID", humans=2)
    before = sequence(db, aid)
    stranger = new_user(client, "stranger")
    assert join(client, aid, "WRONG123", stranger, "MI").status_code == 404
    r = client.post(
        f"/api/v1/auctions/{aid}/join", json={"join_code": code, "franchise_code": "MI"}
    )
    assert r.status_code == 401
    for path in ("lock", "start", "participants/fill-ai", "cancel"):
        assert post(client, aid, path, guest).status_code == 403, path
    # A guest cannot remove the host's seat; only their own or the host can.
    host_seat = next(p.seat_number for p, c in seats(db, aid) if c == "CSK")
    r = client.delete(f"/api/v1/auctions/{aid}/participants/{host_seat}", headers=bearer(guest))
    assert r.status_code == 403
    assert sequence(db, aid) == before and len(seats(db, aid)) == 2
    # The join code is shared with the host only.
    view = client.get(f"/api/v1/auctions/{aid}/state", headers=bearer(guest)).json()
    assert "join_code" not in view


def test_join_after_start_is_rejected(client, db):
    aid, code, tokens = open_room(client, "HYBRID", humans=2)
    assert post(client, aid, "lock", tokens[0]).status_code == 200
    assert post(client, aid, "start", tokens[0]).status_code == 200
    r = join(client, aid, code, new_user(client, "late"), "MI")
    assert r.status_code == 409 and r.json()["error"]["code"] == "AUCTION_LOCKED"


# Regression --------------------------------------------------------------------------------


def test_solo_and_phase_3_auctions_keep_their_behaviour(client, db):
    token = new_user(client, "solo")
    body = solo(client, token).json()
    checks = {c["name"]: c["ok"] for c in body["readiness"]}
    assert body["auction"]["mode"] == "SOLO" and checks["room_mode_seats"] is True
    # Phase 3: no room mode, explicit fill-ai, mode derived at lock.
    host = new_user(client, "legacy")
    state = client.post(
        "/api/v1/auctions",
        json={
            "name": "Legacy",
            "rule_mode": "SIMULATION",
            "assumption_preset": PRESET,
            "host_franchise_code": "CSK",
        },
        headers=bearer(host),
    ).json()
    aid = state["auction"]["id"]
    assert state["auction"]["mode"] is None
    assert post(client, aid, "participants/fill-ai", host).status_code == 200
    r = post(client, aid, "lock", host)
    assert r.status_code == 200 and r.json()["auction"]["mode"] == "SOLO"
    db.expire_all()
    assert (
        db.scalar(
            select(func.count()).where(
                AuctionEvent.auction_id == uuid.UUID(aid),
                AuctionEvent.event_type == "auction.locked",
            )
        )
        == 1
    )


# Room lookup (Phase 8B) --------------------------------------------------------------------


def lookup(client, token, code):
    return client.post(
        "/api/v1/auctions/rooms/lookup", json={"join_code": code}, headers=bearer(token)
    )


def test_room_lookup_previews_seats_without_names(client, db):
    aid, code, tokens = open_room(client, "HYBRID", humans=2)
    stranger = new_user(client, "stranger")
    r = lookup(client, stranger, f"  {code.lower()} ")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["auction_id"] == aid and body["mode"] == "HYBRID" and body["joinable"] is True
    assert (body["humans"], body["min_humans"], body["max_humans"]) == (2, 2, 9)
    occupied = {s["franchise_code"]: s["occupied_by"] for s in body["seats"]}
    assert len(occupied) == 10 and occupied["CSK"] == "HUMAN" and occupied["DC"] == "HUMAN"
    assert occupied["MI"] is None
    assert "display_name" not in repr(body) and "join_code" not in body
    # After lock the preview reports the room as closed and AI seats as AI.
    assert post(client, aid, "lock", tokens[0]).status_code == 200
    after = lookup(client, stranger, code).json()
    assert after["joinable"] is False and after["status"] == "READY"
    assert sum(s["occupied_by"] == "AI" for s in after["seats"]) == 8


def test_room_lookup_rejects_bad_codes_and_hides_solo(client, db):
    token = new_user(client, "seeker")
    assert lookup(client, token, "ZZZZ9999").json()["error"]["code"] == "ROOM_NOT_FOUND"
    assert lookup(client, token, "bad code!").status_code == 422
    r = client.post("/api/v1/auctions/rooms/lookup", json={"join_code": "ABCD1234"})
    assert r.status_code == 401
    solo_code = db.scalar(
        select(Auction.join_code).where(
            Auction.id == uuid.UUID(solo(client, token).json()["auction"]["id"])
        )
    )
    assert lookup(client, token, solo_code).status_code == 404


def test_full_multiplayer_room_is_not_joinable(client, db):
    aid, code, _ = open_room(client, "MULTIPLAYER", humans=10)
    body = lookup(client, new_user(client, "eleventh"), code).json()
    assert body["joinable"] is False and body["humans"] == 10
