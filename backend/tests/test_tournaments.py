"""Phase 9C: tournaments built from completed auctions."""

import threading
import uuid
from collections import Counter

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.db.session import get_engine
from app.tournaments.models import Tournament, TournamentFixture, TournamentFranchise
from app.tournaments.service import round_robin, standings
from tests.conftest import bearer
from tests.test_auctions import new_user
from tests.test_final_results import final, played
from tests.test_live_rooms import running

pytestmark = pytest.mark.usefixtures("imported_dataset")


def create(client, aid, token, **body):
    return client.post(
        f"/api/v1/auctions/{aid}/tournament", json=body or None, headers=bearer(token)
    )


def act(client, tid, path, token):
    return client.post(f"/api/v1/tournaments/{tid}/{path}", headers=bearer(token))


def detail(client, tid, token):
    return client.get(f"/api/v1/tournaments/{tid}", headers=bearer(token))


def result(client, tid, fixture, token, **body):
    return client.post(
        f"/api/v1/tournaments/{tid}/fixtures/{fixture['id']}/result",
        json=body,
        headers=bearer(token),
    )


def started(client):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    t = create(client, aid, tokens[0]).json()
    tid = t["tournament"]["id"]
    assert act(client, tid, "ready", tokens[0]).status_code == 200
    body = act(client, tid, "start", tokens[0]).json()
    return aid, tid, tokens, body


# Fixture generation and standings (pure) -------------------------------------------------

CODES = ["CSK", "DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"]


def test_round_robin_has_no_self_matches_or_duplicate_pairings():
    fixtures = round_robin(CODES)
    assert len(fixtures) == 90
    assert all(home != away for _, home, away in fixtures)
    ordered = [(h, a) for _, h, a in fixtures]
    assert len(set(ordered)) == 90
    unordered = Counter(frozenset(p) for p in ordered)
    assert len(unordered) == 45 and set(unordered.values()) == {2}
    games = Counter(c for _, h, a in fixtures for c in (h, a))
    assert set(games.values()) == {18}
    # Each round has every franchise exactly once.
    for r in range(1, 19):
        teams = [c for rnd, h, a in fixtures if rnd == r for c in (h, a)]
        assert sorted(teams) == sorted(CODES)
    home = Counter(h for _, h, _ in fixtures)
    assert set(home.values()) == {9}
    assert round_robin(list(reversed(CODES))) == fixtures  # deterministic


def _fx(home, away, status, winner=None, score=None):
    return {
        "home_code": home,
        "away_code": away,
        "status": status,
        "winner_code": winner,
        "score": score,
    }


def test_standings_count_only_completed_and_no_result_fixtures():
    rows = standings(
        [
            _fx("CSK", "MI", "COMPLETED", "CSK"),
            _fx("MI", "RR", "NO_RESULT"),
            _fx("RR", "CSK", "CANCELLED"),
            _fx("CSK", "RR", "SCHEDULED"),
        ],
        ["CSK", "MI", "RR"],
    )
    by = {r["franchise_code"]: r for r in rows}
    assert (by["CSK"]["played"], by["CSK"]["won"], by["CSK"]["points"]) == (1, 1, 2)
    assert (by["MI"]["played"], by["MI"]["lost"], by["MI"]["no_result"], by["MI"]["points"]) == (
        2,
        1,
        1,
        1,
    )
    assert (by["RR"]["played"], by["RR"]["no_result"], by["RR"]["points"]) == (1, 1, 1)
    assert [r["franchise_code"] for r in rows] == ["CSK", "MI", "RR"]
    # No scores were recorded, so no net run rate is invented.
    assert all(r["net_run_rate"] is None for r in rows)


def test_net_run_rate_only_when_every_decided_match_has_scores():
    score = {"home_runs": 180, "home_balls": 120, "away_runs": 150, "away_balls": 120}
    rows = {
        r["franchise_code"]: r
        for r in standings([_fx("CSK", "MI", "COMPLETED", "CSK", score)], ["CSK", "MI"])
    }
    assert rows["CSK"]["net_run_rate"] == 1.5 and rows["MI"]["net_run_rate"] == -1.5
    rows = {
        r["franchise_code"]: r
        for r in standings(
            [_fx("CSK", "MI", "COMPLETED", "CSK", score), _fx("MI", "CSK", "COMPLETED", "MI")],
            ["CSK", "MI"],
        )
    }
    assert rows["CSK"]["net_run_rate"] is None and rows["MI"]["net_run_rate"] is None


