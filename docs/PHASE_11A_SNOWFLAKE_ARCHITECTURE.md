# Phase 11A: Snowflake Analytics Architecture

## 1. Principles

- **PostgreSQL stays authoritative** for every auction, bid, result, CFAI decision and tournament. Snowflake receives a read-only analytical copy.
- **The game never depends on Snowflake.** No game module imports the analytics package and the API does not read any `SNOWFLAKE_*` setting. A test proves the API starts and serves without importing it. A missing, wrong or unreachable Snowflake account affects only the analytics command.
- **Least data:** only allowlisted columns leave PostgreSQL. No credentials, contact details or identity of human players are ever exported.
- **Idempotent by design:** every load is a keyed MERGE, so repeats and retries never duplicate rows.

## 2. Architecture

```
 Browser ── Next.js ── FastAPI ── PostgreSQL 16  (authoritative, unchanged)
                          │            │
                       CFAI, clock     │ read-only SELECT of allowlisted columns
                       (unchanged)     ▼
                            python -m app.analytics.cli sync   (scheduled job, separate process)
                                       │  keyed MERGE over TLS, own credentials
                                       ▼
                    Snowflake  AUCTION_GAMER database
                      RAW        one VARIANT table per source table + SYNC_STATE
                       │  views or dynamic tables (Phase 11B)
                      CORE       typed, deduplicated, standardised
                       │
                      ANALYTICS  facts and dimensions
                       │
                      REPORTING  dashboard views, semantic views (later phases)
```

## 3. Data Sources (audited)

### Reference data
Full refresh, merged by key:

| Table | Exported columns (summary) | Notes |
| --- | --- | --- |
| `seasons` | year, status, auction format and data status | 2022 to 2027 |
| `franchises` | id, code, city, active and verification | Names are omitted as display text, and codes identify franchises |
| `franchise_seasons` | Retained counts and spend, purses, slots and post-auction figures | Per franchise per season |
| `players` | Name, country, overseas, styles, roles and wicketkeeper | Public cricket facts. Date of birth, profile URLs and images are omitted |
| `historical_auction_events` | Code, season, type and date | Real IPL auction events |
| `player_auction_records` | Registration, reserve price, set, capped status, real outcome, buyer and price | Real registrations and outcomes, with their verification status |
| `franchise_season_rosters` | Retained and traded players with contract amounts | |
| `auction_rulesets` | Code, version, season and verification | |

### Game auctions
Exported once an auction is `COMPLETED` or `CANCELLED`:

| Table | What it gives analytics |
| --- | --- |
| `auctions` | Season, ruleset, rule mode, assumption preset, room mode (Solo, Hybrid or Multiplayer), status and timestamps |
| `auction_participants` | Seat, franchise, `HUMAN` or `AI` and the CFAI personality code. No user id |
| `auction_franchise_balances` | Starting purse, spent, remaining, squad and overseas counts |
| `auction_lots` | Each lot with reserve, round, status, final bid, leader and timestamps |
| `auction_bids` | Full bid history: franchise, `HUMAN` or `AI`, amount, sequence and time. No user id |
| `auction_results` | Sold, unsold or withdrawn, buyer, price and who decided |
| `auction_squad_entries` | Final squads, with carry-over and purchased players |
| `cfai_decisions` | Every AI evaluation: personality, bid or pass, amount, valuation, ceiling, reason codes and outcome. The detailed `details` JSON is omitted |

### Tournaments
Exported once `COMPLETED` or `CANCELLED`:
- `tournaments`
- `tournament_franchises`: controller type and snapshot hash, with no human name
- `tournament_fixtures`: results and optional scores

Standings are not stored; they are derived from fixtures in Snowflake, exactly as the API does.

### Simulation records (append-only)
- `simulation_runs` by `created_at`
- `simulation_batches` once `finished_at` is set
- `simulation_benchmark_reports` by `created_at`

### Never exported
- **Tables:** `users`, `auth_sessions` and `ws_ticket_uses`.
- **Columns:** user and owner ids, emails, display and controller names, password hashes, refresh token hashes, room join codes, idempotency keys, and auction and tournament names (free text typed by users).

The tests enforce both lists against every dataset.

### Not available as data
These must not be assumed in analytics:
- Real IPL match results or schedules.
- Player match statistics beyond the `player_season_stats` table, which is not exported yet.
- Historical rules for 2022 to 2025 and 2027 (recorded as `UNCONFIRMED`).
- Presence or connection history.

