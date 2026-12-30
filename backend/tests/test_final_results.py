"""Phase 9A: final squads, squad validation and final results of completed auctions."""

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.auctions.final_results import validate_squad
from app.auctions.models import AuctionFranchiseBalance, AuctionSquadEntry
from app.auctions.rules import EffectiveRules
from app.catalog.models import Player
from app.db.session import get_engine
from tests.conftest import bearer
from tests.test_auctions import bid, new_user, present_and_open
from tests.test_live_rooms import running
from tests.test_solo_auction import solo

pytestmark = pytest.mark.usefixtures("imported_dataset")


def post(client, aid, path, token):
    return client.post(f"/api/v1/auctions/{aid}/{path}", headers=bearer(token))


def final(client, aid, token):
    return client.get(f"/api/v1/auctions/{aid}/final-results", headers=bearer(token))


def sell_to(client, aid, host, bidders):
    """Open the next lot, let each token bid in turn and sell to the last bidder."""
    lot = present_and_open(client, aid, host)
    for t in bidders:
        assert bid(client, aid, t, lot).status_code == 201
    assert post(client, aid, f"lots/{lot['lot_id']}/sell", host).status_code == 200
    return lot


def finish(client, aid, host):
    """Withdraw every lot still queued (the existing completion test does the same) and complete."""
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "UPDATE auction_lots SET status = 'WITHDRAWN'"
                " WHERE auction_id = :a AND status = 'QUEUED'"
            ),
            {"a": aid},
        )
    r = post(client, aid, "complete", host)
    assert r.status_code == 200, r.text


def played(client, mode, humans):
    """Two sales, one unsold and one withdrawn lot, then completion. Returns ids and lots."""
    aid, _, tokens = running(client, mode, humans=humans)
    host = tokens[0]
    sold = [sell_to(client, aid, host, [host]), sell_to(client, aid, host, tokens[:2])]
    unsold = present_and_open(client, aid, host)
    assert post(client, aid, f"lots/{unsold['lot_id']}/unsold", host).status_code == 200
    withdrawn = post(client, aid, "lots/present", host).json()["current_lot"]
    assert post(client, aid, f"lots/{withdrawn['lot_id']}/withdraw", host).status_code == 200
    finish(client, aid, host)
    return aid, tokens, sold, unsold, withdrawn


def by_player(body):
    return {p["player_id"]: p for p in body["players"]}


def franchise(body, code):
    return next(f for f in body["franchises"] if f["franchise_code"] == code)


@pytest.mark.parametrize("mode,humans", [("HYBRID", 2), ("MULTIPLAYER", 10)])
def test_completed_room_results_are_built_from_settled_sales(client, db, mode, humans):
    aid, tokens, sold, unsold, withdrawn = played(client, mode, humans)
    body = final(client, aid, tokens[0]).json()
    s = body["summary"]
    assert s["status"] == "COMPLETED" and s["completed_at"] and s["room_mode"] == mode
    assert s["season_year"] == 2026 and s["result_type"] == "SIMULATED"
    assert (s["players_sold"], s["players_unsold"]) == (2, 1)
    # One lot withdrawn through the API plus every never-presented lot finish() withdrew.
    assert s["players_withdrawn"] == s["players_in_pool"] - 3
    assert s["players_presented"] == 4
    assert (
        s["players_in_pool"]
        == s["players_sold"]
        + s["players_unsold"]
        + s["players_withdrawn"]
        + s["players_not_presented"]
    )
    assert body["integrity"] == {
        "sales_match_squads": True,
        "single_ownership": True,
        "unsold_not_in_squads": True,
    }
    players = by_player(body)
    # First lot went to the host's CSK at the opening bid, the second to the last bidder (DC).
    assert players[sold[0]["player_id"]]["franchise_code"] == "CSK"
    assert players[sold[1]["player_id"]]["franchise_code"] == "DC"
    assert players[unsold["player_id"]]["outcome"] == "UNSOLD"
    assert players[unsold["player_id"]]["franchise_code"] is None
    assert players[withdrawn["player_id"]]["outcome"] == "WITHDRAWN"
    spent = sum(p["price_paise"] or 0 for p in body["players"])
    assert (
        s["total_expenditure_paise"] == spent == sum(f["spent_paise"] for f in body["franchises"])
    )
    owned = [p["player_id"] for f in body["franchises"] for p in f["squad"]]
    assert len(owned) == len(set(owned))
    assert unsold["player_id"] not in owned and withdrawn["player_id"] not in owned
    dc = franchise(body, "DC")
    assert [p["player_id"] for p in dc["purchased_players"]] == [sold[1]["player_id"]]
    assert dc["remaining_purse_paise"] == dc["starting_purse_paise"] - dc["spent_paise"]
    assert dc["controller"]["participant_type"] == "HUMAN" and dc["controller"]["display_name"]
    assert sum(dc["role_distribution"].values()) == dc["squad_count"] == len(dc["squad"])
    assert dc["overseas_count"] == sum(p["is_overseas"] for p in dc["squad"])


