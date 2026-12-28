# Auction Gamer — Phase 2 Completion Report

- **Date:** 2026-12-28
- **Scope:** IPL 2026 data foundation and franchise management only. No bidding, timers, CFAI, personalities, rooms or 3D.
- **Status:** **COMPLETE WITH DOCUMENTED DATA CONFLICTS** (2 open for review, section 7)
- **Commit:** local only; hash reported in the chat summary (a commit cannot contain its own hash). Not pushed.

---

## 1. Executive summary

Auction Gamer now holds a provenance-tracked IPL 2026 dataset built entirely from official BCCI/IPL documents. It covers:
- 10 franchises
- 10 franchise season records
- 564 players
- 369 auction registrations
- 77 sales
- 173 retained players
- 71 releases

Each fact carries its source, publication date, retrieval time and verification status. Nothing was typed in by hand or estimated.

The data reconciles exactly with the published totals:
- 173 retained, 49 of them overseas
- ₹237.55 crore remaining purse
- 77 players sold for ₹215.45 crore
- every franchise's post-auction purse and 25-player squad

Where official sources disagree, both values are stored together with the value used and the reason. There are 38 such records; 36 are explained and 2 remain open.

The import pipeline is modular, transactional, idempotent and supports dry runs. Five data-facing pages were added to the frontend. There are 112 backend tests, all passing, including the 47 Phase 1 tests unchanged. The frontend lint, type check and production build pass.

---

## 2. Implemented features

**Backend**
- Migration `0002_catalog_history` with 16 new tables and `users.role` (section 8).
- Data pipeline under `backend/app/data_import/` (section 9) with an operator CLI: `fetch`, `extract`, `validate`, `import [--dry-run]` and `grant-admin`.
- Eleven read-only catalogue endpoints plus one admin endpoint (section 10).
- Role-based authorization: `require_admin`. Roles can only be granted through the CLI.

**Data**
- Nine extracted CSVs and seven header-only templates in `data/ipl_2026/`.

**Frontend**
- Franchise directory and franchise detail.
- Player directory and player profile.
- IPL 2026 auction overview.
- Navigation for the above.

---

## 3. Franchise data verification

| Check | Result |
|---|---|
| Franchise count | 10 (CSK, DC, GT, KKR, LSG, MI, PBKS, RCB, RR, SRH) |
| Unique codes and names | Enforced by unique constraints and tested |
| Code-to-name mapping | From the official auction data's team objects; all 10 cross-checked against official IPL team profile URLs |
| City | Recorded only where the official name contains it (7). GT, PBKS and RR have no verified city and the field is NULL |
| Official franchise websites | Not verified; NULL |
| Logos | Not stored or displayed; trademark note recorded per franchise |
| Season association | `franchise_seasons` holds exactly one 2026 record per franchise (tested) |

---

## 4. Player database status

| Measure | Value |
|---|---|
| Players | 564 |
| Verified identity (auction list: name, country, date of birth, role and styles) | 369 |
| Partial identity (retained or released only: name and overseas flag) | 195 |
| Players with official IPL profile id | 68 (from sold records that include a profile link) |
| Source-row keys | 613 = 369 auction list + 173 retained + 71 released |
| Matching methods | 564 created; 49 linked by unique exact name (for example released players who re-entered the auction, and traded players) |
| Possible duplicates flagged for review | 8, none merged |

The 8 identity flags, which a human should confirm or reject:
- Bevon-John Jacobs and Bevan John Jacobs
- Swastik Chhikara and Swastik Chikara
- Mujeeb Ur Rahman and Mujeeb Rahman
- Chetan Sarkariya and Chetan Sakariya
- Mayank Agarawal and Mayank Agarwal
- Kuldeep Yadav and Kuldip Yadav
- Mohit Sharma and Rohit Sharma (likely different people)
- Akash Singh and Adarsh Singh (likely different people)

Season-specific facts live outside the canonical player row:
- capped status is on the auction record;
- franchise membership is in season rosters;
- releases are in their own table.

---

## 5. Historical IPL 2026 data imported

