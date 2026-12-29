# Phase 3.1 Completion Report: Multi-Season Architecture

## 1. Initial repository state

- Branch `main`, clean working tree, 3 commits ahead of `origin/main` (`0578cdf`): `86477ba` (Phase 2), `d635b12` (manifest fix) and `2d817e3` (Phase 3).
- `git fetch` showed `origin/main` is an ancestor of `main`, so the remote had not diverged.
- Alembic history `0001_initial_auth` then `0002_catalog_history` then `0003_auction_engine` (head, applied).
- 161 backend tests passing at the start.

**Pre-migration snapshot of the development database:**
- A `pg_dump` is stored at `/tmp/pre_0004.dump` (272,195 bytes) inside `auction-gamer-postgres-1`.
- A fingerprint (row count plus MD5 of row contents) was taken of every Phase 1, 2 and 3 table, plus purse totals.

| Table | Rows |
|---|---:|
| `users` | 4 |
| `auth_sessions` | 8 |
| `players` | 564 |
| `player_auction_records` | 369 |
| `franchise_season_rosters` | 250 |
| `player_releases` | 71 |
| `franchise_seasons` | 10 |
| `auctions` | 1 |
| `auction_participants` | 10 |
| `auction_lots` | 369 |
| `auction_bids` | 1 |
| `auction_results` | 1 |
| `auction_events` | 19 |
| `auction_squad_entries` | 174 |

Auction balances (in paise): starting 237,550,000,000; spent 2,000,000,000; remaining 235,550,000,000.

## 2. Architecture audit findings

Places that hardcoded 2026:
- `rules.py`: one ruleset and `DEFAULT_RULESET`. `create_auction` always used it.
- `fill_with_ai`: seated every active franchise, whatever the season.
- `catalog/router.py`: `_latest_season` used `max(seasons.year)` and `franchise_detail` used the first registry year. Once 2027 is registered, both would silently default to an empty season. **Fixed.**
- The import pipeline: constants, file names and the CLI default were all 2026.
- Frontend: the navigation link, the catalogue pages and the `/auction/2026` route.

Integrity gaps found:
- `auctions.season_year`, `ruleset_id` and `historical_event_id` were independent foreign keys, so nothing stopped a 2026 auction from using a 2025 ruleset or event.
- Participants, balances and lots did not carry the season. A lot could point at a record from another event, and a bid or result could point at a lot of another auction.
- **The application never created such rows**; the database simply did not forbid them.

Reuse decision: the conceptual entities map onto existing tables instead of duplicating them.

| Concept | Table |
|---|---|
| IPLSeason | `seasons` |
| SeasonRuleset | `auction_rulesets` plus the code registry |
| SeasonFranchise | `franchise_seasons` |
| SeasonPlayer | `player_auction_records` of the season's event |

## 3. Database schema changes

No new tables.

- **`seasons`:** adds `status`, `auction_format`, `format_verification`, `format_source_url`, `data_status`, `notes`, `created_at` and `updated_at`, each with a check constraint.
- **`auction_rulesets`:** adds `verification_status` (`VERIFIED`, `PARTIALLY_VERIFIED` or `UNVERIFIED`) and `historical_eligible`.
- **New columns, backfilled from the owning auction:**
  - `auction_participants.season_year`;
  - `auction_franchise_balances.season_year`;
  - `auction_lots.historical_event_id`.
- **Seventeen composite foreign keys:** `docs/DATABASE.md` lists all of them, with the unique keys they reference. In short:
  - the auction must match its ruleset and event by season;
  - seats and balances must match a `franchise_seasons` row of the auction's season;
  - lots must match a record of the auction's own event and player;
  - bids, results and squad entries must agree with their lot and a seated franchise;
  - a result's winning bid must belong to the same lot.
- Index `ix_auctions_season`.

## 4. Migration identifier

- **Revision:** `0004_multi_season` (revises `0003_auction_engine`), file `backend/alembic/versions/20261228_0004_multi_season.py`.
- **Applying:** formatted and linted before it was applied. Every new foreign key validated the existing rows when it was created.
- **Downgrade:** reverses every step. It deletes seeded registry rows only when nothing references them.
- **Exercised paths:**
  - downgrade to base then upgrade to head at the start of every test session;
  - downgrade to `0003` then upgrade with an auction present, in `test_downgrade_and_upgrade_preserve_existing_auction`.
- **Earlier migrations unchanged:** `0001` to `0003` show no diff against `2d817e3` and are guarded by SHA-256 in `test_applied_migrations_untouched`.

## 5. How 2026 compatibility was preserved

- **Data:** after the upgrade, all 18 fingerprint lines on the development database are identical, including every row hash and money total. They were checked again after a Docker restart.
- **Backfill:** every existing participant and balance now carries 2026 and every lot carries the `IPL_2026_MINI` event.
- **Old requests:** `POST /api/v1/auctions` without `season_year` resolves to IPL 2026 and the newest 2026 ruleset. `rule_mode` is still accepted; `auction_mode` is an alias and the two must agree.
- **Ruleset identity:** the 2026 ruleset definition is unchanged. Its SHA-256 `4035201d…8055` equals the stored row the existing auction references.
- **Existing clients:** response fields were only added, never removed. All 161 Phase 1, 2 and 3 tests pass unchanged.

