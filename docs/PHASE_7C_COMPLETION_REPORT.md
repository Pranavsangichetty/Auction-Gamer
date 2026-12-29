# Phase 7C Completion Report: 3D Auction Animations and Live Event Integration

## 1. Summary

The 3D hall now animates from real auction data. Steady poses follow the confirmed auction status in the snapshot. One-off gestures are triggered only by server-confirmed events in the existing de-duplicated feed. Animations never change auction state, authorise bids or delay the 2D controls.

- No backend change was needed and no new dependency was added.
- Everything is procedural code on the Phase 7B characters, with no animation library and no asset files.
- Character identities and the seating layout are unchanged.

## 2. Animations Implemented

### Auctioneer
- **Idle:** a gentle head sway and body sway, when effects are on.
- **Bidding open:** holds the gavel at the ready.
- **Bid accepted:** turns and points toward the franchise that bid, then eases back.
- **Sold:** raises the gavel over 0.45 s and strikes by 0.6 s. The strike is deliberately crisp, not eased. He then nods and holds the gavel down while the status stays SOLD.
- **Unsold:** an open-hand gesture to the hall with a slow head shake. The open hand holds while the status stays UNSOLD.
- Transitions between poses are eased, except with reduced motion where they snap.

### Franchise representatives
- **Idle:** seated breathing and small head movements, each phase-shifted so the 20 people do not move in unison (effects on).
- **Paddle:**
  - the first representative of the franchise that made an accepted bid raises a paddle in the franchise colour, holds it and lowers it over 1.6 s
  - the paddle is visible only during the raise
  - only that franchise animates
- **Leader reaction:** while bidding is open, other representatives turn their heads slightly toward the leading franchise's table.
- **Sold:** both winning representatives lift their hands and sit up. Other franchises look down briefly.
- **Unsold:** everyone stays in or returns to idle.

### Player presentation
- **New player:** a dark curtain sweeps off the screen over 1.2 s to reveal the new player.
- **Screen content:** the screen shows the name, role, country, overseas status, base price, current bid, leader and status, all from existing data. No attributes were invented.
- **Active area:** the stage spotlight brightens while a player is presented or bidding is open.
- **Result banner:** a SOLD banner ("SOLD TO CSK · ₹7.5 Cr") or an UNSOLD banner pops in on the server event, after the gavel strike lands for a sale. It stays while that status is confirmed and goes when the lifecycle moves on.

### Crowd and environment
- **Crowd:** on a sale the audience cheers with staggered hops (effects on).
- **Stage lighting:**
  - warm by default and brighter when live
  - a gold pulse and a gold back wash on a sale
  - cool and dimmed on unsold
- **Leading franchise:** its ring and light gently pulse, and a winning franchise's ring enlarges.
- No sounds, music, footage or broadcast graphics are used.

## 3. Event-to-Animation Mapping

| Authoritative source | Animation |
| --- | --- |
| New `bid.accepted` feed entry (key `bid:<lot>:<bid sequence>`) | Paddle raise for that franchise, auctioneer acknowledges the bidder |
| `participant_type` of the bid | Marks the cue as human or AI (both use the same paddle) |
| Snapshot lot changes to a new `lot_id` while PLAYER_PRESENTED or BIDDING_OPEN | Player presentation sweep |
| New `lot.sold` feed entry (key `result:<lot>:lot.sold`) | Gavel strike, SOLD banner pop, winners react, crowd cheer, gold lighting |
| New `lot.unsold` feed entry | Unsold gesture, UNSOLD banner, cool lighting |
| Snapshot status `BIDDING_OPEN`, `SOLD`, `UNSOLD` or other | Steady auctioneer pose: calling, sold, unsold or idle |
| Snapshot `leading_franchise_code` | Leader emphasis, head turns and the winner shown on the SOLD banner |

