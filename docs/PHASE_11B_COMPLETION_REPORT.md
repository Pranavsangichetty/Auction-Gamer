# Phase 11B Completion Report: Live Snowflake Data Pipeline

## 1. Summary

Auction Gamer data now flows from PostgreSQL into Snowflake through the Phase 11A foundation, running live against Snowflake account `DNZEEIU-GV64991`:
- a dedicated key-pair service user and a low-privilege loader role
- a historical backfill of all 22 allowlisted tables
- two incremental syncs proving idempotency
- reconciliation showing exact parity, with no duplicate, missing or extra records

PostgreSQL remains authoritative and the game still never imports the analytics code.

Everything in sections 2 to 6 was done live against Snowflake. Section 7 covers the separate mocked and PostgreSQL-only tests.

## 2. Repository Verification

Before starting, local `main` and `origin/main` were both at `5286802` with a clean working tree. I read the Phase 11A architecture document and completion report.

## 3. Resources Created (verified in Snowflake)

### Provisioning SQL
Run as ACCOUNTADMIN, exactly as supplied by the project owner:

| Object | Details |
| --- | --- |
| Database `AUCTION_GAMER_ANALYTICS` | Created. This replaces the `AUCTION_GAMER` name suggested in the Phase 11A document |
| Schema `AUCTION_GAMER_ANALYTICS.RAW` | Created. The first attempt ran before the database existed and failed; the rerun succeeded |
| Warehouse `AUCTION_GAMER_WH` | X-Small, auto-suspend 60 seconds, auto-resume, initially suspended |
| Role `AUCTION_GAMER_LOADER_ROLE` | Created, then granted to user `PRANAV` as the SQL specified |

### Dedicated service user
The Phase 11B brief requires a dedicated service user and the supplied SQL did not create one, so I added `AUCTION_GAMER_LOADER`:
- **Type:** `TYPE = SERVICE`, so it cannot log in with a password or interactively.
- **Authentication:** RSA key-pair only.
- **Defaults:** default role `AUCTION_GAMER_LOADER_ROLE`, warehouse `AUCTION_GAMER_WH` and namespace `AUCTION_GAMER_ANALYTICS.RAW`.
- **Grants:** only the loader role (`SHOW GRANTS TO USER` returns that single grant).

### Loader role permissions
Verified with `SHOW GRANTS TO ROLE AUCTION_GAMER_LOADER_ROLE`, 7 grants in total:
- `USAGE` on the warehouse
- `USAGE` on the database
- `USAGE` on schema `RAW`
- `CREATE TABLE`, `CREATE STAGE`, `CREATE FILE FORMAT` and `CREATE VIEW` on schema `RAW`

There is no account-level privilege, no `CREATE SCHEMA` and no access to any other database. ACCOUNTADMIN was used only for provisioning and for the independent checks in section 6. All ingestion ran as the loader role.

## 4. Authentication and Secret Handling

- **Private key:** the key pair was generated locally. The private key is an encrypted PKCS#8 file at `%USERPROFILE%\.snowflake\auction_gamer_loader.p8`, outside the repository. Its Windows ACL was reduced to the owner only.
- **Passphrase and settings:** the random passphrase and the `SNOWFLAKE_*` settings are only in `backend/.env`, which is git-ignored (verified with `git check-ignore`). They are not in any committed file, log line or this report.
- **Public key only:** only the public key was sent to Snowflake.
- **Connection check:** `python -m app.analytics.cli check` returned `CONNECTED` with role `AUCTION_GAMER_LOADER_ROLE`, warehouse `AUCTION_GAMER_WH` and Snowflake 10.44.109.

## 5. Implementation Changes

Phase 11A was reused. Only these changes were needed:

