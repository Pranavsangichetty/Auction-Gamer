# Phase 3.2 Completion Report: Production Hardening, IPL 2025 Data and Rules Review

## 1. Initial state

- `main` and `origin/main` were both at `e89295d` (Phase 3.1 report update), with a clean working tree.
- The Alembic head was `0004_multi_season`.
- 185 backend tests were passing.
- The development database still matched the pre-Phase 3.1 fingerprint.

## 2. Scope

Phase 3.2 has four parts: production hardening, an IPL 2025 data import, verification of the 2026 rules plus regression and GitHub sync. No CFAI, AI bidding or 3D work was started.

## 3. Production hardening

| Item | Status | How |
|---|---|---|
| Dedicated clock worker | Done | `python -m app.auctions.worker`. Every clock (worker or in-process) must hold the PostgreSQL session advisory lock `CLOCK_LOCK_KEY`, so exactly one closes lots and the others are hot standbys. A dead holder's lock is released by PostgreSQL. |
| Database time | Done for expiry | The clock holder judges expiry against `clock_timestamp()`. **Residual:** deadlines are still *set* with the API host clock when bidding opens or a bid lands, so host skew still shifts a deadline. |
| Single-use WebSocket tickets | Done | Table `ws_ticket_uses` (primary key `jti`). The first connection records it and any reuse is rejected in every process. Rejected tickets are not consumed, and expired rows are purged. |
| Cross-process fan-out | Done | Trigger `auction_events_notify` calls `pg_notify` on each event insert. It is delivered only on commit, and every API process runs a `LISTEN` thread. The fallback poll is configurable (`AUCTION_WS_POLL_SECONDS`). |
| Lifecycle and concurrency guarantees | Preserved | All writes still go through `SELECT ... FOR UPDATE` on the auction row; `hammer` re-checks lot state. No lifecycle code changed. |
| Accelerated-round nomination | Not done | No official source describes it, so R-23 stays `UNCONFIRMED`. |

**Migration:** `0005_realtime_hardening` (revises `0004_multi_season`), file `backend/alembic/versions/20261229_0005_realtime_hardening.py`.
- It adds one table and one trigger and changes no existing table.
- It was applied to the development database, and the fingerprint was identical before and after.
- It is reversible. The downgrade runs at the start of every test session, and from `0003` in `test_downgrade_and_upgrade_preserve_existing_auction`.

**Multi-process test:** `test_two_processes_share_events_and_one_clock` starts two real Uvicorn processes on the test database, with both clocks enabled and the fallback poll at 30 s.
- A bid written through process A reached a socket on process B in under 5 s.
- The lot closed exactly once: one result row and one `lot.sold` event.
- The same ticket was refused on process A after it was used on B.

## 4. IPL 2025 data import

**Official sources used** (cached in the git-ignored `data/_source_cache/`, never committed):

| Source | What it provides |
|---|---|
| TATA IPL 2025 Auction List PDF, dated 19.11.24 | 577 registrations with reserve prices, 2024 teams and RTM eligibility |
| TATA IPL 2025 Player Auction List Announced, 15.11.24 | category and reserve-price counts |
| iplt20.com/auction/2025 | the 182 sold players plus per-team purse totals, retention spend, purse spent and remaining, squad size and players bought |
| IPL Player Regulations 2025-27 | ₹120 crore auction purse and six retentions or RTMs |

**New code:**
- `parsers/auction_list_pdf_2025.py`: strict 2025 grammar.
- `extract_2025.py`, `validators/dataset_2025.py` and `importers/ipl_2025.py` (which reuses the 2026 upsert and player resolver).
- A 2025 import profile.
- `--season` on every CLI command.

**Reconciliation:** the validator runs 69 checks. 66 pass and 3 are documented conflicts; none fails.
- Every franchise's post-auction purse equals its auction purse minus purchases.
- Squad size equals retained plus bought.
- Total spend equals the published ₹639.15 crore.
- 182 sold and 62 overseas sold by nationality.

**Issues the pipeline caught rather than hid:**
- **Wrong parser:** reusing the 2026 list parser on the 2025 PDF "succeeded" with zero errors but read a caps column as the reserve price, producing prices such as 3, 7 and 12 lakh. The 2025 grammar rejects any reserve price outside the published brackets.
- **List size:** the PDF has 577 rows against the announcement's 574 (three late additions). This is recorded as a conflict and the PDF is used.
- **Overseas flags:** two sold players are flagged not overseas despite a non-Indian nationality, the same portal error seen in 2026. Overseas status follows nationality.
- **Duplicate name:** two different players are named Akash Singh. The sold bowler was matched by role and the match recorded.

**Player identity:** of the 577 registrations, 348 linked to existing players and 229 were created; 18 possible duplicates were flagged, never merged.

| Match method | Players |
|---|---:|
| Official profile id | 14 |
| Name plus date of birth | 194 |
| Unique exact name | 140 |

**Effect on existing players:** checked against the pre-Phase 3.1 backup, no existing value changed. Empty fields were filled only: country and date of birth for 140 players plus the official profile id for 107.

**Is 2025 playable in simulation? No.** This is a source gap, not a code gap:
- No official 2025 retention announcement exists at the expected iplt20.com addresses; the only retention announcements linked are for 2026 and 2027.
- The official pages give each franchise's retained *count* and *spend* (46 retained players in total) but not their *names*. Without names the engine cannot build carry-over squads or overseas counts.
- Squad maximum, overseas maximum and the no-overspend rule are not stated in any reviewed 2025 source, and they are not configurable assumptions.

