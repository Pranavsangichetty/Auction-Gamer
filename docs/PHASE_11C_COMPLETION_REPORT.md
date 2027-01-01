# Phase 11C Completion Report: CFAI Analytics

## Summary

Phase 11C adds a bounded Snowflake analytics layer for CFAI (Cricket Franchise Auction
Intelligence). It is six views over the Phase 11B RAW copy. PostgreSQL stays authoritative and
the game never reads Snowflake.

## Verified starting state

- Branch `main`, clean, in sync with `origin/main` at `6a75c3b`.
- Connected account `DNZEEIU-GV64991`, the verified Phase 11B account.
- The RAW data had 1 COMPLETED Solo auction: 369 lots (2 SOLD and 367 WITHDRAWN), 55 bids, 10
  seats (1 HUMAN and 9 AI), 175 squad entries (2 AUCTION and 173 CARRY_OVER) and 118 CFAI
  decisions across 6 profiles.

## Design

- **Where the views live:** `AUCTION_GAMER_ANALYTICS.RAW`, with the `CFAI_` prefix. The loader
  role holds CREATE VIEW on RAW but not CREATE SCHEMA. Phase 11C changes no grants and runs no
  provisioning SQL, so a separate ANALYTICS schema is left for later.
- **Views, not tables:** no data is copied. Every query recomputes from RAW, so raw records are
  never duplicated and there is nothing to refresh.
- **Idempotent builds:** `CREATE OR REPLACE VIEW` is used throughout. Building twice gives
  identical results, and the test suite checks this.
- **Inputs:** the views read only the RAW tables and RECORD fields on the Phase 11A allowlist.
  The allowlist is unchanged at 22 tables.
- **Code:** `backend/app/analytics/cfai.py` holds the definitions. Sources are `{table}`
  placeholders, so the same SQL runs against fixture tables in tests. Identifiers pass through
  `sink.ident()`.
- **Separation from the game:** no application module imports `cfai.py`. It runs only through
  the analytics CLI.

## Views and metric definitions

All money is in paise. "Observed" means a historical fact from accepted results. `PREDICTED_*`
columns are CFAI estimates recorded at decision time.

| View | Grain | Key metrics |
| --- | --- | --- |
| `CFAI_FRANCHISE_PURSE` | auction and franchise | `TOTAL_PURSE_PAISE`, `RETAINED_SPEND_PAISE`, `STARTING_PURSE_PAISE`, `SPENT_PAISE`, `REMAINING_PURSE_PAISE`, squad, overseas and retained counts, `AUCTION_BUYS`, `PURSE_USED_RATIO` (spent over starting purse), `SPEND_RECONCILES` (balance spend equals the sum of AUCTION squad prices) |
| `CFAI_SQUAD_COMPOSITION` | auction, franchise and primary role | player, overseas and wicketkeeper counts, auction buys and carry-overs, auction spend. A missing role reports as `UNKNOWN` |
| `CFAI_LOT_COMPETITION` | lot | outcome, buyer and final price (SOLD only), `BID_COUNT`, `BIDDING_FRANCHISES`, human and AI bids, opening and top bid, `IS_CONTESTED` (at least 2 distinct bidders), `PRICE_TO_RESERVE_RATIO` and CFAI BID and PASS decision counts |
| `CFAI_DECISION_OUTCOMES` | CFAI decision | action, bid amount, `PREDICTED_VALUATION_PAISE`, `PREDICTED_MAX_JUSTIFIED_BID_PAISE`, reason codes, bid outcome, `OBSERVED_LOT_OUTCOME`, `OBSERVED_FINAL_PRICE_PAISE`, `OBSERVED_WON_LOT`, `DECISION_ALIGNMENT`, `PRICE_MINUS_PREDICTED_VALUATION_PAISE`, `PRICE_WITHIN_PREDICTED_MAX` |
| `CFAI_PROFILE_SUMMARY` | auction and CFAI profile | decisions, BID and PASS counts, accepted and unaccepted bids, lots evaluated, sold lots evaluated, lots won, average predicted valuation, `MEAN_ABS_VALUATION_ERROR_PAISE` (over sold lots only) |
| `CFAI_AUCTION_KPIS` | auction | duration, participants and human participants, lots by outcome, lots without a result, total, average and top spend, bids, `HUMAN_BID_SHARE`, contested lots and CFAI decisions |

`DECISION_ALIGNMENT` compares the recommended action with what actually happened to the lot:

