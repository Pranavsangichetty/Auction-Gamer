"""Read side of the Snowflake analytics layer (Phase 11D): dashboard sections and insights.

Rules enforced here:
- Only fixed, reviewed queries run. Each may read only the six CFAI views, checked by guard().
- Every query is scoped to one auction id that the caller already proved membership of in
  PostgreSQL, is bound as a parameter, carries a LIMIT and runs under a statement timeout.
- Snowflake is reached only when an analytics endpoint is called. Nothing here is imported by
  the bidding path or application startup.
- Answers are cached in process for SNOWFLAKE_CACHE_SECONDS, so repeated views do not wake
  the warehouse and insights do not repeat Cortex calls.
- Cortex (AI_COMPLETE) only narrates facts that were already computed from the views. The
  deterministic answer is always returned, with or without Cortex.
"""

import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from app.analytics import cfai
from app.analytics.config import SnowflakeSettings, config_status
from app.core.errors import AppError

ALLOWED_VIEWS = frozenset(v.name for v in cfai.VIEWS)
MAX_ROWS = 500

# Sections of the dashboard. {VIEW} placeholders resolve to fully qualified CFAI views.
SECTIONS: dict[str, str] = {
    "kpis": """
SELECT * FROM {CFAI_AUCTION_KPIS} WHERE AUCTION_ID = %(auction_id)s LIMIT 1""",
    "franchises": """
SELECT
    p.FRANCHISE_CODE, p.CONTROLLER_TYPE, p.TOTAL_PURSE_PAISE, p.RETAINED_SPEND_PAISE,
    p.STARTING_PURSE_PAISE, p.SPENT_PAISE, p.REMAINING_PURSE_PAISE, p.RETAINED_COUNT,
    p.SQUAD_COUNT, p.OVERSEAS_COUNT, p.AUCTION_BUYS, p.AUCTION_SPEND_PAISE,
    p.PURSE_USED_RATIO, p.SPEND_RECONCILES,
    ROUND(p.AUCTION_SPEND_PAISE / NULLIF(p.AUCTION_BUYS, 0)) AS AVG_PRICE_PER_BUY_PAISE,
    l.RESERVE_OF_BUYS_PAISE,
    p.AUCTION_SPEND_PAISE - l.RESERVE_OF_BUYS_PAISE AS PREMIUM_OVER_RESERVE_PAISE,
    ROUND(p.AUCTION_SPEND_PAISE / NULLIF(l.RESERVE_OF_BUYS_PAISE, 0), 4)
        AS SPEND_TO_RESERVE_RATIO,
    COALESCE(l.CONTESTED_BUYS, 0) AS CONTESTED_BUYS
FROM {CFAI_FRANCHISE_PURSE} p
LEFT JOIN (
    SELECT
        BUYER_FRANCHISE_ID,
        SUM(RESERVE_PRICE_PAISE) AS RESERVE_OF_BUYS_PAISE,
        COUNT_IF(IS_CONTESTED) AS CONTESTED_BUYS
    FROM {CFAI_LOT_COMPETITION}
    WHERE AUCTION_ID = %(auction_id)s AND OUTCOME = 'SOLD'
    GROUP BY 1
) l ON l.BUYER_FRANCHISE_ID = p.FRANCHISE_ID
WHERE p.AUCTION_ID = %(auction_id)s
ORDER BY p.SPENT_PAISE DESC, p.FRANCHISE_CODE
LIMIT 50""",
    "squads": """
SELECT FRANCHISE_CODE, PRIMARY_ROLE, PLAYER_COUNT, OVERSEAS_COUNT, WICKETKEEPER_COUNT,
    AUCTION_BUYS, CARRY_OVERS, AUCTION_SPEND_PAISE
FROM {CFAI_SQUAD_COMPOSITION}
WHERE AUCTION_ID = %(auction_id)s
ORDER BY FRANCHISE_CODE, PRIMARY_ROLE
LIMIT 500""",
    "lots": """
SELECT LOT_NUMBER, ROUND, PLAYER_NAME, PRIMARY_ROLE, IS_OVERSEAS, RESERVE_PRICE_PAISE,
    OUTCOME, BUYER_FRANCHISE_CODE, FINAL_PRICE_PAISE, BID_COUNT, BIDDING_FRANCHISES,
    HUMAN_BIDS, AI_BIDS, IS_CONTESTED, PRICE_TO_RESERVE_RATIO, CFAI_DECISIONS
FROM {CFAI_LOT_COMPETITION}
WHERE AUCTION_ID = %(auction_id)s AND (BID_COUNT > 0 OR OUTCOME = 'SOLD')
ORDER BY BID_COUNT DESC, BIDDING_FRANCHISES DESC, LOT_NUMBER
LIMIT 50""",
    "alignment": """
SELECT PROFILE_CODE, DECISION_ALIGNMENT, COUNT(*) AS DECISIONS
FROM {CFAI_DECISION_OUTCOMES}
WHERE AUCTION_ID = %(auction_id)s
GROUP BY 1, 2
ORDER BY 1, 2
LIMIT 500""",
    # The latest CFAI estimate per franchise for each sold lot, beside the observed price.
    "valuations": """
SELECT PLAYER_NAME, PRIMARY_ROLE, PROFILE_CODE, DECISION_FRANCHISE_CODE, ACTION,
    PREDICTED_VALUATION_PAISE, PREDICTED_MAX_JUSTIFIED_BID_PAISE,
    OBSERVED_FINAL_PRICE_PAISE, OBSERVED_WON_LOT, PRICE_MINUS_PREDICTED_VALUATION_PAISE,
    PRICE_WITHIN_PREDICTED_MAX
FROM {CFAI_DECISION_OUTCOMES}
WHERE AUCTION_ID = %(auction_id)s AND OBSERVED_LOT_OUTCOME = 'SOLD'
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY LOT_ID, DECISION_FRANCHISE_ID ORDER BY LOT_VERSION DESC, DECIDED_AT DESC
) = 1
ORDER BY PLAYER_NAME, PROFILE_CODE
LIMIT 200""",
    "profiles": """
SELECT PROFILE_CODE, FRANCHISES, DECISIONS, BID_DECISIONS, PASS_DECISIONS, ACCEPTED_BIDS,
    UNACCEPTED_BIDS, LOTS_EVALUATED, SOLD_LOTS_EVALUATED, LOTS_WON,
    AVG_PREDICTED_VALUATION_PAISE, VALUATION_ERROR_SAMPLES, MEAN_ABS_VALUATION_ERROR_PAISE
FROM {CFAI_PROFILE_SUMMARY}
WHERE AUCTION_ID = %(auction_id)s
ORDER BY PROFILE_CODE
LIMIT 50""",
}

