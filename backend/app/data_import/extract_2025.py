"""Extract the IPL 2025 mega-auction dataset from cached official sources.

Output goes to data/ipl_2025/. Every row carries its source code and verification status.
Cross-source disagreements go to source_conflicts_2025.csv with the chosen value or an open
status; nothing is resolved silently.

What the official sources contain, and therefore what this dataset contains:
- Auction list PDF (19.11.24): 577 registered players with reserve prices and RTM eligibility.
- Auction overview page: the 182 sold players (team, price, base price, RTM use) and per-team
  totals (purse total, retention spend, purse spent and remaining, squad size, players bought).
- Auction list announcement (15.11.24): published category and reserve-price counts.
- Player Regulations 2025-27: the INR 120 crore auction purse and six retentions or RTMs.

What they do not contain: the names of retained players. No official 2025 retention
announcement was found on iplt20.com. Retained counts are derived from official team totals
(squad size minus players bought); retained names are left absent, never inferred.
"""

import re
from collections import Counter, defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from app.data_import.extract import CITY_IN_NAME, FRANCHISE_ORDER, LOGO_NOTE, Extraction
from app.data_import.extract import ExtractionError as ExtractionError
from app.data_import.normalizers.money import PAISE_PER_LAKH, crore_to_paise
from app.data_import.normalizers.names import is_possible_same_person, normalize_name
from app.data_import.parsers import auction_list_pdf_2025, iplt20_html
from app.data_import.sources.registry import (
    BCCI_TERMS_NOTE,
    IPL_2025_SOURCES,
    SOURCES_2025_BY_CODE,
    sha256_file,
)

SEASON = 2025
ROLE = {
    "Batter": "BATTER",
    "Bowler": "BOWLER",
    "All-Rounder": "ALL_ROUNDER",
    "Wicketkeeper": "WICKETKEEPER",
}


class Extraction2025(Extraction):
    def conflict(self, entity_type, entity_key, field_name, observed, chosen, note):
        super().conflict(entity_type, entity_key, field_name, observed, chosen, note)
        self.conflicts[-1]["season"] = SEASON


def _bool(value: bool | None) -> str:
    return "" if value is None else ("true" if value else "false")


def _crore_text(value) -> str:
    """Official numbers arrive as JSON numbers; keep them exact as decimal text."""
    text = format(Decimal(str(value)).normalize(), "f")
    return text


def _display_crore(display: str) -> str:
    return display.replace("₹", "").replace("Cr", "").strip()


def _teams(page: str) -> list[dict]:
    flight = iplt20_html._flight_text(page)
    i = flight.find('"teams":[{"id"')
    if i < 0:
        raise ExtractionError("Team totals not found in the 2025 auction overview")
    import json

    teams, _ = json.JSONDecoder().raw_decode(flight[i + len('"teams":') :])
    return teams


def _sources_table(cache: Path) -> list[dict]:
    rows = []
    for src in IPL_2025_SOURCES:
        path = cache / src.cache_name
        if not path.exists():
            raise ExtractionError(f"Missing cached source {path}. Run 'fetch --season 2025'.")
        retrieved = datetime.fromtimestamp(path.stat().st_mtime, UTC).replace(microsecond=0)
        rows.append(
            {
                "source_code": src.code,
                "title": src.title,
                "publisher": src.publisher,
                "url": src.url,
                "source_kind": src.source_kind,
                "content_type": src.content_type,
                "published_on": src.published_on.isoformat() if src.published_on else "",
                "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
                "sha256": sha256_file(path),
                "terms_note": BCCI_TERMS_NOTE,
            }
        )
    return rows


