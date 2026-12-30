# Phase 8C Completion Report: Live Multiplayer Auction and Real-Time Reliability

## 1. Summary

Solo, Hybrid and Multiplayer auctions now run in one shared live room where several humans bid against each other, and in Hybrid against the AI. The backend stays authoritative for every action.

Most of the engine already supported this, so it was verified rather than rebuilt:
- **Bidding:** the bid endpoint derives the bidder's seat from the signed-in user.
- **Events:** every event reaches all members over the WebSocket with sequence checks, deduplication and resync.
- **AI seats:** CFAI already acts only for AI seats.

The work in this phase:
- made the shared room understandable for several humans
- fixed two real bugs found by the new multi-user tests
- added backend tests and a multi-user browser suite

## 2. Repository Verification

- Before starting, local `main` and `origin/main` were both at `76ed1fc` (Phase 8B) with a clean working tree, as expected.
- I read `docs/PHASE_8B_COMPLETION_REPORT.md` and inspected:
  - the room UI (`SoloRoom.tsx`) and `useAuctionLive`
  - the bid endpoint and `service.submit_bid`
  - the snapshot, events, results and ws-ticket routes
  - the CFAI coordinator tests and the existing browser suites

## 3. Multiplayer, Hybrid and Bidding Behaviour

### Human bidding (unchanged server path, verified)
- Every human bids through `POST /auctions/{id}/lots/{lot}/bids` with the server's `next_bid_paise` and `version`.
- The server resolves the bidder's seat from the session, and the request schema has no field for naming another franchise. A body that tries returns 422 and a non-member gets 403 or 404.
- Concurrent bids on the same lot version accept exactly one; the others return 409 as stale.
- Bids are refused while paused and after the auction ends.
- The UI keeps one bid in flight, disables bidding while offline or paused, and shows server rejections in plain language through the existing `explainRejection`.

### Hybrid
- CFAI evaluates and bids only for AI seats. An AI bid placed after a human bid is priced above that human bid.
- No CFAI decision is ever recorded for a human seat.
- AI keeps bidding when a human disconnects, because the server clock and the coordinator run regardless of client connections.

### Multiplayer
- With ten human seats, the CFAI coordinator makes no decisions and no AI bids.
- Seats stay human-controlled.

### Solo
- Unchanged. The Solo browser suite still passes 30 of 30 steps.

## 4. Shared Room UI Changes (`frontend/src/features/solo/SoloRoom.tsx`)

- **Room mode badge:** Solo, Hybrid or Multiplayer appears next to the status.
- **Controlled by column:** the franchise purses table shows "You", the other human's display name or "AI" for every franchise. It still shows purse, spent, squad and overseas.
- **Bid history attribution fixed:**
  - before: every human bid was labelled "Your bid"
  - now: "Your bid", "Human bid" (with the franchise badge) or "AI bid"
- **Outbid notice:** when the server state shows another franchise taking your lead, you see "XX placed a higher bid. You are no longer leading."
- **Connection messages:**
  - "Connection lost. Reconnecting…" while offline
  - "You are back in the auction. The latest state and bid history are restored." for six seconds after reconnecting
- **Mobile layout:**
  - the room's grid columns now have `min-w-0`, so the purses table scrolls inside its panel instead of widening the page (it overflowed a 390 px screen by 124 px)
  - the purses table now spans the full width at the bottom, so on a phone the order is lot, paddle, history, then purses

## 5. Bugs Found and Fixed

1. **Results lost after a refresh or reconnect.**
   - *Symptom:* history reloading restored stored bids but not SOLD or UNSOLD results, so a refreshed client lost "sold to …" entries.
   - *Fix:* `GET /auctions/{id}/results` now also returns `decided_at`, the result's existing creation time. This is the only backend change in this phase: it adds one field and no new endpoint or permission.
   - *How it works:* `useAuctionLive` merges results through the new `withResults` and `storedResultItem`. They use the same `result:<lot>:lot.sold|lot.unsold|lot.withdrawn` keys as live events, so nothing duplicates. This is unit tested and checked in browser step L8.
2. **Mobile overflow** of the live room (see section 4).

## 6. WebSocket Synchronisation

