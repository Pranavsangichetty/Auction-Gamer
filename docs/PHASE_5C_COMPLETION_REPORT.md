# Phase 5C Completion Report: Statistical Reliability and Fair Personality Comparison

## 1. Initial state

- `main` and `origin/main` were both at `2958a7a` (Phase 5B report update), with a clean working tree.
- The Alembic head was `0008_simulation_batches` and 305 backend tests were passing.

## 2. Methodology

### Balanced franchise rotation

`POST /api/v1/simulation-batches` accepts `assignment_mode`:
- `SEEDED` is the default and the Phase 5B behaviour.
- `BALANCED_ROTATION` is new.

**Assignment rule.** In balanced mode, with franchise codes sorted, franchise *i* in run *r* of the batch plays personality `(i + r) mod 6`.

**Why it is balanced:**
- Over any six consecutive runs every franchise plays every personality exactly once.
- Each personality is therefore sampled once at every one of the ten franchises per cycle, so franchise strength affects every personality equally over a complete cycle.

**Request rules:**
- the number of seeds must be a multiple of 6 (`BALANCED_ROTATION_NEEDS_FULL_CYCLES`)
- explicit `personalities` cannot be combined with this mode (`ASSIGNMENT_CONFLICT`)

The seed still controls the lot order of each run.

**Reproducibility.** Every run records the exact assignment it used in `config.request.personalities`. Replaying that seed and assignment through the single-run API gives the identical result hash, and a repeated balanced batch gives an identical aggregate.

### Samples and replicates

- **Sample.** One franchise in one completed run. The sample statistics (n, mean, sd, minimum and maximum) describe these.
- **Why samples are not independent.** Franchises in the same auction compete for the same players, so no interval is computed from samples.
- **Replicate.** The independent unit used for intervals:
  - one completed run in seeded mode, because different seeds give independent auctions
  - one complete six-run cycle in balanced mode, because only a full cycle is balanced
- **Incomplete cycles.** A cycle with a failed run is not balanced and is not used as a replicate. The design section reports how many cycles were requested and how many completed.

## 3. Formulas

For values x1 to xn:

| Statistic | Formula |
|---|---|
| mean | (x1 + ... + xn) / n |
| sd (sample) | sqrt( sum (xi - mean)^2 / (n - 1) ); none when n < 2 |
| min and max | smallest and largest value |
| 95% interval of a mean | mean of replicate means +/- t(0.975, n - 1) * sd of replicate means / sqrt(n) |

- **Critical values.** t comes from a fixed table for df 1 to 30, and 1.960 is used above 30. These are standard table values; no new dependency was added.
- **When an interval is reported.** Only when there are at least 5 replicates. Otherwise the result has null bounds and a reason such as `INSUFFICIENT_REPLICATES: 1 < 5`.
- **Rounding.** Money descriptors are rounded to whole paise. Count descriptors are rounded to four decimals.

## 4. Reported structure

The Phase 5B aggregate fields are unchanged. Phase 5C adds:

| Field | Meaning |
|---|---|
| `assignment_mode` | `SEEDED` or `BALANCED_ROTATION` |
| `design` | replicate unit, replicate count, cycles completed and requested, `assignment_balanced` (true only when every personality and franchise pair has the same count), interval threshold and plain-language notes on the assumptions |
| `assignment_counts` | personality, then franchise, then the number of samples |
| `statistics` (**personality-wide**) | for each personality and metric: `samples` descriptors, `replicate_means` descriptors and `ci95_of_mean` |
| `rankings` | for players acquired, roles covered and remaining purse: a stated direction and a competition ranking |
| `franchise_results` (**per franchise**) | samples, personalities played and descriptors for each metric, kept separate from the personality-wide results |

**Metrics described:**
- players acquired
- total spent
- remaining purse
- roles covered
- overseas count
- players passed on

**Rankings:**
- **Method.** Standard competition ranking (1, 2, 2, 4) by sample mean. Ties share a rank and keep the fixed personality order.
- **Direction.** The ordering direction is a stated convention, not a claim that one personality is better overall.
- **`separated_from_next`.** This field says whether two neighbours' intervals:
  - overlap (`INTERVALS_OVERLAP`)
  - do not overlap (`INTERVALS_SEPARATE`)
  - cannot be assessed because an interval is missing (`NOT_ASSESSED`)

  This is descriptive only. **No significance is claimed.**

## 5. Honest reporting of failures

