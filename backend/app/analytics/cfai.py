"""CFAI (Cricket Franchise Auction Intelligence) analytics views over the RAW copy.

Every view reads only RAW tables synced by the Phase 11B pipeline and only fields on the
dataset allowlist, so no personal data can appear. Views hold no data of their own: they are
recomputed from RAW on every query, never duplicate raw records and are rebuilt with
CREATE OR REPLACE, which makes a build repeatable and idempotent.

Naming separates what happened from what CFAI expected:
- PREDICTED_* columns are CFAI model estimates recorded at decision time.
- OBSERVED_* columns and all other measures are historical facts from accepted results.

Sources are written as {table} placeholders so the same SQL can run against fixture tables.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from app.analytics.sink import ident


@dataclass(frozen=True)
class View:
    name: str
    comment: str
    body: str


_LOT_RESULT = """
    SELECT
        RECORD:lot_id::string AS lot_id,
        RECORD:outcome::string AS outcome,
        RECORD:decided_by::string AS decided_by,
        RECORD:franchise_id::string AS buyer_franchise_id,
        RECORD:price_paise::number AS price_paise
    FROM {auction_results}
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY RECORD:lot_id::string
        ORDER BY RECORD:created_at::timestamp_tz DESC, RECORD_KEY
    ) = 1
"""

VIEWS: tuple[View, ...] = (
    View(
        "CFAI_FRANCHISE_PURSE",
        "One row per auction and franchise: purse, spend and squad counts (observed).",
        """
WITH buys AS (
    SELECT
        RECORD:auction_id::string AS auction_id,
        RECORD:franchise_id::string AS franchise_id,
        COUNT(*) AS auction_buys,
        SUM(RECORD:price_paise::number) AS auction_spend_paise
    FROM {auction_squad_entries}
    WHERE RECORD:source::string = 'AUCTION'
    GROUP BY 1, 2
)
SELECT
    b.RECORD:auction_id::string AS AUCTION_ID,
    a.RECORD:season_year::number AS SEASON_YEAR,
    a.RECORD:mode::string AS AUCTION_MODE,
    a.RECORD:status::string AS AUCTION_STATUS,
    b.RECORD:franchise_id::string AS FRANCHISE_ID,
    f.RECORD:code::string AS FRANCHISE_CODE,
    p.RECORD:participant_type::string AS CONTROLLER_TYPE,
    b.RECORD:total_purse_paise::number AS TOTAL_PURSE_PAISE,
    b.RECORD:retained_spend_paise::number AS RETAINED_SPEND_PAISE,
    b.RECORD:starting_purse_paise::number AS STARTING_PURSE_PAISE,
    b.RECORD:spent_paise::number AS SPENT_PAISE,
    b.RECORD:remaining_purse_paise::number AS REMAINING_PURSE_PAISE,
    b.RECORD:retained_count::number AS RETAINED_COUNT,
    b.RECORD:squad_count::number AS SQUAD_COUNT,
    b.RECORD:overseas_count::number AS OVERSEAS_COUNT,
    COALESCE(buys.auction_buys, 0) AS AUCTION_BUYS,
    COALESCE(buys.auction_spend_paise, 0) AS AUCTION_SPEND_PAISE,
    ROUND(
        b.RECORD:spent_paise::number / NULLIF(b.RECORD:starting_purse_paise::number, 0), 4
    ) AS PURSE_USED_RATIO,
    b.RECORD:spent_paise::number = COALESCE(buys.auction_spend_paise, 0) AS SPEND_RECONCILES
FROM {auction_franchise_balances} b
JOIN {auctions} a ON a.RECORD_KEY = b.RECORD:auction_id::string
LEFT JOIN {franchises} f ON f.RECORD_KEY = b.RECORD:franchise_id::string
LEFT JOIN {auction_participants} p
    ON p.RECORD:auction_id::string = b.RECORD:auction_id::string
    AND p.RECORD:franchise_id::string = b.RECORD:franchise_id::string
LEFT JOIN buys
    ON buys.auction_id = b.RECORD:auction_id::string
    AND buys.franchise_id = b.RECORD:franchise_id::string
