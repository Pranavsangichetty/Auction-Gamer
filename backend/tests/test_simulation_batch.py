"""Phase 5B: bounded simulation batches and aggregate personality benchmarks."""

import uuid

import pytest
from sqlalchemy import func, select, text, update

from app.cfai.personalities import PERSONALITY_ORDER
from app.core.config import get_settings
from app.core.errors import AppError
from app.simulation import batch as batches
from app.simulation import runner
from app.simulation.models import SimulationBatch, SimulationRun
from app.users.models import User
from tests.conftest import bearer
from tests.test_auctions import new_user
from tests.test_simulation import AUCTION_TABLES, PRESET

pytestmark = pytest.mark.usefixtures("imported_dataset")


def _batch(client, token, **body):
    payload = {
        "idempotency_key": uuid.uuid4().hex,
        "season_year": 2026,
        "seeds": [1, 2, 3],
        "assumption_preset": PRESET,
        "lot_limit": 12,
    } | body
    return client.post("/api/v1/simulation-batches", json=payload, headers=bearer(token))


def _count(db, model):
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model))


# Limits ------------------------------------------------------------------------------------


def test_batch_size_is_capped_at_twenty(client, db):
    token = new_user(client, "b")
    r = _batch(client, token, seeds=list(range(21)), lot_limit=1)
    assert r.status_code == 422 and r.json()["error"]["code"] == "BATCH_TOO_LARGE"
    assert _batch(client, token, seeds=list(range(20)), lot_limit=1).status_code == 201
    assert _batch(client, token, seeds=[]).status_code == 422
    assert _batch(client, token, seeds=list(range(101))).status_code == 422  # schema bound
    assert _count(db, SimulationBatch) == 1


def test_lower_configured_run_limit_is_enforced(client, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "simulation_batch_max_runs", 3)
    token = new_user(client, "b")
    r = _batch(client, token, seeds=[1, 2, 3, 4])
    assert r.status_code == 422 and "at most 3 runs" in r.json()["error"]["message"]
    assert _count(db, SimulationBatch) == 0


def test_total_workload_is_bounded(client, db):
    token = new_user(client, "b")
    r = _batch(client, token, seeds=list(range(20)), lot_limit=None)  # 20 full seasons
    assert r.status_code == 422 and r.json()["error"]["code"] == "BATCH_WORKLOAD_TOO_LARGE"
    r = _batch(client, token, seeds=[1, 1])
    assert r.status_code == 422 and r.json()["error"]["code"] == "DUPLICATE_SEEDS"
    assert _count(db, SimulationBatch) == 0 and _count(db, SimulationRun) == 0


def test_settings_cannot_raise_the_cap_above_twenty():
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError):
        Settings(simulation_batch_max_runs=21)  # type: ignore[call-arg]


# Determinism and aggregation ---------------------------------------------------------------


def test_batch_runs_reproduce_single_runs_from_recorded_seeds(client):
    token = new_user(client, "b")
    body = _batch(client, token, seeds=[5, 6, 7]).json()
    assert body["status"] == "COMPLETED" and body["completed_runs"] == 3
    assert [r["seed"] for r in body["runs"]] == [5, 6, 7]
    assert len({r["result_sha256"] for r in body["runs"]}) == 3
    for r in body["runs"]:
        single = client.post(
            "/api/v1/simulations",
            json={
                "season_year": 2026,
                "seed": r["seed"],
                "assumption_preset": PRESET,
                "lot_limit": 12,
            },
            headers=bearer(token),
        ).json()
        assert single["result_sha256"] == r["result_sha256"]
    again = _batch(client, token, seeds=[5, 6, 7]).json()  # new key, same inputs
    assert [r["result_sha256"] for r in again["runs"]] == [r["result_sha256"] for r in body["runs"]]
    assert again["aggregate"] == body["aggregate"]


