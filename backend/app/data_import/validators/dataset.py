"""CSV schema validation and cross-source reconciliation for the IPL 2026 dataset.

A dataset passes only when every row is well-formed and every reconciliation check either
holds exactly or is covered by a documented entry in source_conflicts_2026.csv.
"""

import csv
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from app.data_import.normalizers.money import MoneyError, crore_to_paise, lakh_to_paise
from app.data_import.normalizers.names import normalize_name

VERIFICATION = {"verified", "unverified", "conflicting", "missing"}
BOOL = {"true", "false"}
ROLES = {"BATTER", "BOWLER", "ALL_ROUNDER", "WICKETKEEPER"}
CAPPED = {"CAPPED", "UNCAPPED", "ASSOCIATE"}
SQUAD_MAX = 25  # official, retention announcement
OVERSEAS_MAX = 8  # derived from official retention table (Phase 0.1, R-05)


@dataclass(frozen=True)
class FileSpec:
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()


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
    "franchise_seasons_2026": FileSpec(
        (
            "franchise_code",
            "season",
            "retained_player_count",
            "retained_overseas_count",
            "source_code",
            "verification_status",
        ),
        (
            "retained_spend_inr_crore",
            "remaining_purse_inr_crore",
            "total_purse_inr_crore",
            "available_slots",
            "available_overseas_slots",
            "post_auction_purse_inr_crore",
            "post_auction_squad_size",
            "post_auction_overseas_count",
            "post_auction_source_code",
            "notes",
        ),
    ),
    "retained_players_2026": FileSpec(
        (
            "franchise_code",
            "season",
            "player_name",
            "is_overseas",
            "is_traded_in",
            "source_code",
            "verification_status",
        ),
        ("retention_amount_inr_lakh", "notes"),
    ),
    "released_players_2026": FileSpec(
        (
            "franchise_code",
            "season",
            "player_name",
            "is_overseas",
            "source_code",
            "verification_status",
        ),
        ("previous_contract_inr_lakh", "notes"),
    ),
    "auction_list_2026": FileSpec(
        (
            "list_sr_no",
            "full_name",
            "surname",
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
            "first_name",
            "state_association",
            "is_wicketkeeper",
            "batting_style",
            "bowling_style",
            "previous_team_code",
        ),
    ),
    "auction_results_2026": FileSpec(
        (
            "portal_player_id",
            "display_name",
            "nationality",
            "is_overseas",
            "base_price_inr_crore",
            "final_price_inr_crore",
            "status",
            "franchise_code",
            "matched_list_sr_no",
            "match_method",
            "source_code",
            "verification_status",
        ),
        ("ipl_profile_uuid", "portal_is_overseas_flag", "role", "capped", "rtm_used"),
    ),
    "published_figures_2026": FileSpec(
        ("season", "scope", "metric", "value", "unit", "source_code"), ("source_text",)
    ),
    "source_conflicts_2026": FileSpec(
        ("season", "entity_type", "entity_key", "field", "observed", "status", "resolution_note"),
        ("chosen_value",),
    ),
}


@dataclass
class Check:
    name: str
    expected: object
    actual: object
    status: str  # pass | fail | documented_conflict
    detail: str = ""


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    manifest: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors and all(c.status != "fail" for c in self.checks)

    @property
    def manifest_sha256(self) -> str:
        joined = "\n".join(f"{k}:{v}" for k, v in sorted(self.manifest.items()))
        return hashlib.sha256(joined.encode()).hexdigest()

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "errors": self.errors,
            "counts": self.counts,
            "manifest_sha256": self.manifest_sha256,
            "checks": [c.__dict__ for c in self.checks],
        }


@dataclass
class Dataset:
    tables: dict[str, list[dict[str, str]]]
    report: ValidationReport


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(fh)]


def _row_errors(name: str, i: int, row: dict[str, str], sources: set[str]) -> list[str]:
    where = f"{name}.csv row {i + 2}"
    spec = FILES[name]
    errs = [f"{where}: required column '{c}' is empty" for c in spec.required if not row.get(c)]
    if "verification_status" in row and row["verification_status"] not in VERIFICATION:
        errs.append(f"{where}: verification_status '{row['verification_status']}' invalid")
    for key in ("source_code", "post_auction_source_code"):
        if row.get(key) and name != "data_sources" and row[key] not in sources:
            errs.append(f"{where}: unknown {key} '{row[key]}'")
    for key in (
        "is_overseas",
        "is_traded_in",
        "is_active",
        "is_wicketkeeper",
        "capped",
        "rtm_used",
        "portal_is_overseas_flag",
    ):
        if row.get(key) and row[key] not in BOOL:
            errs.append(f"{where}: {key} must be true or false, got '{row[key]}'")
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
            ) or key.endswith(("_count", "_slots", "_squad_size")):
                int(value)
        except (MoneyError, ValueError):
            errs.append(f"{where}: {key} '{value}' is not a valid number")
    if row.get("primary_role") and row["primary_role"] not in ROLES:
        errs.append(f"{where}: primary_role '{row['primary_role']}' invalid")
    if row.get("capped_status") and row["capped_status"] not in CAPPED:
        errs.append(f"{where}: capped_status '{row['capped_status']}' invalid")
    if row.get("date_of_birth"):
        try:
            date.fromisoformat(row["date_of_birth"])
        except ValueError:
            errs.append(f"{where}: date_of_birth '{row['date_of_birth']}' is not ISO-8601")
    return errs