""",
    ),
    View(
        "CFAI_SQUAD_COMPOSITION",
        "One row per auction, franchise and primary role: final squad make-up (observed).",
        """
SELECT
    s.RECORD:auction_id::string AS AUCTION_ID,
    s.RECORD:franchise_id::string AS FRANCHISE_ID,
    f.RECORD:code::string AS FRANCHISE_CODE,
    COALESCE(pl.RECORD:primary_role::string, 'UNKNOWN') AS PRIMARY_ROLE,
    COUNT(*) AS PLAYER_COUNT,
    COUNT_IF(s.RECORD:is_overseas::boolean) AS OVERSEAS_COUNT,
    COUNT_IF(pl.RECORD:is_wicketkeeper::boolean) AS WICKETKEEPER_COUNT,
    COUNT_IF(s.RECORD:source::string = 'AUCTION') AS AUCTION_BUYS,
    COUNT_IF(s.RECORD:source::string = 'CARRY_OVER') AS CARRY_OVERS,
    SUM(IFF(s.RECORD:source::string = 'AUCTION', s.RECORD:price_paise::number, 0))
        AS AUCTION_SPEND_PAISE
FROM {auction_squad_entries} s
LEFT JOIN {franchises} f ON f.RECORD_KEY = s.RECORD:franchise_id::string
LEFT JOIN {players} pl ON pl.RECORD_KEY = s.RECORD:player_id::string
GROUP BY 1, 2, 3, 4
""",
    ),
    View(
        "CFAI_LOT_COMPETITION",
        "One row per lot: result, bidding intensity and CFAI attention (observed).",
        """
WITH bids AS (
    SELECT
        RECORD:lot_id::string AS lot_id,
        COUNT(*) AS bid_count,
        COUNT(DISTINCT RECORD:franchise_id::string) AS bidding_franchises,
        COUNT_IF(RECORD:participant_type::string = 'HUMAN') AS human_bids,
        COUNT_IF(RECORD:participant_type::string = 'AI') AS ai_bids,
        MIN(RECORD:amount_paise::number) AS opening_bid_paise,
        MAX(RECORD:amount_paise::number) AS top_bid_paise
    FROM {auction_bids}
    GROUP BY 1
),
dec AS (
    SELECT
        RECORD:lot_id::string AS lot_id,
        COUNT(*) AS cfai_decisions,
        COUNT_IF(RECORD:action::string = 'BID') AS cfai_bid_decisions,
        COUNT_IF(RECORD:action::string = 'PASS') AS cfai_pass_decisions
    FROM {cfai_decisions}
    GROUP BY 1
),
res AS ("""
        + _LOT_RESULT
        + """)
SELECT
    l.RECORD_KEY AS LOT_ID,
    l.RECORD:auction_id::string AS AUCTION_ID,
    l.RECORD:lot_number::number AS LOT_NUMBER,
    l.RECORD:round::number AS ROUND,
    l.RECORD:player_id::string AS PLAYER_ID,
    pl.RECORD:full_name::string AS PLAYER_NAME,
    pl.RECORD:primary_role::string AS PRIMARY_ROLE,
    l.RECORD:is_overseas::boolean AS IS_OVERSEAS,
    l.RECORD:reserve_price_paise::number AS RESERVE_PRICE_PAISE,
    l.RECORD:status::string AS LOT_STATUS,
    res.outcome AS OUTCOME,
    res.decided_by AS DECIDED_BY,
    res.buyer_franchise_id AS BUYER_FRANCHISE_ID,
    bf.RECORD:code::string AS BUYER_FRANCHISE_CODE,
    IFF(res.outcome = 'SOLD', res.price_paise, NULL) AS FINAL_PRICE_PAISE,
    COALESCE(bids.bid_count, 0) AS BID_COUNT,
    COALESCE(bids.bidding_franchises, 0) AS BIDDING_FRANCHISES,
    COALESCE(bids.human_bids, 0) AS HUMAN_BIDS,
    COALESCE(bids.ai_bids, 0) AS AI_BIDS,
    bids.opening_bid_paise AS OPENING_BID_PAISE,
    bids.top_bid_paise AS TOP_BID_PAISE,
    COALESCE(bids.bidding_franchises, 0) >= 2 AS IS_CONTESTED,
    IFF(
        res.outcome = 'SOLD',
        ROUND(res.price_paise / NULLIF(l.RECORD:reserve_price_paise::number, 0), 4),
        NULL
    ) AS PRICE_TO_RESERVE_RATIO,
    COALESCE(dec.cfai_decisions, 0) AS CFAI_DECISIONS,
    COALESCE(dec.cfai_bid_decisions, 0) AS CFAI_BID_DECISIONS,
    COALESCE(dec.cfai_pass_decisions, 0) AS CFAI_PASS_DECISIONS
