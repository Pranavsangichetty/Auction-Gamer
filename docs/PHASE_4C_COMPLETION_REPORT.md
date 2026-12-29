# Phase 4C Completion Report: AI Management and Decision Transparency

## 1. Initial state

- Local `main` was at `765a527` with a clean working tree. The Alembic head was `0006_cfai_decisions` and 246 backend tests were passing.
- **Repository repair.** `git fetch` failed because the local tracking ref `.git/refs/remotes/origin/main` contained only NUL bytes, likely from an interrupted write. `git ls-remote` confirmed GitHub was at `765a527`, which already existed locally, so the file was rewritten with that hash. Afterwards fetch succeeded and `git fsck` reported nothing. No commit or history changed.
- **Database availability.** Docker Desktop was stopped, so the PostgreSQL 16 container was down and the first test run could not connect. Docker Desktop was started, and `auction-gamer-postgres-1` became healthy before the recorded runs.

## 2. Features implemented

### Host personality assignment

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/auctions/{id}/ai/seats` | every seat with its effective personality and its source (`ASSIGNED` or `SEAT_DEFAULT`), the six assignable codes and whether assignment is still open |
| `PUT /api/v1/auctions/{id}/ai/seats/{seat}/personality` | body `{"personality": "<code>"}` assigns one of the six existing personalities; `{"personality": null}` restores the seat default |

- **When assignment is allowed.** Only before lock (the existing `PRE_LOCK` statuses). After lock the request is refused with `AUCTION_LOCKED` (409), so personalities are frozen for the whole live auction.
- **Rejected requests:**
  - human seats (`NOT_AI_SEAT`, 422)
  - unknown codes (`UNKNOWN_PERSONALITY`, 422)
  - malformed codes (request validation, 422)
  - missing seats (404)
- **Defaults unchanged.** With no explicit assignment the Phase 4B default by seat number still applies.
- **Live effect.** The coordinator already reads `ai_profile_code`, so an assignment drives live decisions. A test confirms this.

### AI decision history

`GET /api/v1/auctions/{id}/ai/decisions?limit=1..500&before=<timestamp>` returns decisions newest first. Each row has:
- the decision id and timestamp
- the seat, franchise and personality
- the lot number and version
- the player id and name
- BID or PASS, the actual bid amount (null for PASS) and the bid outcome
- the reason codes
- the maximum justified bid and valuation (host and admin only, see section 3)

### Interface

No frontend change was made. No existing page uses the live auction API: `/auction/[year]` is the catalogue overview and the war room has no seat controls. The brief allows the UI only where a suitable page already exists, so the API is ready for a future auction room.

### Fairness review and correction

- **Problem.** In Phase 4B, when no AI held the lead (at lot opening or while a human leads), AI seats were always evaluated from the lowest seat number. That seat always made the opening AI bid. With equal maximums the same seat always won every tied lot.
- **Demonstration.** A test reproduces the old rule: 100 of 100 openings went to seat 1 and every tie went to the same seat.
- **Minimal correction.** With no AI leader, the rotation now starts at `lot_number mod AI seat count`. It is still fully deterministic, and evaluation still continues after the leader once an AI leads.
- **Result.** Openings are now spread exactly evenly across 2, 3, 6 and 9 AI seats, and two equal bidders split 100 tied lots 50 to 50.
- No opponent modelling was added.

## 3. Authorization and privacy protections

- **Access to the new endpoints:**
  - non-members (including other auctions' hosts) get 404, so auction ids cannot be probed
  - seated players who are not the host get 403
  - unauthenticated requests get 401
  - admins are allowed, matching `require_host`
- **Concurrency.** Assignment locks the auction row first, so it cannot race the lock transition.
- **Privacy.** Personality assignment emits no auction event. Decision data lives only in `cfai_decisions` and is read only by the host-only history endpoint. Maximum justified bid and valuation appear there and nowhere else.
- **What a test checks.** Snapshots (`/state`), bids, results, events and readiness, for both the host and a player, plus every stored event payload, contain no maximum bid, valuation, reason codes or personality. WebSocket frames are built from snapshots and those event payloads.
- **Known trade-off.** As specified, the host may see AI maximum bids. When the host also holds a franchise seat, that is an information advantage over other human players. See section 6.

## 4. Files changed

| File | Change |
|---|---|
| `backend/app/cfai/management.py` | new: authorization, assignment and decision history |
| `backend/app/cfai/router.py` | new: the three endpoints |
| `backend/app/api/v1/router.py` | registers the CFAI router |
| `backend/app/cfai/coordinator.py` | opening rotation by lot number |
| `backend/tests/test_cfai_management.py` | new: 22 tests |
| `docs/PHASE_4C_COMPLETION_REPORT.md` | this report |

There is no database migration, no applied migration was modified and no frontend file changed.

## 5. Tests executed

All commands were run on 29 December 2026 against PostgreSQL 16 with the backend virtual environment.

| Command | Result |
|---|---|
| `python -m pytest tests/test_cfai_management.py tests/test_cfai_coordinator.py` | first run 41 passed and 1 failed (see below); after the fix the full suite passed |
| `python -m pytest` (full suite) | **268 passed**, exit 0, in 4 min 19 s (246 earlier plus 22 new) |
| `python -m ruff check .` | All checks passed |
| `python -m ruff format --check .` | 102 files left unchanged |
| `python -m alembic check` | No new upgrade operations detected; development database at `0006_cfai_decisions (head)` |

The new tests cover the following:
- host listing with default personalities
- assigning each of the six personalities
- clearing back to the seat default
- rejecting human seats and unknown or malformed codes
- host, admin, player and outsider permissions
- freezing at lock
- an assigned personality driving live decisions
- decision history against the stored records and its ordering and paging
- isolation per auction and per role
- confidential field protection
- the old seat-order bias, the even opening rotation, tie sharing and rotation after the leader

The Phase 4B live AI bidding tests are part of the passing suite.

**Fixed during the run:** `test_assigned_personality_drives_live_decisions` ran the coordinator once. One pass stops at the first bidder, so the assigned seat was not always evaluated. The test now runs the coordinator until every AI seat has passed.

## 6. Remaining limitations

- **No UI.** There is no live auction room page yet, so there is no interface for assignment or history.
- **Host sees AI maximums.** A host who also plays a franchise can see AI maximum bids during the auction. A future option could hide them until the auction completes.
- **Paging.** History pages by timestamp (`before`). Decisions sharing one timestamp can straddle a page boundary.
- **Carried over.** AI seats bid only the next increment. The 2026 simulation preset is still not owner-approved. IPL 2025 still cannot run an auction.

## 7. Recommended next phase

Pending your approval:
- decide whether host visibility of AI maximums should be delayed until completion
- build the live auction room page that would host these controls

## 8. Git

- **Phase 4C commit:** `9f2b14aa897fa1f837d02af1b081cf117cec58c6` (`feat: add host AI personality controls and private decision history`), 7 files, on top of `765a527`.
- **Before committing:** every staged file was in scope. No migration file was staged or modified. A secret scan of the staged diff found nothing, and no `.env`, PDF, HTML or dump file was staged. Changed files were normalised to LF, and the no-Oxford-comma check prompted one rewording in this report.
- **Manifest:** regenerated. Existing entries change only for files modified in this phase.
- **Push:** `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `765a527..9f2b14a  main -> main`.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `9f2b14aa897fa1f837d02af1b081cf117cec58c6`.
- **Follow-up commit:** this section was filled in by `docs: record Phase 4C commit and push verification`, which changes only this report and the manifest.
