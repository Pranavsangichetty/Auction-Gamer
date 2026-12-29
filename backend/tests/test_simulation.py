"""Phase 5A: AI Auction Simulation Laboratory."""

from dataclasses import replace

import pytest
from sqlalchemy import func, select, text, update

from app.auctions.rules import CRORE, DEFAULT_RULESET, LAKH, SIMULATION_ASSUMPTIONS_V1
from app.auctions.rules import build_effective_rules as build
from app.cfai.personalities import PERSONALITY_ORDER
from app.simulation import runner
from app.simulation.runner import SimFranchiseStart, SimInputs, SimLot
from app.users.models import User
from tests.conftest import bearer
from tests.test_auctions import new_user

pytestmark = pytest.mark.usefixtures("imported_dataset")
PRESET = "IPL_2026_SIM_ASSUMPTIONS_V1"
SIM_RULES = build(DEFAULT_RULESET, SIMULATION_ASSUMPTIONS_V1)


@pytest.fixture(scope="module")
def inputs_2026(imported_dataset):
    from app.db.session import get_session_factory

    with get_session_factory()() as db:
        return runner.load_inputs(db, 2026, None, None, PRESET, {})


def lot(n, role="BOWLER", overseas=False, reserve=2 * CRORE, capped="CAPPED"):
    return SimLot(n, f"p{n}", f"Player {n}", role, capped, overseas, reserve, None)


def team(code, purse=50 * CRORE, roles=("BATTER",) * 6, overseas=0):
    return SimFranchiseStart(code, purse, tuple(roles), overseas)


def synthetic(franchises, lots, rules=SIM_RULES):
    return SimInputs(2026, DEFAULT_RULESET, rules, tuple(franchises), tuple(lots))


# Determinism -------------------------------------------------------------------------------


def test_same_seed_and_inputs_give_identical_results(inputs_2026):
    a = runner.run(inputs_2026, 42, lot_limit=40)
    b = runner.run(inputs_2026, 42, lot_limit=40)
    assert a == b and runner.result_hash(a) == runner.result_hash(b)
    c = runner.run(inputs_2026, 43, lot_limit=40)
    assert runner.result_hash(c) != runner.result_hash(a)


def test_explicit_personalities_are_not_changed_by_the_seed(inputs_2026):
    chosen = {"CSK": "AGGRESSIVE_BIDDER", "MI": "BOWLING_SPECIALIST"}
    for seed in (1, 2, 3):
        res = runner.run(inputs_2026, seed, chosen, lot_limit=5)
        got = {f["franchise_code"]: f["personality"] for f in res["franchises"]}
        assert got["CSK"] == "AGGRESSIVE_BIDDER" and got["MI"] == "BOWLING_SPECIALIST"


# Personalities -----------------------------------------------------------------------------


def test_all_six_personalities_take_part_and_are_compared(inputs_2026):
    res = runner.run(inputs_2026, 7, lot_limit=60)
    assert {f["personality"] for f in res["franchises"]} == set(PERSONALITY_ORDER)
    assert [c["personality"] for c in res["comparison"]] == list(PERSONALITY_ORDER)
    assert sum(len(c["franchises"]) for c in res["comparison"]) == len(res["franchises"])


@pytest.mark.parametrize("personality", PERSONALITY_ORDER)
def test_each_personality_buys_within_the_rules(personality):
    inputs = synthetic([team("AAA"), team("BBB")], [lot(i) for i in range(1, 6)])
    res = runner.run(inputs, 1, {"AAA": personality, "BBB": personality})
    assert any(x["outcome"] == "SOLD" for x in res["lots"])
    for f in res["franchises"]:
        assert f["remaining_purse_paise"] == f["starting_purse_paise"] - f["total_spent_paise"]


# Constraints -------------------------------------------------------------------------------


def test_purse_and_squad_constraints_hold_on_a_real_season(inputs_2026):
    res = runner.run(inputs_2026, 11, lot_limit=120)
    for f in res["franchises"]:
        assert 0 <= f["remaining_purse_paise"] == f["starting_purse_paise"] - f["total_spent_paise"]
        assert f["squad_size"] <= 25 and f["overseas_count"] <= 8
        assert f["squad_size"] == f["carry_over_count"] + f["players_acquired"]


def test_purse_reserve_blocks_a_franchise_that_cannot_afford():
    poor = team("AAA", purse=3 * CRORE)  # 7 open minimum slots keep 2.1 cr in reserve
    res = runner.run(synthetic([poor, team("BBB")], [lot(1)]), 1)
    assert res["lots"][0]["franchise_code"] == "BBB"
    aaa = next(f for f in res["franchises"] if f["franchise_code"] == "AAA")
    assert aaa["players_acquired"] == 0 and aaa["pass_reasons"] == {"PURSE_RESERVE_PROTECTED": 1}