def load_and_validate(data_dir: Path) -> ValidationReport:
    return load_dataset(data_dir).report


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
        header = set(rows[0].keys()) if rows else set()
        missing = [c for c in spec.required if c not in header]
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
    if report.errors:
        return Dataset(tables, report)
    _reconcile(tables, report)
    return Dataset(tables, report)


def _reconcile(t: dict[str, list[dict[str, str]]], report: ValidationReport) -> None:
    conflicts = {
        (c["entity_type"], c["entity_key"], c["field"]) for c in t["source_conflicts_2026"]
    }
    figures = {(f["scope"], f["metric"]): int(f["value"]) for f in t["published_figures_2026"]}

    def check(name, expected, actual, conflict_key=None, detail=""):
        if expected == actual:
            status = "pass"
        elif conflict_key is not None and conflict_key in conflicts:
            status = "documented_conflict"
        else:
            status = "fail"
        report.checks.append(Check(name, expected, actual, status, detail))

    franchises = t["franchises"]
    codes = [f["franchise_code"] for f in franchises]
    check("franchise_count", 10, len(franchises))
    check("franchise_codes_unique", len(codes), len(set(codes)))
    check("franchise_count_published", figures[("retention", "franchises")], len(franchises))

    seasons = t["franchise_seasons_2026"]
    per_code = Counter(s["franchise_code"] for s in seasons)
    check("one_season_record_per_franchise", {c: 1 for c in codes}, dict(per_code))

    retained = t["retained_players_2026"]
    released = t["released_players_2026"]
    r_by = defaultdict(list)
    for r in retained:
        r_by[r["franchise_code"]].append(r)
    total_purse = figures.get(("retention", "total_purse_per_franchise"))
    for s in seasons:
        code = s["franchise_code"]
        rows = r_by[code]
        n, os_n = int(s["retained_player_count"]), int(s["retained_overseas_count"])
        check(f"{code}.retained_rows_match_count", n, len(rows))
        check(
            f"{code}.retained_overseas_rows_match_count",
            os_n,
            sum(r["is_overseas"] == "true" for r in rows),
        )
        spend = crore_to_paise(s["retained_spend_inr_crore"])
        remaining = crore_to_paise(s["remaining_purse_inr_crore"])
        check(
            f"{code}.spend_plus_remaining_equals_total_purse",
            crore_to_paise(s["total_purse_inr_crore"]),
            spend + remaining,
        )
        if total_purse is not None:
            check(
                f"{code}.total_purse_matches_published",
                total_purse,
                crore_to_paise(s["total_purse_inr_crore"]),
            )
        row_sum = sum(
            lakh_to_paise(r["retention_amount_inr_lakh"])
            for r in rows
            if r["retention_amount_inr_lakh"]
        )
        check(
            f"{code}.retained_rows_sum_to_spend",
            spend,
            row_sum,
            ("franchise_season", f"2026:{code}", "retained_spend"),
        )
        check(f"{code}.available_slots", SQUAD_MAX - n, int(s["available_slots"]))
        check(
            f"{code}.available_overseas_slots",
            OVERSEAS_MAX - os_n,
            int(s["available_overseas_slots"]),
        )

    sums = {
        "retained_players": sum(int(s["retained_player_count"]) for s in seasons),
        "retained_overseas": sum(int(s["retained_overseas_count"]) for s in seasons),
        "retained_spend": sum(crore_to_paise(s["retained_spend_inr_crore"]) for s in seasons),
        "remaining_purse": sum(crore_to_paise(s["remaining_purse_inr_crore"]) for s in seasons),
        "available_slots": sum(int(s["available_slots"]) for s in seasons),
        "available_overseas_slots": sum(int(s["available_overseas_slots"]) for s in seasons),
    }
    for metric, value in sums.items():
        check(f"total.{metric}", figures[("retention", metric)], value)
    check("total.retained_rows", figures[("retention", "retained_players")], len(retained))

    # Retained and released lists must not contradict each other for the same franchise.
    retained_keys = {(r["franchise_code"], normalize_name(r["player_name"])) for r in retained}
    contradictions = sorted(
        f"{r['franchise_code']}:{r['player_name']}"
        for r in released
        if (r["franchise_code"], normalize_name(r["player_name"])) in retained_keys
    )
    check("retained_and_released_disjoint_per_franchise", [], contradictions)
    dup_retained = [
        k for k, v in Counter(normalize_name(r["player_name"]) for r in retained).items() if v > 1
    ]
    check("no_player_retained_twice", [], dup_retained)

    # Auction list and results.
    alist = t["auction_list_2026"]
    srs = [int(r["list_sr_no"]) for r in alist]
    check("auction_list_serials_unique_and_contiguous", list(range(1, len(alist) + 1)), sorted(srs))
    check(
        "auction_list_count_vs_announcement",
        figures[("auction_list", "shortlisted_players")],
        len(alist),
        ("auction_list", "2026:main", "player_count"),
    )
    check(
        "auction_list_overseas_flag_follows_country",
        0,
        sum((r["country"] != "India") != (r["is_overseas"] == "true") for r in alist),
    )
    allowed = {
        int(k.split("_")[1])
        for (scope, k) in figures
        if scope == "auction_list" and k.startswith("reserve_")
    }
    check(
        "reserve_prices_in_published_brackets",
        [],
        sorted({int(r["reserve_price_inr_lakh"]) for r in alist} - allowed),
    )

    results = t["auction_results_2026"]
    check("players_sold", figures[("auction_result", "players_sold")], len(results))
    check(
        "total_spend",
        figures[("auction_result", "total_spend")],
        sum(crore_to_paise(r["final_price_inr_crore"]) for r in results),
    )
    check(
        "overseas_sold_vs_published_text",
        figures[("auction_result", "overseas_sold_text")],
        sum(r["is_overseas"] == "true" for r in results),
    )
    if ("auction_result", "overseas_sold_tile") in figures:
        check(
            "overseas_sold_vs_published_tile",
            figures[("auction_result", "overseas_sold_tile")],
            sum(r["is_overseas"] == "true" for r in results),
            ("auction_event", "2026:main", "overseas_players_sold"),
        )
    if ("auction_result", "uncapped_sold_tile") in figures:
        by_sr = {int(r["list_sr_no"]): r for r in alist}
        check(
            "uncapped_sold_vs_published_tile",
            figures[("auction_result", "uncapped_sold_tile")],
            sum(
                by_sr[int(r["matched_list_sr_no"])]["capped_status"] == "UNCAPPED" for r in results
            ),
            ("auction_event", "2026:main", "uncapped_players_sold"),
            detail="Uses the auction list's capped status.",
        )
    matched = [int(r["matched_list_sr_no"]) for r in results]
    check("sold_rows_link_to_distinct_list_rows", len(matched), len(set(matched)))
    check(
        "sold_rows_link_by_exact_name",
        [],
        sorted(r["display_name"] for r in results if r["match_method"] != "name_exact"),
    )
    known = {f["franchise_code"] for f in franchises}
    check("sold_franchises_known", [], sorted({r["franchise_code"] for r in results} - known))

    # Post-auction reconciliation per franchise.
    by_list = {int(r["list_sr_no"]): r for r in alist}
    for s in seasons:
        code = s["franchise_code"]
        bought = [r for r in results if r["franchise_code"] == code]
        spent = sum(crore_to_paise(r["final_price_inr_crore"]) for r in bought)
        bought_os = sum(
            by_list[int(r["matched_list_sr_no"])]["is_overseas"] == "true" for r in bought
        )
        if s["post_auction_purse_inr_crore"]:
            check(
                f"{code}.post_auction_purse",
                crore_to_paise(s["post_auction_purse_inr_crore"]),
                crore_to_paise(s["remaining_purse_inr_crore"]) - spent,
            )
        if s["post_auction_squad_size"]:
            check(
                f"{code}.post_auction_squad_size",
                int(s["post_auction_squad_size"]),
                int(s["retained_player_count"]) + len(bought),
            )
        if s["post_auction_overseas_count"]:
            check(
                f"{code}.post_auction_overseas_count",
                int(s["post_auction_overseas_count"]),
                int(s["retained_overseas_count"]) + bought_os,
                ("franchise_season", f"2026:{code}", "post_auction_overseas_count"),
            )
        check(
            f"{code}.bought_within_available_slots", True, len(bought) <= int(s["available_slots"])
        )
