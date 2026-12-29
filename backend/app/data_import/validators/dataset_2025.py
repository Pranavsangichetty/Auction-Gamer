"""Schema validation and reconciliation for the IPL 2025 dataset.

Reuses the 2026 report types and row checks. Every check must hold exactly or be covered by a
documented entry in source_conflicts_2025.csv. Money is compared in integer paise.
"""

import hashlib
from collections import Counter, defaultdict
from pathlib import Path

from app.data_import.normalizers.money import crore_to_paise, lakh_to_paise
from app.data_import.validators.dataset import (
    BOOL,
    CAPPED,
    ROLES,
    VERIFICATION,
    Check,
    Dataset,
    FileSpec,
    ValidationReport,
    read_csv,
)

MAX_RETENTIONS = 6  # official: Player Regulations 2025-27
RESERVE_BRACKETS_LAKH = {30, 40, 50, 75, 100, 125, 150, 200}  # official list announcement

FILES: dict[str, FileSpec] = {
    "data_sources": FileSpec(
        (
            "source_code",
            "title",
            "publisher",
            "url",
            "source_kind",
            "content_type",
            "retrieved_at_utc",
        ),
        ("published_on", "sha256", "terms_note"),
    ),
    "franchises": FileSpec(
        ("franchise_code", "franchise_name", "is_active", "source_code", "verification_status"),
        (
            "city",
            "ipl_profile_url",
            "official_website",
            "logo_asset_ref",
            "logo_license_note",
            "notes",
        ),
    ),
    "franchise_seasons_2025": FileSpec(
        (
            "franchise_code",
            "season",
            "total_purse_inr_crore",
            "retained_spend_inr_crore",
            "remaining_purse_inr_crore",
            "retained_player_count",
            "retained_overseas_count",
            "post_auction_purse_inr_crore",
            "post_auction_squad_size",
            "post_auction_overseas_count",
            "source_code",
            "verification_status",
        ),
        ("post_auction_source_code", "notes"),
    ),
    "auction_list_2025": FileSpec(
        (
            "list_sr_no",
            "full_name",
            "country",
            "is_overseas",
            "date_of_birth",
            "primary_role",
            "capped_status",
            "reserve_price_inr_lakh",
            "source_code",
            "verification_status",
        ),
        (
            "set_no",
            "set_code",
            "state_association",
            "is_wicketkeeper",
            "batting_style",
            "bowling_style",
            "previous_team_code",
            "rtm_franchise_code",
        ),
    ),
    "auction_results_2025": FileSpec(
        (
            "portal_player_id",
            "display_name",
            "is_overseas",
            "final_price_inr_crore",
            "franchise_code",
            "matched_list_sr_no",
            "source_code",
            "verification_status",
        ),
        (
            "ipl_profile_uuid",
            "nationality",
            "portal_is_overseas_flag",
            "role",
            "capped",
            "base_price_inr_crore",
            "status",
            "rtm_used",
            "match_method",
        ),
    ),
    "published_figures_2025": FileSpec(
        ("season", "scope", "metric", "value", "unit", "source_code"), ("source_text",)
    ),
    "source_conflicts_2025": FileSpec(
        ("season", "entity_type", "entity_key", "field", "observed", "status", "resolution_note"),
        ("chosen_value",),
    ),
}


def _row_errors(name: str, i: int, row: dict[str, str], sources: set[str]) -> list[str]:
    where = f"{name}.csv row {i + 2}"
    errs = [
        f"{where}: required column '{c}' is empty" for c in FILES[name].required if not row.get(c)
    ]
    if row.get("verification_status") and row["verification_status"] not in VERIFICATION:
        errs.append(f"{where}: verification_status '{row['verification_status']}' invalid")
    for key in ("source_code", "post_auction_source_code"):
        if row.get(key) and name != "data_sources" and row[key] not in sources:
            errs.append(f"{where}: unknown {key} '{row[key]}'")
    for key in (
        "is_overseas",
        "is_active",
        "is_wicketkeeper",
        "capped",
        "rtm_used",
        "portal_is_overseas_flag",
    ):
        if row.get(key) and row[key] not in BOOL:
            errs.append(f"{where}: {key} must be true or false")
    for key, value in row.items():
        if not value:
            continue
        try:
            if key.endswith("_inr_crore"):
                crore_to_paise(value)
            elif key.endswith("_inr_lakh"):
                lakh_to_paise(value)
            elif key in (
                "season",
                "list_sr_no",
                "set_no",
                "value",
                "matched_list_sr_no",
            ) or key.endswith(("_count", "_squad_size")):
                int(value)
        except ValueError:
            errs.append(f"{where}: {key} '{value}' is not a valid number")
    if row.get("primary_role") and row["primary_role"] not in ROLES:
        errs.append(f"{where}: primary_role invalid")
    if row.get("capped_status") and row["capped_status"] not in CAPPED:
        errs.append(f"{where}: capped_status invalid")
    return errs


