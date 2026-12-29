# IPL 2026 Dataset

This folder holds **facts extracted from official IPL sources** (Phase 2) plus header-only templates for future imports. Nothing here was typed in by hand or estimated: every row was produced by the extraction step from a cached official document and every row names its source.

Raw source documents are **not** stored in the repository. The BCCI terms of use prohibit reproducing site content, so PDFs and HTML pages live only in the git-ignored `data/_source_cache/` folder. `data_sources.csv` records each document's URL, publication date, retrieval time and SHA-256 checksum so the extraction can be reproduced and audited.

## Pipeline

```powershell
cd backend
uv run python -m app.data_import.cli fetch            # download official sources into data/_source_cache/
uv run python -m app.data_import.cli extract          # cached sources -> the CSVs in this folder
uv run python -m app.data_import.cli validate         # schema and reconciliation checks, no database writes
uv run python -m app.data_import.cli import --dry-run # full import inside a transaction, then roll back
uv run python -m app.data_import.cli import           # transactional, idempotent import
```

The import uses the IPL 2026 profile in `backend/app/data_import/seasons.py` (`--season 2026` is the default). IPL 2025 has its own folder, extractor, validator and profile (see `data/ipl_2025/README.md`). Other seasons have none yet, so `--season 2022` is refused rather than importing anything.

## Data files

| File | Rows | Content | Source |
|---|---:|---|---|
| `data_sources.csv` | 8 | URL, publisher, publication date, retrieval time, checksum and terms note per source | Registry in `backend/app/data_import/sources/registry.py` |
| `franchises.csv` | 10 | Code, official name, city where the name states it, IPL profile URL | Official auction data and teams page |
| `franchise_seasons_2026.csv` | 10 | Retained counts, retained spend, auction purse, open slots, post-auction purse and squad | Retention announcement (15 Nov 2025) and auction overview |
| `retained_players_2026.csv` | 173 | Retained and traded-in players with retention amount | Playing Squad PDF, cross-checked against the announcement |
| `released_players_2026.csv` | 71 | Released players with the published deduction | Released Players PDF |
| `auction_list_2026.csv` | 369 | Official auction register: identity, role, styles, capped status, reserve price | Auction List PDF (9 Dec 2025) |
| `auction_results_2026.csv` | 77 | Sold players with buyer and final price, linked to the auction list | Official auction sold page |
| `published_figures_2026.csv` | 32 | Totals exactly as published, used as validation targets | Announcements and overview |
| `source_conflicts_2026.csv` | 38 | Every disagreement between sources, the value used and why | Extraction step |

## Column conventions

- **Money** columns end in `_inr_crore` or `_inr_lakh` and hold exact decimal text as published. The importer converts them to 64-bit integer paise and rejects any value that does not convert exactly.
- **Booleans** are `true` or `false`. A blank means not published, never false.
- **Dates** are ISO-8601 (`YYYY-MM-DD`); timestamps are UTC with a `Z` suffix.
- **`source_code`** must match a row in `data_sources.csv`.
- **`verification_status`** is one of `verified`, `unverified`, `conflicting` or `missing`.
- Blank cells stay NULL in the database with their status. Missing is never converted to zero.

## Templates

`templates/` holds header-only templates for every file type: players, franchises, player statistics, retained players, released players, auction list and auction results. They contain no data. Validation rules for each column are in `docs/IPL_2026_DATA.md` and are enforced by `backend/app/data_import/validators/dataset.py`.

## Known gaps

- **Player statistics:** none imported. No statistics source with confirmed reuse terms has been processed yet, so `player_statistics_template.csv` remains empty.
- **Identity for retained players:** the official squad list gives only name, overseas flag and amount. These players have no date of birth, country or role until a further official source is imported.
- **Unsold outcomes:** inferred from absence in the official sold records. The portal's unsold list is rendered client-side and could not be fetched reproducibly.
