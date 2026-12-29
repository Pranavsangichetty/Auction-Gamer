"""Catalogue API: authorization, pagination, filters and response contracts."""

import pytest
from sqlalchemy import text

from app.db.session import get_engine
from tests.conftest import bearer, register


@pytest.fixture
def token(client, imported_dataset):
    return register(client).json()["access_token"]


@pytest.fixture
def admin_token(client, imported_dataset):
    body = register(client, email="admin@example.com").json()
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE users SET role = 'admin' WHERE email = 'admin@example.com'"))
    return body["access_token"]


PROTECTED = [
    "/api/v1/franchises",
    "/api/v1/franchises/CSK",
    "/api/v1/seasons",
    "/api/v1/seasons/2026/franchises",
    "/api/v1/players",
    "/api/v1/seasons/2026/players",
    "/api/v1/seasons/2026/auction/overview",
    "/api/v1/seasons/2026/auction/results",
    "/api/v1/admin/data-quality",
]


@pytest.mark.parametrize("path", PROTECTED)
def test_catalogue_requires_authentication(client, path):
    r = client.get(path)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "NOT_AUTHENTICATED"


def test_admin_endpoint_requires_admin_role(client, token, admin_token):
    assert client.get("/api/v1/admin/data-quality", headers=bearer(token)).status_code == 403
    r = client.get("/api/v1/admin/data-quality", headers=bearer(admin_token))
    assert r.status_code == 200
    body = r.json()
    assert len(body["conflicts"]) == 38 + 58  # every season by default (2026 and 2025)
    assert len(body["identity_flags"]) >= 1
    assert body["import_runs"]
    only_2026 = client.get(
        "/api/v1/admin/data-quality?season=2026", headers=bearer(admin_token)
    ).json()
    assert len(only_2026["conflicts"]) == 38
    assert {c["season_year"] for c in only_2026["conflicts"]} == {2026}


def test_role_cannot_be_set_through_registration(client):
    r = client.post(
        "/api/v1/auth/register",
        json={
            "email": "x@example.com",
            "password": "Gavel-Strike-Paddle-42",
            "display_name": "Xavier",
            "role": "admin",
        },
        headers={"Origin": "http://localhost:3000", "X-AG-CSRF": "1"},
    )
    assert r.status_code == 422


def test_no_import_endpoint_is_exposed(client, admin_token):
    for path in ("/api/v1/admin/import", "/api/v1/import", "/api/v1/data-import"):
        assert client.post(path, headers=bearer(admin_token)).status_code in (404, 405)


def test_franchise_directory_and_detail(client, token):
    r = client.get("/api/v1/franchises", headers=bearer(token))
    assert r.status_code == 200
    assert [f["code"] for f in r.json()] == [
        "CSK",
        "DC",
        "GT",
        "KKR",
        "LSG",
        "MI",
        "PBKS",
        "RCB",
        "RR",
        "SRH",
    ]
    d = client.get("/api/v1/franchises/kkr", headers=bearer(token)).json()
    assert d["franchise"]["name"] == "Kolkata Knight Riders"
    assert len(d["roster"]) == 25
    assert sum(e["acquisition_type"] == "AUCTION" for e in d["roster"]) == 13
    assert len(d["releases"]) == 9
    season = d["seasons"][0]
    assert (
        season["remaining_purse_paise"] - season["auction_spend_paise"]
        == season["post_auction_purse_paise"]
    )
    assert client.get("/api/v1/franchises/NOPE", headers=bearer(token)).status_code == 404


def test_season_franchises_money_is_integer_paise(client, token):
    rows = client.get("/api/v1/seasons/2026/franchises", headers=bearer(token)).json()
    assert len(rows) == 10
    for row in rows:
        for key in ("retained_spend_paise", "remaining_purse_paise", "total_purse_paise"):
            assert isinstance(row[key], int)
        assert row["total_purse_paise"] == 125 * 1_000_000_000
    assert sum(r["remaining_purse_paise"] for r in rows) == 237_550_000_000


def test_players_pagination(client, token):
    first = client.get("/api/v1/players?page=1&page_size=10", headers=bearer(token)).json()
    second = client.get("/api/v1/players?page=2&page_size=10", headers=bearer(token)).json()
    assert first["total"] == second["total"] == 564
    assert len(first["items"]) == len(second["items"]) == 10
    assert not {p["id"] for p in first["items"]} & {p["id"] for p in second["items"]}
    beyond = client.get("/api/v1/players?page=1000&page_size=10", headers=bearer(token)).json()
    assert beyond["items"] == [] and beyond["total"] == 564


