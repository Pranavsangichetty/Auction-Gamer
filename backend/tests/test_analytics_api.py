"""Phase 11D: analytics API, dashboard queries and insights.

Snowflake is replaced by a fake reader that records every statement, so these tests check
authorization, privacy, failure handling and labelling without a connection. A live check of
the same code against Snowflake is opt-in with AG_SNOWFLAKE_LIVE_TESTS=1.
"""

import json
import os
import uuid

import pytest
from sqlalchemy import text

from app.analytics import dashboard as dash
from app.analytics.config import SnowflakeSettings
from app.analytics_api import router as analytics_router
from app.core.errors import AppError
from app.db.session import get_engine
from app.main import create_app
from tests.conftest import bearer
from tests.test_auctions import new_user
from tests.test_solo_auction import solo

pytestmark = pytest.mark.usefixtures("imported_dataset")

FORBIDDEN_OUTPUT = ("email", "user_id", "display_name", "join_code", "password", "token")


def settings(**kw) -> SnowflakeSettings:
    base = dict(
        enabled=True,
        account="acct",
        user="loader",
        role="ROLE",
        warehouse="WH",
        database="AUCTION_GAMER_ANALYTICS",
        password="x",
        _env_file=None,
    )
    return SnowflakeSettings(**(base | kw))


def sample(auction_id: str) -> dict[str, list[dict]]:
    return {
        "list": [
            {
                "AUCTION_ID": auction_id,
                "SEASON_YEAR": 2026,
                "AUCTION_MODE": "SOLO",
                "AUCTION_STATUS": "COMPLETED",
                "ENDED_AT": "2026-12-29T15:23:57+00:00",
                "LOTS": 3,
                "SOLD_LOTS": 1,
            }
        ],
        "kpis": [{"AUCTION_ID": auction_id, "LOTS": 3, "SOLD_LOTS": 1, "TOTAL_SPEND_PAISE": 300}],
        "franchises": [
            {"FRANCHISE_CODE": "CSK", "SPENT_PAISE": 300, "REMAINING_PURSE_PAISE": 500},
            {"FRANCHISE_CODE": "MI", "SPENT_PAISE": 0, "REMAINING_PURSE_PAISE": 900},
        ],
        "squads": [
            {"FRANCHISE_CODE": "CSK", "PRIMARY_ROLE": "BATTER", "PLAYER_COUNT": 4},
            {"FRANCHISE_CODE": "MI", "PRIMARY_ROLE": "BOWLER", "PLAYER_COUNT": 2},
            {"FRANCHISE_CODE": "MI", "PRIMARY_ROLE": "UNKNOWN", "PLAYER_COUNT": 1},
        ],
        "lots": [
            {
                "PLAYER_NAME": "Player One",
                "BID_COUNT": 5,
                "BIDDING_FRANCHISES": 3,
                "OUTCOME": "SOLD",
                "FINAL_PRICE_PAISE": 300,
            }
        ],
        "alignment": [
            {
                "PROFILE_CODE": "BALANCED",
                "DECISION_ALIGNMENT": "BID_SOLD_ELSEWHERE",
                "DECISIONS": 2,
            },
            {"PROFILE_CODE": "BALANCED", "DECISION_ALIGNMENT": "PASSED_NOT_SOLD", "DECISIONS": 5},
        ],
        "valuations": [
            {
                "PLAYER_NAME": "Player One",
                "PREDICTED_VALUATION_PAISE": 250,
                "OBSERVED_WON_LOT": False,
            }
        ],
        "profiles": [
            {
                "PROFILE_CODE": "BALANCED",
                "VALUATION_ERROR_SAMPLES": 1,
                "MEAN_ABS_VALUATION_ERROR_PAISE": 50,
            }
        ],
        "ai": [{"AI_COMPLETE": '"CSK spent the most."'}],
    }


class FakeConn:
    def __init__(self, reader):
        self.r = reader

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.r.statements.append((sql, params))
        if self.r.fail:
            raise self.r.fail
        self._rows = self.r.data.get(self.r.tag(sql), [])
        self.description = [(k,) for k in (self._rows[0] if self._rows else {"X": 0})]

    def fetchmany(self, n):
        return [tuple(r.values()) for r in self._rows[:n]]

    def close(self):
        self.r.closed += 1


class FakeReader(dash.Reader):
    """The real Reader with the connection swapped for one that answers by query name."""

    def __init__(self, data, model=None, fail=None):
        super().__init__(settings(cortex_model=model), lambda s: FakeConn(self))
        self.data, self.fail, self.statements, self.closed = data, fail, [], 0
        self._by_sql = {}
        for name, template in dash.SECTIONS.items():
            self._by_sql[dash.resolve(template, self.s)] = name
        self._by_sql[dash.resolve(dash.LIST_SQL, self.s)] = "list"
        self._by_sql[dash.resolve(dash.CORTEX_SQL, self.s)] = "ai"

    def tag(self, sql):
        return self._by_sql.get(sql)


