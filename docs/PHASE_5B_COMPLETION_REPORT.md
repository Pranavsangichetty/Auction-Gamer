# Phase 5B Completion Report: Batch Simulations and Personality Benchmarking

## 1. Initial state

- `main` and `origin/main` were both at `7e92e15` (Phase 5A report update), with a clean working tree.
- The Alembic head was `0007_simulation_runs` and 291 backend tests were passing.
- The PostgreSQL 16 container was healthy.

## 2. Batch architecture

`POST /api/v1/simulation-batches` runs a list of seeds in order, inside the request, through the existing `runner.run`. There is no second bidding engine and no background queue.

1. **Replay check.** If the caller already used this `idempotency_key` with the identical request, the stored batch is returned (200, `replayed: true`). The same key with a different request is refused with `IDEMPOTENCY_KEY_REUSED`.
2. **Validation before any work.** Each of the following happens once and no batch row is written if it fails:
   - the inputs are loaded with the Phase 5A `load_inputs`, so missing rules, wrong-season presets, locked rules and incomplete seasons are rejected
   - the limits are checked (section 4)
   - personality assignments are validated
3. **Batch row.** The row is committed with status `RUNNING` and every run pending. The unique key `(owner_user_id, idempotency_key)` makes a concurrent duplicate fail on insert; that request then returns the batch that won.
4. **Per-run commits.** Each run is committed on its own as a `simulation_runs` row linked by `batch_id` and `batch_index`, with the batch counts updated in the same commit.
   - A run that raises is rolled back alone and recorded in `failures` with its index, seed, code and message.
   - Completed runs are never touched by a later failure.
5. **Finish.** The aggregate is computed from the stored runs and the status is set:
   - `COMPLETED` when no run failed
   - `PARTIAL` when some failed
   - `FAILED` when none completed

Pending runs are derived as requested minus completed minus failed. A batch interrupted mid-way therefore stays `RUNNING` with an honest pending count and is never reported as complete.

### Storage (migration `0008_simulation_batches`)

- **New table** `simulation_batches` holds the owner, key, request hash, season, configuration (the request, resolved ruleset and effective rule values with their statuses), seeds, status, counts, failures, aggregate and timestamps.
- **Database checks** limit the status values and require that completed plus failed runs never exceed requested runs.
- **New columns** `batch_id` and `batch_index` on `simulation_runs` are nullable, so single runs are unchanged. A unique key covers `(batch_id, batch_index)`.
- **Isolation.** Nothing references an auction table.

### Reproducibility

- Every batch run stores its own seed and the full configuration.
- A test reruns each batch seed through the unchanged single-run API and gets the identical result hash.
- A second batch with a new key and the same inputs reproduces every hash and an identical aggregate.

## 3. API

| Endpoint | Behaviour |
|---|---|
| `POST /api/v1/simulation-batches` | 201 for a new batch, or 200 for an idempotent replay; returns status, counts, failures, run list and aggregate |
| `GET /api/v1/simulation-batches` | the caller's own batches, with status and counts only |
| `GET /api/v1/simulation-batches/{id}` | one batch, for its owner or an admin |

**Request fields** for `POST /api/v1/simulation-batches`:
- `idempotency_key` (required)
- `season_year`
- `seeds`
- the Phase 5A options: `ruleset_code`, `ruleset_version`, `assumption_preset`, `rule_overrides`, `personalities` and `lot_limit`

**Access:**
- authentication is required (401)
- other users get 404
- runs created by a batch stay private through the single-run API too

**Unchanged:** the Phase 5A endpoints `/api/v1/simulations` behave as before.

## 4. Limits and failure handling

| Limit | Default | Error |
|---|---|---|
| runs per batch (`SIMULATION_BATCH_MAX_RUNS`) | 20; may be lowered, never raised above 20 | `BATCH_TOO_LARGE` |
| simulated lots per batch, runs times lots per run (`SIMULATION_BATCH_MAX_LOT_RUNS`) | 4,000 (about 11 full 2026 seasons) | `BATCH_WORKLOAD_TOO_LARGE` |
| duplicate seeds in one batch | not allowed | `DUPLICATE_SEEDS` |
| seeds parsed by the schema | 1 to 100 | request validation (422) |

The schema accepts up to 100 seeds so that 21 to 100 get the clear `BATCH_TOO_LARGE` error instead of a schema error.

**Failure handling:**
- **Kept separate.** Failed runs are listed in `failures` and `failed_seeds` and counted in `failed_runs`. They are never stored as runs and never reported as completed.
- **Not silently omitted.** Failed runs are excluded from averages because they have no results, but the aggregate states its basis and reports the completed, failed and pending counts plus a completion rate.
- **Error messages.** Unexpected errors are logged and recorded with the code `SIMULATION_RUN_FAILED`.

## 5. Aggregate metrics and definitions

A **sample** is one franchise in one completed run. Averages are per sample unless named per run. Totals are labelled separately under `totals`.

