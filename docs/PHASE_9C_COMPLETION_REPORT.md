# Phase 9C Completion Report: Tournament and Competition System

## 1. Summary

A completed auction can now become a tournament:
- The host creates it from the results dashboard.
- Its ten franchises enter with frozen copies of their final squads.
- The game generates a double round robin of 90 fixtures.
- The host records each result.
- Members follow fixtures and live standings.

Solo, Hybrid and Multiplayer auctions all use the same path. No cricket is simulated, and no real IPL schedule or result is used or invented.

## 2. Repository Verification

- Before starting, local `main` and `origin/main` were both at `f4c4a75` (the Phase 9B docs follow-up) with a clean working tree, as expected.
- I read the Phase 9A and 9B reports and the saved project lessons.

## 3. Audit and Reuse

- **No existing tournament code:** none existed; the only grep hits were unrelated animation names.
- **Reused squad source:** the Phase 9A `build_final_results` is the squad source. Creation reads it once and stores a snapshot per franchise.
- **Reused access checks:** `require_member` and `require_host` from the auction service decide all access.
- **Reused integrity guarantees:** composite foreign keys reuse the existing unique keys `auctions(id, season_year)` and `auction_participants(auction_id, franchise_id)`. A tournament can only name its auction's own season, and only franchises seated in that auction.
- **Franchise identity:** the catalogue `franchises` rows are used directly. No new identity was created.

## 4. Architecture, Models and Migration

### Migration
New migration `0010_tournaments`. It creates three new tables, changes no existing table or row and is fully reversible. I verified upgrade, downgrade and upgrade again on the development database, and `alembic check` reports no drift. No existing migration was touched.

### Tables

| Table | Key protections |
| --- | --- |
| `tournaments` | One per auction (`uq_tournaments_auction`). FK `(auction_id, season_year)` to `auctions`, so the season always matches the auction's. Status and format checks. The scoring policy is stored with the tournament |
| `tournament_franchises` | One entry per franchise per tournament. FK to the auction's seated participant. Stores the controller type and name, squad and overseas counts, the frozen `squad_snapshot` (squad, purse, role distribution and validation status) and its SHA-256 |
| `tournament_fixtures` | Unique fixture number. Unique ordered pairing per tournament. No self-match. Both sides must be entrants of the same tournament. A completed fixture must have a winner, and the winner must be one of its two sides. Scores are all four values or none, with at most 120 balls per innings, and only on decided fixtures |

### Lifecycle
Enforced in `app/tournaments/service.py` under a row lock:
- `DRAFT → READY`: fixtures are generated exactly once.
- `READY → IN_PROGRESS`
- `IN_PROGRESS → COMPLETED`: only when no fixture is still scheduled.
- `DRAFT`, `READY` or `IN_PROGRESS` → `CANCELLED`
- `COMPLETED` and `CANCELLED` are terminal.

Any other transition returns `409 INVALID_TRANSITION`.

## 5. API

| Endpoint | Who | Behaviour |
| --- | --- | --- |
| `POST /api/v1/auctions/{id}/tournament` | Host or admin | `201` creates. A repeat, including concurrent repeats, returns the existing tournament with `200`. Errors: `409 AUCTION_NOT_COMPLETED`, `409 AUCTION_CANCELLED` and `409 TOURNAMENT_NEEDS_TEN` |
| `GET /api/v1/auctions/{id}/tournament` | Members | The auction's tournament, or `404 TOURNAMENT_NOT_FOUND` |
| `GET /api/v1/tournaments/{id}` | Members | Details, entrants with snapshots, fixtures and standings. Non-members get `404` |
| `POST /api/v1/tournaments/{id}/ready`, `/start`, `/complete`, `/cancel` | Host or admin | Lifecycle transitions |
| `POST /api/v1/tournaments/{id}/fixtures/{fixture}/result` | Host or admin | Records `WIN` (with `winner_code`), `NO_RESULT` or `CANCELLED`, with optional full scores and a summary. Repeating the identical result returns `recorded: false`. A different result returns `409 FIXTURE_DECIDED`. Only allowed while the tournament is in progress |

**Validation:** request bodies reject unknown fields. When scores are sent for a win, the winner must have more runs; ties and super overs are not supported.

**Who can create:** I restricted creation to the auction host, matching every other auction control, so guests get `403`. The brief allowed "authorized auction members", and this is the narrower reading.

## 6. Frontend

| File | Purpose |
| --- | --- |
| `src/app/tournaments/[id]/page.tsx` | **New route**, UUID-checked and wrapped in `RequireAuth` |
| `src/features/tournaments/TournamentView.tsx` | **New** tournament page (described below) |
| `src/lib/tournament.ts` and `tournament.test.ts` | Contract types and pure display helpers, unit tested |
| `src/features/results/ResultsDashboard.tsx` | New Tournament panel. The host sees "Create tournament", other members see "The host has not created a tournament for this auction yet" and everyone gets "View tournament" once it exists |
| `frontend/package.json` | Adds the new unit test file to `npm test` |