# Creation ----------------------------------------------------------------------------------


def test_a_completed_auction_creates_one_tournament_with_ten_snapshots(client, db):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    before = final(client, aid, tokens[0]).json()
    r = create(client, aid, tokens[0], name="Hybrid League")
    assert r.status_code == 201, r.text
    body = r.json()
    t = body["tournament"]
    assert t["status"] == "DRAFT" and t["season_year"] == 2026 and t["room_mode"] == "HYBRID"
    assert t["schedule_type"] == "GENERATED" and t["scoring_policy"]["status"] == "GAME_POLICY"
    assert len(body["franchises"]) == 10
    assert len({f["franchise_code"] for f in body["franchises"]}) == 10
    assert body["fixtures"] == []
    by_code = {f["franchise_code"]: f for f in before["franchises"]}
    for f in body["franchises"]:
        snap = f["squad_snapshot"]
        src = by_code[f["franchise_code"]]
        assert snap["squad"] == src["squad"] and snap["spent_paise"] == src["spent_paise"]
        assert f["controller_type"] == src["controller"]["participant_type"]
    # Repeating the request returns the same tournament and creates nothing.
    again = create(client, aid, tokens[0])
    assert again.status_code == 200 and again.json()["tournament"]["id"] == t["id"]
    assert (
        db.scalar(
            select(func.count())
            .select_from(Tournament)
            .where(Tournament.auction_id == uuid.UUID(aid))
        )
        == 1
    )
    # The auction's final results are unchanged by creating the tournament.
    assert final(client, aid, tokens[1]).json() == before