@pytest.mark.parametrize(
    "query",
    [
        "page=0",
        "page_size=0",
        "page_size=101",
        "role=CAPTAIN",
        "capped=MAYBE",
        "franchise=1234",
        "overseas=perhaps",
        "q=" + "x" * 101,
    ],
)
def test_players_rejects_invalid_parameters(client, token, query):
    r = client.get(f"/api/v1/players?{query}", headers=bearer(token))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_player_filters(client, token):
    def total(query):
        return client.get(f"/api/v1/players?{query}&page_size=1", headers=bearer(token)).json()[
            "total"
        ]

    assert total("pool=auction") == 369
    assert total("pool=squad") == 250
    assert total("pool=released") == 71
    assert total("outcome=SOLD") == 77
    assert total("outcome=UNSOLD") == 292
    assert total("pool=auction&overseas=true") == 118
    assert total("outcome=SOLD&overseas=true") == 29
    assert total("outcome=SOLD&capped=UNCAPPED") == 40
    assert total("acquisition=RETAINED") + total("acquisition=TRADE") == 173
    assert total("franchise=CSK") == 25
    assert total("franchise=CSK&role=WICKETKEEPER") >= 1
    assert total("q=kohli") == 1
    assert total("q=%25") == 0  # wildcard characters are escaped


def test_price_sort_and_results(client, token):
    top = client.get(
        "/api/v1/players?sort=price_desc&outcome=SOLD&page_size=2", headers=bearer(token)
    ).json()
    assert top["items"][0]["full_name"] == "Cameron Green"
    assert top["items"][0]["final_price_paise"] == 25_200_000_000
    res = client.get(
        "/api/v1/seasons/2026/auction/results?franchise=KKR&page_size=50", headers=bearer(token)
    ).json()
    assert res["total"] == 13
    assert all(r["buyer_franchise_code"] == "KKR" for r in res["items"])
    unsold = client.get(
        "/api/v1/seasons/2026/auction/results?outcome=UNSOLD&page_size=1", headers=bearer(token)
    ).json()
    assert unsold["total"] == 292
    assert unsold["items"][0]["final_price_paise"] is None
    assert unsold["items"][0]["verification_status"] == "unverified"


def test_auction_overview(client, token):
    o = client.get("/api/v1/seasons/2026/auction/overview", headers=bearer(token)).json()
    assert o["auction_type"] == "MINI"
    assert o["held_on"] == "2025-12-16"
    c = o["computed"]
    assert c["registered_players"] == 369
    assert c["players_sold"] == 77 and c["players_unsold"] == 292
    assert c["total_spend_paise"] == 215_450_000_000
    assert c["overseas_sold"] == 29
    published = {(f["scope"], f["metric"]): f["value"] for f in o["published"]}
    assert published[("auction_list", "shortlisted_players")] == 350
    assert published[("auction_result", "overseas_sold_tile")] == 28
    assert published[("auction_result", "overseas_sold_text")] == 29
    fields = {(x["entity_key"], x["field"]) for x in o["conflicts"]}
    assert ("2026:main", "overseas_players_sold") in fields
    assert ("2026:main", "player_count") in fields
    assert {x["status"] for x in o["conflicts"]} == {"open", "resolved"}
    assert o["top_buys"][0]["full_name"] == "Cameron Green"
    assert len(o["sources"]) == 8


def test_player_profile_and_statistics(client, token):
    pid = client.get("/api/v1/players?q=Rachin", headers=bearer(token)).json()["items"][0]["id"]
    p = client.get(f"/api/v1/players/{pid}", headers=bearer(token)).json()
    assert p["country"] == "New Zealand" and p["is_overseas"] is True
    assert p["date_of_birth"] == "1999-11-18"
    assert p["auction_records"][0]["outcome"] == "SOLD"
    assert p["auction_records"][0]["buyer_franchise_code"] == "KKR"
    # The same portal flag error is recorded once per season it appears in.
    assert {(x["season_year"], x["field"]) for x in p["conflicts"]} == {
        (2026, "is_overseas"),
        (2025, "is_overseas"),
    }
    assert p["ipl_profile_url"].startswith("https://www.iplt20.com/players/")
    assert p["profile_image_url"] is None
    s = client.get(f"/api/v1/players/{pid}/statistics", headers=bearer(token)).json()
    assert s["items"] == [] and s["status"] == "missing"


def test_retained_only_player_reports_missing_fields(client, token):
    pid = client.get("/api/v1/players?q=Virat Kohli", headers=bearer(token)).json()["items"][0][
        "id"
    ]
    p = client.get(f"/api/v1/players/{pid}", headers=bearer(token)).json()
    assert p["rosters"][0]["franchise_code"] == "RCB"
    assert p["rosters"][0]["acquisition_type"] == "RETAINED"
    assert p["verification_status"] == "unverified"
    assert "date_of_birth" in p["missing_fields"] and "country" in p["missing_fields"]


def test_unknown_player_and_bad_id(client, token):
    assert (
        client.get(
            "/api/v1/players/00000000-0000-0000-0000-000000000000", headers=bearer(token)
        ).status_code
        == 404
    )
    assert client.get("/api/v1/players/not-a-uuid", headers=bearer(token)).status_code == 422
    assert (
        client.get("/api/v1/seasons/2030/auction/overview", headers=bearer(token)).status_code
        == 404
    )


def test_catalogue_responses_are_private(client, token):
    r = client.get("/api/v1/franchises", headers=bearer(token))
    assert r.headers["Cache-Control"].startswith("private")
