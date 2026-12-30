# Phase 8B Completion Report: Hybrid and Multiplayer Lobby Frontend

## 1. Summary

Players can now choose Solo, Hybrid or Multiplayer, create a room, share its code, join with a code and wait in a live ten-franchise lobby until the host locks and starts. When the auction starts, the lobby switches straight into the existing auction room. The Solo flow and its routes are unchanged.

**Backend change:** one backend endpoint was needed, because a user holding only a code had no way to find the room or see its open seats. See section 3.

No dependency was added, no migration was added and the 3D hall and animations are untouched.

## 2. Repository Verification

- Before starting, local `main` and `origin/main` were both at `eb6677c` (Phase 8A) with a clean working tree, as expected.
- I read `docs/PHASE_8A_COMPLETION_REPORT.md`, the Solo lobby and room, `useAuctionLive`, the snapshot builder and the create, join, seat, readiness, lock and start routes before using them.

## 3. API Endpoints Used

| Endpoint | Used for |
| --- | --- |
| `GET /seasons` and `GET /seasons/{year}/rules` | Season availability and simulation presets, with the same checks as Solo |
| `GET /seasons/{year}/franchises` | The ten franchises shown in the lobby, including open seats |
| `POST /auctions` with `room_mode`, `host_franchise_code`, `season_year` and `assumption_preset` | Create a Hybrid or Multiplayer room (Phase 8A contract) |
| `POST /auctions/solo` | Solo creation (unchanged) |
| **`POST /auctions/rooms/lookup` (new)** | Resolve a room code to a seat preview |
| `POST /auctions/{id}/join` with `join_code` and `franchise_code` | Claim a seat |
| `GET /auctions/{id}/state` and the WebSocket (`POST /ws-ticket`, then `/ws`) | Live lobby state |
| `GET /auctions/{id}/ai/seats` | AI personalities, for the host after a Hybrid lock |
| `POST /auctions/{id}/lock`, `/start` and `/cancel` | Host controls |

### New lookup endpoint
**Why it was needed:** joining required the auction id and the code, and room state is members-only. A user holding only a code could neither find the room nor see which seats were open.

**What it does:**
- **Access:** it requires sign-in. The code travels in a POST body, so it stays out of URLs and access logs.
- **Scope:** it finds only declared Hybrid and Multiplayer rooms, so Solo and Phase 3 auctions are never exposed.
- **Ambiguity:** a code shared by two rooms returns `ROOM_CODE_AMBIGUOUS` instead of guessing.
- **Response:** the room name, season, mode, status, whether it is joinable, the human count and limits, and for each franchise whether it is open or held by a human or the AI. It contains no names, balances or join code.
- **Permissions:** it grants nothing. Joining still goes through `/join`, which re-checks the code, the lifecycle and every seat rule under the auction row lock.

It is covered by three new backend tests in `test_rooms.py`.

## 4. Screens and User Flows

| Route | Screen |
| --- | --- |
| `/play` (new, "Play" in the header) | Mode selection: Solo Auction, Hybrid Auction and Multiplayer Auction cards, each explained in plain language, plus "Join existing room" |
| `/solo` | Unchanged Solo creation |
| `/rooms/new?mode=HYBRID` or `?mode=MULTIPLAYER` (new) | The Solo creation screen in room mode, reusing the same verified season, franchise and assumptions UI |
| `/rooms/join` (new) | Enter a code, preview the room and claim an open franchise |
| `/rooms/[id]` (new) | The live room. It shows the lobby until start, then the existing auction room |

### Room creation
- Seasons that are not playable are disabled with the backend's readiness reason, as in Solo.
- The 2026 simulation-assumption acknowledgement is required before creating.
- Backend errors are shown with their code.
- Repeated clicks create only one room: the create function ignores calls while a request is pending, and the button is disabled while pending.

