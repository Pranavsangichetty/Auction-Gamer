"""Bounded seeded simulation batches and aggregate personality benchmarks.

A batch is a list of seeds run one after another, inside the request, with runner.run. There
is no second bidding engine and no background queue. Each run is committed on its own as soon
as it finishes, so a later failure never touches earlier results. The batch row is committed
first with every run pending, then updated after each run, so an interrupted batch still shows
exactly how many runs completed, failed or never started.
"""

import hashlib
import json
import logging
from collections import Counter
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.cfai.personalities import PERSONALITY_ORDER
from app.core.config import get_settings
from app.core.errors import AppError
from app.simulation import runner
from app.simulation.models import SimulationBatch, SimulationRun

logger = logging.getLogger(__name__)

RUNNING, COMPLETED, PARTIAL, FAILED = "RUNNING", "COMPLETED", "PARTIAL", "FAILED"


def request_hash(request: dict) -> str:
    return hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()


def check_limits(seeds: list[int], lot_limit: int | None, pool_size: int) -> int:
    """Raise before any work if the batch is too large. Returns the lots per run."""
    settings = get_settings()
    if len(seeds) > settings.simulation_batch_max_runs:
        raise AppError(
            "BATCH_TOO_LARGE",
            f"A batch may hold at most {settings.simulation_batch_max_runs} runs",
            422,
        )
    if len(set(seeds)) != len(seeds):
        raise AppError("DUPLICATE_SEEDS", "Each seed may appear only once in a batch", 422)
    per_run = min(lot_limit, pool_size) if lot_limit else pool_size
    if per_run * len(seeds) > settings.simulation_batch_max_lot_runs:
        raise AppError(
            "BATCH_WORKLOAD_TOO_LARGE",
            f"{len(seeds)} runs of {per_run} lots exceed the limit of "
            f"{settings.simulation_batch_max_lot_runs} simulated lots per batch; "
            "use fewer seeds or a smaller lot_limit",
            422,
        )
    return per_run


def existing(db: Session, owner_id, key: str, req_hash: str) -> SimulationBatch | None:
    batch = db.scalar(
        select(SimulationBatch).where(
            SimulationBatch.owner_user_id == owner_id, SimulationBatch.idempotency_key == key
        )
    )
    if batch is not None and batch.request_sha256 != req_hash:
        raise AppError(
            "IDEMPOTENCY_KEY_REUSED", "This idempotency key was used for a different batch", 422
        )
    return batch


def create(
    db: Session, owner_id, key: str, request: dict, inputs: runner.SimInputs, now: datetime
) -> tuple[SimulationBatch, bool]:
    """Insert the batch with every run pending. Returns (batch, created)."""
    req_hash = request_hash(request)
    batch = SimulationBatch(
        owner_user_id=owner_id,
        idempotency_key=key,
        request_sha256=req_hash,
        season_year=inputs.season_year,
        config={
            "request": request,
            "ruleset": {"code": inputs.ruleset.code, "version": inputs.ruleset.version},
            "effective_rules": inputs.rules.as_json(),
        },
        seeds=list(request["seeds"]),
        status=RUNNING,
        requested_runs=len(request["seeds"]),
        completed_runs=0,
        failed_runs=0,
        failures=[],
        created_at=now,
    )
    db.add(batch)
    try:
        db.commit()
    except IntegrityError:  # a concurrent request with the same key won the insert
        db.rollback()
        return existing(db, owner_id, key, req_hash), False
    return batch, True