- The Phase 5B counts are unchanged: requested, completed, failed and pending runs, failed seeds and completion rate.
- A failed run inside a balanced cycle sets `assignment_balanced` to false and removes that cycle from the replicates.
- The assignment counts show exactly which samples are present.

## 6. Files changed

| File | Change |
|---|---|
| `backend/app/simulation/stats.py` | new: descriptors, the t-interval and competition ranking (standard library only) |
| `backend/app/simulation/batch.py` | balanced assignment, recording of the assignment per run and the reliability section of the aggregate |
| `backend/app/simulation/router.py` | `assignment_mode` and its validation |
| `backend/tests/test_simulation_stats.py` | new: 13 tests |
| `docs/PHASE_5C_COMPLETION_REPORT.md` | this report |

**Compatibility:**
- **No migration.** The mode is stored in the existing batch request JSON.
- **Unchanged stored hashes.** A seeded request omits `assignment_mode` from that JSON, so Phase 5B request hashes and idempotent replays are unchanged. A test sends the same key with and without `"assignment_mode": "SEEDED"` and gets the same batch.
- **Unchanged APIs and engine.** The single-run and batch APIs and the runner are otherwise unchanged.

## 7. Tests executed

All commands were run on 29 December 2026 against PostgreSQL 16 with the backend virtual environment.

| Command | Result |
|---|---|
| `python -m pytest tests/test_simulation_stats.py tests/test_simulation_batch.py` | 27 passed in 36 s |
| `python -m pytest` (full suite) | **318 passed**, exit 0, in 5 min 16 s (305 earlier plus 13 new) |
| `python -m ruff check .` | All checks passed, after shortening one docstring line flagged by E501 |
| `python -m ruff format --check .` | 113 files already formatted |
| `python -m alembic check` | No new upgrade operations detected; head still `0008_simulation_batches` |

The new tests cover the following:
- descriptors against a known dataset (mean 5 and sd sqrt(32/7))
- the interval against a hand calculation for 1 to 5
- empty, single-value and four-replicate samples
- the critical-value table bounds
- competition ranking with ties, missing scores and stability
- equal counts over one and two cycles
- rotation determinism and independence from input order
- a balanced batch giving every personality exactly one sample at each of the ten franchises
- recorded assignments replaying through the single-run API
- identical repeated aggregates
- balanced-mode validation
- seeded intervals containing the mean
- ranking order matching the means
- a failed run breaking its cycle and being reported
- Phase 5B replay compatibility
- real auction tables untouched while a live auction is open

## 8. Limitations

- **Too few balanced replicates for an interval.** The 20-run cap allows at most 3 complete cycles (18 runs), below the 5-replicate threshold. Balanced mode removes franchise bias but cannot give intervals within one batch. Seeded mode can, from 5 runs, but carries franchise bias.
- **Few replicates overall.** With 5 to 20 replicates, intervals are wide and overlapping intervals are expected. Non-overlap is only a rough descriptive signal rather than a test. No multiple-comparison correction is applied.
- **Normality is assumed.** The intervals assume roughly normal replicate means, which was not verified.
- **Batches are not combined.** Pooling replicates across batches is not implemented.
- **Uneven samples per run.** Each run has ten franchises and six personalities, so some personalities have two franchises in a run and others one. Over a complete cycle every personality has exactly ten samples.
- **Carried over.** The 2026 simulation preset is still not owner-approved, so runs that use it are labelled. IPL 2025 cannot be simulated.

## 9. Recommended next step

After your approval:
- pool replicates across several balanced batches of identical configuration, so balanced mode can reach the interval threshold
- or decide whether a larger batch cap is acceptable for balanced mode only

## 10. Git

- **Phase 5C commit:** `1347e17e5bb670dc45151b1a24933c696e2d8c7b` (`feat: add balanced personality rotation and benchmark statistics`), 6 files, on top of `2958a7a`.
- **Before committing:** every staged file was in scope. No migration file was staged or modified. A secret scan of the staged diff found nothing, and no `.env`, PDF, HTML or dump file was staged. Changed files were normalised to LF, and the no-Oxford-comma check prompted one rewording in this report.
- **Manifest:** regenerated. Existing entries change only for files modified in this phase.
- **Push:** `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `2958a7a..1347e17  main -> main`.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `1347e17e5bb670dc45151b1a24933c696e2d8c7b`.
- **Follow-up commit:** this section was filled in by `docs: record Phase 5C commit and push verification`, which changes only this report and the manifest.