LIST_SQL = """
SELECT AUCTION_ID, SEASON_YEAR, AUCTION_MODE, AUCTION_STATUS, ENDED_AT, LOTS, SOLD_LOTS
FROM {CFAI_AUCTION_KPIS}
WHERE ARRAY_CONTAINS(AUCTION_ID::variant, PARSE_JSON(%(ids)s))
ORDER BY ENDED_AT DESC
LIMIT 50"""

CORTEX_SQL = (
    "SELECT AI_COMPLETE(model => %(model)s, prompt => %(prompt)s, "
    "model_parameters => {'temperature': 0, 'max_tokens': 220})"
)

_SOURCE = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z0-9_.{}\"]+)", re.IGNORECASE)
_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|CREATE|ALTER|DROP|TRUNCATE|GRANT|REVOKE|CALL|COPY|PUT|"
    r"GET|USE|EXECUTE)\b|;",
    re.IGNORECASE,
)


def guard(template: str) -> None:
    """Reject any statement that writes or reads anything other than the CFAI views."""
    if _FORBIDDEN.search(template):
        raise ValueError("analytics queries are read-only single statements")
    for src in _SOURCE.findall(template):
        name = src.strip("{}")
        if not (src.startswith("{") and name in ALLOWED_VIEWS):
            raise ValueError(f"analytics queries may read only CFAI views, not {src}")
    if template is not CORTEX_SQL and "LIMIT" not in template.upper():
        raise ValueError("analytics queries must carry a LIMIT")


def resolve(template: str, s: SnowflakeSettings) -> str:
    guard(template)
    return cfai.PLACEHOLDER.sub(
        lambda m: cfai.schema_resolver(s.database, s.raw_schema)(m.group(1)), template
    ).strip()


# Errors -------------------------------------------------------------------------------------