FROM {auction_lots} l
LEFT JOIN {players} pl ON pl.RECORD_KEY = l.RECORD:player_id::string
LEFT JOIN res ON res.lot_id = l.RECORD_KEY
LEFT JOIN {franchises} bf ON bf.RECORD_KEY = res.buyer_franchise_id
LEFT JOIN bids ON bids.lot_id = l.RECORD_KEY
LEFT JOIN dec ON dec.lot_id = l.RECORD_KEY
""",
    ),
    View(
        "CFAI_DECISION_OUTCOMES",
        "One row per CFAI decision: PREDICTED_* estimates beside OBSERVED_* lot outcomes.",
        """
WITH res AS ("""
        + _LOT_RESULT
        + """),
won AS (
    SELECT
        d.RECORD_KEY AS decision_id,
        p.RECORD:franchise_id::string AS franchise_id,
        res.outcome,
        res.buyer_franchise_id,
        res.price_paise,
        IFF(
            res.outcome IS NULL,
            NULL,
            COALESCE(
                res.outcome = 'SOLD'
                AND res.buyer_franchise_id = p.RECORD:franchise_id::string,
                FALSE
            )
        ) AS won_lot
    FROM {cfai_decisions} d
    LEFT JOIN {auction_participants} p ON p.RECORD_KEY = d.RECORD:participant_id::string
    LEFT JOIN res ON res.lot_id = d.RECORD:lot_id::string
)
SELECT
    d.RECORD_KEY AS DECISION_ID,
    d.RECORD:auction_id::string AS AUCTION_ID,
    d.RECORD:lot_id::string AS LOT_ID,
    l.RECORD:player_id::string AS PLAYER_ID,
    pl.RECORD:full_name::string AS PLAYER_NAME,
    pl.RECORD:primary_role::string AS PRIMARY_ROLE,
    won.franchise_id AS DECISION_FRANCHISE_ID,
    f.RECORD:code::string AS DECISION_FRANCHISE_CODE,
    d.RECORD:profile_code::string AS PROFILE_CODE,
    d.RECORD:lot_version::number AS LOT_VERSION,
    d.RECORD:action::string AS ACTION,
    d.RECORD:amount_paise::number AS BID_AMOUNT_PAISE,
    d.RECORD:valuation_paise::number AS PREDICTED_VALUATION_PAISE,
    d.RECORD:max_justified_bid_paise::number AS PREDICTED_MAX_JUSTIFIED_BID_PAISE,
    d.RECORD:reason_codes AS REASON_CODES,
    d.RECORD:bid_outcome::string AS BID_OUTCOME,
    d.RECORD:created_at::timestamp_tz AS DECIDED_AT,
    won.outcome AS OBSERVED_LOT_OUTCOME,
    won.buyer_franchise_id AS OBSERVED_BUYER_FRANCHISE_ID,
    IFF(won.outcome = 'SOLD', won.price_paise, NULL) AS OBSERVED_FINAL_PRICE_PAISE,
    won.won_lot AS OBSERVED_WON_LOT,
    CASE
        WHEN won.outcome IS NULL THEN 'NO_RESULT'
        WHEN d.RECORD:action::string = 'BID' AND won.won_lot THEN 'BID_AND_WON'
        WHEN d.RECORD:action::string = 'BID' AND won.outcome = 'SOLD' THEN 'BID_SOLD_ELSEWHERE'
        WHEN d.RECORD:action::string = 'BID' THEN 'BID_NOT_SOLD'
        WHEN d.RECORD:action::string = 'PASS' AND won.won_lot THEN 'PASSED_BUT_WON'
        WHEN d.RECORD:action::string = 'PASS' AND won.outcome = 'SOLD'
            THEN 'PASSED_SOLD_ELSEWHERE'
        WHEN d.RECORD:action::string = 'PASS' THEN 'PASSED_NOT_SOLD'
        ELSE 'OTHER'
    END AS DECISION_ALIGNMENT,
    IFF(
        won.outcome = 'SOLD', won.price_paise - d.RECORD:valuation_paise::number, NULL
    ) AS PRICE_MINUS_PREDICTED_VALUATION_PAISE,
    IFF(
        won.outcome = 'SOLD', won.price_paise <= d.RECORD:max_justified_bid_paise::number, NULL
    ) AS PRICE_WITHIN_PREDICTED_MAX