**Backend gap analysis:** none. The backend already emits `bid.accepted` with franchise code and participant type, plus `lot.presented`, `bidding.opened`, `lot.sold` and `lot.unsold`. A rejected bid returns an HTTP error and emits no event. This was confirmed in the browser: a deliberately stale bid returned HTTP 409 and produced no cue.

## 4. Synchronisation and Duplicate-Event Handling

`frontend/src/lib/hallCues.ts` (pure and unit tested) turns data into cues:

1. **History is not replayed.** The first pass when the hall opens marks every existing feed key as seen and plays nothing.
2. **Each server key plays at most once.** Replayed WebSocket events are already dropped by sequence in `apply`, history reloads are merged by key in `mergeFeed`, and the cue tracker also remembers seen keys. Duplicates are therefore filtered at three layers.
3. **Entries missed during a disconnect are not played.** Anything older than 8 s on the server clock is treated as history after a reconnect. The snapshot already shows the outcome through the steady pose and banner.
4. **Steady state never depends on events.** Poses, banners and highlights are computed from the current snapshot, so missing intermediate events cannot leave the scene in a wrong animation state.
5. **Sold only after confirmation.** The sold sequence starts only from a `lot.sold` entry or a SOLD status, never from a timer or a leading bid.
6. **Isolated from auction state.** Cues live in an `AnimationBus` timeline that is outside React state and outside auction state. Bidding code never waits on it, and no confidential AI data is used.

## 5. Performance and Reduced Motion

- **Rendering on demand:** the scene still uses `frameloop="demand"`. A ticker requests frames only while a cue is playing or effects are on, so with effects off an idle hall renders nothing.
- **Crowd cost:** the cheer updates about 400 instance matrices only during a sale and costs nothing otherwise.
- **No allocation:** animation drives existing object rotations through refs, with no new meshes per event. The bus is cleared on unmount, and Phase 7B disposal still applies.
- **Effects toggle:**
  - "Effects on" or "Effects off" in the hall toolbar controls idle loops, crowd cheers and light pulses
  - effects default to off on screens narrower than 640 px, and the user can turn them on
- **Reduced motion:**
  - with `prefers-reduced-motion: reduce`, effects are forced off and the toggle is disabled
  - gestures snap to their pose instead of easing, with no sway or shake, and the presentation sweep is skipped
  - camera presets jump, as in Phase 7A
- **Size:** `/solo/[id]` first-load JS went from 12.2 kB to 13.3 kB for the cue tracker. The Three.js chunks are unchanged and still load only when the hall opens.
- **Fallback:** the WebGL fallback to 2D is unchanged and still tested.

## 6. Actual Browser Verification

### Visual inspection
I personally inspected screenshots captured by the browser test in headless Microsoft Edge. They are saved in `frontend/e2e/artifacts/`, which is gitignored.

| Screenshot | Moment | What I saw |
| --- | --- | --- |
| `anim-ai-paddle` | Just after an AI bid cue | A representative at the RR table holds a raised pink paddle. The screen shows ₹3 Cr with CSK leading, and the CSK area has a green leader ring |
| `anim-human-paddle` | Just after your KKR bid cue | Screen at ₹6.75 Cr with SRH leading. KKR's table is at the far back in this view, so the paddle is not distinguishable at screenshot size. The cue log confirms a single KKR paddle cue |
| `anim-result-floor` | After the sale | A "SOLD TO CSK · ₹7.5 Cr" banner across the screen and the CSK area ringed |
| `anim-result-stage` | After the sale, Stage view | The auctioneer at the rostrum holding the gavel below the SOLD banner, with the player and status reading SOLD |
| `anim-mobile` | 390×844 viewport with effects turned on | The full hall renders at phone size |

### Automated browser checks
These are separate from the visual inspection: the `data-hall-*` attributes plus canvas pixel checks, on the real API, WebSocket and server clock.