def test_aggregate_calculations_match_the_stored_runs(client, db):
    token = new_user(client, "b")
    body = _batch(client, token, seeds=[11, 12, 13, 14]).json()
    agg = body["aggregate"]
    assert (
        agg["requested_runs"],
        agg["completed_runs"],
        agg["failed_runs"],
        agg["pending_runs"],
    ) == (4, 4, 0, 0)
    assert agg["completion_rate_bp"] == 10_000
    assert [p["personality"] for p in agg["personalities"]] == list(PERSONALITY_ORDER)
    runs = db.scalars(
        select(SimulationRun).where(SimulationRun.batch_id == uuid.UUID(body["id"]))
    ).all()
    for p in agg["personalities"]:
        rows = [
            f for r in runs for f in r.results["franchises"] if f["personality"] == p["personality"]
        ]
        n = len(rows)
        assert p["samples"] == n > 0
        assert p["runs_included"] == sum(
            any(f["personality"] == p["personality"] for f in r.results["franchises"]) for r in runs
        )
        bought = sum(f["players_acquired"] for f in rows)
        spent = sum(f["total_spent_paise"] for f in rows)
        assert p["totals"] == {
            "players_acquired": bought,
            "purse_spent_paise": spent,
            "remaining_purse_paise": sum(f["remaining_purse_paise"] for f in rows),
        }
        a = p["averages"]
        assert a["players_acquired"] == round(bought / n, 4)
        assert a["purse_spent_paise"] == spent // n and isinstance(a["purse_spent_paise"], int)
        assert a["remaining_purse_paise"] == p["totals"]["remaining_purse_paise"] // n
        assert a["purchase_price_paise"] == (spent // bought if bought else None)
        assert a["roles_covered"] == round(sum(f["roles_covered"] for f in rows) / n, 4)
        assert a["overseas_count"] == round(sum(f["overseas_count"] for f in rows) / n, 4)
        assert a["players_passed_on"] == round(sum(f["players_passed_on"] for f in rows) / n, 4)
    unsold = [r.summary["players_unsold"] for r in runs]
    assert agg["average_unsold_players_per_run"] == round(sum(unsold) / len(unsold), 4)


# Failures ----------------------------------------------------------------------------------


def test_partial_failure_is_reported_and_completed_runs_survive(client, db, monkeypatch):
    real = runner.run

    def flaky(inputs, seed, personalities=None, lot_limit=None):
        if seed == 22 and lot_limit != 0:
            raise AppError("SIMULATION_ENGINE_ERROR", "Validator rejected: TEST", 500)
        if seed == 23 and lot_limit != 0:
            raise RuntimeError("boom")
        return real(inputs, seed, personalities, lot_limit)

    monkeypatch.setattr(runner, "run", flaky)
    token = new_user(client, "b")
    body = _batch(client, token, seeds=[21, 22, 23, 24]).json()
    assert body["status"] == "PARTIAL"
    assert (body["completed_runs"], body["failed_runs"], body["pending_runs"]) == (2, 2, 0)
    assert [r["seed"] for r in body["runs"]] == [21, 24]
    assert body["failures"] == [
        {
            "batch_index": 1,
            "seed": 22,
            "code": "SIMULATION_ENGINE_ERROR",
            "message": "Validator rejected: TEST",
        },
        {
            "batch_index": 2,
            "seed": 23,
            "code": "SIMULATION_RUN_FAILED",
            "message": "Unexpected simulation error",
        },
    ]
    agg = body["aggregate"]
    assert agg["failed_seeds"] == [22, 23] and agg["completion_rate_bp"] == 5_000
    assert all(p["runs_included"] <= 2 for p in agg["personalities"])
    # Completed runs equal a clean rerun of the same seeds.
    monkeypatch.setattr(runner, "run", real)
    clean = _batch(client, token, seeds=[21, 24]).json()
    assert [r["result_sha256"] for r in clean["runs"]] == [r["result_sha256"] for r in body["runs"]]


def test_all_runs_failing_is_failed_not_completed(client, monkeypatch):
    real = runner.run
    monkeypatch.setattr(
        runner,
        "run",
        lambda i, s, p=None, lot_limit=None: (
            real(i, s, p, 0)
            if lot_limit == 0
            else (_ for _ in ()).throw(AppError("SIMULATION_ENGINE_ERROR", "x", 500))
        ),
    )
    body = _batch(client, new_user(client, "b"), seeds=[1, 2]).json()
    assert body["status"] == "FAILED" and body["completed_runs"] == 0 and body["failed_runs"] == 2
    assert body["aggregate"]["completion_rate_bp"] == 0
    assert all(
        p["samples"] == 0 and p["averages"]["players_acquired"] is None
        for p in body["aggregate"]["personalities"]
    )


def test_invalid_configuration_creates_no_batch(client, db):
    token = new_user(client, "b")
    r = _batch(client, token, assumption_preset=None)
    assert r.status_code == 422 and r.json()["error"]["code"] == "SIMULATION_RULES_INCOMPLETE"
    r = _batch(client, token, personalities={"CSK": "NOT_REAL"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "UNKNOWN_PERSONALITY"
    assert _count(db, SimulationBatch) == 0


# Idempotency -------------------------------------------------------------------------------


def test_duplicate_submission_returns_the_same_batch(client, db):
    token = new_user(client, "b")
    first = _batch(client, token, idempotency_key="batch-key-001")
    assert first.status_code == 201
    second = _batch(client, token, idempotency_key="batch-key-001")
    assert second.status_code == 200 and second.json()["replayed"] is True
    assert second.json()["id"] == first.json()["id"]
    assert _count(db, SimulationBatch) == 1 and _count(db, SimulationRun) == 3
    r = _batch(client, token, idempotency_key="batch-key-001", seeds=[9])
    assert r.status_code == 422 and r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"
    # Keys are per owner: another user may use the same key independently.
    other = _batch(client, new_user(client, "c"), idempotency_key="batch-key-001")
    assert other.status_code == 201 and other.json()["id"] != first.json()["id"]


def test_concurrent_insert_with_the_same_key_yields_one_batch(db):
    from app.db.session import get_session_factory

    owner = User(email="race@example.com", display_name="Race", password_hash="x")
    db.add(owner)
    db.commit()
    with get_session_factory()() as s:
        inputs = runner.load_inputs(s, 2026, None, None, PRESET, {})
    request = {"seeds": [1], "season_year": 2026}
    with get_session_factory()() as a, get_session_factory()() as b:
        one, created_one = batches.create(
            a, owner.id, "same-key-0001", request, inputs, batches_now()
        )
        two, created_two = batches.create(
            b, owner.id, "same-key-0001", request, inputs, batches_now()
        )
        assert created_one and not created_two and one.id == two.id
    assert _count(db, SimulationBatch) == 1


def batches_now():
    from app.core.clock import utc_now

    return utc_now()


# Ownership, compatibility and isolation ----------------------------------------------------


def test_batches_are_private_to_their_owner(client, db):
    owner, other = new_user(client, "own"), new_user(client, "oth")
    body = _batch(client, owner).json()
    url = f"/api/v1/simulation-batches/{body['id']}"
    assert client.get(url, headers=bearer(owner)).status_code == 200
    assert client.get(url, headers=bearer(other)).status_code == 404
    assert client.get("/api/v1/simulation-batches", headers=bearer(other)).json()["batches"] == []
    listed = client.get("/api/v1/simulation-batches", headers=bearer(owner)).json()["batches"]
    assert [b["id"] for b in listed] == [body["id"]]
    assert listed[0] | {"id": 0, "created_at": 0} == {
        "id": 0, "created_at": 0, "status": "COMPLETED",
        "requested_runs": 3, "completed_runs": 3, "failed_runs": 0, "pending_runs": 0,
    }  # fmt: skip
    # Runs created by another user's batch stay private through the single-run API too.
    run_id = body["runs"][0]["id"]
    assert client.get(f"/api/v1/simulations/{run_id}", headers=bearer(other)).status_code == 404
    admin = new_user(client, "adm")
    db.execute(update(User).where(User.email == "adm@example.com").values(role="admin"))
    db.commit()
    assert client.get(url, headers=bearer(admin)).status_code == 200
    assert client.get(url).status_code == 401
    assert client.post("/api/v1/simulation-batches", json={}).status_code == 401


def test_single_run_api_is_unchanged(client, db):
    token = new_user(client, "b")
    r = client.post(
        "/api/v1/simulations",
        json={"season_year": 2026, "seed": 3, "assumption_preset": PRESET, "lot_limit": 5},
        headers=bearer(token),
    )
    assert r.status_code == 201 and "results" in r.json()
    run = db.get(SimulationRun, uuid.UUID(r.json()["id"]))
    assert run.batch_id is None and run.batch_index is None
    assert (
        client.get("/api/v1/simulations", headers=bearer(token)).json()["simulations"][0]["id"]
        == r.json()["id"]
    )


def test_batches_never_touch_real_auction_data(client, db):
    from tests.test_auctions import present_and_open, setup_running

    aid, tokens = setup_running(client)
    present_and_open(client, aid, tokens["host"])
    db.expire_all()
    before = {t: db.scalar(text(f"SELECT count(*) FROM {t}")) for t in AUCTION_TABLES}  # noqa: S608
    assert _batch(client, new_user(client, "b")).status_code == 201
    db.expire_all()
    after = {t: db.scalar(text(f"SELECT count(*) FROM {t}")) for t in AUCTION_TABLES}  # noqa: S608
    assert after == before