def load_dataset(data_dir: Path) -> Dataset:
    report = ValidationReport()
    tables: dict[str, list[dict[str, str]]] = {}
    for name, spec in FILES.items():
        path = data_dir / f"{name}.csv"
        if not path.exists():
            report.errors.append(f"Missing file {path.name}")
            continue
        report.manifest[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        rows = read_csv(path)
        missing = [c for c in spec.required if rows and c not in rows[0]]
        if missing:
            report.errors.append(f"{path.name}: missing columns {missing}")
        tables[name] = rows
        report.counts[name] = len(rows)
    if report.errors:
        return Dataset(tables, report)
    sources = {r["source_code"] for r in tables["data_sources"]}
    for name, rows in tables.items():
        for i, row in enumerate(rows):
            report.errors.extend(_row_errors(name, i, row, sources))
    if not report.errors:
        _reconcile(tables, report)
    return Dataset(tables, report)


def _reconcile(t: dict[str, list[dict[str, str]]], report: ValidationReport) -> None:
    conflicts = {
        (c["entity_type"], c["entity_key"], c["field"]) for c in t["source_conflicts_2025"]
    }
    figures = {(f["scope"], f["metric"]): int(f["value"]) for f in t["published_figures_2025"]}

    def check(name, expected, actual, conflict_key=None):
        if expected == actual:
            status = "pass"
        elif conflict_key is not None and conflict_key in conflicts:
            status = "documented_conflict"
        else:
            status = "fail"
        report.checks.append(Check(name, expected, actual, status))

    codes = [f["franchise_code"] for f in t["franchises"]]
    check("franchise_count", 10, len(set(codes)))
    seasons = {r["franchise_code"]: r for r in t["franchise_seasons_2025"]}
    check("franchise_season_rows", set(codes), set(seasons))

    alist = t["auction_list_2025"]
    srs = [int(r["list_sr_no"]) for r in alist]
    check("list_serials_unique", len(srs), len(set(srs)))
    check("list_serials_contiguous", list(range(1, len(srs) + 1)), sorted(srs))
    check(
        "reserve_prices_in_published_brackets",
        0,
        sum(1 for r in alist if int(r["reserve_price_inr_lakh"]) not in RESERVE_BRACKETS_LAKH),
    )
    check(
        "list_count_published",
        figures[("auction_list", "total_players")],
        len(alist),
        ("auction_list", "2025:main", "total_players"),
    )
    for bracket in sorted(RESERVE_BRACKETS_LAKH):
        key = ("auction_list", f"reserve_{bracket}_lakh")
        if key in figures:
            check(
                f"list_reserve_{bracket}_published",
                figures[key],
                sum(1 for r in alist if int(r["reserve_price_inr_lakh"]) == bracket),
                ("auction_list", "2025:main", f"reserve_{bracket}_lakh"),
            )

    results = t["auction_results_2025"]
    matched = [int(r["matched_list_sr_no"]) for r in results]
    check("results_match_distinct_list_rows", len(matched), len(set(matched)))
    check("results_match_existing_rows", 0, len(set(matched) - set(srs)))
    check("players_sold_published", figures[("auction_event", "players_sold")], len(results))
    # Overseas follows nationality. Two portal flags disagree with their own nationality field
    # and are recorded in source_conflicts_2025.csv; counting by nationality matches the
    # published total.
    check(
        "overseas_sold_published",
        figures[("auction_event", "overseas_players_sold")],
        sum(1 for r in results if r["is_overseas"] == "true"),
    )
    spend = defaultdict(int)
    bought = Counter()
    for r in results:
        spend[r["franchise_code"]] += crore_to_paise(r["final_price_inr_crore"])
        bought[r["franchise_code"]] += 1
    check("total_spend_published", figures[("auction_event", "total_spend")], sum(spend.values()))
    purse = figures[("regulations", "auction_purse")]
    for code, s in seasons.items():
        total = crore_to_paise(s["total_purse_inr_crore"])
        retained_spend = crore_to_paise(s["retained_spend_inr_crore"])
        remaining = crore_to_paise(s["remaining_purse_inr_crore"])
        check(f"{code}_total_purse_is_regulation_purse", purse, total)
        check(f"{code}_remaining_equals_total_minus_retained", total - retained_spend, remaining)
        check(
            f"{code}_post_purse_equals_remaining_minus_spend",
            remaining - spend[code],
            crore_to_paise(s["post_auction_purse_inr_crore"]),
        )
        check(
            f"{code}_squad_equals_retained_plus_bought",
            int(s["post_auction_squad_size"]),
            int(s["retained_player_count"]) + bought[code],
        )
        check(
            f"{code}_retentions_within_regulation",
            True,
            int(s["retained_player_count"]) <= MAX_RETENTIONS,
        )