Nothing was inferred to fill these gaps. Eligibility reports `RETAINED_PLAYERS_UNNAMED` and `RULES_MISSING_NOT_CONFIGURABLE`, and creating a 2025 auction returns `SEASON_DATA_INCOMPLETE` with every reason. The registry now shows 2025 as `PARTIALLY_VERIFIED` and `CONFIGURED`, with availability `PARTIALLY_CONFIGURED`.

**Rules:** the new `IPL_2025_MEGA` version 2 adds the sourced purse, starting-purse rule, player pool, reserve brackets and RTM. Version 1 is unchanged.

## 5. IPL 2026 rules verification

- **Official sources checked:** the five unconfirmed essential rules (bid increments, jump bids, lot timer, timer reset and unsold re-entry) were searched for in every cached official source:
  - the 2026 retention article, auction list announcement and auction overview;
  - the 2026 sold and unsold pages;
  - the 2025 auction list announcement and auction overview;
  - the 2025-27 regulations.

  **None states any of them.**
- **Guessed URLs:** three likely official article addresses returned HTTP 404.
- **Secondary sources:** a parallel search was started but did not finish within the session, so **no secondary finding is claimed**.

**Outcome:** all five rules stay `UNCONFIRMED`, they remain configurable only as labelled `SIMULATION_ASSUMPTION` values, and **historical mode stays locked for every season**. The 2026 ruleset was not changed, and its SHA-256 still matches the stored row.

## 6. Other changes

- **Simulation eligibility:** essential rules that are both unsourced and not configurable now block simulation (`RULES_MISSING_NOT_CONFIGURABLE`).
- **Auction creation:** refuses a season whose data or rules cannot support an auction, instead of failing later at lock.
- **Season leak fixed:** the auction overview previously listed data sources from every season. It now lists only sources cited by that season's own records; 2026 still shows exactly its 8.
- **Data quality:** `GET /api/v1/admin/data-quality` accepts `?season=`. Conflicts now carry `season_year`; the field was added, nothing removed.
- **Frontend:**
  - `/auction/2026` is replaced by a dynamic `/auction/[year]` route. 2026 keeps its URL, and the 2025 record is viewable at `/auction/2025`.
  - The overview reads each season's own published figure names.
- **Phase 2 tests:** these assumed the database held only 2026. They now scope to 2026 with **identical expected values**, and the test session imports both seasons, so a query that forgets its season fails.

## 7. Test results

All commands were run on 29 December 2026 against PostgreSQL 16.

| Command | Result |
|---|---|
| `uv run pytest -q` (full suite) | **200 passed**, exit 0 (185 earlier plus 6 in `test_realtime_hardening.py` and 9 in `test_season_2025.py`) |
| `uv run ruff check .` | All checks passed |
| `uv run ruff format --check .` | All files formatted |
| `uv run alembic check` | No new upgrade operations detected |
| `cli validate --season 2025` and `cli validate` | Both `ok: true` |
| `npm run lint` | exit 0 |
| `npx tsc --noEmit` | exit 0 (the first run failed on stale generated `.next` types for the deleted 2026 page; it passed after the build regenerated them) |
| `npm run build` | exit 0; `/auction/[year]` and `/seasons` built |
| `npm audit` | found 0 vulnerabilities |

**Fixed during the run:**
- One new test registered a user with a one-character display name.
- Two Phase 3.1 tests hardcoded `0004` as the head revision; they now read the head from Alembic.

## 8. Development database

- `0005` was applied and the 2025 data imported; a second import created nothing new.
- **Unchanged against the pre-Phase 3.1 fingerprint:** users, sessions, franchises, every auction table and the auction purse totals.
- **Changed, by design:** the rows added for 2025 plus the empty player fields that were filled.
- A temporary `dblink` extension used for the comparison was removed afterwards.

## 9. Known limitations

- **IPL 2025** cannot run an auction until official retained-player names and the squad, overseas and overspend rules are sourced.
- **Historical mode** is locked for every season; the five 2026 rules are not published in any reviewed official source.
- **Lot deadlines** are still set with the API host clock; only expiry uses database time.
- **Accelerated-round nomination** is not modelled.
- **Carried over:** the simulation preset is not owner-approved; the RCB and SRH overseas conflicts remain open; identity flags await review (now including 18 from 2025).

## 10. Git

- **Phase 3.2 commit:** `63c9ec3f4d75aa39213a7620c08e50895eef9995` (`feat: harden realtime clock and tickets, import IPL 2025 data`), 44 files, on top of `e89295d`.
- **Before committing:** every changed file was in scope. The secret scan of the staged diff found nothing, and no PDF, HTML, `.env`, dump or source-cache file was staged.
- **Push:** `git fetch` and `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `e89295d..63c9ec3  main -> main` with exit 0.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `63c9ec3f4d75aa39213a7620c08e50895eef9995`.
- **Fresh clone:** a clone from GitHub at that commit matched all 190 manifest entries, with no mismatches.
- **Follow-up commit:** this section was filled in by `docs: record Phase 3.2 commit and push verification`, which changes only this report and the manifest.

## 11. Next recommended phase

**Phase 4 (CFAI AI bidding)**, after your approval. Two decisions would unlock more of the game first:
- approve or change the 2026 simulation preset;
- decide whether a clearly labelled secondary source may supply the 2025 retained names. This would make 2025 playable in simulation only, never in historical mode.