| Data | Rows | Primary source |
|---|---:|---|
| Franchise season positions | 10 | Retention announcement table (15 Nov 2025) |
| Retained and traded-in players with retention amounts | 173 | Playing Squad PDF (15 Nov 2025), every name cross-checked against the announcement body |
| Released players with published deduction | 71 | Released Players PDF (15 Nov 2025) |
| Auction registrations (eligibility) | 369 | Auction List PDF titled "9.12.25" |
| Sold results with buyer and price | 77 | Official auction sold page (embedded structured records) |
| Unsold outcomes | 292 | Inferred: registered but absent from the official sold records. Marked `unverified` with `outcome_basis = absent_from_sold_records` |
| Post-auction purse, squad size and overseas count | 10 | Official auction overview team tiles |
| Published aggregate figures | 32 | Announcements and overview, stored exactly as published |
| Player season statistics | 0 | No source with confirmed reuse terms processed |

Reconciliation (all exact):
- **Retention per franchise:** retained spend plus remaining purse equals ₹125 crore for every franchise. Open slots equal 25 minus retained players, and open overseas slots equal 8 minus retained overseas players.
- **Retention totals:**
  - 173 retained players, 49 of them overseas
  - ₹1,012.45 crore spent and ₹237.55 crore remaining
  - 77 open slots, 31 of them overseas
- **Auction totals:** 77 players sold for ₹215.45 crore. All 77 link to a distinct auction-list row by exact name.
- **Post-auction per franchise:** remaining purse minus auction spend equals the published post-auction purse for all 10 franchises, and retained plus bought equals 25 for all 10.
- **Consistency:**
  - no player is both retained and released by the same franchise;
  - Sam Curran is correctly linked as released by CSK and traded to RR.

---

## 6. Source provenance and verification status

| Source code | Published | Retrieved (UTC) | SHA-256 (first 16) |
|---|---|---|---|
| `ipl2026_retentions_article` | 2025-11-15 | 2026-12-28T15:56:36Z | `bb44dfebe6ae31e6` |
| `ipl2026_playing_squads_pdf` | 2025-11-15 | 2026-12-28T15:52:14Z | `e9bee925fece4a6b` |
| `ipl2026_released_players_pdf` | 2025-11-15 | 2026-12-28T15:52:14Z | `f471e81b55e8a051` |
| `ipl2026_auction_list_article` | 2025-12-09 | 2026-12-28T15:56:36Z | `add7b7baf3148f20` |
| `ipl2026_auction_list_pdf` | 2025-12-09 | 2026-12-28T15:52:14Z | `bd1fbe5bbcff61dc` |
| `ipl2026_auction_sold_page` | not stated | 2026-12-28T15:56:36Z | `608158437ecb760b` |
| `ipl2026_auction_overview_page` | not stated | 2026-12-28T15:56:36Z | `b30f253babeb4507` |
| `ipl_teams_page` | not stated | 2026-12-28T15:56:36Z | `e3dd34efa2d7a705` |

Full URLs and checksums are in `data/ipl_2026/data_sources.csv` and the `data_sources` table.