The tournament page shows:
- the header and status badge
- a notice that fixtures are game-generated and stating the points policy
- host action buttons for only the transitions the server allows
- fixture count tiles
- the standings table, with your row highlighted
- fixtures grouped by round with a franchise filter
- one-click "XX won" and "No result" buttons on scheduled fixtures while in progress
- an empty state for a tournament without fixtures and a not-found state for non-members

## 7. Fixture Generation

- **Method:** `round_robin` uses the circle method on the sorted franchise codes, so the schedule is deterministic.
- **First half:** 9 rounds in which every pair meets once, with home sides alternated.
- **Second half:** the first half repeated with home and away swapped.
- **Result:** 90 fixtures over 18 rounds. Every franchise plays 18 times, 9 at home, and appears exactly once per round.
- **Labelling:** fixtures are labelled `schedule_type: GENERATED` and `scheduled_at` stays empty. No dates or real IPL schedules were invented.

## 8. Standings and Scoring Policy

- **Policy:** `AUCTION_GAMER_POINTS_V1`, labelled `GAME_POLICY` in every response. A win is 2 points, a no result 1 and a loss 0.
- **What counts:** standings are computed from fixtures on every read, so they cannot drift. Only `COMPLETED` and `NO_RESULT` fixtures count; scheduled and cancelled fixtures never affect the table.
- **Ranking:** points, then wins, then net run rate (when available), then franchise code.
- **Net run rate:** shown only when every decided match of that franchise has both innings recorded. Otherwise it is empty (shown as "—"), never zero. No-result matches are left out of NRR. The all-out rule (counting a team bowled out as having faced its full 20 overs) is not modelled.

## 9. Security and Data Integrity

- Creation is host-only and needs a completed auction. Reads need auction membership, and non-members get `404` for tournaments.
- Every lookup is scoped by the tournament's own auction, so there is no cross-auction access (tested).
- Database constraints enforce one tournament per auction, exactly one entry per franchise, no self-matches, no duplicate pairings and fixtures only between entrants. A concurrent duplicate create is resolved by the unique constraint.
- Squad snapshots are frozen JSON with a SHA-256. Tournament play only writes the tournament tables. Tests confirm the auction's `final-results` response and its squad entries are byte-identical before and after creating the tournament and recording all 90 results.

## 10. Test Results

### New backend tests: `backend/tests/test_tournaments.py`, 17 passed

| Test | Covers |
| --- | --- |
| `test_round_robin_has_no_self_matches_or_duplicate_pairings` | 90 fixtures, no self-matches, each ordered pair once and each unordered pair twice, 18 fixtures per franchise with 9 at home, every franchise once per round and deterministic order |
| `test_standings_count_only_completed_and_no_result_fixtures` | Cancelled and scheduled fixtures ignored, points policy applied, tie-break order and no invented NRR |
| `test_net_run_rate_only_when_every_decided_match_has_scores` | NRR of +1.5 and -1.5 from full scores, and empty once any decided match lacks them |
| `test_a_completed_auction_creates_one_tournament_with_ten_snapshots` | Ten unique entrants, snapshots equal to the final squads, controllers kept, season 2026, an idempotent repeat and auction results unchanged |
| `test_concurrent_creation_makes_exactly_one_tournament` | Four parallel creates give one 201 and one row |
| `test_unfinished_and_cancelled_auctions_cannot_create_tournaments` | `AUCTION_NOT_COMPLETED` and `AUCTION_CANCELLED` |
| `test_only_the_host_creates_and_only_members_read` | Guest creation 403, no auth 401, a non-member 404 and guests barred from every transition |
| `test_tournaments_are_isolated_between_auctions` | No cross-auction read or control |
| `test_database_rejects_a_second_entry_for_one_franchise` | The unique constraint holds |
| `test_lifecycle_transitions_and_fixture_generation` | Invalid transitions rejected, ready only once, 90 fixtures with no duplicates, completion blocked while fixtures are pending and cancellation terminal |
| `test_results_drive_standings_and_repeat_requests_are_idempotent` | Win, no result and cancelled results, an identical repeat is a no-op, a conflicting result 409, guests 403 and exact played and points totals |
| `test_invalid_results_are_rejected` | Seven invalid bodies return 422 and an unknown fixture 404 |
| `test_results_need_an_in_progress_tournament` | `TOURNAMENT_NOT_IN_PROGRESS` |
| `test_completing_after_every_result_and_snapshots_stay_stable` | All 90 results then completion. 90 wins and 180 points, positions 1 to 10, unchanged snapshot hashes, unchanged `final-results` and unchanged squad entry count |
| `test_multiplayer_tournament_keeps_ten_human_controllers` | Ten named human entrants. A guest sees their own franchise and is not the host |
| `test_solo_tournament_has_one_human_and_nine_ai` | One human and nine AI, with the viewer's MI identified |
| `test_tournament_reads_are_never_cached` | Both tournament reads return `Cache-Control: no-store` |

