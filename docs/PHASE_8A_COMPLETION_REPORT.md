# Phase 8A Completion Report: Backend Foundation for Hybrid and Multiplayer Rooms

## 1. Summary

The backend now supports three room modes on the existing auction engine, each with exactly ten franchise seats:

| Mode | Humans | AI | How it is created |
| --- | --- | --- | --- |
| `SOLO` | exactly 1 | 9 | `POST /auctions/solo` (unchanged) |
| `HYBRID` | 2 to 9 | the rest, filled when the host locks | `POST /auctions` with `room_mode: "HYBRID"` |
| `MULTIPLAYER` | exactly 10 | none, ever | `POST /auctions` with `room_mode: "MULTIPLAYER"` |

**What was reused:** most of the foundation already existed and was reused rather than duplicated:
- the participant table and its constraints
- join codes and the join endpoint
- the host seat and the `fill-ai` endpoint
- readiness checks and lock and start
- the CFAI personalities and coordinator
- the snapshot and WebSocket

This phase adds declared room modes and enforces their seat rules.

No migration was needed, because the `auctions.mode` column and its check constraint for SOLO, HYBRID and MULTIPLAYER have existed since migration 0003. No new dependency was added and no frontend code changed.

## 2. Repository Verification

- Before starting, local `main` and `origin/main` were both at `c531629` (Phase 7C) and the working tree was clean, as expected.
- I read `docs/PHASE_7C_COMPLETION_REPORT.md` and inspected `auctions/service.py`, `router.py`, `solo.py`, `models.py`, `snapshot.py` and the Solo, auction and CFAI tests before changing anything.

## 3. API and Model Changes

### `POST /api/v1/auctions`
Accepts an optional `room_mode` of `"HYBRID"` or `"MULTIPLAYER"`. When it is sent:
- `host_franchise_code` is required (`HOST_SEAT_REQUIRED`, 422). The host plays as a human.
- Essential rules must be complete at creation, for example via a simulation preset (`RULES_INCOMPLETE`, 422). This is the same rule Solo applies.
- The usual season checks still apply first: `SEASON_NOT_FOUND` (404), `SEASON_DATA_UNAVAILABLE` or `SEASON_DATA_INCOMPLETE` (409) and `UNKNOWN_FRANCHISE` (422).
- `auctions.mode` is set at creation and kept through lock.
- `room_mode: "SOLO"` is rejected by validation (422), because Solo rooms keep their own endpoint.

When `room_mode` is omitted, the Phase 3 behaviour is unchanged: the mode is derived from the seats at lock.

### Seat rules (`service._seat`, used by join, the host seat and AI filling)
- A human cannot exceed the room's maximum: `HUMAN_SEATS_FULL` (409) for a 10th human in Hybrid.
- No AI can be seated in Multiplayer: `AI_NOT_ALLOWED` (409).
- Existing protections still apply: `FRANCHISE_TAKEN`, `ALREADY_SEATED`, `AUCTION_FULL`, `FRANCHISE_NOT_IN_SEASON`, `AUCTION_LOCKED`, `SOLO_SEATS_FIXED` and the join code check (a wrong code returns 404).

### `POST /participants/fill-ai`
- Multiplayer returns `AI_NOT_ALLOWED` (409).
- Hybrid with fewer than 2 humans returns `NOT_ENOUGH_HUMANS` (409). This stops the room being closed to humans before the minimum has joined.

### `POST /lock`
- For Hybrid, vacant seats are filled with AI inside the lock transaction, so the host does not need a separate step. If the lock fails, no AI seats remain.
- Once locked, every join returns `AUCTION_LOCKED`.

### Readiness
A new `room_mode_seats` check is added for declared modes, for example "HYBRID: 3 humans (needs 2 to 9) and 7 AI". The existing checks are unchanged:
- ten seats
- ten distinct franchises
- at least one human
- franchise season records
- player pool
- essential rules
- rule mode consistency

### Snapshot
It already exposed `auction.mode`, and the join code only to the host. The frontend `Snapshot` type already allowed all three modes.

## 4. Database and Migrations

- No migration was added and no applied migration was changed.
- `alembic check` reported no new upgrade operations, and the head is still `0009_simulation_benchmarks`.

## 5. Security and Concurrency Protections

- **Serialised seat changes:** every seat change runs after `SELECT … FOR UPDATE` on the auction row (`lock_auction`). Concurrent joins, fills and locks for one room are therefore applied one at a time.
- **Database constraints** remain the final guard:
  - unique `(auction_id, seat_number)`
  - unique `(auction_id, franchise_id)`
  - a partial unique index for one seat per user per auction
  - a check that a human has a user and an AI has none
- **Atomic failures:** a rejected request is never committed, so it leaves no partial state. The tests assert that the event sequence and seat count are unchanged after each rejection.
- **Authentication:**
  - joining requires authentication (401 without a token) and the room's join code
  - lock, start, fill-ai and cancel are host-only (403 for a guest)
  - a guest can remove only their own seat
