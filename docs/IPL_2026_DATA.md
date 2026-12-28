# IPL 2026 Historical Data Import and Integrity

## Source hierarchy

1. Official IPL/BCCI publications, auction portal, regulations and official match scorecards.
2. Official franchise announcements for franchise-specific retained/traded squad details.
3. Reputable statistical providers only as secondary sources, with explicit source labels.
4. Community databases only as discovery leads, never sole authority for production facts.

Useful starting references:
- Official 2026 retention announcement: https://www.iplt20.com/news/article/tata-ipl-2026-player-retentions-announced
- Official IPL 2026 auction portal: https://www.iplt20.com/auction/2026
- IPL 2025–27 player regulations announcement: https://www.iplt20.com/news/article/ipl-governing-council-announces-tata-ipl-player-regulations-2025-27
- Official 2026 match playing conditions PDF: https://documents.iplt20.com/bcci/documents/1774265031558_TATA_IPL_2026_Match_Playing_Conditions.pdf

At retrieval time, capture URL, page title, publisher, retrieval timestamp in UTC, publication date if available, checksum for downloaded files and verification status. Confirm rights/terms before bulk reuse.

## Historical event facts currently sourceable

The official retention announcement reports 173 retained players including 49 overseas, ₹237.55 crore combined auction purse and 77 available slots. The auction portal reports 77 sold players, including 29 overseas, with aggregate spend around ₹215.45 crore. Treat these as event-level facts, not as a substitute for complete player-level data.

No player-level CSV rows are pre-populated in this starter pack. The importer must not manufacture a player pool or fill missing statistics with guesses.

## Data separation

- `players`: canonical identity, stable internal ID, display name, normalized name, nationality, primary role and verified identity references.
- `player_season_stats`: season, competition, player ID, metric schema version, metric values, sample size and source.
- `player_auction_records`: historical auction event, player, reserve price, outcome, buyer franchise, final price and official source. Full definition in `DATABASE.md`.
- `franchise_season_rosters`: retained, traded, auction-acquired and replacement players per season with effective dates and source. Full definition in `DATABASE.md`.
- `data_sources`: URL, publisher, retrieval time, publication time, license note and checksum.
- `dataset_versions`: immutable manifest, import timestamp, checksum, reviewer and approval status.

Do not overwrite canonical player identity when importing a new season. Do not place season-specific stats in the canonical player row.

## Import workflow

1. Acquire source document/data from permitted official or trustworthy source.
2. Save raw file unchanged in a versioned raw-data area.
3. Record URL, retrieval timestamp, publisher and SHA-256.
4. Parse to staging tables.
5. Normalize names and roles while retaining source text.
6. Resolve identity collisions manually; never auto-merge ambiguous players.
7. Validate schema, units, nullability, ranges and cross-source consistency.
8. Mark each field `verified`, `unverified`, `conflicting` or `missing`.
9. Generate discrepancy report for human review.
10. Approve and promote an immutable dataset version.
11. Freeze dataset version on each auction.

## Data quality rules

- No invented player names, prices, stats, nationalities or outcomes.
- Missing values remain NULL with a reason code.
- Zero is a real measured value, not a missing-value substitute.
- Store units and source per metric.
- Validate innings, balls, overs, runs and wickets using source-specific semantics.
- Do not infer player role solely from name or one match.
- Validate overseas status against a reliable eligibility source.
- Preserve raw values and normalized values separately.
- Detect duplicate player identities and duplicate auction records.
- Keep corrections as a new dataset version with an audit trail.
- Parse source currency text (for example `2.75` crore or `30` lakh) with `Decimal`, convert to integer paise exactly and reject any value that does not convert without remainder. Store paise only. Use explicit timezone-aware timestamps.

## CSV files and templates

Extracted official data lives in `data/ipl_2026/*.csv`; header-only templates for every file type live in `data/ipl_2026/templates/`. See `data/ipl_2026/README.md` for the file list. `source_code` (resolving to a URL, publication date, retrieval time and checksum in `data_sources.csv`) and `verification_status` are required on every imported fact. `verification_status` values: `verified`, `unverified`, `conflicting`, `missing`.

### Validation rules enforced by the importer (Phase 2)

Row level (`backend/app/data_import/validators/dataset.py`):
- every required column present and non-empty; unknown columns ignored
- `source_code` must exist in `data_sources.csv`
- booleans are `true` or `false`; blank means not published
- `_inr_crore` and `_inr_lakh` values must convert to whole paise exactly
- roles, capped status and verification status must be valid enumerations
- dates must be ISO-8601

Reconciliation (each must hold exactly or be covered by a row in `source_conflicts_2026.csv`):
- exactly 10 unique franchises and exactly one 2026 season record each
- retained rows per franchise equal the announced player and overseas counts
- retained spend plus remaining purse equals the ₹125 crore total for every franchise
- per-player retention amounts sum to the published team spend
- available slots equal 25 minus retained; overseas slots equal 8 minus retained overseas
- totals equal the published 173 players, 49 overseas, ₹1,012.45 crore spent, ₹237.55 crore remaining, 77 slots and 31 overseas slots
- no player is both retained and released by the same franchise; no player is retained twice
- auction list serial numbers are contiguous and unique; overseas flag follows country; reserve prices are in the published brackets
- 77 players sold totalling ₹215.45 crore; each sale links to exactly one auction-list row by exact name; every buyer is a known franchise
- for every franchise: remaining purse minus auction spend equals the published post-auction purse, and retained plus bought equals the published final squad size

### Identity matching

Players are matched in this order: stable source-row key, official IPL profile id, name plus date of birth, then a unique exact name with a consistent overseas flag. Anything weaker creates a new player and a row in `player_identity_flags` for human review. Records are never merged automatically.

## Import acceptance

An import is rejected if:
- a required field has no source or verification status
- auction prices are not linked to an official/verified auction record
- stats lack season, competition, units or provenance
- squad totals contradict source records without a documented discrepancy
- checksum or raw-source manifest is missing

Possible duplicate identities do not block an import; they are flagged for review and listed on the admin data-quality endpoint.