def test_full_squad_buys_nothing():
    full = team("AAA", roles=("BATTER",) * 25)
    res = runner.run(synthetic([full], [lot(1), lot(2)]), 1)
    assert all(x["outcome"] == "UNSOLD" for x in res["lots"])


def test_overseas_limit_is_enforced():
    quota_full = team("AAA", roles=("BATTER",) * 8, overseas=8)
    lots = [lot(i, overseas=True) for i in range(1, 4)] + [lot(9, overseas=False)]
    res = runner.run(synthetic([quota_full], lots), 1)
    sold = [x for x in res["lots"] if x["outcome"] == "SOLD"]
    assert [x["player_id"] for x in sold] == ["p9"]
    aaa = res["franchises"][0]
    assert aaa["overseas_count"] == 8 and aaa["overseas_acquired"] == 0


# Completion and benchmarks -----------------------------------------------------------------


def test_complete_season_simulation(inputs_2026):
    res = runner.run(inputs_2026, 2026)
    first = [x for x in res["lots"] if x["round"] == 1]
    assert len(first) == len(inputs_2026.lots)
    assert len({x["player_id"] for x in first}) == len(first)
    unsold_r1 = {x["player_id"] for x in first if x["outcome"] == "UNSOLD"}
    second = [x for x in res["lots"] if x["round"] == 2]
    # The preset allows one re-run of unsold players.
    assert {x["player_id"] for x in second} == unsold_r1
    total = sum(x.get("price_paise", 0) for x in res["lots"])
    assert total == sum(f["total_spent_paise"] for f in res["franchises"]) > 0


def test_unsold_players_are_not_rerun_without_the_rule():
    rules = build(DEFAULT_RULESET, dict(SIMULATION_ASSUMPTIONS_V1, unsold_rerun_allowed=False))
    full = team("AAA", roles=("BATTER",) * 25)
    res = runner.run(synthetic([full], [lot(1)], rules), 1)
    assert [x["round"] for x in res["lots"]] == [1]