FROM {cfai_decisions} d
JOIN won ON won.decision_id = d.RECORD_KEY
LEFT JOIN {auction_lots} l ON l.RECORD_KEY = d.RECORD:lot_id::string
LEFT JOIN {players} pl ON pl.RECORD_KEY = l.RECORD:player_id::string
LEFT JOIN {franchises} f ON f.RECORD_KEY = won.franchise_id
""",
    ),
    View(
        "CFAI_PROFILE_SUMMARY",
        "One row per auction and CFAI profile: decision mix and valuation error on sold lots.",
        """
SELECT
    AUCTION_ID,
    PROFILE_CODE,
    COUNT(DISTINCT DECISION_FRANCHISE_ID) AS FRANCHISES,
    COUNT(*) AS DECISIONS,
    COUNT_IF(ACTION = 'BID') AS BID_DECISIONS,
    COUNT_IF(ACTION = 'PASS') AS PASS_DECISIONS,
    COUNT_IF(ACTION = 'BID' AND BID_OUTCOME = 'ACCEPTED') AS ACCEPTED_BIDS,
    COUNT_IF(ACTION = 'BID' AND BID_OUTCOME IS DISTINCT FROM 'ACCEPTED') AS UNACCEPTED_BIDS,
    COUNT(DISTINCT LOT_ID) AS LOTS_EVALUATED,
    COUNT(DISTINCT IFF(OBSERVED_LOT_OUTCOME = 'SOLD', LOT_ID, NULL)) AS SOLD_LOTS_EVALUATED,
    COUNT(DISTINCT IFF(OBSERVED_WON_LOT, LOT_ID, NULL)) AS LOTS_WON,
    ROUND(AVG(PREDICTED_VALUATION_PAISE)) AS AVG_PREDICTED_VALUATION_PAISE,
    COUNT(PRICE_MINUS_PREDICTED_VALUATION_PAISE) AS VALUATION_ERROR_SAMPLES,
    ROUND(AVG(ABS(PRICE_MINUS_PREDICTED_VALUATION_PAISE))) AS MEAN_ABS_VALUATION_ERROR_PAISE
FROM {CFAI_DECISION_OUTCOMES}
GROUP BY 1, 2
""",
    ),
    View(
        "CFAI_AUCTION_KPIS",
        "One row per auction: lot outcomes, spend and bidding indicators (observed).",
        """
