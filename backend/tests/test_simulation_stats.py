"""Phase 5C: balanced personality rotation, descriptive statistics and honest rankings."""

import math
import uuid
from collections import Counter

import pytest
from sqlalchemy import text

from app.cfai.personalities import PERSONALITY_ORDER
from app.core.errors import AppError
from app.simulation import batch as batches
from app.simulation import runner, stats
from tests.conftest import bearer
from tests.test_auctions import new_user
from tests.test_simulation import AUCTION_TABLES, PRESET
from tests.test_simulation_batch import _batch

CODES = ["CSK", "DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH"]


# Statistics against known datasets ---------------------------------------------------------


def test_describe_matches_a_known_dataset():
    d = stats.describe([2, 4, 4, 4, 5, 5, 7, 9])
    assert d == {"n": 8, "mean": 5.0, "sd": round(math.sqrt(32 / 7), 4), "min": 2, "max": 9}
    money = stats.describe([100, 101, 104], money=True)
    assert money["mean"] == 102 and isinstance(money["sd"], int)


def test_confidence_interval_matches_a_hand_calculation():
    ci = stats.confidence_interval([1, 2, 3, 4, 5])
    half = 2.776 * math.sqrt(2.5) / math.sqrt(5)
    assert (ci["low"], ci["high"]) == (round(3 - half, 4), round(3 + half, 4))
    assert ci["replicates"] == 5 and ci["reason"] is None and ci["level"] == 0.95


def test_small_samples_are_reported_not_estimated():
    assert stats.describe([]) == {"n": 0, "mean": None, "sd": None, "min": None, "max": None}
    one = stats.describe([7])
    assert one["mean"] == 7 and one["sd"] is None
    ci = stats.confidence_interval([1, 2, 3, 4])
    assert ci["low"] is None and ci["reason"] == "INSUFFICIENT_REPLICATES: 4 < 5"
    assert stats.t_critical(1) == 12.706 and stats.t_critical(31) == 1.96
    with pytest.raises(ValueError):
        stats.t_critical(0)


def test_competition_ranking_is_consistent():
    scores = [("A", 3.0), ("B", 5.0), ("C", 5.0), ("D", None), ("E", 1.0)]
    high = stats.competition_ranks(scores, True)
    assert [(r["personality"], r["rank"]) for r in high] == [
        ("B", 1), ("C", 1), ("A", 3), ("E", 4), ("D", None),
    ]  # fmt: skip
    low = stats.competition_ranks(scores, False)
    assert [(r["personality"], r["rank"]) for r in low][:4] == [
        ("E", 1), ("A", 2), ("B", 3), ("C", 3),
    ]  # fmt: skip
    assert stats.competition_ranks(scores, True) == high  # stable


# Balanced rotation -------------------------------------------------------------------------


def test_balanced_rotation_gives_equal_franchise_counts():
    counts = Counter()
    for index in range(12):
        a = batches.balanced_assignment(CODES, index)
        assert sorted(a) == CODES
        counts.update(a.items())
    assert len(counts) == 60 and set(counts.values()) == {2}  # two cycles: twice each
    one_cycle = Counter(p for i in range(6) for p in batches.balanced_assignment(CODES, i).values())
    assert set(one_cycle.values()) == {10}  # each personality once at every franchise


def test_rotation_is_deterministic_and_order_independent():
    assert batches.balanced_assignment(CODES, 4) == batches.balanced_assignment(
        list(reversed(CODES)), 4
    )
    assert batches.balanced_assignment(CODES, 0)["CSK"] == PERSONALITY_ORDER[0]
    assert batches.balanced_assignment(CODES, 6) == batches.balanced_assignment(CODES, 0)


# API ---------------------------------------------------------------------------------------

pytestmark_db = pytest.mark.usefixtures("imported_dataset")


def _balanced(client, token, **body):
    return _batch(
        client, token, seeds=[31, 32, 33, 34, 35, 36], lot_limit=8,
        assignment_mode="BALANCED_ROTATION", **body,
    )  # fmt: skip


@pytestmark_db
def test_balanced_batch_assigns_every_personality_to_every_franchise(client):
    token = new_user(client, "bal")
    body = _balanced(client, token).json()
    assert body["status"] == "COMPLETED"
    agg = body["aggregate"]
    assert agg["assignment_mode"] == "BALANCED_ROTATION"
    counts = agg["assignment_counts"]
    assert set(counts) == set(PERSONALITY_ORDER)
    assert all(counts[p] == {c: 1 for c in CODES} for p in PERSONALITY_ORDER)
    design = agg["design"]
    assert design["assignment_balanced"] and design["replicates"] == design["complete_cycles"] == 1
    assert all(s["samples"] == 10 for s in agg["statistics"])
    # One cycle is far too few for an interval, and rankings say so.
    ci = agg["statistics"][0]["metrics"]["players_acquired"]["ci95_of_mean"]
    assert ci["low"] is None and ci["reason"].startswith("INSUFFICIENT_REPLICATES")
    for ranking in agg["rankings"].values():
        assert {r["separated_from_next"] for r in ranking["order"]} <= {
            "NOT_ASSESSED",
            "NOT_APPLICABLE",
        }
    # Per-franchise results are separate from personality results.
    assert [f["franchise_code"] for f in agg["franchise_results"]] == CODES
    assert all(f["samples"] == 6 and len(f["personalities"]) == 6 for f in agg["franchise_results"])


