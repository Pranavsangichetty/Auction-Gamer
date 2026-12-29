"""Phase 5D: combined benchmark reports over balanced batches."""

import math
import uuid

import pytest
from sqlalchemy import select, text, update

from app.cfai.personalities import PERSONALITY_ORDER
from app.core.errors import AppError
from app.simulation import runner
from app.simulation.models import SimulationBatch, SimulationBenchmarkReport, SimulationRun
from app.users.models import User
from tests.conftest import bearer
from tests.test_auctions import new_user
from tests.test_simulation import AUCTION_TABLES
from tests.test_simulation_batch import _batch

pytestmark = pytest.mark.usefixtures("imported_dataset")


def balanced(client, token, start, cycles=3, **body):
    seeds = list(range(start, start + 6 * cycles))
    r = _batch(client, token, seeds=seeds, lot_limit=3, assignment_mode="BALANCED_ROTATION", **body)
    assert r.status_code == 201, r.text
    return r.json()


def combine(client, token, *ids):
    return client.post(
        "/api/v1/simulation-benchmarks", json={"batch_ids": list(ids)}, headers=bearer(token)
    )


# Combining ---------------------------------------------------------------------------------


def test_compatible_batches_combine_into_enough_cycles_for_intervals(client, db):
    token = new_user(client, "bm")
    a, b = balanced(client, token, 100), balanced(client, token, 200)
    r = combine(client, token, a["id"], b["id"])
    assert r.status_code == 201, r.text
    rep = r.json()["report"]
    assert rep["cycles_used"] == 6 and rep["cycles_excluded"] == 0
    assert rep["sufficient_for_intervals"] is True
    design = rep["design"]
    assert design["replicates"] == 6 and design["assignment_balanced"] is True
    assert design["requested_cycles"] == 6
    assert [s["personality"] for s in rep["statistics"]] == list(PERSONALITY_ORDER)
    assert all(s["samples"] == 60 for s in rep["statistics"])  # 10 franchises x 6 cycles
    assert all(
        rep["assignment_counts"][p][c] == 6
        for p in PERSONALITY_ORDER
        for c in rep["assignment_counts"][p]
    )
    for ranking in rep["rankings"].values():
        assert {r["separated_from_next"] for r in ranking["order"]} <= {
            "INTERVALS_OVERLAP", "INTERVALS_SEPARATE", "NOT_APPLICABLE",
        }  # fmt: skip


def test_confidence_intervals_match_cycle_means(client, db):
    token = new_user(client, "bm")
    a, b = balanced(client, token, 300), balanced(client, token, 400)
    rep = combine(client, token, a["id"], b["id"]).json()["report"]
    cycle_means = {p: [] for p in PERSONALITY_ORDER}
    for bid in (a["id"], b["id"]):
        runs = db.scalars(
            select(SimulationRun)
            .where(SimulationRun.batch_id == uuid.UUID(bid))
            .order_by(SimulationRun.batch_index)
        ).all()
        for c in range(3):
            cycle = runs[c * 6 : (c + 1) * 6]
            for p in PERSONALITY_ORDER:
                vals = [
                    f["players_acquired"]
                    for r in cycle
                    for f in r.results["franchises"]
                    if f["personality"] == p
                ]
                cycle_means[p].append(sum(vals) / len(vals))
    for s in rep["statistics"]:
        xs = cycle_means[s["personality"]]
        n, mean = len(xs), sum(xs) / len(xs)
        sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (n - 1))
        half = 2.571 * sd / math.sqrt(n)  # t(0.975, 5)
        ci = s["metrics"]["players_acquired"]["ci95_of_mean"]
        assert ci["replicates"] == 6 and ci["reason"] is None
        assert ci["low"] == round(mean - half, 4) and ci["high"] == round(mean + half, 4)


def test_too_few_cycles_report_no_interval(client):
    token = new_user(client, "bm")
    a, b = balanced(client, token, 500, cycles=1), balanced(client, token, 600, cycles=2)
    rep = combine(client, token, a["id"], b["id"]).json()["report"]
    assert rep["cycles_used"] == 3 and rep["sufficient_for_intervals"] is False
    ci = rep["statistics"][0]["metrics"]["players_acquired"]["ci95_of_mean"]
    assert ci["low"] is None and ci["reason"] == "INSUFFICIENT_REPLICATES: 3 < 5"


# Rejections --------------------------------------------------------------------------------


