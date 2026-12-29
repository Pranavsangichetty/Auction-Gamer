"""Descriptive statistics and t-intervals for simulation benchmarks. Standard library only.

Conventions:
- sd is the sample standard deviation (n - 1 denominator); it is None when n < 2.
- A 95% confidence interval is the two-sided Student t interval mean +/- t * sd / sqrt(n).
  It assumes independent replicates whose means are roughly normal. It is reported only
  when n >= MIN_CI_REPLICATES; otherwise it is None with a stated reason. It is never a
  significance test.
"""

import math

MIN_CI_REPLICATES = 5

# Two-sided 95% Student t critical values t(0.975, df) for df 1..30, from standard tables.
_T975 = (
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
    2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
    2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042,
)  # fmt: skip
_Z975 = 1.960  # used for df > 30, where t is within 0.04 of z


def t_critical(df: int) -> float:
    if df < 1:
        raise ValueError("df must be at least 1")
    return _T975[df - 1] if df <= len(_T975) else _Z975


def _r(x: float | None, money: bool) -> float | int | None:
    if x is None:
        return None
    return int(round(x)) if money else round(x, 4)


def describe(values: list[float], money: bool = False) -> dict:
    """n, mean, sd, min and max. Money descriptors are rounded to whole paise."""
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "min": None, "max": None}
    mean = math.fsum(values) / n
    sd = math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (n - 1)) if n > 1 else None
    return {
        "n": n,
        "mean": _r(mean, money),
        "sd": _r(sd, money),
        "min": _r(min(values), money),
        "max": _r(max(values), money),
    }


def confidence_interval(replicates: list[float], money: bool = False) -> dict:
    """95% t-interval of replicate means, or a reason why none is reported."""
    n = len(replicates)
    if n < MIN_CI_REPLICATES:
        return {
            "level": 0.95,
            "low": None,
            "high": None,
            "replicates": n,
            "reason": f"INSUFFICIENT_REPLICATES: {n} < {MIN_CI_REPLICATES}",
        }
    mean = math.fsum(replicates) / n
    sd = math.sqrt(math.fsum((v - mean) ** 2 for v in replicates) / (n - 1))
    half = t_critical(n - 1) * sd / math.sqrt(n)
    return {
        "level": 0.95,
        "low": _r(mean - half, money),
        "high": _r(mean + half, money),
        "replicates": n,
        "reason": None,
    }


def competition_ranks(scores: list[tuple[str, float | None]], higher_is_better: bool) -> list[dict]:
    """Standard competition ranking (1, 2, 2, 4). Equal scores share a rank; None is unranked.

    Input order is the tie order, so callers pass a fixed order for a stable result.
    """
    present = [(k, s) for k, s in scores if s is not None]
    ordered = sorted(present, key=lambda ks: -ks[1] if higher_is_better else ks[1])
    out, prev, rank = [], None, 0
    for i, (key, score) in enumerate(ordered, start=1):
        if score != prev:
            rank, prev = i, score
        out.append({"personality": key, "rank": rank, "score": score})
    out += [{"personality": k, "rank": None, "score": None} for k, s in scores if s is None]
    return out