def execute(
    db: Session,
    batch: SimulationBatch,
    inputs: runner.SimInputs,
    request: dict,
    now_fn,
) -> SimulationBatch:
    for index, seed in enumerate(request["seeds"]):
        try:
            results = runner.run(inputs, seed, request["personalities"], request["lot_limit"])
            db.add(
                SimulationRun(
                    owner_user_id=batch.owner_user_id,
                    season_year=batch.season_year,
                    seed=seed,
                    config={**batch.config, "request": {**request, "seed": seed}},
                    summary=runner.summary_of(inputs, results),
                    results=results,
                    result_sha256=runner.result_hash(results),
                    created_at=now_fn(),
                    batch_id=batch.id,
                    batch_index=index,
                )
            )
            batch.completed_runs += 1
            db.commit()
        except Exception as exc:  # recorded, never hidden; earlier runs are already committed
            db.rollback()
            batch = db.get(SimulationBatch, batch.id)
            code = exc.code if isinstance(exc, AppError) else "SIMULATION_RUN_FAILED"
            message = exc.message if isinstance(exc, AppError) else "Unexpected simulation error"
            if not isinstance(exc, AppError):
                logger.exception("simulation batch %s seed %s failed", batch.id, seed)
            batch.failures = [
                *batch.failures,
                {"batch_index": index, "seed": seed, "code": code, "message": message},
            ]
            batch.failed_runs += 1
            db.commit()
    runs = db.scalars(
        select(SimulationRun)
        .where(SimulationRun.batch_id == batch.id)
        .order_by(SimulationRun.batch_index)
    ).all()
    batch.aggregate = aggregate(batch, runs)
    batch.status = (
        COMPLETED if batch.failed_runs == 0 else (FAILED if batch.completed_runs == 0 else PARTIAL)
    )
    batch.finished_at = now_fn()
    db.commit()
    return batch


# Aggregation -------------------------------------------------------------------------------


def _avg(total: int, n: int) -> float | None:
    """Mean of counts, rounded to 4 decimals. Money never uses this (see _avg_paise)."""
    return round(total / n, 4) if n else None


def _avg_paise(total: int, n: int) -> int | None:
    return total // n if n else None


def aggregate(batch: SimulationBatch, runs: list[SimulationRun]) -> dict:
    """Per-personality benchmarks over completed runs only; failed runs are counted, not hidden.

    A sample is one franchise in one completed run. Averages are per sample unless named
    per_run. Totals are named total_*.
    """
    attempted = batch.completed_runs + batch.failed_runs
    groups: dict[str, list[dict]] = {}
    runs_with: Counter = Counter()
    for run in runs:
        seen = set()
        for f in run.results["franchises"]:
            groups.setdefault(f["personality"], []).append(f)
            seen.add(f["personality"])
        runs_with.update(seen)

    personalities = []
    for code in PERSONALITY_ORDER:
        rows = groups.get(code, [])
        n = len(rows)
        bought = sum(r["players_acquired"] for r in rows)
        spent = sum(r["total_spent_paise"] for r in rows)
        remaining = sum(r["remaining_purse_paise"] for r in rows)
        personalities.append(
            {
                "personality": code,
                "runs_included": runs_with.get(code, 0),
                "samples": n,
                "averages": {
                    "players_acquired": _avg(bought, n),
                    "purse_spent_paise": _avg_paise(spent, n),
                    "remaining_purse_paise": _avg_paise(remaining, n),
                    # Weighted: total spent over total players bought, not a mean of means.
                    "purchase_price_paise": _avg_paise(spent, bought),
                    "roles_covered": _avg(sum(r["roles_covered"] for r in rows), n),
                    "overseas_count": _avg(sum(r["overseas_count"] for r in rows), n),
                    "overseas_acquired": _avg(sum(r["overseas_acquired"] for r in rows), n),
                    "players_passed_on": _avg(sum(r["players_passed_on"] for r in rows), n),
                },
                "totals": {
                    "players_acquired": bought,
                    "purse_spent_paise": spent,
                    "remaining_purse_paise": remaining,
                },
            }
        )
    unsold = [r.summary["players_unsold"] for r in runs]
    return {
        "basis": "completed runs only; failed and pending runs are counted below, not averaged",
        "requested_runs": batch.requested_runs,
        "completed_runs": batch.completed_runs,
        "failed_runs": batch.failed_runs,
        "pending_runs": batch.pending_runs,
        # Share of attempted runs that completed, in basis points (10_000 is 100%).
        "completion_rate_bp": batch.completed_runs * 10_000 // attempted if attempted else None,
        "failed_seeds": [f["seed"] for f in batch.failures],
        "average_unsold_players_per_run": _avg(sum(unsold), len(unsold)),
        "personalities": personalities,
    }