@pytestmark_db
def test_balanced_runs_record_their_assignment_and_replay_exactly(client):
    token = new_user(client, "bal")
    body = _balanced(client, token).json()
    run = client.get(f"/api/v1/simulations/{body['runs'][2]['id']}", headers=bearer(token)).json()
    recorded = run["config"]["request"]["personalities"]
    assert recorded == batches.balanced_assignment(CODES, 2)
    single = client.post(
        "/api/v1/simulations",
        json={"season_year": 2026, "seed": run["seed"], "assumption_preset": PRESET,
              "lot_limit": 8, "personalities": recorded},
        headers=bearer(token),
    ).json()  # fmt: skip
    assert single["result_sha256"] == body["runs"][2]["result_sha256"]
    again = _balanced(client, token).json()
    assert again["aggregate"] == body["aggregate"]


@pytestmark_db
def test_balanced_mode_validation(client):
    token = new_user(client, "bal")
    r = _batch(client, token, seeds=[1, 2, 3, 4, 5], assignment_mode="BALANCED_ROTATION")
    assert (
        r.status_code == 422 and r.json()["error"]["code"] == "BALANCED_ROTATION_NEEDS_FULL_CYCLES"
    )
    r = _balanced(client, token, personalities={"CSK": "STRATEGIC_BUYER"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "ASSIGNMENT_CONFLICT"
    assert _batch(client, token, assignment_mode="RANDOM").status_code == 422


@pytestmark_db
def test_seeded_batches_get_intervals_with_enough_runs(client):
    token = new_user(client, "seed")
    body = _batch(client, token, seeds=[41, 42, 43, 44, 45], lot_limit=10).json()
    agg = body["aggregate"]
    assert agg["design"]["replicate_unit"] == "run" and agg["design"]["replicates"] == 5
    for s in agg["statistics"]:
        m = s["metrics"]["players_acquired"]
        reps = m["replicate_means"]
        if reps["n"] >= 5:
            ci = m["ci95_of_mean"]
            assert ci["reason"] is None and ci["low"] <= reps["mean"] <= ci["high"]
    for key, ranking in agg["rankings"].items():
        means = {s["personality"]: s["metrics"][key]["samples"]["mean"] for s in agg["statistics"]}
        ordered = [r for r in ranking["order"] if r["rank"] is not None]
        assert [r["score"] for r in ordered] == sorted(
            (means[r["personality"]] for r in ordered), reverse=ranking["higher_is_better"]
        )


@pytestmark_db
def test_failed_run_breaks_its_cycle_and_is_reported(client, monkeypatch):
    real = runner.run

    def flaky(inputs, seed, personalities=None, lot_limit=None):
        if seed == 33 and lot_limit != 0:
            raise AppError("SIMULATION_ENGINE_ERROR", "Validator rejected: TEST", 500)
        return real(inputs, seed, personalities, lot_limit)

    monkeypatch.setattr(runner, "run", flaky)
    body = _balanced(client, new_user(client, "bal")).json()
    agg = body["aggregate"]
    assert body["status"] == "PARTIAL" and agg["failed_seeds"] == [33]
    assert agg["design"]["replicates"] == 0 and agg["design"]["requested_cycles"] == 1
    assert agg["design"]["assignment_balanced"] is False
    assert sum(sum(v.values()) for v in agg["assignment_counts"].values()) == 50


@pytestmark_db
def test_phase_5b_requests_replay_unchanged(client):
    token = new_user(client, "old")
    key = uuid.uuid4().hex
    first = _batch(client, token, idempotency_key=key)
    explicit = _batch(client, token, idempotency_key=key, assignment_mode="SEEDED")
    assert explicit.status_code == 200 and explicit.json()["id"] == first.json()["id"]
    assert "assignment_mode" not in first.json()["config"]["request"]
    agg = first.json()["aggregate"]
    for field in ("personalities", "completion_rate_bp", "failed_seeds", "pending_runs"):
        assert field in agg
    assert agg["assignment_mode"] == "SEEDED"


@pytestmark_db
def test_balanced_batches_never_touch_real_auction_data(client, db):
    from tests.test_auctions import present_and_open, setup_running

    aid, tokens = setup_running(client)
    present_and_open(client, aid, tokens["host"])
    db.expire_all()
    before = {t: db.scalar(text(f"SELECT count(*) FROM {t}")) for t in AUCTION_TABLES}  # noqa: S608
    assert _balanced(client, new_user(client, "bal")).status_code == 201
    db.expire_all()
    assert {t: db.scalar(text(f"SELECT count(*) FROM {t}")) for t in AUCTION_TABLES} == before  # noqa: S608
