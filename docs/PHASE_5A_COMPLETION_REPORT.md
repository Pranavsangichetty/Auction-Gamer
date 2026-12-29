# Phase 5A Completion Report: AI Simulation Laboratory Foundation

## 1. Initial state

- `main` and `origin/main` were both at `a9395ad` (Phase 4C report update), with a clean working tree.
- The Alembic head was `0006_cfai_decisions` and 268 backend tests were passing.
- The PostgreSQL 16 container was healthy.

## 2. Simulation architecture

A simulation has three stages.

1. **Read-only load (`runner.load_inputs`).** This mirrors a live auction exactly:
   - the same ruleset resolution and assumption merge as `create_auction` (`service._effective`)
   - the same season checks for player pool, data gaps and unfillable rules
   - carry-over squads and purses read the same way as `lock`
   - the season's own auction list as the player pool
   - age from a recorded date of birth only
   Inputs are frozen dataclasses. Any gap raises a clear error, and nothing is filled in.
2. **Pure run (`runner.run`).** No database access and no wall clock. There is no second bidding engine:
   - every choice comes from the existing `cfai.engine.decide` with the existing six personalities
   - turn order is the Phase 4C fair rotation
   - every accepted bid is also checked by the authoritative `validate_bid` (a disagreement aborts the run with `SIMULATION_ENGINE_ERROR`)
   - each lot runs until a full pass places no bid, then sells to the leader or goes unsold
   - unsold players get one more round only if the effective rules set `unsold_rerun_allowed`
3. **Storage (`simulation_runs`, migration `0007`).** One row holds the owner, season, seed, configuration (the request, resolved ruleset and effective rule values with their statuses), summary, full results and a SHA-256 of the canonical results.
   - The table references only `users` and no auction table.
   - The run writes nothing else.

### Determinism

One `random.Random(seed)` drives two things:
- the lot order (a shuffle of the list in serial order)
- the personality of every franchise without an explicit assignment (a seeded shuffle of the six, cycled across franchises in code order)

Explicit assignments are never changed by the seed. Equal inputs and seed give byte-identical results and an identical `result_sha256`.

### Rules and assumptions

- **Missing rules must be supplied explicitly.** If any essential rule has no value, the run is refused with `SIMULATION_RULES_INCOMPLETE`, which lists the keys. The caller must name an assumption preset or supply `rule_overrides`; nothing is applied silently.
- **Labelled.** Every run is labelled `rule_mode: SIMULATION` and `historically_accurate: false`. The summary lists every `SIMULATION_ASSUMPTION` key.
- **Protected.** Officially confirmed rules cannot be overridden (`RULE_LOCKED`), and a preset written for another season is refused (`PRESET_SEASON_MISMATCH`).
- **Incomplete seasons.** IPL 2025 still cannot be simulated.

## 3. API

| Endpoint | Behaviour |
|---|---|
| `POST /api/v1/simulations` | starts a run synchronously and returns the full result (201) |
| `GET /api/v1/simulations` | lists the caller's own runs, without full results |
| `GET /api/v1/simulations/{id}` | one run, for its owner or an admin |

**Request fields** for `POST /api/v1/simulations`:
- `season_year`
- `seed` (0 to 2^53)
- optional `ruleset_code` and `ruleset_version`
- `assumption_preset`
- `rule_overrides`
- `personalities` (franchise code to personality)
- `lot_limit` (1 to 2,000)

**Access:**
- every endpoint needs authentication (401 otherwise)
- other users get 404 for a run they do not own, so run ids cannot be probed
- unknown fields, a negative seed, a zero lot limit and malformed franchise codes are rejected with 422

## 4. Benchmark metrics

**Per franchise:**
- personality
- players acquired
- total spent, starting purse and remaining purse (in paise)
- squad size and carry-over count
- squad composition by role (with `UNKNOWN` for players whose role is not recorded)
- roles covered (of the four roles)
- overseas players in total and acquired
- average purchase price (floored to whole paise, or null if nothing was bought)
- players passed on (lots in the run the franchise did not acquire)
- pass reasons (the primary reason code of its last decision on each lot it did not win)

**Per personality comparison** (in the fixed personality order):
- the franchises using it
- players acquired
- total spent and remaining purse
- average purchase price
- average roles covered (in basis points)
- overseas acquired
- players passed on

**Summary:**
- season and ruleset
- the assumption keys used
- lots presented
- players sold and unsold
- total spent