@pytest.fixture(autouse=True)
def _fresh_cache():
    dash.cache.clear()
    yield
    dash.cache.clear()


@pytest.fixture
def api(client):
    """A completed Solo auction owned by one user, plus a helper to install a reader."""
    token = new_user(client, "analyst")
    r = solo(client, token)
    assert r.status_code == 201, r.text
    aid = r.json()["auction"]["id"]
    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE auctions SET status = 'COMPLETED', ended_at = now() WHERE id = :a"),
            {"a": aid},
        )

    def use(reader):
        client.app.dependency_overrides[analytics_router.get_reader] = lambda: reader
        return reader

    yield client, token, aid, use
    client.app.dependency_overrides.clear()


def get(client, path, token):
    return client.get(f"/api/v1/analytics{path}", headers=bearer(token))


def ask(client, aid, token, q):
    return client.post(
        f"/api/v1/analytics/auctions/{aid}/insights",
        json={"question_id": q},
        headers=bearer(token) | {"X-AG-CSRF": "1", "Origin": "https://testserver"},
    )


# SQL safety -----------------------------------------------------------------------------------


def test_every_query_reads_only_cfai_views_and_is_bounded():
    s = settings()
    for template in [*dash.SECTIONS.values(), dash.LIST_SQL]:
        sql = dash.resolve(template, s)
        assert "LIMIT" in sql and "%(" in sql  # parameter bound, never formatted in
        for src in dash._SOURCE.findall(sql):
            schema, view = src.rsplit(".", 1)
            assert schema == "AUCTION_GAMER_ANALYTICS.RAW" and view in dash.ALLOWED_VIEWS


@pytest.mark.parametrize(
    "bad",
    [
        "SELECT * FROM {USERS} LIMIT 1",
        "SELECT * FROM AUCTION_GAMER_ANALYTICS.RAW.AUCTIONS LIMIT 1",
        "SELECT * FROM {CFAI_AUCTION_KPIS} JOIN {AUCTION_BIDS} LIMIT 1",
        "SELECT * FROM {CFAI_AUCTION_KPIS}",
        "DELETE FROM {CFAI_AUCTION_KPIS} LIMIT 1",
        "SELECT 1 FROM {CFAI_AUCTION_KPIS} LIMIT 1; DROP TABLE X",
    ],
)
def test_guard_rejects_other_objects_writes_and_unbounded_queries(bad):
    with pytest.raises(ValueError):
        dash.guard(bad)


# Configuration and availability --------------------------------------------------------------


def test_status_never_connects_and_reports_disabled(client):
    token = new_user(client, "status")
    client.app.dependency_overrides[analytics_router.get_settings] = lambda: SnowflakeSettings(
        enabled=False, _env_file=None
    )
    try:
        body = get(client, "/status", token).json()
    finally:
        client.app.dependency_overrides.clear()
    assert body["state"] == "DISABLED" and body["cortex"] == "DISABLED"
    assert [q["id"] for q in body["questions"]] == [q.id for q in dash.QUESTIONS]


@pytest.mark.parametrize(
    "s,code",
    [
        (SnowflakeSettings(enabled=False, _env_file=None), "ANALYTICS_DISABLED"),
        (SnowflakeSettings(enabled=True, account="a", _env_file=None), "ANALYTICS_DISABLED"),
    ],
)
def test_disabled_or_misconfigured_snowflake_returns_503(api, s, code):
    client, token, aid, _ = api
    client.app.dependency_overrides[analytics_router.get_settings] = lambda: s
    r = get(client, f"/auctions/{aid}", token)
    assert r.status_code == 503 and r.json()["error"]["code"] == code


def test_app_starts_and_serves_game_routes_with_snowflake_disabled(monkeypatch):
    monkeypatch.setenv("SNOWFLAKE_ENABLED", "false")
    from fastapi.testclient import TestClient

    with TestClient(create_app(), base_url="https://testserver") as c:
        assert c.get("/api/v1/health").status_code == 200