| Step | Result |
| --- | --- |
| 7C-1 | Opening the hall plays nothing for existing history and effects default to on for desktop |
| 7C-2 | Presenting a player plays exactly one presentation cue |
| 7C-3 | An accepted AI bid cues that franchise's paddle, and the cue franchise matches the feed entry for the same key (GT in both runs) |
| 7C-4 | A deliberately stale bid is rejected with HTTP 409 and no paddle cue follows |
| 7C-5 | A server-confirmed human bid cues exactly one paddle, on KKR, which is your franchise |
| 7C-6 | The lot closed on the server clock as SOLD to CSK. Exactly one sold cue for CSK, matching the leader and the feed's "sold to CSK". The auctioneer pose is `sold` |
| 7C-7 | 28 cues, all with unique keys, and every bid cue matches an accepted bid in the feed |
| 7C-8 | After killing and restarting the API, the page reconnects and is in sync. No cue is replayed (28 before and after) and the pose matches the status |
| 7C-9 | Reduced motion forces effects off and locks the toggle. On a 390 px viewport effects default to off and the toggle turns them on, and the canvas renders |

**Not verified:**
- **Unsold sequence in a browser:** in both runs the AI bid on every lot, so it never occurred. It is covered by unit tests and by the same status-driven code path as sold.
- **Animation smoothness:** no video recording was captured, so motion between frames was not reviewed, only still frames.
- **Real devices:** no real phone or GPU was tested.

## 7. Automated Test Results

| Check | Result |
| --- | --- |
| Backend `pytest` | 347 passed |
| Ruff check and format | Clean |
| Alembic | No changes, head `0009` |
| Frontend unit tests | 42 passed, 0 failed (11 new cue tests) |
| ESLint | Exit 0 |
| Typecheck | Exit 0 |
| Production build | Succeeded |
| Browser tests | 30 of 30 passed in two consecutive runs |
| `npm audit` | 0 vulnerabilities |

The new unit tests in `hallCues.test.ts` cover:
- no animation for history
- AI and human paddle cues on the correct franchise
- no cue for a rejected bid
- duplicate and replayed events, including `apply` dropping an old sequence
- no replay of bids missed during a disconnect
- one presentation per new lot
- sold with the winner and unsold without one
- steady poses from status only
- reduced-motion and mobile effect defaults

**Fixed during testing:**
- **Human bid race:** an earlier version of step 7C-5 failed intermittently. AI franchises sometimes bid first, so the server correctly rejected the human attempt as stale, and the test's success check could be fooled. The step now succeeds only on a server-confirmed human bid in the feed.
- **Step order:** the Phase 7A, 7B and 7C hall steps now run directly after lock and start, before the 2D steps.

## 8. Known Limitations

- **Animation quality:** procedural poses on primitive figures are readable but not motion-captured.
- **Paddles:** only the first representative of each franchise holds a paddle.
- **Unsold:** not seen in a browser run (see section 6).
- **Reconnects:** a bid that arrives during a reconnect window and is older than 8 s will not animate. This is by design, and its outcome still shows through the steady state.
- **Mobile effects:** they default to off by width, not by measured GPU performance.
- **Docker:** Docker Desktop may need restarting before the browser tests, as in Phase 7B.

## 9. Backend Verification

No backend code changed in this phase.

- `pytest`: 347 passed with no failures or errors (one existing Starlette deprecation warning)
- `ruff check`: all checks passed
- `ruff format --check`: 120 files already formatted
- `alembic check`: no new upgrade operations detected
- Alembic head is still `0009_simulation_benchmarks`, with no migration added or changed

## 10. Git

- Feature commit: `1acf64cf631feaa8ed4e4c9f83c1d10c11a02c7f` (fast-forward `ca71486..1acf64c`, no force)
- After the push, local `main`, `origin/main` and GitHub `refs/heads/main` all pointed to `1acf64c`.
- The diff contains no binary or audio files, no backend or migration changes and no Supabase files. Screenshots stay local in the gitignored `frontend/e2e/artifacts/`.
- This section was recorded in a follow-up docs commit.
