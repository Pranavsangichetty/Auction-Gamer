# Phase 4B Completion Report: AI Bidding Integration and Personalities

## 1. Initial state

- `main` and `origin/main` were both at `5b9521a` (Phase 4A report update), with a clean working tree.
- The Alembic head was `0005_realtime_hardening`.
- 226 backend tests were passing.
- `CFAI_BASELINE_V1` was approved by the owner as the initial configurable baseline. Its values are development assumptions, not official IPL valuations.

## 2. Implemented functionality

### AI bidding coordinator (`backend/app/cfai/coordinator.py`)

- **Where it runs.** It runs on the clock leaseholder in `clock_tick`, right after expired lots are closed. It is controlled by the new setting `CFAI_AUTOBID_ENABLED` (default `true`).
  - Only one process holds the clock lease, so only one coordinator is active at a time.
  - Human API requests never wait on AI evaluation, and the human bid path is unchanged.
- **Eligible seats.** Only participants with `participant_type = 'AI'` in an auction that is `BIDDING_OPEN`, with a current lot in `BIDDING` and a deadline still in the future.
- **Triggers.** An AI seat is evaluated once per lot version. Opening a lot and every accepted bid (human or AI) bump the version, so the next tick re-evaluates every AI seat. That is how AI franchises respond to the lot opening, to human bids and to each other.
- **Order.** Seats are evaluated in a fixed rotation that starts after the current leader. The first BID is submitted, and that seat is the only bidder for that version.
- **Authoritative path.** Bids go through `service.submit_bid` with `participant_override`.
  - The auction row is locked with the same `SELECT ... FOR UPDATE` that human bids take.
  - The full `validate_bid` check runs, covering increments, purse, reserve, squad and overseas limits, deadline and stale state.
  - The idempotency key is `cfai:<lot id>:<lot version>`.
  - A rejected AI bid is logged in `auction_bid_rejections` like any other, and its decision row records the rejection code.
- **Failure isolation.** An error in one auction is rolled back and logged. It does not stop the clock or other auctions.

### Duplicate prevention

There are three independent guards:
- the auction row lock serialises every writer
- the unique key `(participant_id, lot_id, lot_version)` on `cfai_decisions` rejects a second decision for the same state
- the bid idempotency key replays rather than repeats a bid

### Decision records (`cfai_decisions`, migration `0006_cfai_decisions`)