def test_concurrent_creation_makes_exactly_one_tournament(client, db):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    codes = []

    def go():
        codes.append(create(client, aid, tokens[0]).status_code)

    threads = [threading.Thread(target=go) for _ in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(60)
    assert sorted(codes).count(201) == 1 and set(codes) <= {200, 201}
    db.expire_all()
    assert (
        db.scalar(
            select(func.count())
            .select_from(Tournament)
            .where(Tournament.auction_id == uuid.UUID(aid))
        )
        == 1
    )


def test_unfinished_and_cancelled_auctions_cannot_create_tournaments(client):
    aid, _, (host, _guest) = running(client, "HYBRID", humans=2)
    r = create(client, aid, host)
    assert r.status_code == 409 and r.json()["error"]["code"] == "AUCTION_NOT_COMPLETED"
    assert client.post(f"/api/v1/auctions/{aid}/cancel", headers=bearer(host)).status_code == 200
    r = create(client, aid, host)
    assert r.status_code == 409 and r.json()["error"]["code"] == "AUCTION_CANCELLED"


def test_only_the_host_creates_and_only_members_read(client):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    host, guest = tokens
    assert create(client, aid, guest).status_code == 403
    assert client.post(f"/api/v1/auctions/{aid}/tournament").status_code == 401
    tid = create(client, aid, host).json()["tournament"]["id"]
    assert detail(client, tid, guest).status_code == 200
    stranger = new_user(client, "t9c-outsider")
    assert detail(client, tid, stranger).status_code == 404
    assert create(client, aid, stranger).status_code in (403, 404)
    assert client.get(
        f"/api/v1/auctions/{aid}/tournament", headers=bearer(stranger)
    ).status_code in (403, 404)
    assert detail(client, uuid.uuid4(), host).status_code == 404
    # Guests cannot run the tournament.
    for path in ("ready", "start", "complete", "cancel"):
        assert act(client, tid, path, guest).status_code == 403


def test_tournaments_are_isolated_between_auctions(client):
    a1, t1, *_ = played(client, "HYBRID", 2)
    a2, t2, *_ = played(client, "HYBRID", 2)
    id1 = create(client, a1, t1[0]).json()["tournament"]["id"]
    id2 = create(client, a2, t2[0]).json()["tournament"]["id"]
    assert id1 != id2
    assert detail(client, id2, t1[0]).status_code == 404
    assert act(client, id2, "ready", t1[0]).status_code == 404
    found = client.get(f"/api/v1/auctions/{a1}/tournament", headers=bearer(t1[0])).json()
    assert found["tournament"]["id"] == id1 and found["tournament"]["auction_id"] == a1


def test_database_rejects_a_second_entry_for_one_franchise(client, db):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    tid = uuid.UUID(create(client, aid, tokens[0]).json()["tournament"]["id"])
    entry = db.scalar(select(TournamentFranchise).where(TournamentFranchise.tournament_id == tid))
    db.add(
        TournamentFranchise(
            tournament_id=tid,
            auction_id=entry.auction_id,
            franchise_id=entry.franchise_id,
            controller_type="AI",
            squad_count=0,
            overseas_count=0,
            squad_snapshot={},
            snapshot_sha256="x" * 64,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


# Lifecycle and fixtures ---------------------------------------------------------------------


def test_lifecycle_transitions_and_fixture_generation(client, db):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    host = tokens[0]
    tid = create(client, aid, host).json()["tournament"]["id"]
    for path in ("start", "complete"):
        r = act(client, tid, path, host)
        assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_TRANSITION"
    body = act(client, tid, "ready", host).json()
    assert body["tournament"]["status"] == "READY"
    assert len(body["fixtures"]) == 90 and body["tournament"]["fixture_counts"]["SCHEDULED"] == 90
    # Readying again is rejected and never duplicates fixtures.
    assert act(client, tid, "ready", host).status_code == 409
    db.expire_all()
    assert (
        db.scalar(
            select(func.count())
            .select_from(TournamentFixture)
            .where(TournamentFixture.tournament_id == uuid.UUID(tid))
        )
        == 90
    )
    games = Counter(c for f in body["fixtures"] for c in (f["home_code"], f["away_code"]))
    assert set(games.values()) == {18}
    assert act(client, tid, "start", host).json()["tournament"]["status"] == "IN_PROGRESS"
    r = act(client, tid, "complete", host)
    assert r.status_code == 409 and r.json()["error"]["code"] == "FIXTURES_PENDING"
    assert act(client, tid, "cancel", host).json()["tournament"]["status"] == "CANCELLED"
    for path in ("ready", "start", "complete", "cancel"):
        assert act(client, tid, path, host).status_code == 409


def test_results_drive_standings_and_repeat_requests_are_idempotent(client, db):
    aid, tid, (host, guest), body = started(client)
    fx = body["fixtures"]
    first, second, third, fourth = fx[0], fx[1], fx[2], fx[3]
    r = result(client, tid, first, host, outcome="WIN", winner_code=first["home_code"],
               home_runs=180, home_balls=120, away_runs=150, away_balls=120)  # fmt: skip
    assert r.status_code == 200 and r.json()["recorded"] is True
    again = result(client, tid, first, host, outcome="WIN", winner_code=first["home_code"],
                   home_runs=180, home_balls=120, away_runs=150, away_balls=120)  # fmt: skip
    assert again.status_code == 200 and again.json()["recorded"] is False
    conflict = result(client, tid, first, host, outcome="WIN", winner_code=first["away_code"])
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "FIXTURE_DECIDED"
    assert result(client, tid, second, host, outcome="NO_RESULT").status_code == 200
    assert result(client, tid, third, host, outcome="CANCELLED").status_code == 200
    # Guests cannot record results.
    assert result(client, tid, fourth, guest, outcome="NO_RESULT").status_code == 403
    table = {r["franchise_code"]: r for r in detail(client, tid, guest).json()["standings"]}
    winner, loser = first["home_code"], first["away_code"]
    assert table[winner]["won"] >= 1 and table[winner]["points"] >= 2
    assert table[loser]["lost"] >= 1
    total_played = sum(r["played"] for r in table.values())
    assert total_played == 4  # one decided match and one no result, two sides each
    assert sum(r["points"] for r in table.values()) == 2 + 1 + 1
    cancelled = {third["home_code"], third["away_code"]} - {
        first["home_code"], first["away_code"], second["home_code"], second["away_code"]
    }  # fmt: skip
    assert all(table[c]["played"] == 0 for c in cancelled)


def _score(hr, hb, ar, ab):
    return {"home_runs": hr, "home_balls": hb, "away_runs": ar, "away_balls": ab}


def test_invalid_results_are_rejected(client):
    _, tid, (host, _), body = started(client)
    f = body["fixtures"][0]
    bad = [
        {"outcome": "WIN", "winner_code": "ZZZ"},
        {"outcome": "WIN"},
        {"outcome": "NO_RESULT", "winner_code": f["home_code"]},
        {"outcome": "WIN", "winner_code": f["home_code"], "home_runs": 100},
        {"outcome": "WIN", "winner_code": f["home_code"], **_score(100, 120, 120, 120)},
        {"outcome": "CANCELLED", "home_runs": 1, "home_balls": 6, "away_runs": 0, "away_balls": 6},
        {"outcome": "WIN", "winner_code": f["home_code"], **_score(10, 121, 0, 6)},
    ]  # fmt: skip
    for body_ in bad:
        assert result(client, tid, f, host, **body_).status_code == 422, body_
    assert result(client, tid, {"id": uuid.uuid4()}, host, outcome="NO_RESULT").status_code == 404


def test_results_need_an_in_progress_tournament(client):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    tid = create(client, aid, tokens[0]).json()["tournament"]["id"]
    body = act(client, tid, "ready", tokens[0]).json()
    r = result(client, tid, body["fixtures"][0], tokens[0], outcome="NO_RESULT")
    assert r.status_code == 409 and r.json()["error"]["code"] == "TOURNAMENT_NOT_IN_PROGRESS"


def test_completing_after_every_result_and_snapshots_stay_stable(client, db):
    aid, tid, (host, guest), body = started(client)
    before = final(client, aid, guest).json()
    shas = {f["franchise_code"]: f["snapshot_sha256"] for f in body["franchises"]}
    for f in body["fixtures"]:
        assert (
            result(client, tid, f, host, outcome="WIN", winner_code=f["home_code"]).status_code
            == 200
        )
    done = act(client, tid, "complete", host).json()
    assert done["tournament"]["status"] == "COMPLETED"
    assert sum(r["won"] for r in done["standings"]) == 90
    assert sum(r["points"] for r in done["standings"]) == 180
    assert [r["position"] for r in done["standings"]] == list(range(1, 11))
    assert {f["franchise_code"]: f["snapshot_sha256"] for f in done["franchises"]} == shas
    # Squad snapshots and auction results are untouched by tournament play.
    assert final(client, aid, guest).json() == before
    with get_engine().connect() as conn:
        n = conn.execute(
            text("SELECT count(*) FROM auction_squad_entries WHERE auction_id = :a"), {"a": aid}
        ).scalar()
    assert n == sum(f["squad_count"] for f in before["franchises"])


def test_tournament_reads_are_never_cached(client):
    # A cached read showed a stale DRAFT tournament after a reload in the browser test.
    aid, tid, (host, _), _ = started(client)
    for path in (f"/api/v1/tournaments/{tid}", f"/api/v1/auctions/{aid}/tournament"):
        r = client.get(path, headers=bearer(host))
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("mode,humans", [("MULTIPLAYER", 10)])
def test_multiplayer_tournament_keeps_ten_human_controllers(client, mode, humans):
    aid, tokens, *_ = played(client, mode, humans)
    body = create(client, aid, tokens[0]).json()
    assert body["tournament"]["room_mode"] == "MULTIPLAYER"
    assert {f["controller_type"] for f in body["franchises"]} == {"HUMAN"}
    assert all(f["controller_name"] for f in body["franchises"])
    # Every member reads the same tournament and sees their own franchise.
    mine = detail(client, body["tournament"]["id"], tokens[3]).json()["tournament"]
    assert mine["your_franchise_code"] and not mine["is_host"]


def test_solo_tournament_has_one_human_and_nine_ai(client):
    from tests.test_final_results import finish, post, sell_to
    from tests.test_solo_auction import solo

    host = new_user(client, "solo9c")
    aid = solo(client, host, franchise="MI").json()["auction"]["id"]
    assert post(client, aid, "lock", host).status_code == 200
    assert post(client, aid, "start", host).status_code == 200
    sell_to(client, aid, host, [host])
    finish(client, aid, host)
    body = create(client, aid, host).json()
    types = Counter(f["controller_type"] for f in body["franchises"])
    assert types == {"AI": 9, "HUMAN": 1} and body["tournament"]["room_mode"] == "SOLO"
    assert body["tournament"]["your_franchise_code"] == "MI"
