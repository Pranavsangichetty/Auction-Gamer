# Phase 6B Completion Report: Playable Solo Auction Interface

## 1. Initial state

- Branch `main` was at `208a50b` (Phase 6A report update), equal to `origin/main`, with a clean working tree.
- The Alembic head was `0009_simulation_benchmarks` and 346 backend tests were passing.
- **What already existed.** The frontend had authentication, the catalogue pages and a typed API client with silent token refresh, but no page used the live auction API or the WebSocket.
- **Backend was enough.** The existing backend already provided every endpoint the interface needed, so **no backend code changed** in this phase.

## 2. Implemented functionality

### Solo lobby (`/solo`)

- **Seasons.** Seasons come from `GET /seasons` and each season's presets from `GET /seasons/{year}/rules`.
  - A season is offered only when it has a player pool, the backend marks simulation possible and its rules are either verified or completable by a simulation preset.
  - Every other season is shown greyed out with the reason, for example "No player pool imported" or "Season data is incomplete".
  - Today only IPL 2026 is offered.
- **Simulation assumptions.** When a season needs assumptions, the preset values are listed and labelled as not official and not owner-approved. **Create stays disabled until the player ticks an explicit acknowledgement**, so assumptions are never applied silently.
- **Franchises.** Franchises come from `GET /seasons/{year}/franchises`, with purse and retained count.
- **Creation.** It uses `POST /api/v1/auctions/solo`. A server error is shown with its message and code, and every selection is kept.

### Auction room (`/solo/{id}`)

One route renders whichever view the server's status calls for.

- **Setup (CONFIGURING and READY):**
  - all ten seats, with "You" on the human seat and each AI seat's personality from the host-only `GET /ai/seats`
  - the server's readiness checks and the list of simulation assumptions in use
  - Lock and Start, shown to the host only
- **Arena (live statuses and PAUSED):**
  - **Player card:** player name, role, country, overseas or Indian, base price, current bid, leading franchise, bid count, lot and round. It also shows a countdown to the server's deadline, which is display only; the server clock closes lots.
  - **Paddle:** purse, squad and overseas count. The Bid button always shows the server's `next_bid_paise`, and the bid is sent with the lot version it was read from and a fresh idempotency key. Server acceptance and rejection messages are shown as returned.
  - **Bid eligibility:** the paddle explains why bidding is unavailable (not open, already leading, squad full, overseas quota full, above the affordable maximum or passed). These messages are guidance only and the server still validates every bid.
  - **Pass:** the backend has no pass action, so Pass is clearly labelled as local to the tab. It only stops this tab offering bids on the current player.
  - **Bid feed:** accepted bids as they happen, marked AI or yours with franchise and amount, plus sold and unsold notices.
  - **Franchise purses:** every franchise's purse, spend, squad and overseas count.
  - **Auctioneer controls (host only):** Present next player, Open bidding, Re-run unsold players, Finish auction, Pause and Resume. Each is shown only when the lifecycle allows it, and the server re-checks every action. Advancement stays manual and there is no client-side lifecycle.
- **Results (COMPLETED):** from `GET /results`.
  - for each franchise, with the player's own first: spent, remaining purse, squad size, overseas count and players bought with prices
  - unsold players
  - a clear note that the outcomes are simulated

### Real time (`useAuctionLive`)

- **Connection.** One WebSocket per room, opened with a fresh single-use ticket through the existing Next.js `/api/v1` proxy. There is no polling.
- **Ordering.** The server's first message is a full snapshot. Events are applied in sequence:
  - duplicates and stale events are ignored
  - a gap asks the server to resync from the last applied sequence
  - an accepted bid updates the lot in place from its own payload
  - any other change (sale, unsold, lifecycle) asks the server for a fresh snapshot over the same socket
  - REST responses from host actions are adopted only if they are not older than the current state
- **Reconnects.** These use exponential backoff up to 10 seconds plus an immediate retry when the browser comes back online. Each reconnect starts from a fresh server snapshot.
- **Status and errors.** The connection status (Connecting, Live, Reconnecting or Offline) is always visible, and a warning appears while reconnecting. Non-members get the page's not-found state and are never retried.