| Value | Meaning |
| --- | --- |
| `BID_AND_WON` | CFAI recommended a bid and its franchise bought the lot |
| `BID_SOLD_ELSEWHERE` | CFAI recommended a bid and another franchise bought the lot |
| `BID_NOT_SOLD` | CFAI recommended a bid and the lot went unsold or was withdrawn |
| `PASSED_BUT_WON` | CFAI passed and its franchise still bought the lot |
| `PASSED_SOLD_ELSEWHERE` | CFAI passed and another franchise bought the lot |
| `PASSED_NOT_SOLD` | CFAI passed and the lot went unsold or was withdrawn |
| `NO_RESULT` | the lot has no result yet |

## Assumptions

- There is one result per lot. The views keep the latest one defensively.
- The decision franchise is the franchise on the decision's participant seat.
- A PASS by a franchise that already held the lead shows as `PASSED_BUT_WON`. There are 3 such
  decisions in the live data. CFAI does not bid against its own leading bid, so these are
  expected.
- Valuation error is measured only on SOLD lots. Unsold and withdrawn lots have no observed
  price.
- Player names are the public cricket names from the allowlisted `players` table. No user data
  is read.
- Nothing is inferred beyond what the source columns record. There are no match or performance
  metrics because the source has none.

## Live results

- **Build:** `cfai-build` created all 6 views and the second run was identical. The views were
  rebuilt again after the final SQL formatting change.
- **Check against PostgreSQL:** `cfai-verify` recomputes four figures directly in PostgreSQL
  and compares them with the views. Every check matched with 0 differences in either direction:

  | Check | Rows matched |
  | --- | --- |
  | franchise spend | 10 of 10 |
  | sold lots | 2 of 2 |
  | decisions by profile | 10 of 10 |
  | squad roles | 48 of 48 |

- **Observed figures:**
  - 369 lots, 2 sold, 367 withdrawn.
  - Total spend 15,750,000,000 paise.
  - 55 bids: 13 human and 42 AI.
  - 2 contested lots and 118 CFAI decisions.
  - Alignment: 7 `BID_AND_WON`, 35 `BID_SOLD_ELSEWHERE`, 3 `PASSED_BUT_WON` and 73
    `PASSED_SOLD_ELSEWHERE`.
  - All 10 franchise purses reconcile.
- **Phase 11B pipeline:** the incremental sync covered 22 datasets with 0 changes and exit
  code 0. Reconciliation passed with exit code 0.
- **Snowflake disabled:** with `SNOWFLAKE_ENABLED=false`, `status` and `cfai-build` report
  `DISABLED` and exit 2 without connecting.

## Tests

`backend/tests/test_cfai_analytics.py` contains 10 tests.

Offline tests check that:
- every view reads only allowlisted tables and fields
- views are built in dependency order
- no forbidden or personal columns appear
- predictions and observations are labelled apart
- the generated DDL is deterministic and idempotent
- unsafe identifiers are rejected
- the build executes each view once

Two live tests are opt-in with `AG_SNOWFLAKE_LIVE_TESTS=1`. They run the real view SQL in
Snowflake over session TEMPORARY fixture tables and never touch the synced RAW data. They cover:
- empty sources, which give empty views
- known records with exact expected values
- null and incomplete records: a player with no role, a lot with no result and a decision
  with no valuation
- one row per decision, with no join fan-out
- repeated builds giving identical answers

Results:

| Run | Result |
| --- | --- |
| CFAI tests with the live tests enabled | 10 passed |
| Full backend suite | 436 collected: 434 passed and 2 skipped (the opt-in live tests) |
| Ruff check, Ruff format check and compileall | clean |

## Changes

- New: `backend/app/analytics/cfai.py` and `backend/tests/test_cfai_analytics.py`.
- `backend/app/analytics/cli.py`: new `cfai-build` and `cfai-verify` commands.
- `backend/pyproject.toml`: S608 ignore for the CFAI test file. Its SQL identifiers are code
  constants.
- There are no Alembic migrations, no new dependencies, no allowlist changes, no grant changes
  and no application behavior changes.

## Limitations

- The views sit in RAW until an ANALYTICS schema is provisioned.
- There is no scheduler. Run `sync` and then query the views; views need no rebuild unless
  their SQL changes.
- There is only one completed auction, so profile comparisons are not yet statistically
  meaningful.
- Tournament and simulation analytics are out of scope. Those RAW tables are empty.