| Field | Definition |
|---|---|
| `runs_included` | completed runs in which the personality was assigned to at least one franchise |
| `samples` | number of franchise-run samples |
| `averages.players_acquired` | mean players bought per sample |
| `averages.purse_spent_paise` | mean purse spent per sample, floored to whole paise |
| `averages.remaining_purse_paise` | mean remaining purse per sample, floored to whole paise |
| `averages.purchase_price_paise` | total spent divided by total players bought, floored (weighted, not a mean of means; null if nothing was bought) |
| `averages.roles_covered` | mean number of the four roles present in the final squad |
| `averages.overseas_count` | mean overseas players in the final squad |
| `averages.overseas_acquired` | mean overseas players bought |
| `averages.players_passed_on` | mean lots not acquired per sample |
| `totals.*` | sums of players acquired, purse spent and remaining purse |

**Batch-level fields:**
- `requested_runs`, `completed_runs`, `failed_runs` and `pending_runs`
- `completion_rate_bp`: completed over attempted runs in basis points, where 10,000 is 100%
- `failed_seeds`
- `average_unsold_players_per_run`

Count averages are rounded to four decimals. Money is always integer paise.

## 6. Files changed

| File | Change |
|---|---|
| `backend/app/simulation/batch.py` | new: limits, idempotent creation, execution and aggregation |
| `backend/app/simulation/models.py` | `SimulationBatch`, plus the batch link on `SimulationRun` |
| `backend/app/simulation/router.py` | the three batch endpoints (single-run endpoints unchanged) |
| `backend/alembic/versions/20261229_0008_simulation_batches.py` | new migration |
| `backend/app/core/config.py` | the two batch limits |
| `backend/app/db/models.py` | registers the new model |
| `backend/tests/test_simulation_batch.py` | new: 14 tests |
| `docs/PHASE_5B_COMPLETION_REPORT.md` | this report |

The new migration was needed to store batch metadata and link runs to batches. No applied migration was modified, and the runner, CFAI, auction and frontend code are unchanged.

## 7. Tests executed

All commands were run on 29 December 2026 against PostgreSQL 16 with the backend virtual environment.

| Command | Result |
|---|---|
| `python -m pytest tests/test_simulation_batch.py tests/test_simulation.py` | 37 passed in 50 s |
| `python -m pytest` (full suite) | **305 passed**, exit 0, in 5 min 16 s (291 earlier plus 14 new) |
| `python -m ruff check .` | All checks passed |
| `python -m ruff format --check .` | 111 files already formatted |
| `alembic upgrade head`, `downgrade -1` and `upgrade head` on the development database | all succeeded; current revision `0008_simulation_batches (head)` |
| `python -m alembic check` | No new upgrade operations detected |

The new tests cover the following:
- the 20-run cap and empty batches
- the schema bound
- a lowered configured cap
- the total workload bound and duplicate seeds
- settings refusing a cap above 20
- reproduction of every batch run through the single-run API
- repeat batches with identical hashes and aggregate
- exact aggregate arithmetic against the stored runs
- a partial batch with one coded failure and one unexpected failure (surviving runs match a clean rerun)
- an all-failed batch
- invalid configuration creating no batch
- idempotent replay, key reuse with a different request and per-owner keys
- a concurrent insert with the same key yielding one batch
- owner, other user, admin and unauthenticated access
- unchanged single-run behaviour
- real auction tables untouched while a live auction is open

Every test passed on the first run.

## 8. Known limitations

- **Blocking requests.** A batch runs inside the request. A maximum-workload batch of about 4,000 lots holds the request for tens of seconds, and there is no cancellation.
- **Interrupted batches.** A batch interrupted by a process crash stays `RUNNING` with its pending count, and there is no resume or cleanup.
- **Workload measure.** The workload limit counts lots and does not measure time, so it is approximate.
- **No statistical tests.** Averages carry no spread or confidence interval. With at most 20 runs, small differences between personalities are not significant.
- **Fixed franchise mapping.** A personality's samples depend on which franchises the seed assigned it to, so franchise strength and personality are not fully separated.
- **Carried over.** The 2026 simulation preset is still not owner-approved, so runs that use it are labelled. IPL 2025 cannot be simulated.

## 9. Recommended next phase

Phase 5C, after your approval:
- spread measures (minimum, maximum and standard deviation) for each average
- a balanced design that rotates each personality across every franchise so franchise strength cancels out
- optionally, a resume path for interrupted batches

## 10. Git

- **Phase 5B commit:** `0829cb28a07515b3436ed1cd440e0426cf85f92b` (`feat: add bounded simulation batches and personality benchmarks`), 9 files, on top of `7e92e15`.
- **Before committing:** every staged file was in scope. The only Alembic change is the newly added `0008` file; no applied migration was modified. A secret scan of the staged diff found nothing, and no `.env`, PDF, HTML or dump file was staged. Changed files were normalised to LF, and the no-Oxford-comma check found nothing.
- **Manifest:** regenerated. Existing entries change only for files modified in this phase.
- **Push:** `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `7e92e15..0829cb2  main -> main`.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `0829cb28a07515b3436ed1cd440e0426cf85f92b`.
- **Follow-up commit:** this section was filled in by `docs: record Phase 5B commit and push verification`, which changes only this report and the manifest.
