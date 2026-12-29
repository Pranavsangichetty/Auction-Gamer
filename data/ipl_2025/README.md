# IPL 2025 Dataset

This folder holds **facts extracted from official IPL sources** for the TATA IPL 2025 mega auction (Jeddah, 24 and 25 November 2024). Every row was produced by `app/data_import/extract_2025.py` from a cached official document and names its source. Nothing was typed in by hand or estimated.

Raw documents stay in the git-ignored `data/_source_cache/`. The BCCI terms of use prohibit redistributing site content, so only URLs, checksums and extracted facts are committed.

## Pipeline

```powershell
uv run python -m app.data_import.cli fetch --season 2025            # cache official sources
uv run python -m app.data_import.cli extract --season 2025          # cached sources -> the CSVs here
uv run python -m app.data_import.cli validate --season 2025         # reconciliation, no writes
uv run python -m app.data_import.cli import --season 2025 --dry-run # import, then roll back
uv run python -m app.data_import.cli import --season 2025           # transactional and idempotent
```

## Sources

| Code | Document |
|---|---|
| `ipl2025_auction_list_pdf` | TATA IPL 2025 Auction List, dated 19.11.24 (577 rows) |
| `ipl2025_auction_list_article` | TATA IPL 2025 Player Auction List Announced, 15 November 2024 (category and reserve-price counts) |
| `ipl2025_auction_overview_page` | iplt20.com/auction/2025: the 182 sold players and per-team totals |
| `ipl2025_player_regulations` | IPL Governing Council announces TATA IPL Player Regulations 2025-27 (purse and retention limits) |
| `ipl_teams_page` | iplt20.com/teams (franchise profile links) |

## Data files

| File | Rows | Notes |
|---|---:|---|
| `data_sources.csv` | 5 | URL, retrieval time, checksum and terms note per source |
| `franchises.csv` | 10 | Identity only; reused from 2026 on import |
| `franchise_seasons_2025.csv` | 10 | Purse ₹120 crore, retention spend, auction purse, retained counts, post-auction purse and squad |
| `auction_list_2025.csv` | 577 | Registration, reserve price, 2024 team and RTM eligibility |
| `auction_results_2025.csv` | 182 | Buyer, price and RTM use, matched to list rows |
| `published_figures_2025.csv` | 19 | Totals exactly as published |
| `source_conflicts_2025.csv` | 58 | Every disagreement, with the value kept or an open status |

## How the franchise figures are derived

The official team totals give purse total, retention spend, purse spent and remaining, squad size and players bought. From them:
- auction purse = regulation purse (₹120 crore) minus retention spend;
- retained players = squad size minus players bought;
- retained overseas = overseas in the squad minus overseas players bought.

The validator checks that each franchise's post-auction purse equals its auction purse minus its purchases, and that squad size equals retained plus bought. Both hold for all ten franchises, and total spend matches the published ₹639.15 crore.

## Known gaps

- **Retained player names are not published** in the reviewed official sources. No official 2025 retention announcement was found on iplt20.com. The 46 retained players are counted but unnamed, so no retained roster rows exist and a 2025 auction cannot build carry-over squads. This is the open conflict `2025:all retained_player_names`.
- **Squad maximum, overseas maximum and the no-overspend rule** are not stated in any reviewed 2025 source.
- **List size:** the announcement (15 November) counts 574 players; the list PDF (19 November) has 577. The PDF is used and the difference is a documented conflict.
- **Overseas flags:** two sold players have a non-Indian nationality but a portal flag of not overseas. Overseas status follows nationality, which matches the published 62 overseas players sold.
- **Duplicate name:** two registrations are named Akash Singh (#220 bowler and #341 wicketkeeper). The sold bowler was matched to #220 by role and recorded as a conflict.