### Design

- **Arena styling.** It uses the existing arena theme, Panel, Button, Badge and display type, with a large player name and current bid and colour-coded franchise badges. The badge colours are display only and no logo assets are used.
- **Responsive.** Grids collapse to a single column on narrow screens.
- **States.** Loading, empty, error and disconnected states are all handled.

### Privacy

The room uses only the public snapshot, events, bids and results, plus the host-only personality list. It never requests CFAI decision records, so maximum bids and valuations are never fetched.

## 3. API changes

None. The interface uses the existing endpoints:
- `/seasons`, `/seasons/{year}/rules` and `/seasons/{year}/franchises`
- `/auctions/solo`, `/auctions/{id}/state` and `/auctions/{id}/ws-ticket` with the WebSocket
- `/auctions/{id}/ai/seats`
- `lock`, `start`, `lots/present`, `lots/{lot}/open`, `rounds/next`, `complete`, `pause` and `resume`
- `lots/{lot}/bids` and `results`

## 4. Files changed

| File | Change |
|---|---|
| `frontend/src/lib/solo.ts` | new: pure event ordering, host-control and bid-eligibility rules and season playability |
| `frontend/src/lib/api/auction-types.ts` | new: types mirroring the snapshot, events, AI seats and results |
| `frontend/src/features/solo/useAuctionLive.ts` | new: WebSocket connection, resync and reconnect |
| `frontend/src/features/solo/SoloLobby.tsx` | new: lobby |
| `frontend/src/features/solo/SoloRoom.tsx` | new: setup, arena and results |
| `frontend/src/features/solo/franchise.tsx` | new: franchise badge and personality labels |
| `frontend/src/app/solo/page.tsx` and `frontend/src/app/solo/[id]/page.tsx` | new routes (the room rejects malformed ids before calling the API) |
| `frontend/src/components/SiteHeader.tsx` | "Solo auction" navigation link |
| `frontend/src/lib/solo.test.ts` | new: 14 unit tests |
| `frontend/package.json` | `npm test` script using Node's built-in test runner (no new dependency) |
| `frontend/tsconfig.json` | `allowImportingTsExtensions` (valid with the existing `noEmit`) so the test can import TypeScript directly |
| `docs/PHASE_6B_COMPLETION_REPORT.md` | this report |

No migration was added and no backend file changed.

## 5. Test results

All commands were run on 29 December 2026 against PostgreSQL 16.

### Code-level checks

| Command | Result |
|---|---|
| `npm test` (Node 24 built-in runner) | **14 passed**, 0 failed |
| `npm run lint` | exit 0 |
| `npx tsc --noEmit` (after `next typegen` in `npm run typecheck`) | exit 0 |
| `npm run build` | exit 0; `/solo` (4.88 kB) and `/solo/[id]` (8.07 kB) built |
| `python -m pytest` (full backend suite) | **346 passed**, exit 0, in 5 min 41 s (unchanged, as no backend code changed) |
| `python -m ruff check .` and `ruff format --check .` | All checks passed; 118 files formatted |
| `python -m alembic check` | No new upgrade operations detected; head `0009_simulation_benchmarks` |

The unit tests cover the following:
- snapshot adoption
- in-place bid updates and the feed
- duplicate and stale events
- gap resync
- full resync on sale
- reconnect snapshot replacement
- never moving backwards on REST adoption
- every bid-eligibility reason
- host controls for a non-host and across the lifecycle
- season playability

### Actual browser verification

This was done with the real API (`uvicorn`, server clock and CFAI on) and the Next.js dev server, in the IDE browser, signed in as an existing development account.