| File | Change |
| --- | --- |
| `backend/pyproject.toml` and `uv.lock` | `snowflake-connector-python` (4.8.1 installed) added as an optional `snowflake` dependency group. The API install (`uv sync --no-dev`) does not include it: `uv export --no-dev` lists 0 Snowflake packages, and `uv lock --check` passes |
| `app/analytics/sink.py` | `ensure_schema()` no longer runs `CREATE SCHEMA` (the loader role intentionally lacks it); it uses the admin-provisioned schema and creates the RAW tables. Added `keys()` for reconciliation |
| `app/analytics/reconcile.py` | **New.** Compares the keys the exporter would send with the keys stored in Snowflake and reports source and target counts, duplicates, missing keys and extra keys per table |
| `app/analytics/cli.py` | New `reconcile` command. It exits 1 on any mismatch |

The 22-table allowlist, the forbidden column list and the five-minute safety window are unchanged.

## 6. Live Results

### Sequence
`sync --backfill`, `sync`, `sync`, `reconcile`, all exiting 0 with no dataset errors.

| Table | Backfill rows (changed) | Sync 1 rows (changed) | Sync 2 rows (changed) | PostgreSQL | Snowflake | Dup | Missing | Extra |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| seasons | 6 (6) | 6 (0) | 6 (0) | 6 | 6 | 0 | 0 | 0 |
| franchises | 10 (10) | 10 (0) | 10 (0) | 10 | 10 | 0 | 0 | 0 |
| franchise_seasons | 20 (20) | 20 (0) | 20 (0) | 20 | 20 | 0 | 0 | 0 |
| players | 793 (793) | 793 (0) | 793 (0) | 793 | 793 | 0 | 0 | 0 |
| historical_auction_events | 2 (2) | 2 (0) | 2 (0) | 2 | 2 | 0 | 0 | 0 |
| player_auction_records | 946 (946) | 946 (0) | 946 (0) | 946 | 946 | 0 | 0 | 0 |
| franchise_season_rosters | 432 (432) | 432 (0) | 432 (0) | 432 | 432 | 0 | 0 | 0 |
| auction_rulesets | 1 (1) | 1 (0) | 1 (0) | 1 | 1 | 0 | 0 | 0 |
| auctions | 1 (1) | 0 (0) | 0 (0) | 1 | 1 | 0 | 0 | 0 |
| auction_participants | 10 (10) | 0 (0) | 0 (0) | 10 | 10 | 0 | 0 | 0 |
| auction_franchise_balances | 10 (10) | 0 (0) | 0 (0) | 10 | 10 | 0 | 0 | 0 |
| auction_lots | 369 (369) | 0 (0) | 0 (0) | 369 | 369 | 0 | 0 | 0 |
| auction_bids | 55 (55) | 0 (0) | 0 (0) | 55 | 55 | 0 | 0 | 0 |
| auction_results | 369 (369) | 0 (0) | 0 (0) | 369 | 369 | 0 | 0 | 0 |
| auction_squad_entries | 175 (175) | 0 (0) | 0 (0) | 175 | 175 | 0 | 0 | 0 |
| cfai_decisions | 118 (118) | 0 (0) | 0 (0) | 118 | 118 | 0 | 0 | 0 |

### How to read the table
- **Reference tables** are resent in full on every run. The MERGE skips unchanged records, so both later syncs changed 0 rows.
- **Finalised-auction tables** sent 0 rows on the later syncs, because the watermark had already passed the auction's `ended_at`.
- **Idempotency:** the two incremental syncs changed 0 rows in total.

### Zero-row tables (not failures)
These six tables have no rows in the development database yet, so 0 were extracted and stored:
- `tournaments`, `tournament_franchises` and `tournament_fixtures`
- `simulation_runs`, `simulation_batches` and `simulation_benchmark_reports`

Each synced without error and has a watermark.

**No dataset failed.**

### Independent checks in Snowflake
Run as ACCOUNTADMIN:
- `INFORMATION_SCHEMA` shows 22 RAW tables holding 3,317 rows, equal to the sum of the table above. `SYNC_STATE` has 22 watermarks.
- **Privacy scan:** 0 records with `user_id`, `display_name` or `email` in `AUCTION_PARTICIPANTS`. 0 with `user_id` or `idempotency_key` in `AUCTION_BIDS`. 0 with `join_code`, `host_user_id` or `name` in `AUCTIONS`. 0 player records containing `@` or `argon2`.
- **Humans:** they appear only as `participant_type = HUMAN`, in 1 seat and 13 bids.

