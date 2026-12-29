"""Per-season import profiles.

The import framework (transactional upserts, the player resolver, provenance rows and the
import-run log) is shared. What differs between seasons is the official source documents and
therefore the extractor and CSV schema, so each season registers a profile that names its own
dataset code, event, dates, data directory and importer. Adding IPL 2022 later means adding a
profile, an extractor and a validator for that season's documents; nothing existing changes.

Only seasons whose data has been extracted from reviewed sources have a profile. There is no
profile for 2022 to 2025 or 2027 yet, so those seasons cannot be imported by accident.
"""

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class SeasonImportProfile:
    season: int
    dataset_code: str
    event_code: str
    auction_type: str  # MINI or MEGA, as stated by the reviewed source
    retention_date: date
    auction_date: date
    data_dir: Path
    importer_module: str
    importer_version: str

    def run_import(self) -> Callable:
        return importlib.import_module(self.importer_module).run_import


PROFILES: dict[int, SeasonImportProfile] = {
    2026: SeasonImportProfile(
        season=2026,
        dataset_code="ipl-2026-official",
        event_code="IPL_2026_MINI",
        auction_type="MINI",
        retention_date=date(2025, 11, 15),
        auction_date=date(2025, 12, 16),
        data_dir=PROJECT_ROOT / "data" / "ipl_2026",
        importer_module="app.data_import.importers.ipl_2026",
        importer_version="ipl_2026/1",
    ),
}


def profile_for(season: int) -> SeasonImportProfile:
    try:
        return PROFILES[season]
    except KeyError:
        raise ValueError(
            f"No import profile for IPL {season}. Extract and review that season's official "
            "sources first; see data/ipl_2026/templates for the CSV layout."
        ) from None