1. **Lobby.** Only 2026 was offered, labelled as needing simulation assumptions. 2027, 2025, 2024, 2023 and 2022 were disabled with their reasons. Create was disabled until a franchise was chosen and the assumptions acknowledged.
2. **Creation.** A KKR Solo auction was created and the browser moved to the room. The connection status showed **Live**, confirming the WebSocket works through the Next.js proxy.
3. **Seats.** All ten were shown: KKR as "You" and nine AI seats covering all six personalities. All readiness checks passed and the assumptions were listed.
4. **Lock and start.** Both worked through the host controls.
5. **First lot.** Devon Conway was presented and opened.
   - AI bids from DC, LSG, RCB, SRH, RR and CSK streamed into the feed and onto the card in real time.
   - A human bid of ₹7.75 crore was accepted, and CSK's AI answered with ₹8 crore.
   - The server clock sold the lot to CSK for ₹8 crore. The feed, status, purses and paddle ("Bidding is not open") all updated.
6. **Second lot.** Jake Fraser-McGurk: human and AI bids alternated correctly and the lot sold to CSK for ₹7.75 crore.
7. **Reconnection.** The API process was stopped while the room was open and the page showed **Reconnecting** with its warning. After the API restarted, it returned to **Live** and showed the state that had changed during the outage (the lot now SOLD) from the fresh snapshot.
8. **Finishing.** To reach the results without playing all 369 lots by hand, the remaining 367 lots were withdrawn with the existing host present and withdraw endpoints, called from the page. The UI then offered only Finish auction and Pause, as the lifecycle allows.
9. **Results.** Finish auction moved the room to Results. CSK showed 2 players bought for ₹15.75 crore with a squad of 18 (16 retained plus 2), KKR showed no purchases and an unchanged purse, and the unsold list was empty.
10. **Console.** No console errors were reported.

**Not verified in the browser:**
- **A server bid rejection.** Rapid clicking never produced one, because the Bid button is disabled while a request is in flight. Rejection display is covered only at code level here, and backend tests cover rejections.
- **A second user.** Non-member access was not tried in the browser, to avoid disturbing the signed-in session. It is covered by the backend authorization tests (non-members get 404, non-hosts 403) and by the unit test that a non-host gets no controls.
- **A real phone.** Only a narrow desktop viewport (about 800 px) was viewed, not a phone.

## 6. Known limitations and deferred work

- **Pass is local.** The backend has no pass action, so passing only affects the current tab.
- **Feed history.** The bid feed shows bids since the page opened. Bids made before opening or during a disconnect are not back-filled, although the current bid and leader are always correct from the snapshot.
- **Countdown.** The countdown is display only and aligned with server time at the last snapshot, so it can drift slightly between snapshots.
- **Manual advancement.** Lot advancement stays manual, as required.
- **Withdraw and cancel.** There is no withdraw or cancel control in the room. The endpoints exist and were used only to shorten verification.
- **No browser test framework.** There are no automated browser tests; the browser checks above were done by hand with the IDE browser.
- **Carried over.** The 2026 simulation preset is still not owner-approved, so it is labelled and acknowledged in the lobby. There is no duplicate-creation protection for Solo auctions, no Hybrid or Multiplayer interface and no 3D, which is Phase 7.

## 7. Git

- **Phase 6B commit:** `b20a75cffa232007e45832690fd090d6ede9cc5f` (`feat: add playable Solo auction interface`), 14 files, on top of `208a50b`.
- **Before committing:** every staged file was in scope. No backend, migration, `.env`, build output, `node_modules`, screenshot or Supabase file was staged and no applied migration was modified. A secret scan of the staged diff found nothing. Changed files were normalised to LF, and the no-Oxford-comma check prompted one rewording in this report.
- **Manifest:** regenerated. Existing entries change only for files modified in this phase.
- **Push:** `git merge-base --is-ancestor origin/main HEAD` confirmed a fast-forward. A plain `git push origin main` (no force) reported `208a50b..b20a75c  main -> main`.
- **Hashes:** local `main`, `origin/main` and `git ls-remote origin refs/heads/main` all returned `b20a75cffa232007e45832690fd090d6ede9cc5f`.
- **Follow-up commit:** this section was filled in by `docs: record Phase 6B commit and push verification`, which changes only this report and the manifest.