@pytest.mark.parametrize(
    "err,status,code",
    [
        (RuntimeError("network down"), 503, "ANALYTICS_UNAVAILABLE"),
        (type("E", (Exception,), {"errno": 604})("cancelled"), 504, "ANALYTICS_TIMEOUT"),
        (
            RuntimeError("Statement reached its statement or warehouse timeout"),
            504,
            "ANALYTICS_TIMEOUT",
        ),
    ],
)
def test_query_failures_and_timeouts_map_to_clean_errors(api, err, status, code):
    client, token, aid, use = api
    reader = use(FakeReader(sample(aid), fail=err))
    r = get(client, f"/auctions/{aid}", token)
    assert r.status_code == status and r.json()["error"]["code"] == code
    assert "network" not in r.text and "warehouse" not in r.text  # no driver detail leaks
    assert reader.closed == 1


def test_connection_failure_is_unavailable():
    def boom(s):
        raise OSError("refused")

    with pytest.raises(AppError) as e:
        dash.Reader(settings(), boom).run({"k": (dash.SECTIONS["kpis"], {"auction_id": "x"})})
    assert e.value.code == "ANALYTICS_UNAVAILABLE"


def test_statement_timeout_is_set_before_any_query(api):
    client, token, aid, use = api
    reader = use(FakeReader(sample(aid)))
    assert get(client, f"/auctions/{aid}", token).status_code == 200
    first_sql, first_params = reader.statements[0]
    assert first_sql.startswith("ALTER SESSION SET STATEMENT_TIMEOUT_IN_SECONDS")
    assert first_params == {"t": reader.s.query_timeout_seconds}


# Authorization -------------------------------------------------------------------------------


def test_analytics_requires_authentication(api):
    client, _, aid, use = api
    use(FakeReader(sample(aid)))
    for path in ("/status", "/auctions", f"/auctions/{aid}"):
        assert client.get(f"/api/v1/analytics{path}").status_code == 401


def test_non_members_get_404_and_snowflake_is_not_queried(api):
    client, _, aid, use = api
    reader = use(FakeReader(sample(aid)))
    other = new_user(client, "outsider")
    assert get(client, f"/auctions/{aid}", other).status_code == 404
    assert ask(client, aid, other, "top_spender").status_code == 404
    assert get(client, f"/auctions/{uuid.uuid4()}", other).status_code == 404
    assert reader.statements == []
    assert get(client, "/auctions", other).json() == []


def test_unfinished_auctions_are_not_analysable(api):
    client, token, aid, use = api
    use(FakeReader(sample(aid)))
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE auctions SET status = 'RUNNING' WHERE id = :a"), {"a": aid})
    assert get(client, f"/auctions/{aid}", token).status_code == 404


def test_list_only_sends_and_returns_the_callers_auctions(api):
    client, token, aid, use = api
    data = sample(aid)
    data["list"].append(dict(data["list"][0], AUCTION_ID=str(uuid.uuid4())))
    reader = use(FakeReader(data))
    body = get(client, "/auctions", token).json()
    assert [a["auction_id"] for a in body] == [aid] and body[0]["name"] == "Solo Test"
    sent = json.loads(reader.statements[1][1]["ids"])
    assert sent == [aid]


# Responses, labelling and privacy ------------------------------------------------------------


def test_dashboard_response_is_labelled_and_cached(api):
    client, token, aid, use = api
    reader = use(FakeReader(sample(aid)))
    body = get(client, f"/auctions/{aid}", token).json()
    assert body["kpis"]["SOLD_LOTS"] == 1 and len(body["franchises"]) == 2
    assert "PREDICTED_VALUATION_PAISE" in body["labels"]["predicted_fields"]
    assert body["labels"]["observed"].startswith("Historical facts")
    assert "not statistically significant" in body["sample"]["note"]
    runs = len(reader.statements)
    assert get(client, f"/auctions/{aid}", token).json() == body
    assert len(reader.statements) == runs  # served from cache


def test_empty_and_unsynced_auctions(api):
    client, token, aid, use = api
    empty = {k: [] for k in sample(aid)}
    use(FakeReader(empty))
    r = get(client, f"/auctions/{aid}", token)
    assert r.status_code == 404 and r.json()["error"]["code"] == "ANALYTICS_NOT_SYNCED"
    assert get(client, "/auctions", token).json() == []


def test_insights_are_computed_without_cortex(api):
    client, token, aid, use = api
    reader = use(FakeReader(sample(aid)))
    expected = {
        "top_spender": "CSK spent the most",
        "most_purse": "MI has the most remaining purse",
        "role_gaps": "BOWLER is the least represented role",
        "competitive_lots": "Player One drew the strongest competition: 5 bids from 3",
        "valuation_accuracy": "BALANCED had the smallest mean absolute gap",
        "decision_patterns": "PASSED_NOT_SOLD (5 of 7 decisions)",
    }
    for q, phrase in expected.items():
        body = ask(client, aid, token, q).json()
        assert phrase in body["answer"], (q, body["answer"])
        assert body["answer_source"] == "COMPUTED" and body["narrative"] is None
        assert body["cortex"] == {"state": "DISABLED"}
    assert not any("AI_COMPLETE" in s for s, _ in reader.statements)


