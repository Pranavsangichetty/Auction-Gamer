# Phase 6A Completion Report: Solo Auction Mode Backend Foundation

## 1. Initial state

- Branch `main` was at `fa020b1` (Phase 5D report update), equal to `origin/main`, with a clean working tree.
- The Alembic head was `0009_simulation_benchmarks` and 327 backend tests were passing.
- **Database availability.** Docker Desktop had stopped, so the PostgreSQL 16 container was down. It was started and was healthy before any test ran.
- **Verified before building.** The existing pieces Solo relies on were confirmed present:
  - auction creation with a host seat
  - AI fill
  - readiness checks and lock, which already records `mode = SOLO` when exactly one human is seated
  - the CFAI coordinator and personalities
  - host AI management

## 2. Implemented functionality

`POST /api/v1/auctions/solo` creates a Solo auction in one transaction from existing parts (`backend/app/auctions/solo.py`). There is no second auction engine.

1. **Personality choices are checked first:**
   - every code must be one of the six existing personalities (`UNKNOWN_PERSONALITY`)
   - the human's own franchise may not be given one (`HUMAN_SEAT_HAS_NO_PERSONALITY`)
2. **`service.create_auction` runs unchanged.** It:
   - validates the season (`SEASON_NOT_FOUND`), its player pool and data (`SEASON_DATA_UNAVAILABLE`, `SEASON_DATA_INCOMPLETE`)
   - checks the ruleset, any preset or overrides and locked official rules (`RULE_LOCKED`, `PRESET_SEASON_MISMATCH`)
   - checks historical-mode verification (`RULES_UNVERIFIED`)
   - seats the caller as host on the chosen franchise (`UNKNOWN_FRANCHISE` for a code that does not exist)
3. **Rule completeness.** Solo also requires every essential rule to have a value now, rather than letting lock fail later. Otherwise the request fails with `RULES_INCOMPLETE`, which lists the missing rules and asks for a preset or overrides. Nothing is assumed silently, and a preset remains labelled `SIMULATION_ASSUMPTION`.
4. **The auction is marked `mode = SOLO`.** This is the value lock would set anyway for one human.
5. **AI seats.** `service.fill_with_ai` runs unchanged and seats every other franchise of that season as AI.
6. **Seat count.** There must be exactly 10 seats with 1 human and 9 AI (`SOLO_SEATS_UNAVAILABLE` otherwise).
7. **Personalities applied.** Each AI seat gets its chosen personality. A seat without a choice keeps the existing seat default, and nine seats always cover all six personalities. Choices for franchises that are not AI seats are refused (`UNKNOWN_FRANCHISE`).
8. **Readiness.** The existing readiness checks must all pass (`NOT_READY` otherwise).

**On failure nothing is written.** Each failing case is tested and leaves no auction and no seat.

**On success** the caller receives the normal auction state plus `ai_seats`: the existing host-only seat and personality view, with no maximum bids or valuations. The auction is in `CONFIGURING` and ready to lock.

**After creation** everything is the existing lifecycle: lock, start, present, open, bids, CFAI bidding, hammer and completion.

## 3. Human and AI seat behaviour

- **Fixed seats.** A Solo auction's seats can never change. Joining with the join code, the host taking another seat and removing any seat all fail with `SOLO_SEATS_FIXED` (409), so a Solo auction cannot drift into Hybrid.
  - This guard was added to `join`, `host_take_seat` and `remove_participant`.
  - It applies only when `mode` is `SOLO`. Other auctions keep `mode` null until lock, so their behaviour is unchanged.
- **The human bids only for their own franchise.** Bids are tied to the caller's seat by the existing `participant_for_user`, and a non-member cannot bid at all.
- **AI seats have no user and cannot be controlled by the human.**
- **The coordinator evaluates AI seats only.** A test confirms the human seat never receives a CFAI decision or an AI bid, every accepted AI bid is within its maximum justified bid and all nine AI seats are evaluated.
- **Unchanged infrastructure.** AI bids still go through `submit_bid` and `validate_bid` with the auction lock, idempotency and decision deduplication. Purse, squad and overseas limits and integer-paise arithmetic are unchanged.
- **Privacy.** AI reasoning stays private. The Solo state response and every event payload contain no maximum bids, valuations or reason codes.

## 4. API changes

| Endpoint | Change |
|---|---|
| `POST /api/v1/auctions/solo` | new; authenticated; returns 201 with the auction state and `ai_seats` |

