# Phase 9B Completion Report: Results Dashboard and Squad Viewer

## 1. Summary

A completed auction now has a full results screen at `/auctions/{id}/results`. It is built only on the Phase 9A endpoint `GET /api/v1/auctions/{id}/final-results` and shows:
- the auction summary
- all ten franchises
- a squad viewer with purse, counts, role distribution, the bought and retained players and squad validation
- searchable player outcomes in four categories

Solo, Hybrid and Multiplayer use the same screen. There are no backend changes, and the live room and its `/results` endpoint are unchanged apart from one new link to the dashboard.

## 2. Repository Verification

- Before starting, local `main` and `origin/main` were both at `6f92ba9` (the Phase 9A docs follow-up) with a clean working tree, as expected.
- I read `docs/PHASE_9A_COMPLETION_REPORT.md` and the project lessons.
- I inspected:
  - `app/auctions/final_results.py` and its tests
  - the room routes (`/solo/[id]` and `/rooms/[id]`), which both render `SoloRoom`
  - the existing `Results` panel that reads `/results`
  - `apiFetch` with its single-flight refresh, `useApi` and `RequireAuth`
  - the UI kit (`Panel`, `Alert`, `Badge`, `StatTile`, `EmptyState` and `FranchiseBadge`)
  - the browser test harness

## 3. Features

### Results dashboard
- **Header:** season, room mode, auction name, completion time and ruleset.
- **Badges:** Completed, all squads valid or some invalid and Simulation rules.
- **Notice:** the results come from a simulated game, followed by the readable list of simulation assumptions the server reports.
- **Integrity warning:** a warning appears only if the server's `integrity` block reports a mismatch.
- **Stat tiles:** sold, unsold, withdrawn, never presented, presented out of the pool size and total spend.