def test_completed_solo_results_show_ai_controllers_and_correct_prices(client, db):
    host = new_user(client, "solo9a")
    aid = solo(client, host, franchise="MI").json()["auction"]["id"]
    assert post(client, aid, "lock", host).status_code == 200
    assert post(client, aid, "start", host).status_code == 200
    lot = sell_to(client, aid, host, [host])
    finish(client, aid, host)
    body = final(client, aid, host).json()
    assert body["summary"]["room_mode"] == "SOLO"
    mi = franchise(body, "MI")
    bought = mi["purchased_players"]
    assert [p["player_id"] for p in bought] == [lot["player_id"]]
    assert bought[0]["price_paise"] == lot["reserve_price_paise"] == mi["spent_paise"]
    player = db.get(Player, uuid.UUID(lot["player_id"]))
    assert bought[0]["role"] == player.primary_role
    assert bought[0]["is_overseas"] == player.is_overseas
    others = [f for f in body["franchises"] if f["franchise_code"] != "MI"]
    assert len(others) == 9 and all(f["controller"]["participant_type"] == "AI" for f in others)
    assert all(f["controller"]["display_name"] is None for f in others)


def test_repeated_retrieval_is_identical_and_writes_nothing(client, db):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    with get_engine().connect() as conn:
        before = conn.execute(
            text("SELECT event_sequence, version FROM auctions WHERE id = :a"), {"a": aid}
        ).one()
    first, second = final(client, aid, tokens[0]).json(), final(client, aid, tokens[1]).json()
    assert first == second
    with get_engine().connect() as conn:
        after = conn.execute(
            text("SELECT event_sequence, version FROM auctions WHERE id = :a"), {"a": aid}
        ).one()
    assert before == after


def test_live_cancelled_and_unfinished_auctions_have_no_final_results(client):
    aid, _, (host, guest) = running(client, "HYBRID", humans=2)
    sell_to(client, aid, host, [guest])
    r = final(client, aid, guest)
    assert r.status_code == 409 and r.json()["error"]["code"] == "RESULTS_NOT_FINAL"
    # Completion still refuses while players remain, so no partial auction becomes final.
    assert post(client, aid, "complete", host).json()["error"]["code"] == "AUCTION_NOT_FINISHED"
    assert post(client, aid, "cancel", host).status_code == 200
    r = final(client, aid, host)
    assert r.status_code == 409 and r.json()["error"]["code"] == "AUCTION_CANCELLED"
    # The raw live-room results feed keeps working exactly as before.
    assert client.get(f"/api/v1/auctions/{aid}/results", headers=bearer(host)).status_code == 200


def test_final_results_require_authentication_and_membership(client):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    assert client.get(f"/api/v1/auctions/{aid}/final-results").status_code == 401
    stranger = new_user(client, "outsider9a")
    assert final(client, aid, stranger).status_code in (403, 404)
    assert final(client, uuid.uuid4(), tokens[0]).status_code == 404


def test_results_are_isolated_between_auctions(client):
    a1, t1, sold1, *_ = played(client, "HYBRID", 2)
    a2, *_ = played(client, "HYBRID", 2)
    # Each host is a member of their own auction only.
    assert final(client, a2, t1[0]).status_code in (403, 404)
    body = final(client, a1, t1[0]).json()
    assert body["summary"]["auction_id"] == a1
    assert all(p["player_id"] in by_player(body) for p in sold1)
    # The same players sold in the other auction do not leak into this one's results.
    assert body["summary"]["players_sold"] == 2
    players = by_player(body)
    assert body["summary"]["total_expenditure_paise"] == sum(
        players[p["player_id"]]["price_paise"] for p in sold1
    )