def disabled() -> AppError:
    return AppError("ANALYTICS_DISABLED", "Snowflake analytics is not configured", 503)


def unavailable() -> AppError:
    return AppError("ANALYTICS_UNAVAILABLE", "Analytics is temporarily unavailable", 503)


def timed_out() -> AppError:
    return AppError("ANALYTICS_TIMEOUT", "The analytics query took too long", 504)


def _is_timeout(err: Exception) -> bool:
    return getattr(err, "errno", None) == 604 or "timeout" in str(err).lower()


# Reader -------------------------------------------------------------------------------------


def _plain(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


class Reader:
    """Runs guarded queries on one short-lived Snowflake connection."""

    def __init__(self, settings: SnowflakeSettings, connect_fn: Callable | None = None) -> None:
        self.s = settings
        if connect_fn is None:
            from app.analytics.sink import connect as connect_fn  # noqa: PLC0415
        self._connect = connect_fn

    @property
    def cortex_model(self) -> str | None:
        return self.s.cortex_model

    def run(self, queries: dict[str, tuple[str, dict]]) -> dict[str, list[dict]]:
        try:
            conn = self._connect(self.s)
        except ImportError as err:
            raise unavailable() from err
        except Exception as err:
            raise (timed_out() if _is_timeout(err) else unavailable()) from err
        try:
            out = {}
            with conn.cursor() as cur:
                cur.execute(
                    "ALTER SESSION SET STATEMENT_TIMEOUT_IN_SECONDS = %(t)s",
                    {"t": self.s.query_timeout_seconds},
                )
                for name, (template, params) in queries.items():
                    cur.execute(resolve(template, self.s), params)
                    cols = [c[0] for c in cur.description]
                    rows = cur.fetchmany(MAX_ROWS)
                    out[name] = [{c: _plain(v) for c, v in zip(cols, r, strict=True)} for r in rows]
            return out
        except AppError:
            raise
        except Exception as err:
            raise (timed_out() if _is_timeout(err) else unavailable()) from err
        finally:
            conn.close()


def reader_for(settings: SnowflakeSettings) -> Reader:
    if not config_status(settings).usable:
        raise disabled()
    return Reader(settings)


# Cache --------------------------------------------------------------------------------------


class TTLCache:
    def __init__(self) -> None:
        self._data: dict[tuple, tuple[float, object]] = {}
        self._lock = threading.Lock()

    def get_or(self, key: tuple, ttl: int, make: Callable[[], object], keep=lambda v: True):
        now = time.monotonic()
        with self._lock:
            hit = self._data.get(key)
            if hit and hit[0] > now:
                return hit[1]
        value = make()
        if ttl > 0 and keep(value):
            with self._lock:
                self._data[key] = (now + ttl, value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


cache = TTLCache()


# Dashboard ----------------------------------------------------------------------------------

PREDICTED_FIELDS = (
    "PREDICTED_VALUATION_PAISE",
    "PREDICTED_MAX_JUSTIFIED_BID_PAISE",
    "AVG_PREDICTED_VALUATION_PAISE",
)


def list_auctions(reader: Reader, auction_ids: list[str]) -> list[dict]:
    if not auction_ids:
        return []
    key = ("list", tuple(sorted(auction_ids)))
    return cache.get_or(
        key,
        reader.s.cache_seconds,
        lambda: reader.run({"list": (LIST_SQL, {"ids": json.dumps(sorted(auction_ids))})})["list"],
    )


def dashboard(reader: Reader, auction_id: str) -> dict:
    def make():
        rows = reader.run({k: (sql, {"auction_id": auction_id}) for k, sql in SECTIONS.items()})
        return {
            "auction_id": auction_id,
            "kpis": rows["kpis"][0] if rows["kpis"] else None,
            "franchises": rows["franchises"],
            "squads": rows["squads"],
            "lots": rows["lots"],
            "alignment": rows["alignment"],
            "valuations": rows["valuations"],
            "profiles": rows["profiles"],
            "labels": {
                "observed": "Historical facts from accepted auction results",
                "predicted": "CFAI model estimates recorded at decision time",
                "predicted_fields": list(PREDICTED_FIELDS),
            },
            "sample": {
                "auctions": 1,
                "note": "One auction is a single observation. Comparisons are descriptive, "
                "not statistically significant.",
            },
        }

    return cache.get_or(("dash", auction_id), reader.s.cache_seconds, make)


# Insights -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    section: str
    answer: Callable[[dict], tuple[str, list[dict]]]


def _money(paise) -> str:
    if paise is None:
        return "not recorded"
    crore = paise / 1_000_000_000
    return f"Rs {crore:,.2f} crore"


def _top_spender(d):
    f = [r for r in d["franchises"] if r["SPENT_PAISE"] is not None]
    if not f:
        return "No franchise spending is recorded for this auction.", []
    top = max(f, key=lambda r: (r["SPENT_PAISE"], r["FRANCHISE_CODE"]))
    facts = [
        {"franchise": r["FRANCHISE_CODE"], "spent_paise": r["SPENT_PAISE"]}
        for r in sorted(f, key=lambda r: -r["SPENT_PAISE"])[:10]
    ]
    if top["SPENT_PAISE"] == 0:
        return "No franchise spent any purse in this auction.", facts
    return f"{top['FRANCHISE_CODE']} spent the most: {_money(top['SPENT_PAISE'])}.", facts


def _most_purse(d):
    f = [r for r in d["franchises"] if r["REMAINING_PURSE_PAISE"] is not None]
    if not f:
        return "No remaining purse is recorded for this auction.", []
    top = max(f, key=lambda r: (r["REMAINING_PURSE_PAISE"], r["FRANCHISE_CODE"]))
    facts = [
        {"franchise": r["FRANCHISE_CODE"], "remaining_purse_paise": r["REMAINING_PURSE_PAISE"]}
        for r in sorted(f, key=lambda r: -r["REMAINING_PURSE_PAISE"])[:10]
    ]
    return (
        f"{top['FRANCHISE_CODE']} has the most remaining purse: "
        f"{_money(top['REMAINING_PURSE_PAISE'])}.",
        facts,
    )


def _role_gaps(d):
    totals: dict[str, int] = {}
    for r in d["squads"]:
        totals[r["PRIMARY_ROLE"]] = totals.get(r["PRIMARY_ROLE"], 0) + (r["PLAYER_COUNT"] or 0)
    if not totals:
        return "No squad entries are recorded for this auction.", []
    facts = [{"role": k, "players": v} for k, v in sorted(totals.items(), key=lambda kv: kv[1])]
    known = [f for f in facts if f["role"] != "UNKNOWN"]
    if not known:
        return "No squad player has a recorded role in this auction.", facts
    low = known[0]
    return (
        f"{low['role']} is the least represented role across all squads "
        f"with {low['players']} players.",
        facts,
    )


def _competitive_lots(d):
    lots = [r for r in d["lots"] if r["BID_COUNT"]]
    if not lots:
        return "No lot in this auction received a bid.", []
    facts = [
        {
            "player": r["PLAYER_NAME"],
            "bids": r["BID_COUNT"],
            "bidding_franchises": r["BIDDING_FRANCHISES"],
            "outcome": r["OUTCOME"],
            "final_price_paise": r["FINAL_PRICE_PAISE"],
        }
        for r in lots[:10]
    ]
    top = lots[0]
    return (
        f"{top['PLAYER_NAME']} drew the strongest competition: {top['BID_COUNT']} bids "
        f"from {top['BIDDING_FRANCHISES']} franchises.",
        facts,
    )


def _valuation_accuracy(d):
    samples = [p for p in d["profiles"] if p["VALUATION_ERROR_SAMPLES"]]
    if not samples:
        return "No sold lot has a CFAI valuation to compare with, so accuracy is unknown.", []
    facts = [
        {
            "profile": p["PROFILE_CODE"],
            "samples": p["VALUATION_ERROR_SAMPLES"],
            "mean_abs_error_paise": p["MEAN_ABS_VALUATION_ERROR_PAISE"],
        }
        for p in sorted(samples, key=lambda p: p["MEAN_ABS_VALUATION_ERROR_PAISE"])
    ]
    best = facts[0]
    return (
        f"{best['profile']} had the smallest mean absolute gap between predicted valuation "
        f"and observed price ({_money(best['mean_abs_error_paise'])} over "
        f"{best['samples']} estimates). This is one auction, not a significant result.",
        facts,
    )


def _decision_patterns(d):
    if not d["alignment"]:
        return "No CFAI decisions are recorded for this auction.", []
    totals: dict[str, int] = {}
    for r in d["alignment"]:
        totals[r["DECISION_ALIGNMENT"]] = totals.get(r["DECISION_ALIGNMENT"], 0) + r["DECISIONS"]
    facts = [{"alignment": k, "decisions": v} for k, v in sorted(totals.items())]
    top = max(facts, key=lambda f: (f["decisions"], f["alignment"]))
    return (
        f"The most common CFAI pattern was {top['alignment']} "
        f"({top['decisions']} of {sum(totals.values())} decisions).",
        facts,
    )


QUESTIONS: tuple[Question, ...] = (
    Question("top_spender", "Which franchise spent the most?", "franchises", _top_spender),
    Question(
        "most_purse", "Which franchise has the most remaining purse?", "franchises", _most_purse
    ),
    Question("role_gaps", "Which player roles are underrepresented?", "squads", _role_gaps),
    Question(
        "competitive_lots",
        "Which lots attracted the strongest bidding competition?",
        "lots",
        _competitive_lots,
    ),
    Question(
        "valuation_accuracy",
        "How accurate were CFAI valuation estimates?",
        "profiles",
        _valuation_accuracy,
    ),
    Question(
        "decision_patterns",
        "What patterns appear in CFAI bidding decisions?",
        "alignment",
        _decision_patterns,
    ),
)
QUESTION_BY_ID = {q.id: q for q in QUESTIONS}


def _for_prompt(facts: list[dict]) -> list[dict]:
    """Money as crore so the model never has to convert units itself."""
    out = []
    for f in facts:
        row = {}
        for k, v in f.items():
            if k.endswith("_paise"):
                row[k.removesuffix("_paise") + "_crore"] = (
                    None if v is None else round(v / 1_000_000_000, 2)
                )
            else:
                row[k] = v
        out.append(row)
    return out


def cortex_prompt(question: Question, answer: str, facts: list[dict]) -> str:
    return (
        "You summarise cricket auction analytics for a game. Answer the question in at most "
        "three short sentences using ONLY the facts below. Money values are in Indian rupees "
        "crore. Franchise codes are team codes and profile codes are CFAI bidding profiles, "
        "not teams. The facts come from a single simulated auction, so never claim a trend "
        "or statistical significance. Do not invent numbers or add outside knowledge.\n"
        f"Question: {question.text}\n"
        f"Computed answer: {answer}\n"
        f"Facts (JSON): {json.dumps(_for_prompt(facts), default=str)}"
    )


def insight(reader: Reader, auction_id: str, question_id: str) -> dict:
    question = QUESTION_BY_ID.get(question_id)
    if question is None:
        raise AppError("UNKNOWN_QUESTION", "Choose one of the listed questions", 422)
    data = dashboard(reader, auction_id)
    answer, facts = question.answer(data)
    result = {
        "question_id": question.id,
        "question": question.text,
        "answer": answer,
        "answer_source": "COMPUTED",
        "facts": facts,
        "narrative": None,
        "cortex": {"state": "DISABLED" if not reader.cortex_model else "PENDING"},
    }
    if not reader.cortex_model or not facts:
        if reader.cortex_model:
            result["cortex"] = {"state": "SKIPPED", "reason": "no facts to summarise"}
        return result

    def narrate():
        try:
            rows = reader.run(
                {
                    "ai": (
                        CORTEX_SQL,
                        {
                            "model": reader.cortex_model,
                            "prompt": cortex_prompt(question, answer, facts),
                        },
                    )
                }
            )["ai"]
            text = next(iter(rows[0].values())) if rows else None
            if isinstance(text, str):
                text = text.strip().strip('"').strip()
            return {"state": "OK", "model": reader.cortex_model, "text": text or None}
        except AppError as err:
            return {"state": "UNAVAILABLE", "reason": err.code}

    ai = cache.get_or(
        ("ai", auction_id, question.id),
        reader.s.cache_seconds,
        narrate,
        keep=lambda v: v["state"] == "OK",  # failures are retried, never cached
    )
    result["cortex"] = {k: v for k, v in ai.items() if k != "text"}
    result["narrative"] = ai.get("text")
    return result
