# Phase 11A Completion Report: Snowflake Analytics Foundation

## 1. Summary

Auction Gamer now has a safe foundation for exporting analytical data to Snowflake. It is built as a separate, optional and disabled-by-default `app/analytics` package:
- an explicit export allowlist
- read-only incremental extraction from PostgreSQL
- an idempotent MERGE-based Snowflake loader with watermarks and retries
- a connectivity check
- a command-line interface

The full design is in `docs/PHASE_11A_SNOWFLAKE_ARCHITECTURE.md`. No game behaviour, authentication, migration or dependency changed.

**Not done:** a live load into Snowflake (section 6).

## 2. Repository Verification

Before starting:
- local `main` and `origin/main` were both at `c32390b` with a clean working tree
- `docs/PHASE_10_COMPLETION_REPORT.md` existed

## 3. Data Audit Findings

- **Personal data:** `users` holds email, password hash and display name. `auth_sessions` and `ws_ticket_uses` hold credentials. None are exported.
- **No update timestamps:** auctions, lots and balances have none. The incremental unit is therefore the finalised auction: a COMPLETED or CANCELLED auction never changes again, so `ended_at` is a safe watermark. Tournaments work the same way.
- **Append-only:** simulation runs, batches and benchmark reports are append-only, with `created_at` or `finished_at` as the watermark.
- **Reference data:** the catalogue tables are small and are fully refreshed each run.
- **Not available:** real IPL match results, historical rules for unreviewed seasons and connection history. They are documented as such, not invented.

The audited tables and their exported columns are listed in section 3 of the architecture document.

## 4. Implementation

| File | Purpose |
| --- | --- |
| `app/analytics/config.py` | `SnowflakeSettings` with its own `SNOWFLAKE_` prefix, read only by the analytics CLI. `config_status()` reports DISABLED, MISCONFIGURED (listing the missing variables) or CONFIGURED without connecting |
| `app/analytics/datasets.py` | The export allowlist: 22 datasets in four sync modes, plus the forbidden tables and columns |
| `app/analytics/extract.py` | Read-only, batched extraction of allowlisted columns for a watermark window |
| `app/analytics/sink.py` | The `Sink` interface, `MemorySink` and `SnowflakeSink` (schema setup, keyed MERGE that skips unchanged rows, `SYNC_STATE` watermarks). Also identifier validation and `run_sync` with per-batch retry and backoff and per-dataset failure isolation |
| `app/analytics/cli.py` | `status`, `plan`, `dry-run`, `check`, `sync` and `sync --backfill`. Exit codes: 0 success, 1 failure, 2 disabled or misconfigured |
| `backend/.env.example` | Snowflake variables, disabled and commented out |
| `backend/pyproject.toml` | A documented ruff `S608` exception for `sink.py`, whose SQL names only validated constants |

### Safety measures
- The Snowflake driver is imported only inside `connect()`. It is not a project dependency, so the API image and normal startup are unchanged.
- Only allowlisted columns are selected.
- Errors are reported by exception type only, never with credentials.
- A sync stops five minutes behind the current time, so rows committed late are not skipped.

## 5. Tests and Verification

### New tests: `backend/tests/test_analytics.py`, 15 tests

| Group | Covers |
| --- | --- |
| Export contract | No forbidden table or column is in any dataset, and every exported column exists in the real schema |
| Disabled | Disabled by default. `check` never connects when disabled or misconfigured. The CLI exits 2 for `status`, `check` and `sync` |
| Misconfigured and configured | Missing values are listed. A missing key file is detected. Complete configuration reports CONFIGURED without connecting |
| Unavailable | A missing driver gives DRIVER_MISSING. An unreachable account gives UNAVAILABLE with no credential echoed. A stubbed working connection gives CONNECTED and is closed |
| SQL generation | Identifier validation rejects injection attempts. The MERGE is keyed and skips unchanged hashes. Parameters are bound |
| Extraction and sync on PostgreSQL | Only finalised auctions are exported (a live one is not). Humans appear only as `HUMAN`, with no user id, email or password hash. Reference data is complete. A second run changes nothing. Incremental runs pick up only newly finalised auctions and tournaments. A failing dataset keeps its watermark after two retries while the others continue. Batching and the window are respected |
| Game independence | A separate process with `SNOWFLAKE_ENABLED=true` and an empty account starts the API and serves `/api/v1/health` with 200, without importing `app.analytics` or the Snowflake driver |

### Results

| Check | Result |
| --- | --- |
| `pytest` (full backend suite) | **423 passed, 0 failed**: 408 from Phase 10 and 15 new |
| `ruff check` and `ruff format --check` (app, tests, alembic and scripts) | All checks passed, 137 files formatted |
| `compileall` | Exit 0 |
| `alembic check` | No new upgrade operations. No migration added |

**Environment note:** the Docker daemon stopped once during this phase and was restarted before the reported runs.

### Real data dry run
`python -m app.analytics.cli dry-run` on the development database (read-only, into memory) extracted all 22 datasets with no errors. That included:
- 6 seasons, 10 franchises, 20 franchise seasons, 793 players, 946 auction records and 432 roster rows
- 1 finalised auction with its 10 seats, 369 lots, 55 bids, 369 results, 175 squad entries and 118 CFAI decisions

`status` and `check` both report `DISABLED` with exit code 2, as expected.

### No frontend changes
No frontend files changed, so the frontend typecheck, build and browser suites were not rerun. Their Phase 10 results stand.

## 6. Live Snowflake Verification and Blockers

- **The app could not connect.** It has no Snowflake account or credentials, and the Snowflake driver is not installed. I did not fake a connection.
- **What I could check against real Snowflake**, read-only through this session's own Snowflake connection:
  - **Ran successfully:** the MERGE source query (`SELECT … PARSE_JSON(column2) … FROM VALUES …`) returned the expected rows.
  - **Not verified:** compiling the full `MERGE` and the RAW `CREATE TABLE` failed only because the target database does not exist. I did not create objects in your account without approval, so these two statements are unverified against Snowflake.
  - **Privileges:** this session's connection uses ACCOUNTADMIN. The design calls for a dedicated least-privilege service role instead (architecture document, section 9).
- **Not yet exercised live:** `SnowflakeSink`'s watermark SQL and `rowcount` handling. It is clearly labelled in the code.

### Needs a real account (Phase 11B)
1. Run the setup SQL in section 9 of the architecture document.
2. Install `snowflake-connector-python` where the sync runs.
3. Set the variables, run `check`, then `sync --backfill`.
4. Reconcile row counts against PostgreSQL.

## 7. Scope Kept

- **Unchanged:** PostgreSQL, the auction engine, CFAI, authentication and the frontend.
- **No migrations:** none added or changed.
- **No dashboards or infrastructure:** no dashboards and no new infrastructure.
- **Game independence:** nothing in the game imports the analytics package.

## 8. Git

- **Feature commit:** `3cd455f6e9b7c3f22275f5602ab44885f19702d1` (fast-forward `c32390b..3cd455f`, no force).
- **Contents:** 12 files:
  - the `app/analytics` package (5 modules) and `tests/test_analytics.py`
  - `backend/.env.example` and `backend/pyproject.toml`
  - the architecture document and this report
  - the regenerated `FILE_MANIFEST.md`
- **Excluded:** no migration, no `uv.lock` change, no frontend file and no new dependency.
- **Secret scan:** the staged diff found no real credential. The only password-like value is the obvious fake `not-a-real-password` in the tests, which checks that credentials are never echoed.
- **Follow-up:** this section was recorded in a docs commit, and synchronisation was verified after that push.