## 4. Proposed Snowflake Schemas

| Schema | Contents | Owner |
| --- | --- | --- |
| `RAW` | One table per source table (`RECORD_KEY`, `RECORD VARIANT`, `RECORD_SHA256`, `SOURCE_TABLE`, `SYNCED_AT`), plus `SYNC_STATE` (`DATASET`, `WATERMARK`, `LAST_ROWS`, `UPDATED_AT`). Created by the loader with `CREATE … IF NOT EXISTS` | Loader role |
| `CORE` | Typed views over `RAW`, for example `CORE.AUCTION_BIDS` with real numeric and timestamp columns. Money is kept as integer paise, as in PostgreSQL | Transform role |
| `ANALYTICS` | Dimensions and facts (below) | Transform role |
| `REPORTING` | Read-only views for dashboards, plus semantic views for Cortex Analyst in a later phase | Transform role |

### Proposed analytical model (Phase 11B)
- **Dimensions:** `DIM_SEASON`, `DIM_FRANCHISE`, `DIM_PLAYER`, `DIM_RULESET`, `DIM_CFAI_PERSONALITY`, `DIM_AUCTION` (mode, rule mode, preset and status).
- **Facts:**
  - `FACT_BID`, one row per accepted bid
  - `FACT_LOT_RESULT`, one row per lot outcome
  - `FACT_SQUAD_ENTRY`
  - `FACT_FRANCHISE_AUCTION`, purse and squad per franchise per auction
  - `FACT_CFAI_DECISION`
  - `FACT_FIXTURE`
  - `FACT_SIMULATION_RUN`
  - `FACT_REAL_AUCTION_RECORD`, from `player_auction_records`, kept separate so real and simulated outcomes are never mixed

## 5. Ingestion Strategy

- **Extraction:** `app/analytics/extract.py` reads only allowlisted columns with SQLAlchemy, in key order and in batches of `SNOWFLAKE_BATCH_ROWS` (default 500). It never writes to PostgreSQL. Point it at a read replica in production if one exists.
- **Loading:** `SnowflakeSink` does the following:
  - **Schema setup:** it creates `RAW` and the tables if missing.
  - **Batch merge:** it runs one `MERGE` per batch, keyed on `RECORD_KEY`. Unchanged records (same SHA-256) are not rewritten and new ones are inserted. Repeats and retries cannot duplicate rows.
  - **Watermarks:** it stores per-dataset watermarks in `RAW.SYNC_STATE`.
- **Failure handling:**
  - A batch is retried twice with exponential backoff.
  - A dataset that still fails is reported, keeps its old watermark and is redone on the next run.
  - The other datasets continue.
- **Exit code:** the command exits 1 if any dataset failed, so a scheduler can alert.
- **Validation now:** the column allowlist is checked against the live schema by tests, and every row carries its SHA-256.
- **Validation planned (Phase 11B):** reconciliation queries comparing PostgreSQL and Snowflake row counts per finalised auction.
- **Backfill:** `sync --backfill` ignores watermarks and resends everything. Because loads are keyed MERGEs this is safe at any time, for example after adding a dataset.

## 6. Incremental Synchronisation

| Mode | Watermark | Why it is safe |
| --- | --- | --- |
| Reference | None (full each run) | Small tables. Measured on the development database: 793 players, 946 auction records and 432 roster rows |
| Auction | `auctions.ended_at` of COMPLETED or CANCELLED auctions | A terminal auction never changes again (enforced by the lifecycle), so each auction is exported whole, exactly once per change |
| Tournament | `tournaments.ended_at` of COMPLETED or CANCELLED tournaments | Same reasoning |
| Append | `created_at` or `finished_at` | These rows are never updated |

- **Window:** each run covers (watermark, now − 5 minutes]. The five-minute lag covers transactions that commit shortly after the timestamp they record. Overlap only re-sends rows the MERGE then skips.
- **Freshness:** run `sync` on a schedule, for example every 15 to 60 minutes with cron, a systemd timer or a `docker compose run` job. A single run is cheap because finalised auctions are exported once.
- **Live auctions:** in-progress auctions are deliberately not exported. Real-time streaming (CDC, Snowpipe Streaming) is not needed for post-auction analytics and is not proposed.

## 7. Security Design

