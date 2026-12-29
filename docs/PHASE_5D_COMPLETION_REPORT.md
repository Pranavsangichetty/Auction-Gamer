# Phase 5D Completion Report: Extended Statistical Benchmarking

## 1. Initial state

- Branch `main` was at `e90c4a6` (Phase 5C report update), equal to `origin/main`, with a clean working tree.
- The Alembic head was `0008_simulation_batches` and 318 backend tests were passing.

## 2. Implementation summary

A combined benchmark report joins several finished balanced batches into one statistical comparison of the six personalities. **Nothing is rerun.** The report reads the stored batches and runs and computes its statistics with the existing Phase 5C reliability code.

- **No engine or batch changes.** The simulation engine, CFAI decisions, personality definitions and single-run and batch behaviour are unchanged. The 20-run batch limit is unchanged too.
- **One small extension.** `batch.reliability` gained an optional `reps` argument so a caller can supply cycles gathered from several batches. With no argument it behaves exactly as in Phase 5C; the full 5C test suite passes unchanged.
- **Read-only.** Original batches and runs are never modified. A test compares every batch's status, aggregate and failures and every run's result hash before and after report creation.

### Building a report

1. **Selection is validated:**
   - 2 to 20 distinct batch ids (`INVALID_BATCH_SELECTION`, `DUPLICATE_BATCH`)
   - each batch must exist and be visible to the caller, meaning owned or the caller is an admin; otherwise 404, so ids of other users' batches cannot be probed
   - each batch must use balanced rotation (`BATCH_NOT_BALANCED`)
   - each batch must have finished (`BATCH_NOT_FINISHED`)
2. **Compatibility.** The compatibility key of every batch must equal that of the earliest selected batch. It covers the season, the ruleset code and version, every effective rule value and status plus every request setting except the seeds (lot limit, preset, overrides, assignment mode and so on). A mismatch fails with `INCOMPATIBLE_BATCHES`, which names every differing field, for example `request.lot_limit`.
3. **Cycle collection.** Batches are taken in creation order and each six-run cycle is examined in turn:
   - a cycle with any missing run is excluded as `INCOMPLETE_CYCLE`, listing its missing seeds
   - a cycle whose six seeds equal an earlier cycle's is excluded as `DUPLICATE_CYCLE`, naming the original; runs are deterministic, so it would be an identical copy rather than independent evidence
   - every other cycle is used
4. **Statistics.** These are computed over the used cycles only. The report also lists every batch with its own status and counts, and every excluded cycle with its reason.

## 3. API and data model changes

| Endpoint | Behaviour |
|---|---|
| `POST /api/v1/simulation-benchmarks` | body `{"batch_ids": [...]}`; validates the selection, builds and stores the report and returns it (201) |
| `GET /api/v1/simulation-benchmarks` | the caller's own reports, with id, batch ids, cycles used and whether intervals were possible |
| `GET /api/v1/simulation-benchmarks/{id}` | one report, for its owner or an admin; others get 404 |

Every endpoint requires authentication (401).

**Data model:**
- **Table** `simulation_benchmark_reports`, migration `0009_simulation_benchmarks`.
- **Columns:** owner, the selected batch ids (in creation order), a hash of the compatibility key, the report, a SHA-256 of the report and the creation time.
- **Isolation.** The table references only `users`.

## 4. Statistical methodology

- **Replicate.** One complete six-run balanced rotation cycle is one independent replicate. The franchises inside a cycle compete in the same auctions, so they are never treated as independent observations.
- **Sample statistics** (n, mean, sd, minimum and maximum) are reported for every metric, alongside the same statistics for the cycle means.
- **95% intervals.**
  - Formula: mean of the cycle means +/- t(0.975, n - 1) * sd of the cycle means / sqrt(n), where n is the number of used cycles.
  - They are reported only when at least 5 cycles are used.
  - Otherwise the bounds are null with the reason `INSUFFICIENT_REPLICATES: n < 5`, and the report sets `sufficient_for_intervals` to false.
- **Rankings.**
  - Standard competition ranking by sample mean, so ties share a rank.
  - Each entry says whether its interval overlaps the next-ranked personality's (`INTERVALS_OVERLAP`), does not overlap (`INTERVALS_SEPARATE`) or cannot be assessed.
  - The report notes state that overlapping intervals mean the data cannot tell the personalities apart, and that separate intervals are still not proof of a real difference. **No significance or superiority is claimed.**