### Lobby (`features/rooms/RoomLobby.tsx`)
- **Seat grid:** all ten franchises appear once each, using the existing franchise colour badges (no logos).
- **Seat states:** each seat is marked **You** (gold), **Human** with the player's display name (blue), **AI** with its personality for the host after lock, or **Open seat** (dashed).
- **Mode wording:** Hybrid open seats say "a human can claim it, or the AI takes it at lock". Multiplayer open seats say "waiting for a human", and the lobby never offers AI.
- **Status:** the room's mode, human, AI and open counts, the human capacity, a live "waiting for" status line and the backend readiness checks, including Phase 8A's `room_mode_seats`.
- **Room code:** shown to the host only, with **Copy code** and **Share invite**. Share uses the browser share sheet where supported, falls back to copying an invite link and reports failures.
- **Host controls:**
  - "Lock room and fill AI seats" for Hybrid, or "Lock room" for Multiplayer, disabled with a reason until the mode's minimum is met
  - then "Start auction", plus "Cancel room" with a confirmation
  - repeated clicks are ignored while an action is pending, and host actions pause while offline
  - backend errors are shown with their code
- Guests see a "You are in" panel and no host controls.

### Join (`features/rooms/RoomJoin.tsx`)
- **Validation:** empty, malformed and wrong-length codes are rejected before any request.
- **Invite links:** a shared link (`/rooms/join?code=…`) looks the room up on arrival.
- **Seats:** occupied seats are disabled and labelled as human or AI. A closed room explains that it has locked or started, or that all human seats are taken.
- **Joining:** only one join request runs at a time. On `FRANCHISE_TAKEN`, `HUMAN_SEATS_FULL`, `AUCTION_LOCKED` or `AUCTION_FULL` the preview refreshes so the current seats are shown. A user who is already seated gets a link to their room.

### Shared logic
`lib/rooms.ts` holds the pure logic, mirroring the backend limits for display only: modes, code validation, seat model, counts and host-control reasons.

## 5. WebSocket Behaviour

No new socket code and no polling were added. The lobby uses the existing `useAuctionLive` hook:
- **Joins and leaves:** the server's `participant.joined` and `participant.left` events make the client request a full resync. A new seat therefore appears from an authoritative snapshot. In the browser test the guest's seat appeared for the host about 800 ms after joining.
- **Lock and start:** lock and start events update every member's page, so guests see the AI seats after lock and switch into the auction on start.
- **Reconnects:** every reconnect starts from a server snapshot, as already built in Phase 6C.
- **No duplicates:** the seat list is derived from the snapshot and keyed by franchise, so a seat cannot render twice. This is unit tested and checked after a reconnect in the browser.

## 6. Tests and Actual Results

### Frontend unit tests: 52 passed, 0 failed
These include 12 new tests in `lib/rooms.test.ts`:
- mode list and limits
- code normalisation and validation
- the share link
- human, AI, empty and you seat rendering
- duplicate suppression
- counts
- Hybrid two-human lock gating and AI-fill message
- Multiplayer ten-human gating
- host-only lock and start

### New lobby browser test: `npm run test:e2e:rooms`, 13 of 13 passed
It runs headless Microsoft Edge with three users in separate browser contexts, on the isolated test database.

| Step | Checked |
| --- | --- |
| R1 | Three users sign up |
| R2 | Mode selection shows all three modes and their actions. Seasons 2022 to 2025 and 2027 are not playable |
| R3 | A double-clicked create makes exactly one Hybrid room. The code is shown with copy and share. There are ten seats, the host's seat is marked yours, the counts are 1 human, 0 AI and 9 open, and lock is disabled with "Needs at least 2 humans (1 joined)" |
| R4 | Empty, malformed and unknown codes each show the right message |
| R5 | The guest joins with a lowercase code. The host's seat is disabled. The guest lands in the room marked as theirs and sees no code and no host controls |
| R6 | The host sees the guest and their name live over the WebSocket (about 800 ms), the count becomes 2, lock enables and there are still exactly ten seats |
| R7 | A third user opening an invite link sees CSK and DC as taken |
| R8 | The API is killed and restarted. The host shows Reconnecting then Live, with ten seats and the same state |
| R9 | Lock fills 8 AI seats and the human seats are unchanged. The host sees AI personalities and the guest's lobby shows locked. The third user's join is refused as locked |
| R10 | Start moves the host into auctioneer controls and the guest into "Your paddle" |
| R11 | Multiplayer lock is disabled with "Waiting for 9 more humans" and "9 of 10 seats still open". Nine seats are open and nothing mentions AI filling |
| R12 | At a 390×844 viewport the page and every seat card fit without overflow. The room is then cancelled |
| R13 | Solo regression: creating a Solo auction still lands on `/solo/<id>` with the ten-franchise setup |