## 6. Season registry details for 2022 to 2027

Formats were checked against each season's official page `iplt20.com/auction/{year}`. Only an explicit statement counts as verified.

| Season | Format | Format verification | Data status | Status | Ruleset |
|---|---|---|---|---|---|
| 2022 | MEGA | VERIFIED_OFFICIAL ("IPL 2022 Mega Auction") | NOT_IMPORTED | DRAFT | `IPL_2022_MEGA` v1 |
| 2023 | MINI | INFERRED (page says "Player Auction") | NOT_IMPORTED | DRAFT | `IPL_2023_MINI` v1 |
| 2024 | MINI | INFERRED (page says "Player Auction") | NOT_IMPORTED | DRAFT | `IPL_2024_MINI` v1 |
| 2025 | MEGA | VERIFIED_OFFICIAL ("IPL 2025 Mega Auction") | NOT_IMPORTED | DRAFT | `IPL_2025_MEGA` v1 |
| 2026 | MINI | VERIFIED_OFFICIAL (rule R-01, retention article) | PARTIALLY_VERIFIED | CONFIGURED | `IPL_2026_MINI_HISTORICAL` v1 |
| 2027 | UNKNOWN | UNVERIFIED | CONFIGURABLE | DRAFT | `IPL_2027_CONFIGURABLE` v1 |

Rule values sourced for the new seasons:
- 10 franchises in each of 2022 to 2025.
- A ₹100 crore salary cap for 2024 and ₹120 crore for 2025, from the same official pages.

Every other rule for these seasons is `UNCONFIRMED` with no value. No 2026 value was copied to another season.

**2027:** the official 2027 auction page states that the 2027 auction has taken place. Following the instruction to treat 2027 as configurable, nothing from it was reviewed or imported. It has no rules, players, retentions or outcomes. The registry note says so.

## 7. Historical versus simulation mode behavior

Eligibility is computed by `backend/app/seasons/eligibility.py` and returned with blocker codes.

- **Historical mode** requires:
  - every essential rule officially confirmed;
  - a `VERIFIED_OFFICIAL` format;
  - data status `VERIFIED` or `PARTIALLY_VERIFIED`;
  - an imported auction list;
  - franchise records with purses.

  Requests are rejected with `RULES_UNVERIFIED` or `HISTORICAL_DATA_UNVERIFIED`. **No season qualifies today.** 2026 is blocked by its five unconfirmed essential rules.
- **Simulation mode** requires the season's real auction list and franchise records. Unconfirmed rules may be filled only with labelled `SIMULATION_ASSUMPTION` values. Presets are bound to their season, so `IPL_2026_SIM_ASSUMPTIONS_V1` used for 2022 returns `PRESET_SEASON_MISMATCH`. **Only 2026 qualifies.**
- **Seasons without data** (2022 to 2025 and 2027) return `SEASON_DATA_UNAVAILABLE` on creation. No players are invented.
- **Ruleset version pinning:** every auction stores its ruleset row and a frozen copy of its effective rules. A later version never changes an existing auction; this is tested by registering a version 2. `ruleset_version` pins an older version.
- **Result labels:** the auction snapshot and the results endpoint carry `result_type: "SIMULATED"` in every mode. Engine outcomes are game results, never real IPL outcomes; real outcomes remain only in `player_auction_records`.

## 8. Source provenance architecture

The Phase 2 conventions were kept because they are stronger than the suggested labels.

**Per-row provenance:** `data_sources` holds the URL, publisher, publication date, retrieval time, checksum and terms note. Rows reference their source and their `dataset_versions` row.

**Verification labels** map to the suggested names as follows:

| Existing | Suggested |
|---|---|
| `verified` + `official` source | VERIFIED_OFFICIAL |
| `verified` + `secondary` source | VERIFIED_SECONDARY |
| inferred `outcome_basis` | INFERRED |
| `unverified` / `missing` | UNVERIFIED |
| `SIMULATION_ASSUMPTION` | SIMULATED |

**Conflicts:** `source_conflicts` keeps unresolved disagreements, and `player_identity_flags` keeps possible duplicates without merging them.

**New in Phase 3.1:**
- `backend/app/data_import/seasons.py` adds a per-season import profile registry. It records the dataset code, event, dates, data directory, importer module and importer version.
- `import_runs.summary` now records `season_year` and `importer_version` (`ipl_2026/1`).
- The CLI takes `--season` (default 2026). Seasons without a reviewed profile are refused.

**What is shared and what is per season:** the shared layer is the upsert and never-overwrite logic, the player resolver, provenance and the run log. Extractors and validators stay per season because each season's official documents differ.

**Licensing:** the Phase 2 caution stands. Raw documents stay in the git-ignored `data/_source_cache/`, and no source document is committed.

## 9. API changes