def test_insights_with_incomplete_data():
    data = {k: [] for k in ("franchises", "squads", "lots", "alignment", "profiles")}
    for q in dash.QUESTIONS:
        answer, facts = q.answer(data)
        assert answer.startswith("No") and facts == []
    only_unknown = {"squads": [{"PRIMARY_ROLE": "UNKNOWN", "PLAYER_COUNT": 3}]}
    assert (
        "No squad player has a recorded role"
        in dash.QUESTION_BY_ID["role_gaps"].answer(only_unknown)[0]
    )
    nulls = {
        "franchises": [{"FRANCHISE_CODE": "X", "SPENT_PAISE": None, "REMAINING_PURSE_PAISE": None}]
    }
    assert dash.QUESTION_BY_ID["top_spender"].answer(nulls)[1] == []


def test_cortex_narrative_is_labelled_bound_and_cached(api):
    client, token, aid, use = api
    reader = use(FakeReader(sample(aid), model="llama3.1-8b"))
    body = ask(client, aid, token, "top_spender").json()
    assert body["answer"].startswith("CSK spent the most")
    assert body["narrative"] == "CSK spent the most."
    assert body["cortex"] == {"state": "OK", "model": "llama3.1-8b"}
    ((sql, params),) = [(s, p) for s, p in reader.statements if "AI_COMPLETE" in s]
    assert params["model"] == "llama3.1-8b" and "single simulated auction" in params["prompt"]
    assert "_crore" in params["prompt"] and "_paise" not in params["prompt"]
    ask(client, aid, token, "top_spender")
    assert sum("AI_COMPLETE" in s for s, _ in reader.statements) == 1


def test_cortex_failure_still_returns_the_computed_answer_and_is_retried(api):
    client, token, aid, use = api
    reader = use(FakeReader(sample(aid), model="llama3.1-8b"))
    dash.dashboard(reader, aid)  # warm the cache, then make only Cortex fail
    reader.fail = RuntimeError("Cortex is not available in this region")
    body = ask(client, aid, token, "top_spender").json()
    assert body["answer"].startswith("CSK") and body["narrative"] is None
    assert body["cortex"] == {"state": "UNAVAILABLE", "reason": "ANALYTICS_UNAVAILABLE"}
    reader.fail = None
    assert ask(client, aid, token, "top_spender").json()["cortex"]["state"] == "OK"


@pytest.mark.parametrize("q", ["drop_table", "", "Top Spender", "x" * 41])
def test_unknown_or_malformed_questions_are_rejected(api, q):
    client, token, aid, use = api
    reader = use(FakeReader(sample(aid)))
    assert ask(client, aid, token, q).status_code == 422
    assert reader.statements == []


def test_no_personal_fields_in_any_query_or_response(api):
    client, token, aid, use = api
    use(FakeReader(sample(aid), model="llama3.1-8b"))
    texts = [get(client, f"/auctions/{aid}", token).text, get(client, "/auctions", token).text]
    texts += [ask(client, aid, token, q.id).text for q in dash.QUESTIONS]
    queries = " ".join([*dash.SECTIONS.values(), dash.LIST_SQL]).lower()
    for word in FORBIDDEN_OUTPUT:
        assert word not in queries
        for t in texts:
            assert f'"{word}' not in t.lower(), word
    assert "analyst@example.com" not in " ".join(texts)


def test_analytics_responses_are_not_cached_by_browsers(api):
    client, token, aid, use = api
    use(FakeReader(sample(aid)))
    r = get(client, f"/auctions/{aid}", token)
    assert "no-store" in r.headers["cache-control"]


# Live ----------------------------------------------------------------------------------------


@pytest.mark.skipif(os.environ.get("AG_SNOWFLAKE_LIVE_TESTS") != "1", reason="live only")
def test_live_dashboard_queries_run_against_the_cfai_views():
    reader = dash.reader_for(SnowflakeSettings())
    ids = reader.run({"x": ("SELECT AUCTION_ID FROM {CFAI_AUCTION_KPIS} LIMIT 1", {})})["x"]
    if not ids:
        pytest.skip("no synced auction")
    body = dash.dashboard(reader, ids[0]["AUCTION_ID"])
    assert body["kpis"] and body["franchises"]
    totals = sum(f["AUCTION_SPEND_PAISE"] for f in body["franchises"])
    assert totals == body["kpis"]["TOTAL_SPEND_PAISE"]
    assert all(f["SPEND_RECONCILES"] for f in body["franchises"])