### Other checks
- **Existing Solo and 3D browser suite** (`npm run test:e2e`): 30 of 30 steps passed.
- **Lint, typecheck and production build:** all exit 0. `/play` is 180 B, `/rooms/join` 3.9 kB and `/rooms/new` 2.71 kB. The shared bundle is unchanged at 103 kB.
- **`npm audit`:** 0 vulnerabilities.
- **Backend:** 369 passed (see section 7).

**Fixed during testing:** an early version of step R6 waited on text that never appears and silently swallowed the timeout. It now asserts that the host sees the guest's name on the DC seat.

## 7. Backend Verification

Backend files changed (`router.py`, `service.py`, `tests/test_rooms.py`), so the full backend checks were run.

| Check | Result |
| --- | --- |
| `pytest` (full suite) | 369 passed, 0 failed (366 from Phase 8A and 3 new lookup tests) |
| `ruff check` | All checks passed |
| `ruff format --check` | 121 files already formatted |
| `compileall` on app and tests | No errors |
| `alembic check` | No new upgrade operations detected, head `0009_simulation_benchmarks` |

No migration was added or changed.

## 8. Desktop and Mobile Verification

I inspected screenshots myself. They are saved in the gitignored `frontend/e2e/artifacts/`.
- **Hybrid host lobby (desktop):** ten seats with the host gold, the room code with copy and share, readiness with the Hybrid seat check and the disabled lock with its reason.
- **Locked Hybrid lobby (desktop):** the host and guest as You and Human, eight AI seats each showing a personality (for example Bowling Specialist or Data-Driven Bidder), and Start auction.
- **Multiplayer lobby (390 px):** a single column with the code panel, readiness and host controls stacked.

**Issues found by inspection and fixed:**
- The room header said "Solo auction" for Hybrid and Multiplayer rooms.
- A long Multiplayer seat badge overflowed its card on mobile.

A per-card overflow check was added so the second issue cannot recur unnoticed.

**Not verified:** a real phone, and the native share sheet. Headless Edge has no share sheet, so the copy fallback path is the one that runs.

## 9. Solo Regression

- The Solo route, creation screen and room are unchanged in behaviour. Solo now shares `SoloLobby` (default `mode="SOLO"`) and the host action helpers moved to `features/solo/actions.tsx`.
- The full Solo and 3D browser suite passed 30 of 30, and step R13 creates a Solo auction from the new build.

## 10. Known Limitations

- **Changing franchise:** the lobby has no in-place franchise change or leave button. The backend supports leaving (`DELETE /participants/{seat}`), but it is not exposed in this phase.
- **Personalities:** they are shown to the host only, because `/ai/seats` is host-only.
- **Finding rooms:** there is no browsable list of open rooms. Joining needs a code.
- **Post-start bidding:** after start, all players use the existing Solo-style auction room. Multi-human bidding works through the same validated endpoints, but the room is not yet tuned for several humans.

## 11. Deferred to Phase 8C

- Live multi-human auction room polish: per-player bid attribution, other humans' paddle states and turn awareness.
- Leaving and switching seats from the lobby.
- Host management of guests before lock.
- Broader multi-browser bidding tests.

## 12. Git

- Feature commit: `f91e0baf4d894c2a1dfbe24d2d790e12cd65e685` (fast-forward `eb6677c..f91e0ba`, no force)
- After the push, local `main`, `origin/main` and GitHub `refs/heads/main` all pointed to `f91e0ba`.
- The diff contains no migration, Supabase or binary files. The only secret-like match is the throwaway browser-test password, the same one `solo.e2e.mjs` already uses against the isolated test database. Screenshots stay local in the gitignored `frontend/e2e/artifacts/`.
- This section was recorded in a follow-up docs commit.