def test_a_sold_lot_cannot_be_sold_again_or_owned_twice(client, db):
    aid, _, (host, guest) = running(client, "HYBRID", humans=2)
    lot = sell_to(client, aid, host, [guest])
    again = post(client, aid, f"lots/{lot['lot_id']}/sell", host)
    assert again.status_code == 409
    entry = db.scalar(
        select(AuctionSquadEntry).where(
            AuctionSquadEntry.auction_id == uuid.UUID(aid),
            AuctionSquadEntry.player_id == uuid.UUID(lot["player_id"]),
        )
    )
    other = db.scalar(
        select(AuctionFranchiseBalance.franchise_id).where(
            AuctionFranchiseBalance.auction_id == uuid.UUID(aid),
            AuctionFranchiseBalance.franchise_id != entry.franchise_id,
        )
    )
    db.add(
        AuctionSquadEntry(
            auction_id=entry.auction_id,
            franchise_id=other,
            player_id=entry.player_id,
            source="AUCTION",
            price_paise=entry.price_paise,
            is_overseas=entry.is_overseas,
            lot_id=entry.lot_id,
            created_at=entry.created_at,
        )
    )
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_validation_uses_the_auctions_frozen_season_rules(client, db):
    aid, tokens, *_ = played(client, "HYBRID", 2)
    body = final(client, aid, tokens[0]).json()
    checks = {c["rule"]: c for c in franchise(body, "CSK")["validation"]["checks"]}
    assert checks["squad_max"]["status"] == "PASS"
    assert checks["squad_max"]["rule_status"] == "OFFICIAL"
    assert checks["overseas_squad_max"]["rule_status"] == "OFFICIAL_DERIVED"
    # 2026 has no official squad minimum; this room uses the labelled simulation preset value.
    assert checks["squad_min"]["rule_status"] == "SIMULATION_ASSUMPTION"
    assert checks["role_composition"]["status"] == "UNAVAILABLE"
    assert "squad_min" in body["summary"]["simulation_assumptions"]
    assert body["summary"]["ruleset_code"] == "IPL_2026_MINI_HISTORICAL"
    # A squad below the minimum is reported, not altered.
    for f in body["franchises"]:
        v = f["validation"]
        short = f["squad_count"] < 18
        assert ("squad_min" in v["violations"]) == short
        assert (v["status"] == "INVALID") == bool(v["violations"])


def _balance(squad, overseas, spent=0):
    return AuctionFranchiseBalance(
        starting_purse_paise=100,
        spent_paise=spent,
        remaining_purse_paise=100 - spent,
        squad_count=squad,
        overseas_count=overseas,
    )


def _player(pid, role="BATTER", overseas=False, source="CARRY_OVER", price=None):
    return {
        "player_id": pid,
        "role": role,
        "is_overseas": overseas,
        "source": source,
        "price_paise": price,
    }


def test_missing_season_rules_are_reported_unavailable_not_guessed():
    rules = EffectiveRules(
        values={"squad_max": None, "squad_min": None, "overseas_squad_max": None},
        status={
            "squad_max": "UNCONFIRMED",
            "squad_min": "UNCONFIRMED",
            "overseas_squad_max": "UNCONFIRMED",
        },
    )
    v = validate_squad(rules, _balance(1, 0), [_player("a")])
    assert v["status"] == "VALID" and v["violations"] == []
    assert set(v["unavailable_rules"]) == {
        "squad_max",
        "squad_min",
        "overseas_squad_max",
        "role_composition",
    }
    assert any("bowler" in o for o in v["observations"])


def test_hard_violations_and_advisory_observations_are_separate():
    rules = EffectiveRules(
        values={"squad_max": 2, "squad_min": 1, "overseas_squad_max": 1},
        status={
            "squad_max": "OFFICIAL",
            "squad_min": "SIMULATION_ASSUMPTION",
            "overseas_squad_max": "OFFICIAL",
        },
    )
    squad = [
        _player("a", overseas=True),
        _player("b", "BOWLER", overseas=True, source="AUCTION", price=10),
        _player("b", "BOWLER", source="AUCTION", price=5),
    ]
    v = validate_squad(rules, _balance(3, 2, spent=15), squad)
    assert v["status"] == "INVALID"
    assert set(v["violations"]) == {
        "squad_max",
        "overseas_squad_max",
        "no_duplicate_players",
    }
    # Missing roles are observations only and never make a squad invalid by themselves.
    assert "role_composition" not in v["violations"] and v["observations"]