- **Covered personalities.** All six personalities appear in the fixed order Strategic Buyer, Aggressive Bidder, Bowling Specialist, Young Talent Hunter, Balanced Franchise and Data-Driven Bidder.

**Reproducibility.** Equal selections give an identical report and `report_sha256`, whatever order the ids are listed in.

## 5. Tests

All commands were run on 29 December 2026 against PostgreSQL 16 with the backend virtual environment.

| Command | Result |
|---|---|
| `python -m pytest tests/test_simulation_benchmark.py` | 9 passed in 24 s, first run |
| `python -m pytest` (full suite) | **327 passed**, exit 0, in 5 min 35 s (318 earlier plus 9 new) |
| `python -m ruff check .` | All checks passed |
| `python -m ruff format --check .` | 116 files already formatted |
| `alembic upgrade head`, `downgrade -1` and `upgrade head` on the development database | all succeeded; current revision `0009_simulation_benchmarks (head)` |
| `python -m alembic check` | No new upgrade operations detected |

No frontend file was touched, so the frontend checks did not apply.

The new tests cover the following:
- two compatible 3-cycle batches combining into 6 cycles, with balanced counts and 60 samples per personality
- intervals matching a hand calculation from the stored cycle means with t(0.975, 5) = 2.571
- 3 cycles reporting no interval with the stated reason
- rejection of a different lot limit (naming the field), a seeded batch, a single batch, a duplicate id and an unknown id
- rejection of an unfinished batch
- an incomplete cycle and a duplicate cycle excluded and reported with their reasons and counts
- reproducibility regardless of id order, with batches and runs unchanged
- real auction tables untouched while a live auction is open
- owner, other user, admin and unauthenticated access, including refusing to combine another user's batch

The Phase 5A to 5C suites pass unchanged.

## 6. Migration details

- `backend/alembic/versions/20261229_0009_simulation_benchmarks.py` creates `simulation_benchmark_reports` and one index on owner and creation time.
- It changes no existing table or row and is fully reversible.
- No applied migration (`0001` to `0008`) was modified.

## 7. Files changed

| File | Change |
|---|---|
| `backend/app/simulation/benchmark.py` | new: selection checks, compatibility, cycle collection and the report |
| `backend/app/simulation/batch.py` | optional `reps` argument on `reliability` |
| `backend/app/simulation/models.py` | new: `SimulationBenchmarkReport` |
| `backend/app/simulation/router.py` | the three benchmark endpoints |
| `backend/app/db/models.py` | registers the new model |
| `backend/alembic/versions/20261229_0009_simulation_benchmarks.py` | new migration |
| `backend/tests/test_simulation_benchmark.py` | new: 9 tests |
| `docs/PHASE_5D_COMPLETION_REPORT.md` | this report |

## 8. Known limitations and deferred work

- **Snapshots.** Reports are snapshots. A later batch is not added automatically; create a new report instead.
- **Duplicate detection.** Only cycles with exactly the same six seeds are detected as duplicates. Cycles that share some seeds are partly correlated and are still counted.
- **Normality is assumed.** Intervals assume roughly normal cycle means. With 5 to 20 cycles they remain wide.
- **No corrections.** There is no correction for comparing six personalities on several metrics, which is one more reason no significance is claimed.
- **Admin-created reports.** An admin may combine any users' batches. The report is then owned by the admin.
- **Carried over.** The 2026 simulation preset is still not owner-approved, so runs that use it are labelled. IPL 2025 cannot be simulated. There is no dashboard.

## 9. Recommended next phase

After your approval: a read-only frontend view of batches and benchmark reports. Alternatively, approval of the 2026 simulation preset so benchmark results stop depending on an unapproved assumption set.

## 10. Git

- **Phase 5D commit:** `b44996f552680f851f29b7faa90e13ff8a65feaf` (`feat: add combined benchmark reports over balanced simulation batches`), 9 files, on top of `e90c4a6`.
- **Before committing:** every staged file was in scope. The only Alembic change is the newly added `0009` file; no applied migration was modified. A secret scan of the staged diff found nothing, and no `.env`, PDF, HTML, dump, frontend or Supabase file was staged. Changed files were normalised to LF, and the no-Oxford-comma check prompted three rewordings in this report.
- **Manifest:** regenerated. Existing entries change only for files modified in this phase.
- **Push:** `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `e90c4a6..b44996f  main -> main`.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `b44996f552680f851f29b7faa90e13ff8a65feaf`.
- **Follow-up commit:** this section was filled in by `docs: record Phase 5D commit and push verification`, which changes only this report and the manifest.