**Request body:**
- `name` and `franchise_code` (required)
- optional `season_year` (default 2026, the existing convention), `rule_mode` (default `SIMULATION`), `ruleset_code`, `ruleset_version`, `assumption_preset` and `rule_overrides`
- optional `personalities`, mapping AI franchise codes to personality codes

Existing endpoints are unchanged, except that the three seat-changing endpoints now refuse Solo auctions.

## 5. Migration details

No migration was added. Solo uses the existing `auctions.mode` column, whose check constraint already allows `SOLO`. No applied migration was modified, and `alembic check` reports no difference.

## 6. Files changed

| File | Change |
|---|---|
| `backend/app/auctions/solo.py` | new: Solo creation flow |
| `backend/app/auctions/router.py` | `POST /auctions/solo` |
| `backend/app/auctions/service.py` | the Solo seat guard on three seat-changing functions |
| `backend/tests/test_solo_auction.py` | new: 19 tests |
| `docs/PHASE_6A_COMPLETION_REPORT.md` | this report |

## 7. Test results

All commands were run on 29 December 2026 against PostgreSQL 16 with the backend virtual environment.

| Command | Result |
|---|---|
| `python -m pytest tests/test_solo_auction.py` | first run 17 passed and 2 failed (see below); 19 passed after the fix |
| `python -m pytest` (full suite) | **346 passed**, exit 0, in 6 min 20 s (327 earlier plus 19 new) |
| `python -m ruff check .` | All checks passed |
| `python -m ruff format --check .` | 118 files already formatted |
| `python -m alembic check` | No new upgrade operations detected; head `0009_simulation_benchmarks` |

**Fixed during the run:** two test expectations were wrong about existing behaviour, which was deliberately left unchanged:
- an unknown franchise code returns 422 `UNKNOWN_FRANCHISE` (not 404)
- the existing host-only lifecycle controls return 403 to non-hosts (the read endpoints return 404)

The new tests cover the following:
- one human and nine AI seats
- all ten franchises exactly once
- the chosen franchise held by the caller
- default personalities covering all six
- explicit personalities with their source
- nine invalid requests creating nothing: personality on the human seat, an unknown personality, an unknown AI franchise, an unknown franchise, missing rules, IPL 2025 data gaps, an unknown season, unverified historical rules and a locked rule
- labelled assumptions
- authentication
- fixed seats on join, removal and host seat
- host and non-member permissions
- readiness, lock with mode `SOLO`, start and a lot with human and AI bids
- the human seat never receiving AI decisions
- the human bidding only for their own franchise
- AI reasoning absent from state and events
- three concurrent creations producing three independent and complete auctions

All existing auction, CFAI and simulation tests pass unchanged.

## 8. Known limitations and deferred work

- **Duplicate requests.** There is no idempotency key, so a repeated request creates a second, independent Solo auction. Each one is complete and consistent. Preventing this would need a stored key and so a migration.
- **Seasons.** Only seasons whose data and rules are usable can be played: today IPL 2026 with an explicit simulation preset or overrides. IPL 2025 is refused with its documented data gaps. Other seasons in the 2022 to 2027 registry are refused until their data is imported.
- **Unapproved preset.** The 2026 preset is still not owner-approved, so every Solo auction on it is labelled simulation.
- **Personalities after creation.** Personalities can still be changed before lock through the Phase 4C host endpoint.
- **Not yet built.** There is no frontend, no AI auto-advance of lots (the host still presents and opens each lot) and no Hybrid or Multiplayer changes.

## 9. Recommended next phase

Phase 6B, after your approval: a minimal Solo auction room in the frontend (create, lock and start, the current lot, bidding and results) on top of these endpoints, plus a decision on lot auto-advance for Solo play.

## 10. Git

- **Phase 6A commit:** `ed3f4087e449fbfa24e038e405f4566a6b8f4d20` (`feat: add Solo auction mode backend foundation`), 6 files, on top of `fa020b1`.
- **Before committing:** every staged file was in scope. The `service.py` diff is only the Solo guard helper and its three calls. No migration, frontend or Supabase file was staged and no applied migration was modified. A secret scan of the staged diff found nothing. Changed files were normalised to LF, and the no-Oxford-comma check found nothing.
- **Manifest:** regenerated. Existing entries change only for files modified in this phase.
- **Push:** `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `fa020b1..ed3f408  main -> main`.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `ed3f4087e449fbfa24e038e405f4566a6b8f4d20`.
- **Follow-up commit:** this section was filled in by `docs: record Phase 6A commit and push verification`, which changes only this report and the manifest.