def extract(cache: Path) -> Extraction2025:
    out = Extraction2025()
    out.tables["data_sources"] = _sources_table(cache)

    def read(code):
        return iplt20_html.read(cache / SOURCES_2025_BY_CODE[code].cache_name)

    overview = read("ipl2025_auction_overview_page")
    list_article = read("ipl2025_auction_list_article")
    regulations = read("ipl2025_player_regulations")
    teams_page = read("ipl_teams_page")

    sold = iplt20_html.embedded_auction_players(overview)
    teams = {t["shortName"]: t for t in _teams(overview)}
    if set(teams) != set(FRANCHISE_ORDER):
        raise ExtractionError(f"2025 team totals cover {sorted(teams)}")
    slugs = iplt20_html.team_slugs(teams_page)

    def profile_url(name: str) -> str:
        slug = iplt20_html.slugify(name)
        return f"https://www.iplt20.com/teams/{slug}" if slug in slugs else ""

    out.tables["franchises"] = [
        {
            "franchise_code": code,
            "franchise_name": teams[code]["name"],
            "city": CITY_IN_NAME.get(code, ""),
            "ipl_profile_url": profile_url(teams[code]["name"]),
            "official_website": "",
            "logo_asset_ref": "",
            "logo_license_note": LOGO_NOTE,
            "is_active": "true",
            "source_code": "ipl2025_auction_overview_page",
            "verification_status": "verified",
            "notes": "",
        }
        for code in FRANCHISE_ORDER
    ]

    # Regulations: the auction purse stated for 2025.
    reg_text = iplt20_html.visible_text(regulations)
    purse = re.search(r"auction purse for the franchises has been set at INR (\d+) Crore", reg_text)
    if not purse:
        raise ExtractionError("2025 auction purse sentence not found in the regulations")
    purse_crore = purse.group(1)

    # Franchise seasons from the official team totals.
    bought = Counter(p["soldTeam"]["shortName"] for p in sold)
    bought_overseas = Counter(p["soldTeam"]["shortName"] for p in sold if p["isOverseas"])
    season_rows = []
    for code in FRANCHISE_ORDER:
        t = teams[code]
        if str(t["purseTotal"]) != purse_crore:
            out.conflict(
                "franchise_season",
                f"{SEASON}:{code}",
                "total_purse",
                [("regulations", purse_crore), ("overview_team_totals", t["purseTotal"])],
                purse_crore,
                "Regulations state the auction purse; team tile value recorded.",
            )
        if t["playersBought"] != bought[code]:
            raise ExtractionError(f"{code}: playersBought {t['playersBought']} != {bought[code]}")
        retained = t["totalPlayers"] - t["playersBought"]
        retained_overseas = t["overseas"] - bought_overseas[code]
        remaining = Decimal(purse_crore) - Decimal(str(t["retainedSpent"]))
        season_rows.append(
            {
                "franchise_code": code,
                "season": SEASON,
                "total_purse_inr_crore": purse_crore,
                "retained_spend_inr_crore": _crore_text(t["retainedSpent"]),
                "remaining_purse_inr_crore": format(remaining.normalize(), "f"),
                "retained_player_count": retained,
                "retained_overseas_count": retained_overseas,
                "post_auction_purse_inr_crore": _display_crore(t["purseRemainingDisplay"]),
                "post_auction_squad_size": t["totalPlayers"],
                "post_auction_overseas_count": t["overseas"],
                "post_auction_source_code": "ipl2025_auction_overview_page",
                "source_code": "ipl2025_auction_overview_page",
                "verification_status": "verified",
                "notes": (
                    "Official-derived: retained = squad size minus players bought; retained "
                    "overseas = overseas in squad minus overseas bought; auction purse = "
                    "regulation purse minus retention spend. Retained player names are not "
                    "published in the reviewed official sources."
                ),
            }
        )
    out.tables["franchise_seasons_2025"] = season_rows

    # Auction list.
    list_rows, errors = auction_list_pdf_2025.parse(cache / "auction_list_2025.pdf")
    if errors:
        raise ExtractionError(f"2025 auction list rows failed to parse: {errors[:3]}")
    out.tables["auction_list_2025"] = [
        {
            "list_sr_no": r.list_sr_no,
            "set_no": r.set_no,
            "set_code": r.set_code,
            "full_name": r.full_name,
            "country": r.country,
            "is_overseas": _bool(r.country != "India"),
            "state_association": r.state_association or "",
            "date_of_birth": r.date_of_birth.isoformat(),
            "primary_role": r.primary_role,
            "is_wicketkeeper": _bool(r.primary_role == "WICKETKEEPER"),
            "batting_style": r.batting_style or "",
            "bowling_style": r.bowling_style or "",
            "previous_team_code": r.team_2024_code or "",
            "rtm_franchise_code": r.rtm_franchise_code or "",
            "capped_status": r.capped_status,
            "reserve_price_inr_lakh": r.reserve_price_lakh,
            "source_code": "ipl2025_auction_list_pdf",
            "verification_status": "verified",
        }
        for r in list_rows
    ]

    # Sold records matched to list rows, using the same rules as 2026.
    by_name: dict[str, list] = defaultdict(list)
    for r in list_rows:
        by_name[normalize_name(r.full_name)].append(r)
    results, matched = [], set()
    for p in sorted(sold, key=lambda p: (-p["winningBid"], p["displayName"])):
        name = p["displayName"].strip()
        candidates = [
            r for r in by_name.get(normalize_name(name), []) if r.list_sr_no not in matched
        ]
        method = "name_exact"
        if len(candidates) > 1:
            # Two registrations share the exact name (for example two players named Akash
            # Singh). Keep the one whose official role agrees; anything else is an error.
            same_role = [r for r in candidates if r.primary_role == ROLE[p["role"]]]
            if len(same_role) != 1:
                raise ExtractionError(f"Sold player '{name}' matches {len(candidates)} list rows")
            out.conflict(
                "auction_record",
                f"{SEASON}:list:{same_role[0].list_sr_no}",
                "duplicate_name_match",
                [
                    (
                        "auction_list_pdf",
                        ", ".join(f"#{r.list_sr_no} {r.primary_role}" for r in candidates),
                    ),
                    ("overview_page", f"{name} {p['role']}"),
                ],
                same_role[0].list_sr_no,
                "Exact name matches several registrations; matched on the official role.",
            )
            candidates, method = same_role, "name_exact_role"
        if len(candidates) != 1:
            fuzzy = [
                r
                for r in list_rows
                if r.list_sr_no not in matched
                and is_possible_same_person(name, r.full_name)[0]
                and (r.country == "India") == (not p["isOverseas"])
            ]
            if len(fuzzy) != 1:
                raise ExtractionError(f"Cannot match sold player '{name}' to the 2025 list")
            candidates, method = fuzzy, "name_similar"
        row = candidates[0]
        matched.add(row.list_sr_no)
        key = f"{SEASON}:list:{row.list_sr_no}"
        if method == "name_similar":
            out.conflict(
                "auction_record",
                key,
                "name_spelling",
                [("auction_list_pdf", row.full_name), ("overview_page", name)],
                row.full_name,
                "Auction list spelling kept; matched on similar name, nationality and sale.",
            )
        role = ROLE[p["role"]]
        if role != row.primary_role:
            out.conflict(
                "player",
                key,
                "primary_role",
                [("auction_list_pdf", row.primary_role), ("overview_page", role)],
                row.primary_role,
                "Auction list role kept; portal role recorded.",
            )
        portal_capped = "CAPPED" if p["capped"] else "UNCAPPED"
        if portal_capped != row.capped_status:
            out.conflict(
                "auction_record",
                key,
                "capped_status",
                [("auction_list_pdf", row.capped_status), ("overview_page", portal_capped)],
                row.capped_status,
                "Auction list status kept; portal value recorded.",
            )
        list_overseas = row.country != "India"
        if list_overseas != bool(p["isOverseas"]):
            out.conflict(
                "player",
                key,
                "is_overseas",
                [
                    ("auction_list_pdf_country", row.country),
                    ("overview_nationality", p["nationality"]),
                    ("overview_isOverseas", p["isOverseas"]),
                ],
                _bool(list_overseas),
                "Overseas status follows nationality; portal flag recorded for review.",
            )
        base = _display_crore(p["basePriceDisplay"])
        if crore_to_paise(base) != row.reserve_price_lakh * PAISE_PER_LAKH:
            out.conflict(
                "auction_record",
                key,
                "reserve_price",
                [
                    ("auction_list_pdf", f"{row.reserve_price_lakh} lakh"),
                    ("overview_page", p["basePriceDisplay"]),
                ],
                f"{row.reserve_price_lakh} lakh",
                "Auction list reserve price kept; portal base price recorded.",
            )
        profile = re.search(r"/players/([0-9a-f\-]{36})/", p.get("profilePath", "") or "")
        results.append(
            {
                "portal_player_id": p["id"],
                "ipl_profile_uuid": profile.group(1) if profile else "",
                "display_name": name,
                "nationality": p["nationality"],
                "is_overseas": _bool(list_overseas),
                "portal_is_overseas_flag": _bool(bool(p["isOverseas"])),
                "role": role,
                "capped": _bool(bool(p["capped"])),
                "base_price_inr_crore": base,
                "final_price_inr_crore": _display_crore(p["winningBidDisplay"]),
                "status": "SOLD",
                "franchise_code": p["soldTeam"]["shortName"],
                "rtm_used": _bool(bool(p.get("rtmUsed"))),
                "matched_list_sr_no": row.list_sr_no,
                "match_method": method,
                "source_code": "ipl2025_auction_overview_page",
                "verification_status": "verified",
            }
        )
    out.tables["auction_results_2025"] = results

    # Published figures exactly as stated.
    figures = []

    def figure(scope, metric, value, unit, source, text):
        figures.append(
            {
                "season": SEASON,
                "scope": scope,
                "metric": metric,
                "value": value,
                "unit": unit,
                "source_code": source,
                "source_text": text,
            }
        )

    for cells in iplt20_html.table_rows(list_article):
        if len(cells) == 3 and cells[0].isdigit():
            label = cells[1].lower().replace(" ", "_").replace("/", "_")
            metric = f"reserve_{label}_lakh" if label.isdigit() else label
            figure(
                "auction_list",
                metric,
                int(cells[2]),
                "count",
                "ipl2025_auction_list_article",
                f"{cells[1]}: {cells[2]}",
            )
        elif len(cells) == 3 and cells[1] == "Total":
            figure(
                "auction_list",
                "total_players",
                int(cells[2]),
                "count",
                "ipl2025_auction_list_article",
                f"Total: {cells[2]}",
            )
    desc = iplt20_html.meta_description(overview) or ""
    m = re.search(
        r"spend a record ₹([\d.]+) crore to sign (\d+) players \(including (\d+) overseas", desc
    )
    if not m:
        raise ExtractionError("2025 overview headline figures not found")
    figure(
        "auction_event",
        "total_spend",
        crore_to_paise(m.group(1)),
        "paise",
        "ipl2025_auction_overview_page",
        m.group(0),
    )
    figure(
        "auction_event",
        "players_sold",
        int(m.group(2)),
        "count",
        "ipl2025_auction_overview_page",
        m.group(0),
    )
    figure(
        "auction_event",
        "overseas_players_sold",
        int(m.group(3)),
        "count",
        "ipl2025_auction_overview_page",
        m.group(0),
    )
    figure(
        "regulations",
        "auction_purse",
        crore_to_paise(purse_crore),
        "paise",
        "ipl2025_player_regulations",
        purse.group(0),
    )
    out.tables["published_figures_2025"] = figures

    # The PDF (19.11.24) has more rows than the announcement (15.11.24) counts.
    published = {f["metric"]: f["value"] for f in figures if f["scope"] == "auction_list"}
    capped = Counter(r.capped_status for r in list_rows)
    for metric, actual in (
        ("total_players", len(list_rows)),
        ("reserve_200_lakh", sum(r.reserve_price_lakh == 200 for r in list_rows)),
        ("reserve_30_lakh", sum(r.reserve_price_lakh == 30 for r in list_rows)),
        ("associate", capped["ASSOCIATE"]),
    ):
        if metric in published and published[metric] != actual:
            out.conflict(
                "auction_list",
                f"{SEASON}:main",
                metric,
                [
                    ("announcement_15_11_24", published[metric]),
                    ("auction_list_pdf_19_11_24", actual),
                ],
                actual,
                "The list PDF is dated four days after the announcement and is the registration "
                "document, so its rows are used; the announcement count is recorded.",
            )
    out.conflict(
        "franchise_season",
        f"{SEASON}:all",
        "retained_player_names",
        [("reviewed_official_sources", "not published")],
        None,
        "No official 2025 retention announcement was found. Retained counts and spend come "
        "from official team totals; names stay unknown, so 2025 cannot build carry-over squads.",
    )
    out.tables["source_conflicts_2025"] = out.conflicts
    return out
