"""Extract structured, reviewable CSVs from the cached official sources.

    uv run python -m app.data_import.cli extract

Output goes to data/ipl_2026/. Every row carries its source code and verification status.
Cross-source disagreements are written to source_conflicts_2026.csv with the chosen value
and the reason, so nothing is resolved silently.
"""

import csv
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app.data_import.normalizers.money import PAISE_PER_LAKH, crore_to_paise, paise_to_crore_text
from app.data_import.normalizers.names import (
    is_possible_same_person,
    normalize_name,
    strip_trade_marker,
)
from app.data_import.parsers import auction_list_pdf, iplt20_html, squad_pdf
from app.data_import.sources.registry import (
    BCCI_TERMS_NOTE,
    IPL_2026_SOURCES,
    SOURCES_BY_CODE,
    sha256_file,
)

SEASON = 2026
FRANCHISE_ORDER = ("CSK", "DC", "GT", "KKR", "LSG", "MI", "PBKS", "RCB", "RR", "SRH")
# Cities are recorded only where the official franchise name itself names the city.
CITY_IN_NAME = {
    "CSK": "Chennai",
    "DC": "Delhi",
    "KKR": "Kolkata",
    "LSG": "Lucknow",
    "MI": "Mumbai",
    "RCB": "Bengaluru",
    "SRH": "Hyderabad",
}
LOGO_NOTE = (
    "Official franchise logos are trademarks of the BCCI or the franchise. Not stored or "
    "displayed without a licence."
)


class ExtractionError(RuntimeError):
    pass


@dataclass
class Extraction:
    tables: dict[str, list[dict]] = field(default_factory=dict)
    conflicts: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def conflict(self, entity_type, entity_key, field_name, observed, chosen, note):
        self.conflicts.append(
            {
                "season": SEASON,
                "entity_type": entity_type,
                "entity_key": entity_key,
                "field": field_name,
                "observed": " || ".join(f"{src}={val}" for src, val in observed),
                "chosen_value": "" if chosen is None else str(chosen),
                "status": "resolved" if chosen is not None else "open",
                "resolution_note": note,
            }
        )


def _lakh_text_to_crore(lakh: int) -> str:
    return paise_to_crore_text(lakh * PAISE_PER_LAKH)


def _bool(value: bool | None) -> str:
    return "" if value is None else ("true" if value else "false")


def _sources_table(cache: Path) -> list[dict]:
    rows = []
    for src in IPL_2026_SOURCES:
        path = cache / src.cache_name
        if not path.exists():
            raise ExtractionError(f"Missing cached source {path}. Run 'fetch' first.")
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


def _retention_table(page: str) -> dict[str, list[str]]:
    rows = iplt20_html.table_rows(page)
    table = {r[0]: r for r in rows if len(r) == 7 and r[0] not in ("Franchise",)}
    if set(table) != set(FRANCHISE_ORDER) | {"Total"}:
        raise ExtractionError(f"Retention table franchises unexpected: {sorted(table)}")
    return table


def _article_retained_names(page: str, names: dict[str, str]) -> dict[str, list[str]]:
    """Retained-player name lists from the announcement body, for cross-checking the PDF."""
    text = iplt20_html.visible_text(page)
    headings = "|".join(re.escape(f"{full} ({code})") for code, full in names.items())
    result = {}
    for code, full in names.items():
        pattern = (
            re.escape(full) + r" \(" + code + r"\) \d+ players retained \| \d+ overseas \| "
            r"Total spent: ₹[\d.]+ \| Cap remaining: ₹[\d.]+ (.*?)"
            rf"(?= (?:{headings}) \d+ players retained| Notes:)"
        )
        match = re.search(pattern, text)
        if not match:
            raise ExtractionError(f"Retained list for {code} not found in announcement")
        result[code] = [n.strip() for n in match.group(1).split(",") if n.strip()]
    return result


