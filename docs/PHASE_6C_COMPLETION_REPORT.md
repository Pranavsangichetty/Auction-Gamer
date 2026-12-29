# Phase 6C Completion Report: Solo Auction Completion and Reliability

## 1. Summary

Phase 6C finishes the playable Solo auction. The room now loads persistent bid history and keeps it in sync. The host can withdraw a player or cancel the auction, and both actions ask for confirmation first. Rejected actions are explained in plain language, and duplicate actions are blocked. An automated browser test covers the full journey. While writing that test we found and fixed a caching bug in the API. This phase adds no database migration.

## 2. Features Added

- Persistent bid history loads when you enter the room, on refresh and after a reconnect. Entries are merged from `GET /auctions/{id}/bids` and live WebSocket events, so each appears only once, oldest first. The panel shows the newest first and is capped at 500 entries.
- A sync badge shows "Syncing history", "In sync" or "History unavailable" next to the connection badge.
- Host-only controls sit in a "Host only" panel with a dashed outline, so they are easy to tell apart from bidding.
- "Withdraw this player" is available while a player is presented or while bidding is open with no bids. It asks for confirmation.
- "Cancel auction" is available in setup and during the live auction. It asks for confirmation. Once cancelled, the room shows the results with a banner explaining that sold players stay sold.
- A "Manual advancement" badge in the header makes the advancement mode explicit.
- Rejection codes from the server are shown as readable sentences, for example "Bid of ₹2.20 Cr rejected: Someone bid first. The price has moved on."
- The Bid button is disabled while offline or while a bid is already in flight. Every host action ignores repeat clicks while it is pending.
- While reconnecting, the alert reads "Showing the last known state…".

## 3. Bid History Behaviour

- After each WebSocket `snapshot`, the client pages through `/bids` (200 per page, up to 10 pages) and merges the results.
- Each entry has a stable key. A bid uses `bid:<lot>:<bid sequence>` and a result uses `result:<lot>:<event type>`. The same bid arriving from history and from the live stream therefore counts once.
- Entries are sorted by time and then by key, so the order is identical after a refresh.
- Bid history is available only to members. Non-members get 404 and unauthenticated users get 401, using the existing access checks.
- **Bug fixed:** the API sent `Cache-Control: private, max-age=60` for auction routes, so a reloaded page could show stale bid history from the browser cache. Responses under `/api/v1/auth`, `/users`, `/admin`, `/auctions`, `/auction-rulesets` and `/simulation*` now send `no-store`. Catalogue reads keep their 60 second private caching. The fix is covered by a regression test, `test_live_auction_and_simulation_reads_are_never_cached`.

## 4. Withdraw and Cancel Behaviour

Both actions use the existing server lifecycle. No backend change was needed.

- **Withdraw:** allowed for a lot that is QUEUED or PRESENTED, or BIDDING with no bids. Withdrawing the current lot records a WITHDRAWN result, emits `lot.withdrawn` and returns the auction to RUNNING. The bid history shows "<player> was withdrawn".
- **Cancel:** allowed from any non-terminal state. Only the status changes, completed sales are kept and the server emits `auction.cancelled`.
- The server stays the authority on both. The UI only hides buttons that would certainly be rejected.

## 5. Automatic Advancement Decision

Advancement stays manual, with the host presenting each player and opening bidding. Safe automatic advancement would need two things the project does not have yet. The first is a setting stored per auction, which needs a migration. The second is a server actor driven by the clock that can present and open lots, which today require a human host action. Building this on the client alone would be unreliable whenever the host tab is closed or offline. It is deferred, and the header badge says the auction is manual.

## 6. Browser Test Coverage

`frontend/e2e/solo.e2e.mjs` (`npm run test:e2e`) uses `playwright-core` 1.66.1 to drive the installed Microsoft Edge in headless mode. It starts its own API on port 8100 via `backend/scripts/e2e_server.py`, against the isolated `TEST_DATABASE_URL`, and refuses to start if that equals `DATABASE_URL`. It also starts its own web server on port 3100. Every wait is based on a condition, not a fixed sleep.

| Step | Check |
| --- | --- |
| 1 | Register, sign out and log in |
| 2 | Open Solo |
| 3 | Only 2026 is playable, choose KKR and Create stays disabled until the confirmation box is ticked |
| 4 | Create an auction, the URL is `/solo/<id>` and the connection shows Live |
| 5 | Ten seats, nine AI and one human |
| 6 | Lock and start |
| 11a | Present a player, then withdraw it |
| 7 | AI bids appear |
| 8 | A human bid is accepted |
| 9 | After a reload, every bid key is still present, nothing is duplicated and the badge reads In sync |
| 10 | Kill and restart the API, see Reconnecting then Live again, and the lot closes on the server clock |
| Privacy | State, bids and events contain no `max_justified`, valuation or `reason_codes` |
| 12 | Finish shows 10 result cards |
| 11b | A second auction is created and cancelled |

**Actual results:** two consecutive full runs each reported "15 steps passed".

**Test-only shortcut:** to keep the run short, step 12 withdraws the remaining lots before finishing, without auctioning each one.

**Not verified:**
- a server bid rejection shown in the browser (covered by unit tests only)
- a real phone
- a second user in a separate browser

## 7. Backend Results

- `pytest`: 347 passed, including the new cache test
- `ruff check`: all checks passed
- `ruff format --check`: 120 files already formatted
- `alembic check`: no new upgrade operations detected, head `0009_simulation_benchmarks`
- No migration was added and the applied migrations are unchanged

## 8. Frontend Results

- Unit tests (`node --test src/lib/solo.test.ts`): 22 passed, 0 failed
- `eslint`: exit 0
- `npm run typecheck`: exit 0
- `npm run build`: succeeded, with `/solo` at 5.62 kB and `/solo/[id]` at 9.63 kB
- `npm audit`: 0 vulnerabilities

## 9. Limitations

- Advancement is manual only (see section 5).
- History loading stops after 10 pages of 200 bids, and the panel keeps the most recent 500 entries.
- Confirmations use the browser's native dialog.
- The browser test needs Microsoft Edge installed locally and a running PostgreSQL test database.

## 10. Git

- Feature commit: `d9288935cfbfd9cc7154ddde41c34e7dc553232f` (fast-forward `b39fbe0..d928893`, no force)
- After the push, local `main`, `origin/main` and GitHub `refs/heads/main` all pointed to `d928893`.
- No migration files changed and no Supabase files were added.
- This section was recorded in a follow-up docs commit.