- **Contents.** One row per AI seat per lot version: personality, action, amount, maximum justified bid, valuation, reason codes, details, bid outcome (`ACCEPTED` or the validator's code) and the bid id.
- **Private.** The table is never added to auction events or snapshots, so human players cannot see AI maximum bids. A test checks that no event payload contains them.
- **Why a migration was needed.** Storing this in `auction_events` would have leaked AI maximums to every client.
- **Scope of the migration.** It adds one table, changes no existing table and is reversible. Downgrade and upgrade were both run on the development database.

### Six personalities (`backend/app/cfai/personalities.py`)

All six are `ValuationConfig` variants of `CFAI_BASELINE_V1`. They change only valuation factors. Legal limits are applied after valuation by the engine and again by the validator, so no personality can exceed them.

| Personality | Change from baseline |
|---|---|
| Strategic Buyer | need 1.15x, filled 0.5x, at most 20% of usable purse per player |
| Aggressive Bidder | need 1.5x, filled 0.7x, at most 40% of usable purse per player |
| Bowling Specialist | bowlers 1.3x, bowler target 8 and batter target 5 |
| Young Talent Hunter | uncapped 2.0x, plus 1.25x for players aged 23 or under **only when a date of birth is recorded** |
| Balanced Franchise | need 1.35x, filled 0.5x (stronger pull toward an even squad) |
| Data-Driven Bidder | the approved baseline factors exactly, with no stylistic bias |

- **Age.** Age is computed from `players.date_of_birth` against the official auction date (`historical_auction_events.held_on`) and is never estimated. With no date of birth the youth premium is not applied, and the decision carries `AGE_UNKNOWN_NO_YOUTH_PREMIUM`.
- **Assignment.** A seat uses its stored `ai_profile_code` when one is set. Otherwise the personality is fixed by seat number (seat 1 Strategic Buyer through seat 6 Data-Driven Bidder, then repeating), so assignment is reproducible. An unknown stored code gives a PASS with `PROFILE_UNKNOWN`.

### Engine additions (`backend/app/cfai/engine.py`)

- an optional `PlayerProfile.age_years`
- optional youth factors in `ValuationConfig`
- the reason codes `YOUTH_PREMIUM` and `AGE_UNKNOWN_NO_YOUTH_PREMIUM`

The defaults are neutral, so every Phase 4A result is unchanged.

## 3. Files changed

| File | Change |
|---|---|
| `backend/app/cfai/coordinator.py` | new: AI bidding coordinator |
| `backend/app/cfai/personalities.py` | new: the six personalities |
| `backend/app/cfai/models.py` | new: `CfaiDecision` |
| `backend/alembic/versions/20261229_0006_cfai_decisions.py` | new migration |
| `backend/app/cfai/engine.py` | optional age and youth factors |
| `backend/app/cfai/context.py` | age from recorded date of birth |
| `backend/app/auctions/realtime.py` | `clock_tick` runs the coordinator when enabled |
| `backend/app/core/config.py` | `cfai_autobid_enabled` |
| `backend/app/db/models.py` | registers the new model |
| `backend/tests/test_cfai_coordinator.py` | new: 20 tests |
| `backend/tests/test_realtime_hardening.py` | sets `CFAI_AUTOBID_ENABLED=false` in the multi-process test's server environment |
| `docs/PHASE_4B_COMPLETION_REPORT.md` | this report |

No applied migration was modified and `service.py` is unchanged.

## 4. Tests executed

All commands were run on 29 December 2026 against PostgreSQL 16 with the backend virtual environment.

| Command | Result |
|---|---|
| `python -m pytest tests/test_cfai_coordinator.py tests/test_cfai_engine.py` | 46 passed |
| `python -m pytest` (full suite) | **246 passed**, exit 0, in 3 min 53 s (226 earlier plus 20 new) |
| `python -m ruff check .` | All checks passed |
| `python -m ruff format --check .` | 99 files already formatted |
| `alembic upgrade head`, then `downgrade -1` and `upgrade head` on the development database | all succeeded; current revision `0006_cfai_decisions (head)` |
| `python -m alembic check` | No new upgrade operations detected |

The test session itself also downgrades to base and upgrades to head.

The new tests cover the following:
- the six personalities and their styles
- the approved baseline values
- the youth premium with known, unknown and older ages
- age arithmetic
- legal limits for every personality
- personality resolution
- AI-only seat evaluation
- automatic bidding when a lot opens, through the validator
- AI responses to a human bid until every AI passes
- the maximum justified bid on every accepted AI bid
- duplicate decision and bid replay protection
- four concurrent coordinators (at most one accepted AI bid per lot version and a gapless bid sequence)
- human and AI lots settling with consistent balances
- no decision on an expired lot
- the clock switch
- AI reasoning never published in events

**Fixed during the run:** the first full run failed `test_two_processes_share_events_and_one_clock`. That test starts real servers with the clock on, so an AI bid arrived before the test's prepared human bid and made it stale. The test is about cross-process delivery and a single clock, so its server environment now disables CFAI auto-bidding. Its assertions are unchanged.

## 5. Known limitations

- **Response latency.** AI response time is the clock interval (0.25 s by default), and only one AI bid is placed per tick.
- **Bid size.** AI seats bid only the next legal increment and never jump bid.
- **No opponent modelling.** It is out of scope. Personalities do not react to who is bidding.
- **Stored personalities.** `fill-ai` still stores no `ai_profile_code`, so personalities come from seat number until a host-facing assignment exists. No API or frontend exposes them.
- **Decision review.** `cfai_decisions` can only be read from the database. There is no admin endpoint yet.
- **Age coverage.** The youth premium depends on recorded dates of birth, which many players lack.
- **Carried over.** The 2026 simulation preset is still not owner-approved. Without it every AI decision is `PASS / RULE_MISSING`. When it is used, decisions are labelled `RULES_INCLUDE_SIMULATION_ASSUMPTIONS`. IPL 2025 still cannot run an auction.

## 6. Recommended next step

Pending your approval:
- an admin read-only endpoint for `cfai_decisions`
- host assignment of personalities to AI seats
- then Phase 4C as you define it

## 7. Git

- **Phase 4B commit:** `ad3b0f78ce22a55583601f381f385b61278698bb` (`feat: connect CFAI to AI seats and add six personalities`), 13 files, on top of `5b9521a`.
- **Before committing:** every staged file was in scope. The only migration change is the new `0006` file; no applied migration was modified. A secret scan of the staged diff found nothing, and no `.env`, PDF, HTML or dump file was staged. Changed files were normalised to LF, and the no-Oxford-comma check found one comment, which was fixed.
- **Manifest:** regenerated. Existing entries change only for files modified in this phase.
- **Push:** `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `5b9521a..ad3b0f7  main -> main`.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `ad3b0f78ce22a55583601f381f385b61278698bb`.
- **Follow-up commit:** this section was filled in by `docs: record Phase 4B commit and push verification`, which changes only this report and the manifest.