No socket code changed and no polling was added. The existing behaviour was verified with three live clients:
- **Delivery:** accepted human and AI bids reach every other participant through `bid.accepted`. In the browser test, each human bid appeared on the other two pages with the same feed key.
- **Ordering:** the client applies events in sequence. A gap or a partial event triggers a resync and a duplicate sequence is ignored, as built in Phase 6.
- **Lot changes:** presentation, SOLD and UNSOLD, pause and resume, and cancellation all arrived at every client. All three clients showed the identical result line, for example "Devon Conway sold to KKR ₹7.25 Cr".
- **Snapshot catch-up:** each reconnect starts from a server snapshot, then reloads bids and results.
- **Animations:** they are still derived only from new feed keys (Phase 7C), so they never delay bidding or state changes.

**Not implemented: presence.** Other participants' connection status is not shown, because the backend does not publish presence events. Adding it would need connection tracking across API processes, which goes beyond a minimal change. Each user sees their own connection state.

## 7. Disconnection and Reconnection

- **Seat ownership:** after lock, seats cannot be taken or released. Join returns `AUCTION_LOCKED` and removing a seat returns 409. No `participant.left` event is emitted.
- **No AI takeover:** a disconnected human keeps their franchise, purse and squad. A seat is never converted to AI.
- **Reconnecting:** the client gets a fresh single-use WebSocket ticket through the existing authenticated flow. It then restores the snapshot, the user's own identity ("You are DC" and "You" in the table) and the bid and result history without duplicates.
- **No stale bids:** bidding is disabled while disconnected. Every bid is a fresh authenticated REST request validated against the current lot version, so a stale connection cannot place a bid.

## 8. 3D Integration

- No hall code changed.
- With three humans connected, a guest's hall raised DC's paddle for the other guest's accepted bid, with `human: true` on the cue.
- A deliberately stale bid (HTTP 409) produced no paddle cue on the other client.
- After the sale, the other client's hall showed the same status as the feed, and its sold cue named the same winning franchise.
- The reconnect replayed no animations: the cue count was unchanged.
- The 2D room stays fully usable alongside the hall.

## 9. Security and Authorization

- No permission was added or loosened.
- The only backend change is the `decided_at` field on the members-only results endpoint.
- Host-only actions (present, complete, cancel, pause and resume) return 403 to guests, as covered by tests.
- WebSocket access still requires a single-use ticket bound to the user, the session and the auction, so events cannot leak across auctions.
- No tokens are logged.
- The browser tests read refresh responses only inside their own pages.

## 10. Test Results

### New backend tests: `backend/tests/test_live_rooms.py`, 8 passed

| Test | Covers |
| --- | --- |
| `test_two_humans_bid_and_every_member_sees_the_same_lead` | Two humans bid and both members see the same leader, amount and version, each identified as themself |
| `test_a_human_cannot_bid_for_another_franchise` | A body naming another seat returns 422 and a non-member returns 403 or 404. No bids are recorded |
| `test_concurrent_human_bids_on_one_version_accept_exactly_one` | Five concurrent humans, one accepted and four 409 |
| `test_multiplayer_never_produces_ai_decisions_or_bids` | No CFAI decisions or bids and ten human seats |
| `test_hybrid_ai_answers_the_latest_human_bid_for_ai_seats_only` | AI bids follow the human bid, only from AI seats, with no decisions for humans |
| `test_pause_blocks_bids_for_everyone_and_resume_restores_them` | Pause is host-only, a paused bid returns 409 and a bid after resume is accepted |
| `test_guests_cannot_run_the_auction_and_an_ended_auction_takes_no_bids` | Guests get 403 for present, complete and cancel. A bid after cancel returns 409 |
| `test_human_seats_cannot_be_taken_or_released_after_lock` | Seats are reserved, with no seat change and no `participant.left` event |

### Full backend suite
377 passed, 0 failed (369 from Phase 8B and 8 new). See section 11.

### Frontend unit tests: 54 passed, 0 failed
These include 2 new result-history tests.

### Lint, typecheck and build
All exit 0. `/solo/[id]` and `/rooms/[id]` are 128 kB first load and the shared bundle is unchanged at 103 kB.

### `npm audit`
0 vulnerabilities.

### New live browser test: `npm run test:e2e:live`, 12 of 12 passed
Three humans in separate authenticated Edge contexts, against the real API, WebSocket and server clock.