def extract(cache: Path) -> Extraction:
    out = Extraction()
    out.tables["data_sources"] = _sources_table(cache)
    read = lambda code: iplt20_html.read(cache / SOURCES_BY_CODE[code].cache_name)  # noqa: E731

    retention_page = read("ipl2026_retentions_article")
    list_article = read("ipl2026_auction_list_article")
    sold_page = read("ipl2026_auction_sold_page")
    overview_page = read("ipl2026_auction_overview_page")
    teams_page = read("ipl_teams_page")

    # Franchise identity: code <-> name from the official structured auction data,
    # cross-checked against the official teams page.
    sold = iplt20_html.embedded_auction_players(sold_page)
    code_to_name = {p["soldTeam"]["shortName"]: p["soldTeam"]["name"] for p in sold}
    slugs = iplt20_html.team_slugs(teams_page)
    if set(code_to_name) != set(FRANCHISE_ORDER):
        raise ExtractionError(f"Franchise codes from auction data: {sorted(code_to_name)}")

    def profile_url(code: str) -> str:
        slug = iplt20_html.slugify(code_to_name[code])
        return f"https://www.iplt20.com/teams/{slug}" if slug in slugs else ""

    out.tables["franchises"] = [
        {
            "franchise_code": code,
            "franchise_name": code_to_name[code],
            "city": CITY_IN_NAME.get(code, ""),
            "ipl_profile_url": profile_url(code),
            "official_website": "",
            "logo_asset_ref": "",
            "logo_license_note": LOGO_NOTE,
            "is_active": "true",
            "source_code": "ipl_teams_page",
            "verification_status": "verified" if profile_url(code) else "unverified",
            "notes": (
                "City taken from the official franchise name."
                if code in CITY_IN_NAME
                else "Official name does not name a city; home city not verified."
            )
            + " Official franchise website not yet verified.",
        }
        for code in FRANCHISE_ORDER
    ]

    # Retentions: announcement table (primary) plus the official squad PDF (per player).
    table = _retention_table(retention_page)
    squads, squad_errors = squad_pdf.parse(cache / "playing_squads_2026.pdf")
    released, released_errors = squad_pdf.parse(cache / "released_players_2026.pdf")
    if squad_errors or released_errors:
        raise ExtractionError(f"PDF parse errors: {squad_errors + released_errors}")
    article_names = _article_retained_names(retention_page, code_to_name)

    purses = {
        code: (crore, players, overseas)
        for code, crore, players, overseas in iplt20_html.team_purses(overview_page)
    }
    if set(purses) != set(FRANCHISE_ORDER):
        out.warnings.append(f"Post-auction purse tiles found for: {sorted(purses)}")

    season_rows, retained_rows, released_rows = [], [], []
    for code in FRANCHISE_ORDER:
        _, n, os_n, spent, cap, slots, os_slots = table[code]
        col = squads[code]
        notes = []
        if len(col.entries) != int(n) or sum(e.is_overseas for e in col.entries) != int(os_n):
            raise ExtractionError(f"{code}: squad PDF counts do not match announcement")
        if col.footer.get("total_spent_lakh") != crore_to_paise(spent) // PAISE_PER_LAKH:
            raise ExtractionError(f"{code}: squad PDF total spent differs from announcement")
        row_sum = sum(e.deduction_lakh for e in col.entries)
        if row_sum != col.footer["total_spent_lakh"]:
            out.conflict(
                "franchise_season",
                f"{SEASON}:{code}",
                "retained_spend",
                [
                    ("announcement_total", f"{spent} crore"),
                    ("squad_pdf_total", f"{col.footer['total_spent_lakh']} lakh"),
                    ("sum_of_squad_pdf_rows", f"{row_sum} lakh"),
                ],
                f"{spent}",
                "Published team total (announcement and PDF footer agree) is used for purse "
                "accounting. Per-player amounts are kept as published; their sum differs by "
                f"{col.footer['total_spent_lakh'] - row_sum} lakh.",
            )
            notes.append("Per-player retention amounts do not sum to the published total.")
        crore_post, squad_post, os_post = purses.get(code, ("", "", ""))
        season_rows.append(
            {
                "franchise_code": code,
                "season": SEASON,
                "retained_player_count": n,
                "retained_overseas_count": os_n,
                "retained_spend_inr_crore": spent,
                "remaining_purse_inr_crore": cap,
                "total_purse_inr_crore": "125",
                "available_slots": slots,
                "available_overseas_slots": os_slots,
                "post_auction_purse_inr_crore": crore_post,
                "post_auction_squad_size": squad_post,
                "post_auction_overseas_count": os_post,
                "source_code": "ipl2026_retentions_article",
                "post_auction_source_code": "ipl2026_auction_overview_page" if crore_post else "",
                "verification_status": "verified",
                "notes": " ".join(notes),
            }
        )

        article = {
            normalize_name(strip_trade_marker(a.lstrip("*"))[0]): a for a in article_names[code]
        }
        for entry in col.entries:
            name, traded = strip_trade_marker(entry.name)
            key = normalize_name(name)
            match_note = ""
            art = article.pop(key, None)
            if art is None:
                candidates = [
                    (k, v) for k, v in article.items() if is_possible_same_person(name, k)[0]
                ]
                if len(candidates) == 1:
                    k, art = candidates[0]
                    article.pop(k)
                    out.conflict(
                        "retained_player",
                        f"{SEASON}:{code}:{key}",
                        "name_spelling",
                        [("squad_pdf", name), ("announcement", art)],
                        name,
                        "Squad PDF spelling kept as the record name; announcement spelling "
                        "recorded here.",
                    )
                    match_note = f"Announcement spells the name '{art}'."
                else:
                    raise ExtractionError(f"{code}: '{name}' not in announcement list")
            if art.startswith("*") != entry.is_overseas:
                raise ExtractionError(f"{code}: overseas flag differs for {name}")
            retained_rows.append(
                {
                    "franchise_code": code,
                    "season": SEASON,
                    "player_name": name,
                    "is_overseas": _bool(entry.is_overseas),
                    "is_traded_in": _bool(traded),
                    "retention_amount_inr_lakh": entry.deduction_lakh,
                    "source_code": "ipl2026_playing_squads_pdf",
                    "verification_status": "verified",
                    "notes": match_note,
                }
            )
        if article:
            raise ExtractionError(
                f"{code}: announcement names not in PDF: {list(article.values())}"
            )

        rcol = released[code]
        if len(rcol.entries) != rcol.footer.get("players") or sum(
            e.is_overseas for e in rcol.entries
        ) != rcol.footer.get("overseas"):
            raise ExtractionError(f"{code}: released PDF rows do not match its footer")
        for entry in rcol.entries:
            released_rows.append(
                {
                    "franchise_code": code,
                    "season": SEASON,
                    "player_name": entry.name,
                    "is_overseas": _bool(entry.is_overseas),
                    "previous_contract_inr_lakh": entry.deduction_lakh,
                    "source_code": "ipl2026_released_players_pdf",
                    "verification_status": "verified",
                    "notes": "Amount is the 'Deduction' column as published.",
                }
            )
    out.tables["franchise_seasons_2026"] = season_rows
    out.tables["retained_players_2026"] = retained_rows
    out.tables["released_players_2026"] = released_rows

    # Auction list (registration and eligibility).
    list_rows, list_errors = auction_list_pdf.parse(cache / "auction_list_2026.pdf")
    if list_errors:
        raise ExtractionError(f"Auction list parse errors: {list_errors}")
    out.tables["auction_list_2026"] = [
        {
            "list_sr_no": r.list_sr_no,
            "set_no": r.set_no,
            "set_code": r.set_code,
            "full_name": r.full_name,
            "first_name": r.first_name or "",
            "surname": r.surname,
            "country": r.country,
            "is_overseas": _bool(r.country != "India"),
            "state_association": r.state_association or "",
            "date_of_birth": r.date_of_birth.isoformat(),
            "primary_role": r.primary_role,
            "is_wicketkeeper": _bool(r.primary_role == "WICKETKEEPER"),
            "batting_style": r.batting_style or "",
            "bowling_style": r.bowling_style or "",
            "previous_team_code": r.previous_team_code or "",
            "capped_status": r.capped_status,
            "reserve_price_inr_lakh": r.reserve_price_lakh,
            "source_code": "ipl2026_auction_list_pdf",
            "verification_status": "verified",
        }
        for r in sorted(list_rows, key=lambda r: r.list_sr_no)
    ]

    # Auction results: official embedded data, matched to auction-list rows.
    by_name: dict[str, list] = defaultdict(list)
    for r in list_rows:
        by_name[normalize_name(r.full_name)].append(r)
    results, matched = [], set()
    for p in sorted(sold, key=lambda p: (-p["winningBid"], p["displayName"])):
        name = p["displayName"].strip()
        candidates = by_name.get(normalize_name(name), [])
        method = "name_exact"
        if len(candidates) != 1:
            fuzzy = [
                r
                for r in list_rows
                if r.list_sr_no not in matched
                and is_possible_same_person(name, r.full_name)[0]
                and (r.country == "India") == (not p["isOverseas"])
            ]
            if len(fuzzy) != 1:
                raise ExtractionError(f"Cannot match sold player '{name}' to the auction list")
            candidates, method = fuzzy, "name_similar"
        row = candidates[0]
        if row.list_sr_no in matched:
            raise ExtractionError(f"Auction list row {row.list_sr_no} matched twice")
        matched.add(row.list_sr_no)
        key = f"{SEASON}:list:{row.list_sr_no}"
        if method == "name_similar":
            out.conflict(
                "auction_record",
                key,
                "name_spelling",
                [("auction_list_pdf", row.full_name), ("sold_page", name)],
                row.full_name,
                "Auction list spelling kept; matched on similar name, nationality and sale record.",
            )
        portal_role = {
            "Batter": "BATTER",
            "Bowler": "BOWLER",
            "All-Rounder": "ALL_ROUNDER",
            "Wicketkeeper": "WICKETKEEPER",
        }[p["role"]]
        if portal_role != row.primary_role:
            out.conflict(
                "player",
                key,
                "primary_role",
                [("auction_list_pdf", row.primary_role), ("sold_page", portal_role)],
                row.primary_role,
                "Auction list (registration document) role kept as "
                "canonical; portal role recorded here.",
            )
        portal_capped = "CAPPED" if p["capped"] else "UNCAPPED"
        if portal_capped != row.capped_status:
            out.conflict(
                "auction_record",
                key,
                "capped_status",
                [("auction_list_pdf", row.capped_status), ("sold_page", portal_capped)],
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
                    ("sold_page_nationality", p["nationality"]),
                    ("sold_page_isOverseas", p["isOverseas"]),
                ],
                _bool(list_overseas),
                "Overseas status follows nationality (non-Indian players are overseas). "
                "Both sources give a non-Indian nationality, so the portal flag is "
                "treated as a data-entry error and kept here for review.",
            )
        base_paise = crore_to_paise(
            p["basePriceDisplay"].replace("₹", "").replace("Cr", "").strip()
        )
        if base_paise != row.reserve_price_lakh * PAISE_PER_LAKH:
            out.conflict(
                "auction_record",
                key,
                "reserve_price",
                [
                    ("auction_list_pdf", f"{row.reserve_price_lakh} lakh"),
                    ("sold_page", p["basePriceDisplay"]),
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
                "role": portal_role,
                "capped": _bool(bool(p["capped"])),
                "base_price_inr_crore": p["basePriceDisplay"]
                .replace("₹", "")
                .replace("Cr", "")
                .strip(),
                "final_price_inr_crore": p["winningBidDisplay"]
                .replace("₹", "")
                .replace("Cr", "")
                .strip(),
                "status": "SOLD",
                "franchise_code": p["soldTeam"]["shortName"],
                "rtm_used": _bool(bool(p.get("rtmUsed"))),
                "matched_list_sr_no": row.list_sr_no,
                "match_method": method,
                "source_code": "ipl2026_auction_sold_page",
                "verification_status": "verified",
            }
        )
    out.tables["auction_results_2026"] = results

    # Published aggregate figures exactly as the sources state them.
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

    total = table["Total"]
    src = "ipl2026_retentions_article"
    figure("retention", "retained_players", total[1], "count", src, "Total row, No of Players")
    figure("retention", "retained_overseas", total[2], "count", src, "Total row, overseas")
    figure(
        "retention", "retained_spend", crore_to_paise(total[3]), "paise", src, f"{total[3]} crore"
    )
    figure(
        "retention", "remaining_purse", crore_to_paise(total[4]), "paise", src, f"{total[4]} crore"
    )
    figure("retention", "available_slots", total[5], "count", src, "Total row, Available Slots")
    figure(
        "retention", "available_overseas_slots", total[6], "count", src, "Total row, Overseas Slots"
    )
    figure("retention", "franchises", 10, "count", src, "'all 10 franchises confirming'")

    src = "ipl2026_auction_list_article"
    text = iplt20_html.visible_text(list_article)
    for metric, pattern in [
        ("registered_players", r"A total of ([\d,]+) players registered"),
        ("shortlisted_players", r"out of which (\d+) players were shortlisted"),
        ("shortlisted_indian", r"shortlisted; (\d+) Indian"),
        ("shortlisted_overseas", r"and (\d+) are overseas"),
        ("available_slots", r"compete for (\d+) available slots"),
        ("available_overseas_slots", r"including (\d+) spots reserved for overseas"),
    ]:
        m = re.search(pattern, text)
        if not m:
            raise ExtractionError(f"Figure {metric} not found in auction list announcement")
        figure("auction_list", metric, int(m.group(1).replace(",", "")), "count", src, m.group(0))
    for cells in iplt20_html.table_rows(list_article):
        if len(cells) == 3 and cells[0].isdigit():
            label = cells[1].lower().replace(" ", "_").replace("/", "_")
            metric = f"reserve_{label}_lakh" if label.isdigit() else label
            figure("auction_list", metric, int(cells[2]), "count", src, f"{cells[1]}: {cells[2]}")

    src = "ipl2026_auction_overview_page"
    meta = iplt20_html.meta_description(overview_page) or ""
    m = re.search(r"spend ₹([\d.]+) crore to sign (\d+) players \(including (\d+) overseas", meta)
    if not m:
        raise ExtractionError("Overview description figures not found")
    figure("auction_result", "total_spend", crore_to_paise(m.group(1)), "paise", src, m.group(0))
    figure("auction_result", "players_sold", int(m.group(2)), "count", src, m.group(0))
    figure("auction_result", "overseas_sold_text", int(m.group(3)), "count", src, m.group(0))
    m2 = re.search(r"₹(\d+)-crore salary cap", meta)
    if m2:
        figure(
            "retention",
            "total_purse_per_franchise",
            crore_to_paise(m2.group(1)),
            "paise",
            src,
            m2.group(0),
        )
    for label, metric in [
        ("Overseas Players Sold", "overseas_sold_tile"),
        ("Uncapped Players Sold", "uncapped_sold_tile"),
        ("Players Sold", "players_sold_tile"),
    ]:
        value = iplt20_html.stat_tile(overview_page, label)
        if value:
            figure("auction_result", metric, int(value), "count", src, f"{label} {value}")
    out.tables["published_figures_2026"] = figures

    # Cross-source conflicts on aggregates.
    fig = {(f["scope"], f["metric"]): int(f["value"]) for f in figures}
    computed_overseas_sold = sum(1 for r in results if r["is_overseas"] == "true")
    published = {
        "overview_and_sold_page_text": fig.get(("auction_result", "overseas_sold_text")),
        "overview_stat_tile": fig.get(("auction_result", "overseas_sold_tile")),
    }
    if any(v != computed_overseas_sold for v in published.values() if v is not None):
        out.conflict(
            "auction_event",
            f"{SEASON}:main",
            "overseas_players_sold",
            [
                *published.items(),
                (
                    "portal_isOverseas_flags",
                    sum(1 for r in results if r["portal_is_overseas_flag"] == "true"),
                ),
                ("nationality_based_count", computed_overseas_sold),
            ],
            computed_overseas_sold,
            "Count uses nationality (non-Indian equals overseas). One portal record (Rachin "
            "Ravindra, New Zealand) carries isOverseas=false, which explains the tile's 28. The "
            "nationality-based count agrees with the published narrative figure.",
        )
    by_sr = {r.list_sr_no: r for r in list_rows}
    uncapped_sold = sum(by_sr[r["matched_list_sr_no"]].capped_status == "UNCAPPED" for r in results)
    tile = fig.get(("auction_result", "uncapped_sold_tile"))
    if tile is not None and tile != uncapped_sold:
        out.conflict(
            "auction_event",
            f"{SEASON}:main",
            "uncapped_players_sold",
            [
                ("overview_stat_tile", tile),
                ("sold_page_capped_flags", sum(r["capped"] == "false" for r in results)),
                ("auction_list_capped_status", uncapped_sold),
            ],
            uncapped_sold,
            "Auction list capped status is canonical (see capped_status conflicts for the "
            "players the portal marks capped). The tile matches the portal flags.",
        )
    for season_row in season_rows:
        code = season_row["franchise_code"]
        if not season_row["post_auction_overseas_count"]:
            continue
        bought_os = sum(
            1 for r in results if r["franchise_code"] == code and r["is_overseas"] == "true"
        )
        computed = int(season_row["retained_overseas_count"]) + bought_os
        published_os = int(season_row["post_auction_overseas_count"])
        if computed != published_os:
            flag_based = int(season_row["retained_overseas_count"]) + sum(
                1
                for r in results
                if r["franchise_code"] == code and r["portal_is_overseas_flag"] == "true"
            )
            explained = flag_based == published_os
            out.conflict(
                "franchise_season",
                f"{SEASON}:{code}",
                "post_auction_overseas_count",
                [
                    ("overview_team_tile", published_os),
                    ("retained_overseas_plus_overseas_buys", computed),
                    ("using_portal_isOverseas_flags", flag_based),
                ],
                computed if explained else None,
                "Explained by the portal isOverseas flag error (see player conflicts). "
                "Nationality-based count used."
                if explained
                else "Player-level records give a different count from the official team "
                "tile and no source explains it. Left open for review; the tile value is "
                "stored as published.",
            )

    shortlisted = fig[("auction_list", "shortlisted_players")]
    if shortlisted != len(list_rows):
        counts = Counter(r.country == "India" for r in list_rows)
        out.conflict(
            "auction_list",
            f"{SEASON}:main",
            "player_count",
            [
                ("announcement_9_dec_2025", shortlisted),
                ("auction_list_pdf", len(list_rows)),
                ("pdf_indian", counts[True]),
                ("pdf_overseas", counts[False]),
            ],
            len(list_rows),
            "The cached auction list PDF has more rows than the announcement. Every PDF row "
            "is imported because each is an official registration record; the announced "
            "figure is kept for reference. Confirm against the official addendum.",
        )
    out.tables["source_conflicts_2026"] = out.conflicts
    return out


def write_csvs(extraction: Extraction, target: Path) -> dict[str, int]:
    target.mkdir(parents=True, exist_ok=True)
    counts = {}
    for name, rows in extraction.tables.items():
        if not rows:
            continue
        path = target / f"{name}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        counts[name] = len(rows)
    return counts
