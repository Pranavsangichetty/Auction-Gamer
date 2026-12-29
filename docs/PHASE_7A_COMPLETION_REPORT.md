# Phase 7A Completion Report: 3D Auction Environment Foundation

## 1. Summary

Phase 7A adds an optional 3D auction hall to the Solo auction room. The 2D room stays the default and remains authoritative. The hall opens on request, is read-only and closes itself back to 2D if WebGL is missing or rendering fails. The backend, CFAI behaviour and migrations are unchanged.

## 2. Technology and Dependency Decisions

| Package | Version | Why |
| --- | --- | --- |
| `three` | 0.188.0 | WebGL renderer, geometry and materials |
| `@react-three/fiber` | 9.8.2 | Declarative React renderer for Three.js, peer range `react >=19 <19.4` matches React 19.1.0 |
| `@types/three` | 0.188.0 (dev) | TypeScript types |

- Next.js 15.5.31 and React 19.1.0 were not upgraded.
- **Drei was not added.** The only piece needed was orbit controls, which ships with Three itself (`three/examples/jsm/controls/OrbitControls.js`). Text on the screen and tables is drawn onto canvas textures, so no font files or extra packages are required.
- Versions are pinned exactly and `npm audit` reports 0 vulnerabilities.
- All geometry, colours and textures are original and generated in code. No models, images, fonts, logos or broadcast assets were added.

## 3. Scene Architecture

| File | Role |
| --- | --- |
| `frontend/src/lib/hall.ts` | Pure logic: `hallView` (the read-only data boundary), table layout, camera presets, responsive framing, pixel-ratio cap and WebGL detection |
| `frontend/src/features/hall/Hall3D.tsx` | Client wrapper: WebGL check, lazy loading, loading state, error boundary, reduced-motion detection, camera buttons and fallback messages |
| `frontend/src/features/hall/HallScene.tsx` | The React Three Fiber scene, loaded only through `next/dynamic` with `ssr: false` |
| `frontend/src/features/solo/SoloRoom.tsx` | Adds the "Open 3D hall" button and mounts the hall above the unchanged 2D room |

Scene contents:
- **Stage:** a raised semicircular platform with a gold edge.
- **Auctioneer position:** a wooden rostrum with a gold top. The auctioneer figure is left for a later phase.
- **Presentation screen:** shows the auction status, the current player, the current bid and the leading franchise.
- **Ten franchise tables:** placed in an arc facing the stage. Each has a coloured name plate and three placeholder seats. Your table and the leading table are ringed, and the leading table glows.
- **Audience:** four tiers of static instanced placeholder figures (about 160 instances in one draw call).
- **Lighting:** hemisphere, directional and a warm stage spotlight, with fog for depth.

**Integration boundary:** `hallView(snapshot)` passes only the status, player name, current bid, leading franchise and the franchise list. It is computed from the snapshot that the live 2D room already holds. The hall sends no requests and has no bidding controls, and there is no second copy of auction state.

## 4. Camera and Responsive Behaviour

- The hall opens on a cinematic **Hall overview**. **Stage** and **Franchise floor** presets are also available.
- Moving between presets eases toward the target.
- Orbit controls have panning off, a limited distance (5 to 38), a limited vertical angle that keeps the camera above the floor and a limited sideways range (about ±72°). Rotate and zoom speeds are reduced for comfort.
- On narrow screens, with an aspect ratio below 1.2, the camera moves back by up to 1.9 times so the whole arc of tables stays in frame.
- The hall's height is 52vh on phones and 60vh from the small breakpoint up, with a minimum of 260 px.

## 5. 2D Fallback and Loading

- The 2D room is the default. The hall opens only from the "Open 3D hall" button and closes with "Back to 2D only".
- **WebGL check:** if no WebGL context can be created, the hall never mounts and a notice says the 2D room is shown instead.
- **Rendering errors:** an error boundary around the scene closes the hall with a notice. A failed chunk download also lands here.
- **Context loss:** a lost WebGL context closes the hall with a notice.
- **Loading state:** "Loading the 3D auction hall" stays visible until the first frame is actually drawn (`data-hall-state` changes from `loading` to `ready`).
- **Reduced motion:** with `prefers-reduced-motion: reduce`, camera presets jump straight to position instead of animating.
- Auction controls sit outside the hall, so a 3D failure cannot affect bidding or host actions.

