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
from app.simulation import runner, stats
from app.simulation.models import SimulationBatch, SimulationRun

logger = logging.getLogger(__name__)

RUNNING, COMPLETED, PARTIAL, FAILED = "RUNNING", "COMPLETED", "PARTIAL", "FAILED"
SEEDED, BALANCED = "SEEDED", "BALANCED_ROTATION"
CYCLE = len(PERSONALITY_ORDER)  # a balanced rotation repeats every 6 runs


def balanced_assignment(codes: list[str], index: int) -> dict[str, str]:
    """Run `index` of a balanced batch: franchise i (sorted codes) plays (i + index) mod 6.

    Over any CYCLE consecutive runs every franchise plays every personality exactly once, so
    each personality is sampled once at every franchise per cycle.
    """
    return {code: PERSONALITY_ORDER[(i + index) % CYCLE] for i, code in enumerate(sorted(codes))}


def mode_of(request: dict) -> str:
    return request.get("assignment_mode", SEEDED)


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
            personalities = (
                balanced_assignment([f.code for f in inputs.franchises], index)
                if mode_of(request) == BALANCED
                else request["personalities"]
            )
            results = runner.run(inputs, seed, personalities, request["lot_limit"])
            db.add(
                SimulationRun(
                    owner_user_id=batch.owner_user_id,
                    season_year=batch.season_year,
                    seed=seed,
                    # The assignment actually used is recorded, so any run can be replayed.
                    config={
                        **batch.config,
                        "request": {**request, "seed": seed, "personalities": personalities},
                    },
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
    mode = mode_of(batch.config["request"])
    return {
        "basis": "completed runs only; failed and pending runs are counted below, not averaged",
        "assignment_mode": mode,
        "requested_runs": batch.requested_runs,
        "completed_runs": batch.completed_runs,
        "failed_runs": batch.failed_runs,
        "pending_runs": batch.pending_runs,
        # Share of attempted runs that completed, in basis points (10_000 is 100%).
        "completion_rate_bp": batch.completed_runs * 10_000 // attempted if attempted else None,
        "failed_seeds": [f["seed"] for f in batch.failures],
        "average_unsold_players_per_run": _avg(sum(unsold), len(unsold)),
        "personalities": personalities,
        **reliability(runs, mode, batch.requested_runs),
    }


# Reliability (Phase 5C) --------------------------------------------------------------------

# Metric, whether it is money and whether a higher mean ranks first. Direction is a stated
# convention for ordering only; it does not say one personality is better overall.
METRICS = (
    ("players_acquired", False, True),
    ("total_spent_paise", True, True),
    ("remaining_purse_paise", True, True),
    ("roles_covered", False, True),
    ("overseas_count", False, True),
    ("players_passed_on", False, False),
)
RANKED = ("players_acquired", "roles_covered", "remaining_purse_paise")


def _replicates(runs: list[SimulationRun], mode: str) -> list[list[SimulationRun]]:
    """Independent units for intervals: a run (seeded) or a complete 6-run cycle (balanced).

    Franchises within one auction compete, so they are never treated as independent.
    """
    if mode != BALANCED:
        return [[r] for r in runs]
    cycles: dict[int, list[SimulationRun]] = {}
    for r in runs:
        cycles.setdefault(r.batch_index // CYCLE, []).append(r)
    # An incomplete cycle (a failed run inside it) is not balanced, so it is not a replicate.
    return [c for c in cycles.values() if len(c) == CYCLE]


def reliability(
    runs: list[SimulationRun],
    mode: str,
    requested: int,
    reps: list[list[SimulationRun]] | None = None,
) -> dict:
    """`reps` lets a combined benchmark supply cycles from several batches; None keeps 5C."""
    reps = _replicates(runs, mode) if reps is None else reps
    assignment = {p: {} for p in PERSONALITY_ORDER}
    by_franchise: dict[str, list[dict]] = {}
    for run in runs:
        for f in run.results["franchises"]:
            cell = assignment[f["personality"]]
            cell[f["franchise_code"]] = cell.get(f["franchise_code"], 0) + 1
            by_franchise.setdefault(f["franchise_code"], []).append(f)
    codes = sorted(by_franchise)
    counts = [assignment[p].get(c, 0) for p in PERSONALITY_ORDER for c in codes]
    balanced = bool(counts) and len(set(counts)) == 1

    statistics = []
    for code in PERSONALITY_ORDER:
        samples = [f for r in runs for f in r.results["franchises"] if f["personality"] == code]
        metrics = {}
        for key, money, _ in METRICS:
            rep_means = []
            for rep in reps:
                vals = [
                    f[key] for r in rep for f in r.results["franchises"] if f["personality"] == code
                ]
                if vals:
                    rep_means.append(sum(vals) / len(vals))
            metrics[key] = {
                "samples": stats.describe([f[key] for f in samples], money),
                "replicate_means": stats.describe(rep_means, money),
                "ci95_of_mean": stats.confidence_interval(rep_means, money),
            }
        statistics.append({"personality": code, "samples": len(samples), "metrics": metrics})

    rankings = {}
    for key in RANKED:
        higher = next(h for k, _, h in METRICS if k == key)
        scores = [(s["personality"], s["metrics"][key]["samples"]["mean"]) for s in statistics]
        ranked = stats.competition_ranks(scores, higher)
        cis = {s["personality"]: s["metrics"][key]["ci95_of_mean"] for s in statistics}
        for row in ranked:
            row["separated_from_next"] = _separation(row, ranked, cis)
        rankings[key] = {"higher_is_better": higher, "order": ranked}

    franchises = [
        {
            "franchise_code": c,
            "samples": len(by_franchise[c]),
            "personalities": {
                p: assignment[p].get(c, 0) for p in PERSONALITY_ORDER if assignment[p].get(c)
            },
            "metrics": {
                key: stats.describe([f[key] for f in by_franchise[c]], money)
                for key, money, _ in METRICS
            },
        }
        for c in codes
    ]
    return {
        "design": {
            "assignment_mode": mode,
            "replicate_unit": "6-run rotation cycle" if mode == BALANCED else "run",
            "replicates": len(reps),
            "complete_cycles": len(reps) if mode == BALANCED else None,
            "requested_cycles": requested // CYCLE if mode == BALANCED else None,
            "assignment_balanced": balanced,
            "ci_min_replicates": stats.MIN_CI_REPLICATES,
            "notes": [
                "Sample statistics treat each franchise in each completed run as one sample.",
                "Franchises in one auction compete, so samples are not independent; intervals"
                " use replicate means instead.",
                "A 95% interval assumes roughly normal replicate means. It is not a"
                " significance test and rankings do not claim significance.",
            ],
        },
        "assignment_counts": assignment,
        "statistics": statistics,
        "rankings": rankings,
        "franchise_results": franchises,
    }


def _separation(row: dict, ranked: list[dict], cis: dict) -> str:
    """Whether this personality's interval clears the next-ranked one's. Descriptive only."""
    i = ranked.index(row)
    if row["rank"] is None or i + 1 >= len(ranked) or ranked[i + 1]["rank"] is None:
        return "NOT_APPLICABLE"
    a, b = cis[row["personality"]], cis[ranked[i + 1]["personality"]]
    if a["low"] is None or b["low"] is None:
        return "NOT_ASSESSED"
    overlap = a["low"] <= b["high"] and b["low"] <= a["high"]
    return "INTERVALS_OVERLAP" if overlap else "INTERVALS_SEPARATE"