### Franchise strip
- Ten selectable tiles, with the viewer's franchise first.
- Each tile shows:
  - the controller ("You", "AI" or the human's display name)
  - amount spent
  - squad and overseas counts
  - a bar for the share of the purse spent
  - a valid or invalid dot

### Squad viewer
- **Opens on:** the viewer's own franchise.
- **Header:** franchise name, controller and a "Your franchise" badge.
- **Purse tiles:** auction purse, spent, remaining, squad size (retained and bought) and overseas.
- **Player tables:** one for players bought at this auction and one for players retained before it, each with role, country and price.
  - Retained contract amounts appear only where the server has them; otherwise the table says "Not published".
  - A missing role reads "Role not recorded" and a missing country reads "Not recorded". Nothing is invented.
- **Role distribution:** in a fixed order, keeping the server's `UNKNOWN` as "Role not recorded".

### Squad validation
- Checks are shown in separate groups: Failed, Passed and "Rule unavailable for this season".
- Each check shows its detail and its rule provenance (Official, Derived from official data, Simulation assumption and so on).
- Advisory notes are a separate list.
- Unavailable rules are never shown as passed or failed.

### Player outcomes
- **Tabs:** Sold, Unsold, Withdrawn and Never presented, each with its count.
- **Sold tab:** sorted by price, with the buying franchise and the price.
- **Search:** by name, and the list shows at most 200 rows with a hint to narrow it.
- **Re-auctioned players:** they appear once, using the backend's final row, and the list also de-duplicates by player id. A round number appears when a player's final row is from a later round.

### States
| State | What the user sees |
| --- | --- |
| Loading | "Loading final results" |
| `409 RESULTS_NOT_FINAL` | "Results are not final yet" with a link back to the auction room |
| `409 AUCTION_CANCELLED` | "Auction cancelled" with a link back to the auction room. No dashboard |
| 404 or 403 | "Auction not found" in both cases, so membership is not revealed |
| 401 after the client's own refresh retry | "Session expired" with a sign-in link back to this page |
| Empty or malformed data | "No results available" |
| Other errors | The server message and a Try again button |

### Navigation
- The completed room shows a "View full results and squads" button. It is not shown for cancelled rooms.
- The dashboard links back to the room (`/solo/{id}` or `/rooms/{id}` by mode) and to `/play`.

## 4. Routes and Components

| File | Change |
| --- | --- |
| `frontend/src/app/auctions/[id]/results/page.tsx` | **New route.** It checks the id is a UUID and is wrapped in `RequireAuth` like the room routes |
| `frontend/src/features/results/ResultsDashboard.tsx` | **New** dashboard, franchise strip, squad viewer, validation and player outcomes |
| `frontend/src/lib/results.ts` | **New** types for the backend contract plus pure view logic |
| `frontend/src/lib/results.test.ts` | **New** unit tests |
| `frontend/src/features/solo/SoloRoom.tsx` | Adds only the "View full results and squads" link for completed auctions |
| `frontend/e2e/results.e2e.mjs` | **New** browser suite |
| `frontend/package.json` | Adds the new unit test file and the `test:e2e:results` script. No dependency added |

## 5. Backend Endpoint and Fields Used

`GET /api/v1/auctions/{id}/final-results`, typed field for field from `backend/app/auctions/final_results.py`:
- **`summary`:** `auction_id`, `name`, `season_year`, `room_mode`, `rule_mode`, `ruleset_code`, `ruleset_version`, `simulation_assumptions`, `status`, `completed_at`, `players_in_pool`, `players_presented`, `players_sold`, `players_unsold`, `players_withdrawn`, `players_not_presented`, `total_expenditure_paise` and `all_squads_valid`. `ruleset_verification`, `assumption_preset` and `unverified_rules` are typed but not displayed.
- **`integrity`:** all three flags.
- **`franchises[]`:** every field, including `controller`, `validation.checks[].rule_status` and `validation.observations`.
- **`players[]`:** every field.

`GET /api/v1/auctions/{id}/state` is used only for `you.franchise_code`, to highlight and preselect the viewer's franchise. It is requested only after the final results load.

No backend file changed, so the backend suite was not rerun; its last result was 388 passed in Phase 9A.

## 6. Tests and Results

### Unit tests (`npm test`): 74 passed, 0 failed
That is 54 existing and 20 new in `results.test.ts`, covering:
- every page state (loading, ready, not final, cancelled, not found for 403 and 404, signed out, other errors, empty and malformed)
- outcome counts and separation
- sold ordering with buyers
- a re-auctioned player listed once
- search
- passed, failed and unavailable grouping
- rule labels with a fallback
- franchise ordering with and without a viewer
- role ordering that keeps `UNKNOWN`
- a safe purse share for a zero purse
- the back-to-room path by mode

### Lint, typecheck and build
All exit 0. `/auctions/[id]/results` is 117 kB first load, `/solo/[id]` and `/rooms/[id]` are unchanged at 128 kB. The shared bundle is unchanged at 103 kB.

### New browser suite (`npm run test:e2e:results`)
Real API on the isolated test database and headless Edge:

| Step | Verified |
| --- | --- |
| X1 | The host signs up |
| X2 | A Solo auction is created, locked, started, one player is sold, one is withdrawn and the auction completes through the real API |
| X3 | The completed room's link opens the dashboard, which preselects the host's MI with "Your franchise" |
| X4 | Every summary tile equals the API response, there are ten franchise tiles and the simulated-game notice is shown |
| X5 | Selecting the buying franchise shows its name, bought count, the bought player and validation. The number of passed, failed and unavailable checks equals the API's |
| X6 | The Sold rows equal `players_sold`, the Withdrawn tab caps at 200 with the hint and search finds a player |
| X7 | A live auction shows "Results are not final yet" and after cancelling it shows "Auction cancelled" with no dashboard |
| X8 | A separate non-member account gets "Auction not found" and the auction name never appears |
| X9 | At 390 px the dashboard has no horizontal overflow |

To avoid playing about 370 lots, X2 marks the still-queued lots `WITHDRAWN` directly on the TEST database. This is the same shortcut the backend completion tests use.

**Result:** in its final form the suite passed 9 of 9 steps on three consecutive runs. The non-member page settled in 3.1 to 4.1 seconds.

**Earlier failures (not hidden):**
- X2 once hit a `409 STALE_STATE`, because AI seats bid live on this server. It now re-reads the lot and retries its human bid.
- X4 once misread a tile because of blank lines in the page text. The dashboard values were correct.
- X8 failed in four runs. The non-member's page, signed up at the start and then left idle, stayed on "Checking your credentials" and sent no refresh request. Bringing the page to the front did not reliably fix it. Signing the non-member up inside X8 did, with three passes in a row.

### Regression browser suites
Run once after the dashboard was finished, all exit 0:
- Solo and 3D (`npm run test:e2e`): 30 of 30
- Lobby (`npm run test:e2e:rooms`): 13 of 13
- Live multi-user (`npm run test:e2e:live`): 12 of 12

## 7. Visual Inspection

I inspected the screenshots myself. They are in the gitignored `frontend/e2e/artifacts/`.

| Screenshot | What I saw |
| --- | --- |
| `results-dashboard.png` | Header, badges, simulation notice, six tiles and the ten-franchise strip |
| `results-squad-viewer.png` | DC selected: purse tiles, the bought player (Devon Conway, overseas, ₹2.2 Cr) and 17 retained players with "Role not recorded" where the data has no role. Also shows six passed checks, role composition under "Rule unavailable for this season" and an advisory note about 4 players without a role |
| `results-cancelled.png` | Only the "Auction cancelled" notice and the room link |
| `results-mobile.png` | 390 px: tiles in two columns, franchise tiles in two columns, scrollable tables and no overflow |

The screenshots led to two fixes:
- Raw rule keys such as "bid increment ladder" appeared in the assumptions notice, so they now have readable labels.
- The viewer opened on CSK instead of the viewer's MI on a fresh load, so it now opens on the viewer's franchise until another is picked.

## 8. Known Limitations

- **Test sign-in stall:** in some runs an idle background test page stayed on "Checking your credentials" and never sent its session refresh. This matches the stall noted in Phase 8C. The test now signs the non-member up within X8 instead of at the start; no assertion was weakened.
- **Tests:** frontend unit tests cover the pure logic in `lib/results.ts`. There is no component test runner in the project, so rendering is covered by the browser suite.
- **Player list size:** the outcomes list shows at most 200 rows per tab, and search narrows it.
- **Room link:** the "not final" and "cancelled" states link to `/rooms/{id}`, which renders the same room for Solo, because the mode is unknown without results.
- **Not yet built:** exporting or sharing results.

## 9. Deferred Work

- Phase 9C tournament work, not started.
- Optional result export or share.

## 10. Git

- Feature commit: `f3202ab097eaf93328107067aae8f082eef96db8` (fast-forward `6f92ba9..f3202ab`, no force).
- After the push, local `main`, `origin/main` and GitHub `refs/heads/main` all pointed to `f3202ab` and the working tree was clean.
- The commit has nine files, all frontend, docs or manifest. It contains no backend, migration, Supabase or binary files and no new dependency.
- The only secret-like value is the throwaway browser-test password the existing suites already use against the isolated test database.
- Screenshots stay local in the gitignored `frontend/e2e/artifacts/`.
- `FILE_MANIFEST.md` was regenerated from the staged blobs, and lint, typecheck and unit tests were rerun after it (74 of 74).
- This section was recorded in a follow-up docs commit.