**Terms of use.** The BCCI terms (https://www.iplt20.com/terms-and-conditions) prohibit copying, reproducing or redistributing site content without written authorization. Decisions taken:
- raw PDFs and HTML are kept only in the git-ignored `data/_source_cache/`;
- the repository stores URLs, checksums and extracted factual records;
- catalogue endpoints require sign-in, so the data is not published anonymously;
- logos and player images are not used.

**This does not amount to permission.** Committing extracted facts to a GitHub repository, especially a public one, is a residual legal risk that needs your decision (section 17).

Verification status: 369 players are `verified` and 195 are `unverified` because only their name and overseas flag are known. All 77 sales are `verified`; the 292 unsold outcomes are `unverified` because they are inferred.

---

## 7. Conflicting or missing data

38 conflicts are recorded in `source_conflicts` (also in `data/ipl_2026/source_conflicts_2026.csv`). Each one stores the observed values, the value used and the reason.

| Conflict | Observed | Used | Status |
|---|---|---|---|
| Overseas players sold | Text 29; stat tile 28; portal flags 28; by nationality 29 | **29** | Resolved: Rachin Ravindra's record has nationality New Zealand but `isOverseas=false`. This reconciles the Phase 0.1 conflict (R-26) |
| Rachin Ravindra overseas flag | Country New Zealand in both sources; portal flag false | Overseas | Resolved (nationality rule) |
| Auction list size | Announcement 350 (240 Indian, 110 overseas); PDF 369 (251 Indian, 118 overseas) | 369 | Resolved: every PDF row is an official registration. The 77 sold plus 292 unsold on the official portal also equals 369. The 19 additions are not explained by any source |
| Uncapped players sold | Tile 38; portal flags 38; auction list 40 | 40 | Resolved: the auction list is canonical. Two players (Ashok Sharma and Jack Edwards) are marked uncapped in the list and capped on the portal |
| Capped status for those two players | List UNCAPPED; portal CAPPED | UNCAPPED | Resolved per record |
| Retained spend detail for CSK, DC, KKR and RR | Team totals agree (announcement and PDF footer); per-player amounts sum lower by 200, 325, 600 and 400 lakh | Published team totals | Resolved: per-player amounts are kept as published |
| KKR post-auction overseas count | Tile 7; records 8 | 8 | Resolved: the same Ravindra flag error |
| **RCB post-auction overseas count** | Tile 7; records 8 (6 retained overseas plus Jacob Duffy and Jordan Cox) | Not chosen | **Open**: no source explains it |
| **SRH post-auction overseas count** | Tile 7; records 8 (6 retained overseas plus Liam Livingstone and Jack Edwards) | Not chosen | **Open**: no source explains it |
| Primary role, 25 players | Auction list role differs from portal role (for example Liam Livingstone ALL_ROUNDER versus Batter) | Auction list role | Resolved per player |

Missing data (stored as NULL, never zero):
- **Season statistics:** none imported.
- **Retained-only players (195):** no country, date of birth, role or batting and bowling styles.
- **Franchise records:** official website for every franchise, and the home city for GT, PBKS and RR.
- **Auction mechanics:** bid increments, squad minimum and the playing XI overseas limit remain unconfirmed (Phase 0.1 R-04, R-06 and R-21).

---

## 8. Database models and migration details

Migration `0002_catalog_history` (`backend/alembic/versions/20261228_0002_catalog_history.py`), revising `0001_initial_auth`.

| Table | Purpose | Key constraints and indexes |
|---|---|---|
| `data_sources` | One row per source document | Unique `code`; kind check; SHA-256 length check |
| `dataset_versions` | Imported dataset identified by manifest hash | Unique `manifest_sha256`; status check |
| `import_runs` | Every import, dry run and failure with summary and errors | Status check; index on `started_at` |
| `published_figures` | Aggregates exactly as published | Unique (season, scope, metric, source); unit check |
| `source_conflicts` | Cross-source disagreements | Unique (season, entity type, key, field); status check |
| `seasons` | Season by year | Year range check |
| `franchises` | Canonical identity | Unique `code` and `name`; code format check |
| `franchise_seasons` | Season purse and squad position | Unique (franchise, season); non-negative money and slot checks; overseas within retained |
| `players` | Canonical person | Role, batting style and verification checks; partial unique `ipl_profile_uuid`; indexes on name, overseas and role |
| `player_source_keys` | Source row to player mapping | Unique (source, record key); match-method check |
| `player_identity_flags` | Possible duplicates | Unique pair; distinct-players check; similarity range |
| `historical_auction_events` | Real auctions | Unique `code`; unique (season, type, date); `MINI` or `MEGA` |
| `player_auction_records` | Registration, participation and outcome | Unique (event, player) and (event, list number); sold requires buyer and price; non-sold forbids them; final at least reserve |
| `franchise_season_rosters` | Season ownership | Unique entry; auction entries must reference a record; partial unique index allows one open roster spot per player per season |
| `player_releases` | Released players | Unique (franchise, player, season) |
| `player_season_stats` | Season metrics (structure only) | Unique (player, season, competition, schema version) |
| `users.role` | `player` (default) or `admin` | Check constraint (added by hand; autogenerate does not detect it) |

- **Foreign keys:** all use `ON DELETE RESTRICT`.
- **Money:** every money column is `BIGINT` paise.
- **Timestamps:** all are `timestamptz`.

Verification:
- `alembic upgrade head` applied `0002` to the development database.
- `alembic check` reports "No new upgrade operations detected".
- The test suite downgrades to base and upgrades to head on every run.

Phase 1 integrity:
- `0001_initial_auth` is byte-for-byte unchanged (`git diff` is empty).
- MD5 fingerprints of the 1 user and 2 sessions matched before and after the upgrade; the existing user received `role = 'player'`.

Disclosure: after `0002` was applied to the local development database, `ruff format` changed its whitespace and line wrapping (no semantic change). The migration has not been committed or applied anywhere else, and tests rebuild it from scratch on every run. From this commit on, `0002` must be treated as applied and never edited.

---

## 9. Import pipeline architecture

```text
backend/app/data_import/
  cli.py                     fetch | extract | validate | import [--dry-run] | grant-admin
  extract.py                 cached sources -> reviewed CSVs + conflict log
  sources/registry.py        official source list, cache download, SHA-256
  parsers/auction_list_pdf.py  strict row grammar (handles fused PDF cells)
  parsers/squad_pdf.py       coordinate-based column parsing for squad PDFs
  parsers/iplt20_html.py     article tables, embedded auction records, tiles
  normalizers/money.py       exact Decimal -> integer paise
  normalizers/names.py       normalisation and flag-only similarity
  validators/dataset.py      row schema + 135 reconciliation checks
  importers/ipl_2026.py      transactional idempotent importer + identity resolver
  reports/report.py          structured import report
```

Guarantees:
- **Transactional:** the whole import is one transaction, and any exception rolls back everything. Tested by injecting a failure after partial writes; table counts were unchanged and a failed run was logged.
- **Validation first:** invalid CSVs are rejected before any write. Tested with a fractional-paise value, missing provenance, a bad enum and five kinds of contradiction.
- **Idempotent:** natural keys make every write an upsert. A second run created 0 rows (tested, and observed manually).
- **Non-destructive:** the importer never deletes. Existing values are kept, nulls are filled and any differing incoming value is reported for review (tested).
- **Dry run:** runs every step, rolls back and is logged (tested).
- **Reproducible:** `fetch` downloads the sources, then `extract` rebuilds the CSVs deterministically from the cached documents.

---

## 10. API endpoints

All endpoints sit under `/api/v1` and require a bearer token.

| Endpoint | Notes |
|---|---|
| `GET /franchises` | `?active=` |
| `GET /franchises/{code}` | Identity, season records, squad and releases; `?season=` |
| `GET /seasons` | |
| `GET /seasons/{year}/franchises` | Purse and squad position, with computed auction spend |
| `GET /players` and `GET /seasons/{year}/players` | Filters for search, role, overseas, capped, franchise, outcome, acquisition, pool and sort; `page` and `page_size` (1 to 100) |
| `GET /players/{id}` | Profile, missing fields, auction history, rosters, releases, conflicts and duplicate flags |
| `GET /players/{id}/statistics` | Returns `status: missing` with an explanation |
| `GET /seasons/{year}/auction/overview` | Computed and published figures, purses, top buys, conflicts and sources |
| `GET /seasons/{year}/auction/results` | Paginated with filters |
| `GET /admin/data-quality` | Admin role only |

There is deliberately no HTTP import endpoint; imports run only through the server-side CLI.

Every request is validated:
- enum filters reject unknown values;
- `franchise` must match `^[A-Za-z]{2,5}$`;
- `q` is limited to 100 characters, and LIKE wildcards in it are escaped;
- invalid UUIDs return 422;
- unknown resources return 404.

Catalogue responses carry `Cache-Control: private, max-age=60`, and admin responses `no-store`.

---

## 11. Frontend pages

| Route | Content |
|---|---|
| `/franchises` | 10 franchise cards: purse, retained, open slots and auction buys |
| `/franchises/[code]` | Purse and squad tiles; retained and traded table; auction buys; releases; source link |
| `/players` | Search (debounced); filters for group, role, nationality, capped status, franchise, outcome and sort; URL-synced; paginated |
| `/players/[id]` | Identity facts with "Not published" for missing values; franchise and auction history; source notes; duplicate flags |
| `/auction/2026` | Headline figures; computed versus published table with match or differ badges; franchise purses; filterable results; conflicts; source list |

All pages:
- are protected by `RequireAuth`;
- have loading, empty and error states (with retry);
- use responsive tables with horizontal scroll;
- format money with integer-only paise arithmetic (₹25 lakh, ₹25.2 crore);
- show no logos or player images.

Browser verification:
1. Registered through the real form in the IDE browser.
2. Loaded `/auction/2026` and `/players` with filters; screenshots and snapshot confirmed the content rendered.

---

## 12. Testing results

The final run took 53.6 s on PostgreSQL 16.15 and exited with code 0.

| Suite | Tests | Result |
|---|---:|---|
| `test_auth.py`, `test_passwords.py`, `test_health.py`, `test_config.py` (Phase 1) | 47 | passed |
| `test_normalizers.py`: money exactness, names, parser grammar | 11 | passed |
| `test_catalog_data.py`: content, reconciliation, identity, idempotency, dry run, rollback, validation | 24 | passed |
| `test_catalog_api.py`: authorization, admin role, pagination, filters and contracts | 30 | passed |
| **Total** | **112** | **112 passed, 0 failed, 0 skipped** |

The required coverage maps to these tests:

| Required area | Tests |
|---|---|
| All 10 franchises | `test_all_ten_franchises` |
| Identity matching | `test_player_identity_is_not_name_alone` |
| Duplicate detection | `test_possible_duplicates_are_flagged_not_merged` |
| Season association | `test_traded_player_links_release_and_new_franchise` |
| Retained and released | `test_retained_and_released_do_not_contradict` |
| Auction history | `test_auction_history_and_overseas_classification` |
| Purse | `test_retention_counts_and_purse_reconcile` and `test_post_auction_purse_reconciles_for_every_franchise` |
| Counts | `test_reconciliation_catches_contradictions` (5 cases) |
| Overseas classification | Auction history test and Rachin Ravindra profile test |
| Missing and unverified data | `test_missing_values_are_null_not_zero` and `test_unsold_outcome_is_marked_inferred` |
| Conflicts | `test_conflicts_are_recorded_not_silently_resolved` |
| CSV validation | `test_committed_csvs_validate`, `test_missing_provenance_is_rejected` and `test_invalid_csv_is_rejected_before_any_write` |
| Idempotency | `test_import_is_idempotent` |
| Rollback | `test_failed_import_rolls_back_everything` |
| API authorization | 9 unauthenticated cases plus the admin role test |
| Pagination and filters | `test_players_pagination`, `test_player_filters` and 8 invalid-parameter cases |

Other checks:

| Check | Result |
|---|---|
| `ruff check .` | All checks passed |
| `ruff format --check .` | 65 files already formatted |
| `alembic check` | No new upgrade operations detected |
| `alembic current` | `0002_catalog_history (head)` |
| `data_import.cli validate` | Exit 0: 125 checks pass and 10 differences are documented conflicts |
| Import run 1, run 2 and dry run (development database) | Run 1 succeeded (564 players and so on); run 2 created 0 rows; dry run wrote nothing |
| `npm run lint` | Exit 0 |
| `npm run typecheck` | Exit 0 |
| `npm run build` | Exit 0; 10 routes (`/franchises/[code]` and `/players/[id]` dynamic) |
| `npm audit` | 0 vulnerabilities |
| Text files normalised to LF before commit (31 files) | Backend suite re-run afterwards (see chat summary for the final run) |

---

## 13. Phase 1 regression results

| Check | Result |
|---|---|
| The 47 Phase 1 tests | Passed (separate run: `47 passed`) |
| `0001_initial_auth` | Unchanged |
| Existing user and sessions | Identical fingerprints before and after migration |
| Auth endpoints and cookie flags | Unchanged; covered by the passing tests |
| One intentional change | `SecurityHeadersMiddleware` adds `private, max-age=60` for catalogue routes and `no-store` for `/api/v1/admin`; auth and user routes still return `no-store` |

---

## 14. Security assessment

| Item | Assessment |
|---|---|
| Authorization | Catalogue requires sign-in; data quality requires the admin role; roles cannot be set through the API (registration rejects extra fields, tested); there is no import endpoint |
| Input handling | Enum, pattern and length limits on every query parameter; LIKE wildcards escaped; UUID path parameters validated; ORM parameter binding everywhere |
| Source download | Fixed HTTPS allowlist in code; no user-supplied URLs |
| Data integrity | Database constraints for money, outcomes, roster exclusivity and uniqueness; transactional import |
| Secrets | No new secrets. The staged diff was scanned (section 16) |
| Licensing | Raw documents not committed; logos and images not used; residual risk in committing extracted facts (section 17) |
| Caching | Catalogue data is cached privately only, never in shared caches |
| New dependency | `pypdf` 6.21.4 (pure Python, dev group only, used by the extraction step); not loaded by the API at runtime |

---

## 15. Files created and modified

**Created (backend)**
- `app/provenance/models.py`
- `app/catalog/{models,schemas,router}.py`
- `app/data_import/{cli,extract}.py`
- `app/data_import/sources/registry.py`
- `app/data_import/parsers/{auction_list_pdf,squad_pdf,iplt20_html}.py`
- `app/data_import/normalizers/{money,names}.py`
- `app/data_import/validators/dataset.py`
- `app/data_import/importers/ipl_2026.py`
- `app/data_import/reports/report.py`
- package `__init__.py` files
- `alembic/versions/20261228_0002_catalog_history.py`
- `tests/{test_catalog_data,test_catalog_api,test_normalizers}.py`

**Created (data)**
- `data/ipl_2026/{data_sources,franchises,franchise_seasons_2026,retained_players_2026,released_players_2026,auction_list_2026,auction_results_2026,published_figures_2026,source_conflicts_2026}.csv`
- `data/ipl_2026/templates/{auction_list,auction_results,released_players,retained_players}_template.csv`

**Created (frontend)**
- `src/app/franchises/page.tsx` and `src/app/franchises/[code]/page.tsx`
- `src/app/players/page.tsx` and `src/app/players/[id]/page.tsx`
- `src/app/auction/2026/page.tsx`
- `src/features/catalog/{FranchiseDirectory,FranchiseDetailView,PlayerDirectory,PlayerProfile,AuctionOverviewView}.tsx`
- `src/components/data.tsx`
- `src/lib/{format.ts,api/catalog-types.ts,api/useApi.ts}`

**Modified**
- **Backend code:** `app/api/v1/router.py`, `app/core/middleware.py`, `app/db/models.py`, `app/users/models.py` (role), `pyproject.toml` and `uv.lock` (`pypdf`), `tests/conftest.py` (dataset fixture)
- **Frontend code:** `src/components/SiteHeader.tsx` (navigation), `src/features/auth/WarRoom.tsx` (links)
- **Repository files:** `.gitignore` (source cache), `README.md`, `backend/README.md`, `FILE_MANIFEST.md`
- **Docs:** `docs/DATABASE.md`, `docs/IPL_2026_DATA.md`, `docs/AUCTION_RULES.md` (R-07 and R-26)
- **Data:** `data/ipl_2026/README.md`

**Moved (git mv, content updated)**
- `data/ipl_2026/{players,franchises,player_statistics}_template.csv` to `data/ipl_2026/templates/`

**Created (docs)**
- this report

---

## 16. Git commit information

- Branch `main`, based on `0578cdf` (which is also `origin/main`).
- One local Phase 2 commit; its hash is reported in the chat summary.
- **Not pushed.** Pushing needs your approval.
- Before committing:
  - the staged diff was scanned for secrets;
  - `data/_source_cache/`, `.env`, `.venv`, `node_modules` and `.next` were confirmed ignored;
  - `FILE_MANIFEST.md` was regenerated and verified.

---

## 17. Remaining blockers

| Blocker | Impact | Needed |
|---|---|---|
| Licensing of extracted facts in a GitHub repository | Possible terms-of-use exposure, especially if the repository is public | Your decision. Options: keep the repository private, remove the extracted CSVs from git and keep them local, or seek BCCI authorization |
| Open conflicts: RCB and SRH post-auction overseas counts | Display only; no gameplay effect yet | Review against a further official source |
| 8 identity flags | Possible duplicate player rows | Human review (admin endpoint lists them) |
| 195 partial player identities | No country, date of birth or role for retained-only players | A further official source (for example team squad pages) |
| No season statistics | Phase 4 CFAI valuation depends on them | Identify a statistics source with acceptable reuse terms |
| Unsold outcomes inferred | Marked `unverified` | A reproducible official unsold record |
| Auction rule parameters R-04, R-06 and R-21 | Squad minimum, playing XI overseas limit and bid increments | Required before Phase 3 (owner-approved assumptions or official sources) |

---

## 18. Phase 3 readiness assessment

**Ready, with conditions.** Phase 3 can build on:
- franchise identities;
- verified starting purses and open slots;
- retained squads;
- the official 369-player auction pool with reserve prices;
- integer paise money;
- a tested transactional data layer.

Before Phase 3 starts you need to:
1. Approve this report and decide the licensing question (section 17).
2. Approve values or sources for the bid increment ladder (R-21), squad minimum (R-04) and playing XI overseas limit (R-06), labelled as `game_assumption` where not official.
3. Optionally review the 8 identity flags and 2 open conflicts.

Phase 2 is complete. No Phase 3 work has started. Waiting for owner approval.
