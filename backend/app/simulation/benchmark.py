"""Combined benchmark reports over several finished balanced batches (Phase 5D).

Nothing is rerun: a report reads stored batches and runs and computes statistics with the
Phase 5C reliability code. Only complete six-run rotation cycles are used. Each cycle is one
independent replicate; the franchises inside a cycle are never treated as independent.

Excluded cycles are reported with a reason and never averaged:
- INCOMPLETE_CYCLE: at least one of its six runs failed or never ran
- DUPLICATE_CYCLE: its six seeds repeat an earlier cycle, so its runs are identical copies
"""

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.simulation import batch as batches
from app.simulation.models import SimulationBatch, SimulationRun

MIN_BATCHES, MAX_BATCHES = 2, 20
FINISHED = {batches.COMPLETED, batches.PARTIAL, batches.FAILED}


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def compatibility_key(b: SimulationBatch) -> dict:
    """Every setting that changes what a run measures. Seeds are the only allowed difference."""
    request = {k: v for k, v in b.config["request"].items() if k != "seeds"}
    return {
        "season_year": b.season_year,
        "ruleset": b.config["ruleset"],
        "effective_rules": b.config["effective_rules"],
        "request": request,
    }


def _differences(a: dict, b: dict) -> list[str]:
    keys = []
    for k in sorted(set(a) | set(b)):
        if isinstance(a.get(k), dict) and isinstance(b.get(k), dict) and k == "request":
            keys += [f"request.{x}" for x in _differences(a[k], b[k])]
        elif a.get(k) != b.get(k):
            keys.append(k)
    return keys


def load_batches(db: Session, ids: list, user) -> list[SimulationBatch]:
    from app.auctions.service import is_admin

    if len(set(ids)) != len(ids):
        raise AppError("DUPLICATE_BATCH", "Each batch may be selected only once", 422)
    if not MIN_BATCHES <= len(ids) <= MAX_BATCHES:
        raise AppError(
            "INVALID_BATCH_SELECTION", f"Select {MIN_BATCHES} to {MAX_BATCHES} batches", 422
        )
    rows = db.scalars(select(SimulationBatch).where(SimulationBatch.id.in_(ids))).all()
    found = {b.id: b for b in rows}
    for bid in ids:
        b = found.get(bid)
        if b is None or (b.owner_user_id != user.id and not is_admin(user)):
            raise AppError("NOT_FOUND", f"Simulation batch {bid} not found", 404)
    selected = sorted(found.values(), key=lambda b: (b.created_at, str(b.id)))
    for b in selected:
        if batches.mode_of(b.config["request"]) != batches.BALANCED:
            raise AppError(
                "BATCH_NOT_BALANCED", f"Batch {b.id} is not a balanced rotation batch", 422
            )
        if b.status not in FINISHED or b.finished_at is None:
            raise AppError("BATCH_NOT_FINISHED", f"Batch {b.id} has not finished", 409)
    base = compatibility_key(selected[0])
    for b in selected[1:]:
        diff = _differences(base, compatibility_key(b))
        if diff:
            raise AppError(
                "INCOMPATIBLE_BATCHES",
                f"Batch {b.id} differs from batch {selected[0].id} in: {', '.join(diff)}",
                422,
            )
    return selected


def build(db: Session, selected: list[SimulationBatch]) -> dict:
    cycles, excluded, seen = [], [], {}
    per_batch = []
    for b in selected:
        runs = db.scalars(
            select(SimulationRun)
            .where(SimulationRun.batch_id == b.id)
            .order_by(SimulationRun.batch_index)
        ).all()
        by_index = {r.batch_index: r for r in runs}
        used = 0
        for c in range(b.requested_runs // batches.CYCLE):
            slots = range(c * batches.CYCLE, (c + 1) * batches.CYCLE)
            seeds = tuple(b.seeds[i] for i in slots)
            missing = [b.seeds[i] for i in slots if i not in by_index]
            entry = {"batch_id": str(b.id), "cycle": c, "seeds": list(seeds)}
            if missing:
                excluded.append({**entry, "reason": "INCOMPLETE_CYCLE", "missing_seeds": missing})
            elif seeds in seen:
                excluded.append({**entry, "reason": "DUPLICATE_CYCLE", "duplicate_of": seen[seeds]})
            else:
                seen[seeds] = {"batch_id": str(b.id), "cycle": c}
                cycles.append([by_index[i] for i in slots])
                used += 1
        per_batch.append(
            {
                "batch_id": str(b.id),
                "status": b.status,
                "requested_runs": b.requested_runs,
                "completed_runs": b.completed_runs,
                "failed_runs": b.failed_runs,
                "pending_runs": b.pending_runs,
                "cycles_requested": b.requested_runs // batches.CYCLE,
                "cycles_used": used,
            }
        )

    runs_used = [r for cycle in cycles for r in cycle]
    stats_part = batches.reliability(runs_used, batches.BALANCED, len(runs_used), reps=cycles)
    stats_part["design"]["requested_cycles"] = sum(b["cycles_requested"] for b in per_batch)
    stats_part["design"]["notes"] = [
        *stats_part["design"]["notes"],
        "Cycles come from several batches with identical settings; only seeds differ.",
        "Ties share a rank. Overlapping intervals mean these data cannot tell the"
        " personalities apart on that metric; separate intervals are still not proof of"
        " a real difference.",
    ]
    return {
        "basis": "complete unique balanced cycles only; excluded cycles are listed, not averaged",
        "compatibility": compatibility_key(selected[0]),
        "batches": per_batch,
        "cycles_used": len(cycles),
        "cycles_excluded": len(excluded),
        "excluded_cycles": excluded,
        "sufficient_for_intervals": len(cycles) >= batches.stats.MIN_CI_REPLICATES,
        **stats_part,
    }


def report_hash(report: dict) -> str:
    return _sha(report)