WITH lots AS (
    SELECT
        AUCTION_ID,
        COUNT(*) AS lots,
        COUNT_IF(OUTCOME = 'SOLD') AS sold_lots,
        COUNT_IF(OUTCOME = 'UNSOLD') AS unsold_lots,
        COUNT_IF(OUTCOME = 'WITHDRAWN') AS withdrawn_lots,
        COUNT_IF(OUTCOME IS NULL) AS lots_without_result,
        COALESCE(SUM(FINAL_PRICE_PAISE), 0) AS total_spend_paise,
        ROUND(AVG(FINAL_PRICE_PAISE)) AS avg_sold_price_paise,
        MAX(FINAL_PRICE_PAISE) AS top_sold_price_paise,
        SUM(BID_COUNT) AS bids,
        SUM(HUMAN_BIDS) AS human_bids,
        SUM(AI_BIDS) AS ai_bids,
        COUNT_IF(IS_CONTESTED) AS contested_lots,
        SUM(CFAI_DECISIONS) AS cfai_decisions
    FROM {CFAI_LOT_COMPETITION}
    GROUP BY 1
),
seats AS (
    SELECT
        RECORD:auction_id::string AS auction_id,
        COUNT(*) AS participants,
        COUNT_IF(RECORD:participant_type::string = 'HUMAN') AS human_participants
    FROM {auction_participants}
    GROUP BY 1
)
SELECT
    a.RECORD_KEY AS AUCTION_ID,
    a.RECORD:season_year::number AS SEASON_YEAR,
    a.RECORD:mode::string AS AUCTION_MODE,
    a.RECORD:rule_mode::string AS RULE_MODE,
    a.RECORD:status::string AS AUCTION_STATUS,
    a.RECORD:started_at::timestamp_tz AS STARTED_AT,
    a.RECORD:ended_at::timestamp_tz AS ENDED_AT,
    DATEDIFF(
        'second', a.RECORD:started_at::timestamp_tz, a.RECORD:ended_at::timestamp_tz
    ) AS DURATION_SECONDS,
    COALESCE(seats.participants, 0) AS PARTICIPANTS,
    COALESCE(seats.human_participants, 0) AS HUMAN_PARTICIPANTS,
    COALESCE(lots.lots, 0) AS LOTS,
    COALESCE(lots.sold_lots, 0) AS SOLD_LOTS,
    COALESCE(lots.unsold_lots, 0) AS UNSOLD_LOTS,
    COALESCE(lots.withdrawn_lots, 0) AS WITHDRAWN_LOTS,
    COALESCE(lots.lots_without_result, 0) AS LOTS_WITHOUT_RESULT,
    COALESCE(lots.total_spend_paise, 0) AS TOTAL_SPEND_PAISE,
    lots.avg_sold_price_paise AS AVG_SOLD_PRICE_PAISE,
    lots.top_sold_price_paise AS TOP_SOLD_PRICE_PAISE,
    COALESCE(lots.bids, 0) AS BIDS,
    COALESCE(lots.human_bids, 0) AS HUMAN_BIDS,
    COALESCE(lots.ai_bids, 0) AS AI_BIDS,
    ROUND(lots.human_bids / NULLIF(lots.bids, 0), 4) AS HUMAN_BID_SHARE,
    COALESCE(lots.contested_lots, 0) AS CONTESTED_LOTS,
    COALESCE(lots.cfai_decisions, 0) AS CFAI_DECISIONS
FROM {auctions} a
LEFT JOIN lots ON lots.AUCTION_ID = a.RECORD_KEY
LEFT JOIN seats ON seats.auction_id = a.RECORD_KEY
""",
    ),
)

BY_NAME = {v.name: v for v in VIEWS}
PLACEHOLDER = re.compile(r"\{(\w+)\}")
FIELD = re.compile(r"RECORD:(\w+)")


def sources(view: View) -> set[str]:
    """RAW tables (lower case) and CFAI views (upper case) a view reads."""
    return set(PLACEHOLDER.findall(view.body))


def fields(view: View) -> set[str]:
    return set(FIELD.findall(view.body))


def render(view: View, resolve: Callable[[str], str]) -> str:
    """The SELECT of a view with every source replaced by a fully qualified name."""
    return PLACEHOLDER.sub(lambda m: resolve(m.group(1)), view.body).strip()


def schema_resolver(database: str, schema: str, prefix: str = "") -> Callable[[str], str]:
    def resolve(source: str) -> str:
        return f"{ident(database)}.{ident(schema)}.{ident(prefix + source)}"

    return resolve


def create_view_sql(view: View, resolve: Callable[[str], str], temporary: bool = False) -> str:
    comment = view.comment.replace("'", "''")
    target = resolve(view.name)
    kind = "TEMPORARY VIEW" if temporary else "VIEW"
    return f"CREATE OR REPLACE {kind} {target} COMMENT = '{comment}' AS\n{render(view, resolve)}"


def build(conn, database: str, schema: str, prefix: str = "", temporary: bool = False) -> list[str]:
    """Create or replace every CFAI view, in dependency order. Returns the view names."""
    resolve = schema_resolver(database, schema, prefix)
    with conn.cursor() as cur:
        for view in VIEWS:
            cur.execute(create_view_sql(view, resolve, temporary))
    return [resolve(v.name) for v in VIEWS]