def test_benchmark_metrics_are_computed_exactly():
    lots = [
        lot(1, role="BOWLER"),
        lot(2, role="WICKETKEEPER", overseas=True, reserve=50 * LAKH),
        lot(3, role="BATTER", reserve=30 * LAKH, capped="UNCAPPED"),
    ]
    res = runner.run(synthetic([team("AAA"), team("BBB")], lots), 5)
    for f in res["franchises"]:
        mine = [x for x in res["lots"] if x.get("franchise_code") == f["franchise_code"]]
        spent = sum(x["price_paise"] for x in mine)
        assert f["players_acquired"] == len(mine) and f["total_spent_paise"] == spent
        assert f["average_purchase_price_paise"] == (spent // len(mine) if mine else None)
        assert f["players_passed_on"] == len(lots) - len(mine)
        comp = f["squad_composition"]
        assert sum(comp.values()) == f["squad_size"] and comp["BATTER"] >= 6
        assert f["roles_covered"] == sum(
            1 for r in ("BATTER", "BOWLER", "ALL_ROUNDER", "WICKETKEEPER") if comp[r]
        )
        assert f["overseas_acquired"] == sum(1 for x in mine if x["player_id"] == "p2")
    groups = {c["personality"]: c for c in res["comparison"]}
    for c in groups.values():
        rows = [f for f in res["franchises"] if f["personality"] == c["personality"]]
        assert c["players_acquired"] == sum(r["players_acquired"] for r in rows)
        assert c["total_spent_paise"] == sum(r["total_spent_paise"] for r in rows)


def test_invalid_assignments_are_rejected(inputs_2026):
    from app.core.errors import AppError

    with pytest.raises(AppError) as exc:
        runner.run(inputs_2026, 1, {"XYZ": "STRATEGIC_BUYER"})
    assert exc.value.code == "UNKNOWN_FRANCHISE"
    with pytest.raises(AppError) as exc:
        runner.run(inputs_2026, 1, {"CSK": "NOT_REAL"})
    assert exc.value.code == "UNKNOWN_PERSONALITY"


# API, rules and isolation ------------------------------------------------------------------

AUCTION_TABLES = (
    "auctions", "auction_participants", "auction_franchise_balances", "auction_squad_entries",
    "auction_lots", "auction_bids", "auction_bid_rejections", "auction_results",
    "auction_events", "cfai_decisions", "players", "franchise_seasons", "player_auction_records",
)  # fmt: skip


def _counts(db):
    db.expire_all()
    return {t: db.scalar(text(f"SELECT count(*) FROM {t}")) for t in AUCTION_TABLES}  # noqa: S608


def _start(client, token, **body):
    payload = {"season_year": 2026, "seed": 1, "assumption_preset": PRESET, "lot_limit": 15} | body
    return client.post("/api/v1/simulations", json=payload, headers=bearer(token))


def test_simulation_never_touches_real_auction_data(client, db):
    token = new_user(client, "sim")
    from tests.test_auctions import present_and_open, setup_running

    aid, tokens = setup_running(client)
    present_and_open(client, aid, tokens["host"])
    before = _counts(db)
    r = _start(client, token)
    assert r.status_code == 201, r.text
    assert _counts(db) == before
    assert db.scalar(text("SELECT count(*) FROM simulation_runs")) == 1


def test_missing_rules_require_an_explicit_labelled_configuration(client):
    token = new_user(client, "sim")
    r = _start(client, token, assumption_preset=None)
    assert r.status_code == 422 and r.json()["error"]["code"] == "SIMULATION_RULES_INCOMPLETE"
    assert "bid_increment_ladder" in r.json()["error"]["message"]
    ok = _start(client, token).json()
    assert ok["summary"]["rule_mode"] == "SIMULATION"
    assert ok["summary"]["historically_accurate"] is False
    assert "bid_increment_ladder" in ok["summary"]["simulation_assumptions"]
    assert (
        ok["config"]["effective_rules"]["status"]["bid_increment_ladder"] == "SIMULATION_ASSUMPTION"
    )
    # Overrides alone also work and are labelled the same way.
    r = _start(client, token, assumption_preset=None, rule_overrides=SIMULATION_ASSUMPTIONS_V1)
    assert r.status_code == 201
    assert set(r.json()["summary"]["simulation_assumptions"]) == set(SIMULATION_ASSUMPTIONS_V1)
    # A preset written for another season is refused, and incomplete seasons cannot run.
    r = _start(client, token, season_year=2025)
    assert r.status_code == 422 and r.json()["error"]["code"] == "PRESET_SEASON_MISMATCH"
    r = _start(client, token, season_year=2025, assumption_preset=None)
    assert r.status_code in (409, 422)
    # Officially confirmed rules can never be overridden by a simulation.
    r = _start(client, token, rule_overrides={"squad_max": 30})
    assert r.status_code == 422 and r.json()["error"]["code"] == "RULE_LOCKED"


def test_api_results_are_reproducible(client):
    token = new_user(client, "sim")
    a, b = _start(client, token, seed=99).json(), _start(client, token, seed=99).json()
    assert a["id"] != b["id"] and a["result_sha256"] == b["result_sha256"]
    assert a["results"] == b["results"]


def test_runs_are_private_to_their_owner(client, db):
    owner, other = new_user(client, "own"), new_user(client, "oth")
    run = _start(client, owner).json()
    assert client.get(f"/api/v1/simulations/{run['id']}", headers=bearer(owner)).status_code == 200
    assert client.get(f"/api/v1/simulations/{run['id']}", headers=bearer(other)).status_code == 404
    listed = client.get("/api/v1/simulations", headers=bearer(other)).json()["simulations"]
    assert listed == []
    mine = client.get("/api/v1/simulations", headers=bearer(owner)).json()["simulations"]
    assert [m["id"] for m in mine] == [run["id"]] and "results" not in mine[0]
    admin = new_user(client, "adm")
    db.execute(update(User).where(User.email == "adm@example.com").values(role="admin"))
    db.commit()
    assert client.get(f"/api/v1/simulations/{run['id']}", headers=bearer(admin)).status_code == 200
    assert (
        client.post("/api/v1/simulations", json={"season_year": 2026, "seed": 1}).status_code == 401
    )
    assert client.get(f"/api/v1/simulations/{run['id']}").status_code == 401
    assert db.scalar(select(func.count()).select_from(User)) >= 3


def test_request_validation(client):
    token = new_user(client, "sim")
    assert _start(client, token, seed=-1).status_code == 422
    assert _start(client, token, lot_limit=0).status_code == 422
    assert _start(client, token, personalities={"csk": "STRATEGIC_BUYER"}).status_code == 422
    assert _start(client, token, unexpected=True).status_code == 422


def test_replace_keeps_dataclass_inputs_immutable(inputs_2026):
    with pytest.raises(AttributeError):
        inputs_2026.lots[0].reserve_price_paise = 1  # type: ignore[misc]
    assert (
        replace(inputs_2026.lots[0]).reserve_price_paise == inputs_2026.lots[0].reserve_price_paise
    )