| Step | Verified |
| --- | --- |
| L1 | Three humans create and fill a Hybrid room from separate browsers |
| L2 | Start reaches all three. Each sees their own franchise as "You" and the others by name, 7 AI franchises and no host controls for guests |
| L3 | Guest1's bid appears on the host and guest2 with the same key, attributed to DC as "Human bid". Guest2's 3D hall raises DC's paddle |
| L4 | Guest2's bid reaches the others and guest1 sees the outbid notice |
| L5 | AI bids appear, never for CSK, DC or GT |
| L6 | A stale bid is refused and animates nothing on another client |
| L7 | All three clients show the identical sale line and the 3D hall agrees on the winner |
| L8 | A refresh restores identity and all bids and results with no duplicates |
| L9 | An API outage shows Reconnecting with bidding disabled. All three return to Live with "You are back in the auction", the same seat and no replayed animations |
| L10 | Pause and resume reach both guests and bidding is blocked while paused. The mobile 390 px room has no horizontal overflow |
| L11 | Ten humans in Multiplayer (three browsers plus seven API-seated users): no AI franchises, two human bids reach the host and no AI bid appears |
| L12 | Cancelling reaches all three and a bid afterwards returns 409 |

The final configuration was run twice in a row, passing 12 of 12 both times.

### Regression browser suites
- Solo and 3D (`npm run test:e2e`): 30 of 30 passed, including the Phase 7C animation steps.
- Lobby (`npm run test:e2e:rooms`): 13 of 13 passed.

### Test investigation (not hidden)
In some runs, L11 timed out on "Checking your credentials". Passive request logging showed the page had not yet issued its session refresh at all. The cause was the Next.js dev server recompiling the route while guest2's 3D hall ran a continuous software-rendered loop on the same machine.

I first tried a client request timeout, but it was not shown to fix anything, so I reverted it.

The test now:
- closes guest2's hall once its checks are done
- allows the dev-server page compile the same ceiling as the server-clock steps
- logs how long the page took (2 to 4 seconds in the final runs)

No assertion was weakened.

## 11. Backend Verification

| Check | Result |
| --- | --- |
| `pytest` (full suite) | 377 passed, 0 failed (one existing Starlette deprecation warning) |
| `ruff check` | All checks passed |
| `ruff format --check` | 122 files already formatted |
| `compileall` on app and tests | No errors |
| `alembic check` | No new upgrade operations detected, head `0009_simulation_benchmarks` |

No migration was added or changed.

## 12. Screenshots Reviewed

I inspected screenshots myself. They are saved in the gitignored `frontend/e2e/artifacts/`.

| Screenshot | What I saw |
| --- | --- |
| `live-hybrid-human-and-ai.png` | Host room: Hybrid badge, "You" on CSK, guests named on DC and GT, AI on seven franchises and the history mixing "AI bid" and "Human bid" |
| `live-human-bid-accepted.png` | Guest1 (DC): "LSG placed a higher bid. You are no longer leading." with GT's human bid in the history |
| `live-multiplayer-room.png` | All ten franchises controlled by named humans and only two human bids in the history |
| `live-3d-hall-dc-bid.png` | Guest2's 3D hall with the live player, current bid and KKR leading, above the working 2D room |
| `live-mobile-room.png` | 390 px: "You are back in the auction", then lot, paddle, history and purses in that order, with no page overflow |

## 13. Known Limitations

- **Presence:** there are no presence indicators for other humans' connections (see section 6).
- **Pass:** passing on a player is still per tab, because the server has no pass action.
- **Human bidding limits:** humans bid only at the server's next legal amount, with no custom jump bids, as in Solo.
- **Automatic advancement:** the auction still advances manually by the host, as before. No scheduler was added.
- **Real devices:** browser verification used headless Edge on one machine. Real phones and separate networks were not tested.

## 14. Deferred Work

- Presence indicators, which would need a backend presence channel.
- A host tool to hand over hosting if the host leaves.

## 15. Git

- Feature commit: `fb9a81db18ab608183a33149051c37e599c8ce38` (fast-forward `76ed1fc..fb9a81d`, no force)
- After the push, local `main`, `origin/main` and GitHub `refs/heads/main` all pointed to `fb9a81d`.
- The diff contains no migration, Supabase or binary files. The only secret-like match is the throwaway browser-test password, the same one the existing suites use against the isolated test database. Screenshots stay local in the gitignored `frontend/e2e/artifacts/`.
- This section was recorded in a follow-up docs commit.