## 7. Tests

### Mocked and PostgreSQL-only tests
These use no Snowflake connection.

`backend/tests/test_analytics.py` now has 18 tests: the 15 from Phase 11A plus 3 new.
- `test_reconciliation_detects_duplicates_missing_and_extra_keys`
- `test_reconcile_after_a_memory_sync_matches_postgres`: an in-memory sync of a played auction reconciles exactly, and a removed row is reported as missing.
- `test_loader_never_creates_schemas_and_only_creates_raw_tables`: the loader issues `USE SCHEMA RAW`, no `CREATE SCHEMA` and exactly 23 `CREATE TABLE IF NOT EXISTS RAW.…` statements.

The retry, partial-failure, privacy, disabled, misconfigured, unavailable and game-independence tests from Phase 11A still pass unchanged.

| Check | Result |
| --- | --- |
| `pytest` (full backend suite) | **426 passed, 0 failed**: 423 from Phase 11A and 3 new |
| `ruff check` and `ruff format --check` | All checks passed, 138 files formatted |
| `compileall` | Exit 0 |
| `alembic check` | No new upgrade operations. No migration added or changed |
| `uv lock --check` | Consistent |

**Environment note:** the Docker daemon stopped once during this phase and was restarted before the PostgreSQL steps.

### Application without Snowflake
`test_the_api_starts_and_serves_without_snowflake_and_never_imports_it` starts the API in a fresh process and serves `/api/v1/health` with 200. It imports neither `app.analytics` nor the `snowflake` package. The API never reads the local `SNOWFLAKE_*` settings.

### Not run
No frontend file changed, so the frontend checks were not rerun.

## 8. Security Verification

- The 22-table allowlist and the forbidden tables and columns are unchanged and test-enforced.
- No email, display name, password or password hash, session, refresh token, room code or user-entered name reached Snowflake (section 6).
- The service user holds only the loader role, and that role holds only the grants listed in section 3.
- The credential scan of the Git diff is in section 10.
- Snowflake takes no part in bidding, CFAI, the clock or tournaments. It runs only as the analytics CLI, in its own process.

## 9. Remaining Limitations

- **Manual scheduling:** the sync runs when `python -m app.analytics.cli sync` is invoked. No scheduler or Snowflake task was set up.
- **Only RAW exists:** the `CORE`, `ANALYTICS` and `REPORTING` layers, typed views and dashboards are not built.
- **Small volume:** the development database holds one finished auction and no tournaments or simulations, so volume and performance at scale are untested.
- **Reconciliation at scale:** it compares full key sets, which suits current volumes. Large tables would need per-partition checksums instead.
- **Personal user access:** the loader role is also granted to the personal user `PRANAV`, as the supplied SQL requested. Revoke it if it is not needed.
- **Key rotation:** it is manual. Set `RSA_PUBLIC_KEY_2`, switch the key file, then unset the old key.
- **No network policy:** none restricts the service user yet.

## 10. Git

- **Feature commit:** `b7c97a60586dc8a295d95e98f089c0975de8aba7` (fast-forward `5286802..b7c97a6`, no force).
- **Contents:** 8 files:
  - `app/analytics/cli.py`, `reconcile.py` (new) and `sink.py`
  - `tests/test_analytics.py`
  - `pyproject.toml` and `uv.lock`
  - this report
  - the regenerated `FILE_MANIFEST.md`
- **Excluded:** no migration and no frontend file.
- **Secret scan of the staged diff:**
  - The key passphrase does not appear.
  - No private key block appears.
  - `backend/.env` is ignored and untracked.
  - No `.p8`, `.pem` or `.env` file is tracked.
  - The only `.p8` mention is the key's location in section 4, which is not a secret.
- **Follow-up:** this section was recorded in a docs commit, and synchronisation was verified after that push.