## 6. Performance

- Three.js and React Three Fiber are split into separate chunks of about 940 KB uncompressed. They are fetched only when the hall is opened, and the browser test asserts this.
- `/solo/[id]` first-load JS went from 9.63 kB to 12 kB. The `/solo` page and the shared bundle (103 kB) are unchanged.
- The scene uses `frameloop="demand"`, so it renders only when the view changes, the camera moves or controls are used. An idle hall uses no render loop.
- The device pixel ratio is capped at 1.75.
- Shadows are off and the crowd is a single instanced mesh.
- React Three Fiber disposes of geometries and materials on unmount. Canvas textures are disposed of when they are replaced or unmounted, and orbit controls and listeners are removed.

**Browser requirements:** a current Chrome, Edge, Firefox or Safari with WebGL 1 or 2 and hardware acceleration enabled. Browsers without WebGL fall back to 2D.

## 7. Actual Browser Rendering Verification

The browser test (`npm run test:e2e`) drives the installed Microsoft Edge in headless mode against the isolated test database. Five new steps cover the hall:

| Step | Check | Result |
| --- | --- | --- |
| 3D-1 | No 3D script is requested before the hall is opened | Passed |
| 3D-2 | The hall reaches `ready` and the 3D chunk loads on demand. The scene receives the live player and `PLAYER_PRESENTED` status. A screenshot of the canvas has 539 colour buckets at 1102×540, where a blank canvas has one or two. No WebGL errors appear in the console | Passed |
| 3D-3 | The Stage preset is selected. At a 390×844 phone viewport the canvas resizes to 356×439 and still renders (129 colour buckets) | Passed |
| 3D-4 | Closing the hall removes the canvas and the 2D host controls still work | Passed |
| 3D-5 | In a separately signed-in browser with WebGL disabled, opening the hall shows the fallback notice. No canvas mounts and the 2D room stays usable | Passed |

**Full run:** 20 of 20 steps passed, including all 15 Solo steps from Phase 6C.

**Not verified:**
- a human review of how the scene looks (the checks above confirm real pixels are drawn, not their aesthetics)
- a real phone or GPU device (headless Edge renders through its software path)
- the reduced-motion path in a browser (it is covered only by the code path, not by a test)

## 8. Test Results

| Check | Result |
| --- | --- |
| Backend `pytest` | 347 passed |
| Ruff check and format | Clean |
| Alembic | No changes, head `0009` |
| Frontend unit tests | 28 passed, 0 failed (22 Solo and 6 new hall tests) |
| ESLint | Exit 0, no warnings |
| Typecheck | Exit 0 |
| Production build | Succeeded |
| Browser tests | 20 of 20 passed |
| `npm audit` | 0 vulnerabilities |

The new hall unit tests cover the data passed into the scene (current player, bid, leader and status), hiding the player between lots, the ten-table layout, narrow-screen framing, the pixel-ratio cap and WebGL detection when a context is present, missing or throwing.

## 9. Known Limitations

- The scene uses simple geometry only. There are no characters, crowd animations or gavel, paddle or sold animations, as Phase 7A scoped.
- Text on the presentation screen is drawn on a canvas texture with system fonts, so long player names are shortened.
- Camera presets are fixed and there is no keyboard camera control yet. The hall itself is view only, and every action remains in the accessible 2D controls.
- The hall is not shown on the results screen.
- The 3D chunks add about 940 KB uncompressed to the download when the hall is opened.

## 10. Backend Verification

No backend code changed in this phase.

- `pytest`: the full suite of 347 tests exited 0 with no failures
- `ruff check`: all checks passed
- `ruff format --check`: 120 files already formatted
- `alembic check`: no new upgrade operations detected
- Alembic head is still `0009_simulation_benchmarks`, with no migration added or changed

## 11. Git

- Feature commit: `fe5bd47ab2c508a6e01c2a0b0ffcf1526187d24d` (fast-forward `ed0e2ca..fe5bd47`, no force)
- After the push, local `main`, `origin/main` and GitHub `refs/heads/main` all pointed to `fe5bd47`.
- No backend or migration files changed and no Supabase files were added.
- This section was recorded in a follow-up docs commit.