All money is integer paise.

## 5. Files changed

| File | Change |
|---|---|
| `backend/app/simulation/__init__.py` | new package |
| `backend/app/simulation/runner.py` | loading, the deterministic run and metrics |
| `backend/app/simulation/models.py` | new: `SimulationRun` |
| `backend/app/simulation/router.py` | new: the three endpoints |
| `backend/alembic/versions/20261229_0007_simulation_runs.py` | new migration |
| `backend/app/api/v1/router.py` | registers the simulation router |
| `backend/app/db/models.py` | registers the new model |
| `backend/tests/test_simulation.py` | new: 23 tests |
| `docs/PHASE_5A_COMPLETION_REPORT.md` | this report |

The new migration was needed to keep simulation records apart from real auctions. No applied migration was modified, and no CFAI, auction or frontend code changed.

## 6. Tests executed

All commands were run on 29 December 2026 against PostgreSQL 16 with the backend virtual environment.

| Command | Result |
|---|---|
| `python -m pytest tests/test_simulation.py` | first run 22 passed and 1 failed (see below); 23 passed after the fix, in about 20 s |
| `python -m pytest` (full suite) | **291 passed**, exit 0, in 4 min 18 s (268 earlier plus 23 new) |
| `python -m ruff check .` | All checks passed |
| `python -m ruff format --check .` | 108 files already formatted |
| `alembic upgrade head`, `downgrade -1` and `upgrade head` on the development database | all succeeded; current revision `0007_simulation_runs (head)` |
| `python -m alembic check` | No new upgrade operations detected |

The new tests cover the following:
- identical results and hash for an equal seed, different results for a different seed and through the API
- explicit personalities unaffected by the seed
- all six personalities taking part and compared
- each personality buying within the rules
- purse and squad invariants on a real 2026 run
- purse reserve protection
- full squads
- the overseas limit
- a complete 2026 season with the re-run round exactly matching the first-round unsold players
- no re-run without the rule
- exact benchmark arithmetic
- invalid assignments
- missing rules, labelled assumptions, overrides, preset season mismatch, incomplete seasons and locked rules
- simulation leaving 13 real auction and catalogue tables untouched while a live auction is open
- owner, other user, admin and unauthenticated access
- request validation

**Fixed during the run:**
- **Overseas test data.** The test gave a synthetic franchise 8 overseas players in a 6-player squad. The engine correctly treated that as an invalid franchise state and passed. The test data now has a consistent squad.
- **Ruff findings.** Ruff flagged the seeded generator (S311), which gets a scoped `noqa` because it is for reproducibility, not security. It also asked for `raise ... from exc` (B904).

## 7. Known limitations

- **Synchronous runs.** A run executes inside the request, so a full season takes a few seconds and blocks that request. There is no background queue, run cancellation or per-user rate limit yet.
- **Bid safety stop.** A lot still open after 10,000 bids is closed as a safety stop. No test reached that limit.
- **Lot order.** The seed shuffles the whole list. Official set ordering is not modelled.
- **Pass reasons.** A pass reason records only the last decision on each lot.
- **AI only.** The simulation has no human seats and no opponent modelling, as scoped.
- **Carried over.** The 2026 simulation preset is still not owner-approved, so runs that use it are labelled. IPL 2025 cannot be simulated until its data gaps are sourced.

## 8. Recommended next phase

Phase 5B, after your approval:
- batch runs over a range of seeds with aggregated personality statistics
- a run size or rate limit
- if wanted, a background execution path for full-season batches

## 9. Git

- **Phase 5A commit:** `5dd762b27fa6e6f567e0f947cfcdfaf054dbe755` (`feat: add deterministic AI auction simulation laboratory`), 10 files, on top of `a9395ad`.
- **Before committing:** every staged file was in scope. The only Alembic change is the newly added `0007` file; no applied migration was modified. A secret scan of the staged diff found nothing, and no `.env`, PDF, HTML or dump file was staged. Changed files were normalised to LF, and the no-Oxford-comma check found nothing.
- **Manifest:** regenerated. Existing entries change only for files modified in this phase.
- **Push:** `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `a9395ad..5dd762b  main -> main`.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `5dd762b27fa6e6f567e0f947cfcdfaf054dbe755`.
- **Follow-up commit:** this section was filled in by `docs: record Phase 5A commit and push verification`, which changes only this report and the manifest.