- **AI isolation:** AI is never seated on a franchise that already has a participant. CFAI evaluates and bids only for AI participants, as verified in the Hybrid lifecycle test.
- **Privacy:** no new private data is exposed. Join codes stay host-only, and AI valuations and maximum bids are still never returned.

## 6. Test Results

### New tests: `backend/tests/test_rooms.py`, 19 tests, all passed

| Area | Test |
| --- | --- |
| Hybrid and Multiplayer creation | `test_room_is_created_with_only_the_host_seated` (both modes) |
| Season, rule and input readiness | `test_invalid_room_requests_create_nothing` (6 cases: missing host seat, missing rules, Solo via this endpoint, IPL 2025 data incomplete, unknown season, unknown franchise). Nothing is created in any case |
| Hybrid minimum | `test_hybrid_needs_two_humans_and_a_failed_lock_adds_no_ai` |
| AI filling and joining after lock | `test_hybrid_lock_fills_every_vacant_seat_with_ai`: 7 AI seats, all with CFAI personalities, humans unchanged and a late join rejected |
| Hybrid maximum | `test_hybrid_allows_at_most_nine_humans`: the 10th human is rejected and one AI seat is filled |
| Lifecycle and CFAI compatibility | `test_hybrid_runs_through_the_existing_lifecycle_and_cfai`: lock, start, present, open, a human bid accepted and CFAI decisions only for AI seats |
| Multiplayer | `test_multiplayer_never_adds_ai_and_needs_ten_humans`: fill-ai rejected, lock refused at 9 humans, then 10 humans lock and start with no AI |
| Duplicate user and duplicate franchise | `test_duplicate_user_and_duplicate_franchise_are_rejected_without_changes` |
| Concurrent claims on one franchise | `test_concurrent_claims_on_one_franchise_seat_exactly_one`: 6 threads, exactly one 201 and five `FRANCHISE_TAKEN` |
| One user racing for several franchises | `test_one_user_racing_for_two_franchises_gets_one_seat`: 4 threads, exactly one seat |
| Unauthorised and host-only operations | `test_unauthorised_seat_and_host_operations_are_rejected` |
| Joining after start | `test_join_after_start_is_rejected` |
| Solo and Phase 3 regression | `test_solo_and_phase_3_auctions_keep_their_behaviour` |

### Full suite
366 passed, 0 failed (347 existing and 19 new). See section 7.

## 7. Verification

| Check | Result |
| --- | --- |
| Backend `pytest` (full suite) | 366 passed, 0 failed (one existing Starlette deprecation warning) |
| New room tests | 19 passed |
| `ruff check` | All checks passed |
| `ruff format --check` | 121 files already formatted |
| Python compilation (`compileall` on app, scripts and tests) | No errors |
| `alembic check` | No new upgrade operations detected, head `0009_simulation_benchmarks` |
| Frontend `npm run typecheck` | Exit 0 (no shared contract change: the `Snapshot.mode` type already covered all three modes) |

Frontend lint, build and browser tests were not rerun, because no frontend file changed in this phase.

## 8. Solo Regression

All existing Solo tests in `test_solo_auction.py` pass unchanged. They cover:
- one human and nine AI seats
- personalities
- invalid requests creating nothing
- fixed seats
- AI bidding
- privacy
- concurrent creation

A Solo auction also passes the new `room_mode_seats` readiness check. The Solo frontend, 3D hall, animations and simulations are untouched by this phase.

## 9. Known Limitations

- **Seat moves:** humans cannot switch franchise in place. They leave their seat (`DELETE /participants/{seat}`) and join again.
- **Host departure:** if the host leaves their own seat, the room keeps the host role but has no host seat. This is unchanged existing behaviour.
- **Lobby listing:** there is no lobby listing of open rooms. Joining needs the join code from the host.
- **Hybrid start:** a Hybrid lock fails with `NOT_ENOUGH_HUMANS` rather than waiting. The host retries once two humans have joined.
- **Multiplayer disconnects:** there is no handling yet for a disconnected human whose seat is still bidding. That human simply does not bid.

## 10. Deferred to Phase 8B

- Frontend lobby to create Hybrid and Multiplayer rooms and share the join code.
- Seat picker showing open and taken franchises, plus a live seat list over the existing WebSocket.
- Readiness display for the `room_mode_seats` check.
- Multiplayer and Hybrid bidding UI for several humans in the same room, and browser tests with several users.

## 11. Git

- Feature commit: `80df06c95ab4019e202e864e44e87cbd78dfd609` (fast-forward `c531629..80df06c`, no force)
- After the push, local `main`, `origin/main` and GitHub `refs/heads/main` all pointed to `80df06c`.
- Files changed: `backend/app/auctions/service.py`, `backend/app/auctions/router.py`, the new `backend/tests/test_rooms.py`, this report and `FILE_MANIFEST.md`.
- No migration, frontend, Supabase or secret changes.
- This section was recorded in a follow-up docs commit.