- **Separate credentials:** a separate Snowflake service user, never the PostgreSQL credentials and never a personal or ACCOUNTADMIN login.
- **Authentication:** key-pair authentication is preferred (`SNOWFLAKE_PRIVATE_KEY_PATH`, an encrypted PKCS#8 key mounted as a secret). A password is supported as a fallback.
- **No secrets in the repository:** credentials are read only from environment variables. `backend/.env.example` holds commented placeholders.
- **Safe error reporting:** errors are reported by exception type only, so credentials are never echoed. A test checks this.
- **Identifier safety:** identifiers in generated SQL come only from code constants and are validated by `ident()`. Every value is a bound parameter.
- **Isolation:** Snowflake failures cannot affect the game, because the integration runs in a separate process the game never imports.

## 8. Environment Variables

All are read only by `python -m app.analytics.cli`.

| Variable | Required when enabled | Default |
| --- | --- | --- |
| `SNOWFLAKE_ENABLED` | Yes | `false` |
| `SNOWFLAKE_ACCOUNT` | Yes | |
| `SNOWFLAKE_USER` | Yes | |
| `SNOWFLAKE_PRIVATE_KEY_PATH` or `SNOWFLAKE_PASSWORD` | One of them | |
| `SNOWFLAKE_PRIVATE_KEY_PASSPHRASE` | If the key is encrypted | |
| `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE` | Yes | |
| `SNOWFLAKE_RAW_SCHEMA` | No | `RAW` |
| `SNOWFLAKE_LOGIN_TIMEOUT_SECONDS`, `SNOWFLAKE_NETWORK_TIMEOUT_SECONDS` | No | `10`, `30` |
| `SNOWFLAKE_BATCH_ROWS` | No | `500` |

## 9. Required Snowflake Permissions

Run once by an administrator. Names are suggestions:

```sql
CREATE ROLE AUCTION_GAMER_LOADER;
CREATE WAREHOUSE AUCTION_GAMER_WH WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE;
CREATE DATABASE AUCTION_GAMER;
CREATE SCHEMA AUCTION_GAMER.RAW;
GRANT USAGE ON WAREHOUSE AUCTION_GAMER_WH TO ROLE AUCTION_GAMER_LOADER;
GRANT USAGE ON DATABASE AUCTION_GAMER TO ROLE AUCTION_GAMER_LOADER;
GRANT USAGE, CREATE TABLE ON SCHEMA AUCTION_GAMER.RAW TO ROLE AUCTION_GAMER_LOADER;
CREATE USER AUCTION_GAMER_LOADER TYPE = SERVICE DEFAULT_ROLE = AUCTION_GAMER_LOADER
  DEFAULT_WAREHOUSE = AUCTION_GAMER_WH RSA_PUBLIC_KEY = '<public key>';
GRANT ROLE AUCTION_GAMER_LOADER TO USER AUCTION_GAMER_LOADER;
```

- **Schema creation:** if the schema is created by the administrator as above, the loader's `CREATE SCHEMA IF NOT EXISTS` is a no-op. Otherwise the loader also needs `CREATE SCHEMA` on the database.
- **Transform role:** a separate role reads `RAW` and owns `CORE`, `ANALYTICS` and `REPORTING`.
- **Readers:** dashboard readers get `SELECT` on `REPORTING` only.
- **Network policy:** add one for the service user that allows only the host that runs the sync.

## 10. Deployment Considerations

- **Driver:** the Snowflake driver is an optional install on the machine or image that runs the sync: `uv pip install snowflake-connector-python`. It is deliberately not a dependency of the API image, so normal startup never needs it.
- **Running it:** run the sync as a scheduled one-shot job next to the stack, for example a `docker compose run` of the backend image with the driver added.
- **Database access:** it needs the PostgreSQL `DATABASE_URL` (a read-only database user is recommended) plus the `SNOWFLAKE_*` variables.
- **Cost:** an XSMALL warehouse with a 60-second auto-suspend keeps cost to the minutes the sync runs.

## 11. Remaining Implementation Steps

1. **Phase 11B:**
   - provision the Snowflake objects in section 9
   - install the driver and run `check`, then `sync --backfill`, against a real account
   - verify the MERGE, the watermarks and the row counts against PostgreSQL
2. Build the `CORE` typed views and the `ANALYTICS` facts and dimensions.
3. Add reconciliation checks and a scheduled job.
4. Later phases:
   - add `REPORTING` views and semantic views
   - add dashboards
   - consider AI insights over the analytical model