- **`GET /api/v1/seasons`:** each entry now also has `status`, `auction_format`, `format_verification`, `format_source_url`, `data_status`, `notes`, `historical_eligible`, `simulation_eligible` and `availability`. `availability` is one of `HISTORICALLY_VERIFIED`, `SIMULATION_ONLY`, `PARTIALLY_CONFIGURED` or `NOT_YET_CONFIGURED`.
- **New endpoints:**
  - `GET /api/v1/seasons/{year}`: detail with full eligibility.
  - `GET /api/v1/seasons/{year}/rules`: every version with SHA-256, verification and presets.
  - `GET /api/v1/seasons/{year}/eligibility`.
- **Existing season catalogue endpoints** (franchises, players, auction overview and results) are scoped by year. Defaults now use the newest season that has data.
- **`POST /api/v1/auctions`:** accepts `season_year`, `auction_mode`, `ruleset_code` and `ruleset_version`. New error codes:
  - `SEASON_NOT_FOUND`;
  - `RULESET_NOT_FOUND`;
  - `RULESET_SEASON_MISMATCH`;
  - `PRESET_SEASON_MISMATCH`;
  - `SEASON_DATA_UNAVAILABLE`;
  - `HISTORICAL_DATA_UNVERIFIED`;
  - `FRANCHISE_NOT_IN_SEASON` (raised when seating a franchise with no record in the season).
- **Authentication:** every new endpoint requires sign-in (tested).

## 10. Frontend changes

- A new `/seasons` page (`SeasonRegistry.tsx`) and a "Seasons" navigation link.
- Each season card shows the format and whether a source states it, an availability badge, historical and simulation availability, franchise and auction record counts and the registry note.
- Seasons with an imported auction link to their record.
- It uses the existing arena components. There is no full auction interface.

## 11. Exact test results

All commands were run on 29 December 2026 against PostgreSQL 16 (`auction_gamer_test`).

| Command | Result |
|---|---|
| `uv run pytest -q` (full suite) | **185 passed**, exit 0 (161 existing plus 24 in `tests/test_seasons.py`) |
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | 82 files already formatted |
| `uv run alembic check` | No new upgrade operations detected |
| `npm run lint` | exit 0 |
| `npx tsc --noEmit` | exit 0 |
| `npm run build` | exit 0; `/seasons` built (1.39 kB) |
| `npm audit` | found 0 vulnerabilities |

Isolation tests use clearly labelled TEST-ONLY fixture rows for 2022 and 2023. These are source `test_fixture_source` and players named "Test Fixture …". They are created and deleted inside each test in the test database only.

Mid-run, Docker Desktop stopped and one test run failed to connect. It was restarted and rerun. One new test deadlocked on its own open transaction; that test was fixed. Neither involved application code.

## 12. Known limitations

- **No season beyond 2026 has imported data**, so only 2026 is playable, and only in simulation mode.
- **Unverified or unimported data:**
  - the 2023 and 2024 formats are inferred, not stated;
  - 2027 information exists officially but has not been reviewed or imported.
- **Extractors and validators are 2026 only.** Each new season needs its own.
- **The production review in `docs/ARCHITECTURE.md` documents three limitations, none fixed:**
  - a per-process auction clock (local development is safe; a dedicated worker is recommended for production);
  - non-single-use WebSocket tickets (the `jti` is not recorded);
  - accelerated-round nomination is not modelled.
- **Carried over from earlier phases:**
  - five essential 2026 rules remain `UNCONFIRMED`;
  - the simulation preset is not owner-approved;
  - the RCB and SRH overseas conflicts remain open;
  - eight identity flags await review.

## 13. Git commit hash

- Phase 3.1 commit: `9efe0a43e9bc53e0bfd64c8b7dbca03336f3d1cf` (`feat: add multi-season IPL auction architecture`), 28 files. It sits on top of `2d817e3` (Phase 3), which remains in history.
- This report's sections 13 and 14 were filled in by the follow-up commit `docs: record Phase 3.1 commit and push verification`, which changes only this file and the manifest.
- Before committing:
  - every changed file was checked against the intended scope;
  - the secret scan of the staged diff found nothing;
  - no `.env`, dump, database, PDF or source-cache file was staged.

## 14. GitHub push verification

- **Divergence check:** `git fetch` and `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. Then a plain `git push origin main` (no force) reported `0578cdf..9efe0a4  main -> main` with exit 0.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `9efe0a43e9bc53e0bfd64c8b7dbca03336f3d1cf`. `git branch -r --contains 2d817e3` lists `origin/main`.
- **Fresh clone:** a clone from GitHub at `9efe0a4` matched all 173 manifest entries, with no mismatches and no untracked omissions.
- **Follow-up commit:** pushed the same way and checked again; the result is in the final chat summary.

## 15. Next recommended phase

Phase 4 (CFAI AI bidding engine), after your approval. Before historical mode can be enabled, an owner decision is also needed on the simulation preset and on sourcing the five unconfirmed 2026 rules. Importing a second season (2025 is the best documented) would be a separate data task.