### Full backend suite
405 passed, 0 failed (388 from Phase 9B and 17 new), on the final code including the cache fix. It includes the existing Solo, Hybrid, Multiplayer, live room and lifecycle regressions.

### Other backend checks
- `ruff check`: all checks passed
- `ruff format --check`: all files formatted
- `compileall` on app, tests and alembic: exit 0
- `alembic check`: no new upgrade operations, single head `0010_tournaments`

**Season compatibility:** the tournament takes its season from the auction, and the database enforces it through the composite foreign key. Only 2026 auctions can currently complete without extra simulation assumptions, so tests ran on 2026. The points policy is a game policy for every season, never presented as a season's official IPL rule.

### Frontend checks
- Unit tests (`npm test`): 79 passed, 0 failed. That is 74 existing and 5 new in `tournament.test.ts`, covering host actions per status, overs formatting, result lines that show only recorded data, an empty NRR shown as "—", and grouping and filtering.
- Lint, typecheck and production build: all exit 0. `/tournaments/[id]` is a new route, and `/auctions/[id]/results` stays at 117 kB first load.

## 11. Browser Verification

### Bug found and fixed
The first browser run caught a real bug:
- **Symptom:** after a reload, the tournament page showed the stale DRAFT state with no fixtures.
- **Cause:** `/api/v1/tournaments` was not on the API's no-store list, so browsers could cache tournament reads for 60 seconds.
- **Fix:** I added it to the list in `app/core/middleware.py`, alongside auctions and simulation. `test_tournament_reads_are_never_cached` covers both tournament read paths. This is the only change to an existing backend file apart from registering the router and models.
- **Recheck:** after the fix the full backend suite was rerun: 405 passed, 0 failed.

### Results suite (`npm run test:e2e:results`)
It now has four tournament steps after the nine Phase 9B steps:

| Step | Verified |
| --- | --- |
| T1 | The host creates a tournament from the results dashboard and lands on a DRAFT tournament with the generated-schedule notice, ten standings rows and the "No fixtures yet" state |
| T2 | Generate fixtures gives 90 fixture rows. Starting it, then clicking "XX won" on fixture 1, puts that franchise first with 1 win and 2 points while NRR stays "—" |
| T3 | After a reload the state is still IN_PROGRESS with exactly one result. The auction's `final-results` JSON is identical to before the tournament, a repeat create returns 200 with the same id and the results dashboard shows "View tournament" |
| T4 | A non-member opening the tournament URL gets "Tournament not found" |

**Run history (not hidden):**
- After the cache fix, the full 13-step suite passed in five of six runs.
- One run failed in T3. My log filter cut the message off, so I cannot name the cause. It did not reproduce in the four runs after it.
- Until it is seen again with full output, treat T3 as possibly flaky.

### Regression suites
Run after the tournament UI was added, all exit 0:
- Solo and 3D: 30 of 30
- Lobby: 13 of 13
- Live multi-user: 12 of 12

### Visual inspection
I checked `tournament-in-progress.png` myself:
- the status badge and the game-generated notice
- the cancel button and the "89 fixtures still need a result" hint
- the four count tiles
- the standings, with CSK first on 2 points, SRH with one loss, MI highlighted as "You" and NRR "—"
- fixtures by round with the recorded "CSK won" result and the win and no-result buttons on the rest

## 12. Known Limitations

- **Results are entered, not played:** the host records results by hand, and the UI offers only win and no-result buttons. Scores and cancelled fixtures are supported by the API but have no UI yet.
- **No dates:** `scheduled_at` is never set, because no dates are generated or accepted.
- **Ties:** ties and super overs are not supported.
- **NRR:** the all-out rule is not modelled.
- **One format:** one tournament per auction and a double round robin league only, with no playoffs.
- **No live updates:** the page updates after the viewer's own actions and on reload. There is no live push.

## 13. Deferred Work

- Playoffs, a score entry UI, fixture dates and live updates.
- Any match simulation, which was out of scope for this phase.

## 14. Git

- Feature commit: `9de79adfd8ccd2ddc17d70456ad5f91d1f8f6944` (fast-forward `f4c4a75..9de79ad`, no force).
- The commit has 18 files:
  - the new migration `0010_tournaments`
  - the new `app/tournaments` package and its tests
  - router and model registration and the no-store fix
  - the frontend route, page, helpers, tests and dashboard entry
  - the browser steps, this report and the regenerated `FILE_MANIFEST.md`
- No existing migration, Supabase file, binary or new dependency is included. The secret scan of the staged diff found nothing.
- After the manifest was regenerated, ruff, format, lint, typecheck and unit tests (79 of 79) were rerun and passed.
- This section was recorded in a follow-up docs commit, and synchronisation was verified after that push.