def test_incompatible_batches_are_rejected(client):
    token = new_user(client, "bm")
    a = balanced(client, token, 700, cycles=1)
    other_limit = _batch(
        client, token, seeds=list(range(800, 806)), lot_limit=4, assignment_mode="BALANCED_ROTATION"
    ).json()
    r = combine(client, token, a["id"], other_limit["id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "INCOMPATIBLE_BATCHES"
    assert "request.lot_limit" in r.json()["error"]["message"]
    seeded = _batch(client, token, seeds=[1, 2], lot_limit=3).json()
    r = combine(client, token, a["id"], seeded["id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "BATCH_NOT_BALANCED"
    r = combine(client, token, a["id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_BATCH_SELECTION"
    r = combine(client, token, a["id"], a["id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "DUPLICATE_BATCH"
    r = combine(client, token, a["id"], str(uuid.uuid4()))
    assert r.status_code == 404


def test_unfinished_batch_is_rejected(client, db):
    token = new_user(client, "bm")
    a, b = balanced(client, token, 900, cycles=1), balanced(client, token, 910, cycles=1)
    db.execute(
        update(SimulationBatch)
        .where(SimulationBatch.id == uuid.UUID(b["id"]))
        .values(status="RUNNING", finished_at=None)
    )
    db.commit()
    r = combine(client, token, a["id"], b["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "BATCH_NOT_FINISHED"


# Failed and duplicate cycles ---------------------------------------------------------------


def test_incomplete_and_duplicate_cycles_are_excluded_and_reported(client, monkeypatch):
    token = new_user(client, "bm")
    real = runner.run

    def flaky(inputs, seed, personalities=None, lot_limit=None):
        if seed == 1003 and lot_limit != 0:
            raise AppError("SIMULATION_ENGINE_ERROR", "Validator rejected: TEST", 500)
        return real(inputs, seed, personalities, lot_limit)

    monkeypatch.setattr(runner, "run", flaky)
    partial = balanced(client, token, 1000, cycles=2)  # cycle 0 loses seed 1003
    monkeypatch.setattr(runner, "run", real)
    assert partial["status"] == "PARTIAL"
    copy = balanced(client, token, 1006, cycles=1)  # same six seeds as partial cycle 1
    rep = combine(client, token, partial["id"], copy["id"]).json()["report"]
    assert rep["cycles_used"] == 1 and rep["cycles_excluded"] == 2
    reasons = {(e["batch_id"], e["cycle"]): e for e in rep["excluded_cycles"]}
    inc = reasons[(partial["id"], 0)]
    assert inc["reason"] == "INCOMPLETE_CYCLE" and inc["missing_seeds"] == [1003]
    dup = reasons[(copy["id"], 0)]
    assert dup["reason"] == "DUPLICATE_CYCLE" and dup["duplicate_of"] == {
        "batch_id": partial["id"],
        "cycle": 1,
    }
    by_batch = {b["batch_id"]: b for b in rep["batches"]}
    assert (
        by_batch[partial["id"]]["failed_runs"] == 1 and by_batch[partial["id"]]["cycles_used"] == 1
    )
    assert all(s["samples"] == 10 for s in rep["statistics"])


# Reproducibility and preservation ----------------------------------------------------------


def test_reports_are_reproducible_and_leave_batches_untouched(client, db):
    token = new_user(client, "bm")
    a, b = balanced(client, token, 1100, cycles=1), balanced(client, token, 1200, cycles=1)

    def snapshot():
        db.expire_all()
        rows = db.scalars(select(SimulationBatch).order_by(SimulationBatch.id)).all()
        runs = db.scalars(select(SimulationRun).order_by(SimulationRun.id)).all()
        return [(x.id, x.status, x.aggregate, x.failures) for x in rows], [
            (r.id, r.result_sha256) for r in runs
        ]

    before = snapshot()
    one = combine(client, token, a["id"], b["id"]).json()
    two = combine(client, token, b["id"], a["id"]).json()  # order does not matter
    assert one["id"] != two["id"] and one["report_sha256"] == two["report_sha256"]
    assert one["report"] == two["report"] and one["batch_ids"] == two["batch_ids"]
    assert snapshot() == before


def test_benchmarks_never_touch_real_auction_data(client, db):
    from tests.test_auctions import present_and_open, setup_running

    token = new_user(client, "bm")
    a, b = balanced(client, token, 1300, cycles=1), balanced(client, token, 1400, cycles=1)
    aid, tokens = setup_running(client)
    present_and_open(client, aid, tokens["host"])
    db.expire_all()
    before = {t: db.scalar(text(f"SELECT count(*) FROM {t}")) for t in AUCTION_TABLES}  # noqa: S608
    assert combine(client, token, a["id"], b["id"]).status_code == 201
    db.expire_all()
    assert {t: db.scalar(text(f"SELECT count(*) FROM {t}")) for t in AUCTION_TABLES} == before  # noqa: S608


# Access ------------------------------------------------------------------------------------


def test_ownership_and_cross_user_isolation(client, db):
    owner, other = new_user(client, "own"), new_user(client, "oth")
    a, b = balanced(client, owner, 1500, cycles=1), balanced(client, owner, 1600, cycles=1)
    mine = balanced(client, other, 1700, cycles=1)
    # Another user's batches cannot be combined, alone or with one's own.
    assert combine(client, other, a["id"], b["id"]).status_code == 404
    assert combine(client, other, mine["id"], a["id"]).status_code == 404
    rep = combine(client, owner, a["id"], b["id"]).json()
    url = f"/api/v1/simulation-benchmarks/{rep['id']}"
    assert client.get(url, headers=bearer(owner)).status_code == 200
    assert client.get(url, headers=bearer(other)).status_code == 404
    assert (
        client.get("/api/v1/simulation-benchmarks", headers=bearer(other)).json()["benchmarks"]
        == []
    )
    listed = client.get("/api/v1/simulation-benchmarks", headers=bearer(owner)).json()["benchmarks"]
    assert [x["id"] for x in listed] == [rep["id"]] and "report" not in listed[0]
    admin = new_user(client, "adm")
    db.execute(update(User).where(User.email == "adm@example.com").values(role="admin"))
    db.commit()
    assert client.get(url, headers=bearer(admin)).status_code == 200
    assert client.get(url).status_code == 401
    assert (
        client.post(
            "/api/v1/simulation-benchmarks", json={"batch_ids": [a["id"], b["id"]]}
        ).status_code
        == 401
    )
    assert db.scalar(select(SimulationBenchmarkReport.owner_user_id)) is not None
