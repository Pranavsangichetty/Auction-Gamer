# Phase 7B Completion Report: 3D Auction Hall Characters and Environment

## 1. Summary

The 3D hall from Phase 7A now has the following, all original and generated in code:
- a standing auctioneer
- twenty seated franchise representatives across ten franchise seating areas
- a detailed venue
- a full presentation screen showing live player data

A GLB/GLTF asset pipeline with procedural fallbacks is in place for future models. Nothing is animated. The 2D room, the backend, CFAI behaviour and migrations are unchanged.

**Main limitation:** no licensed realistic human models could be sourced with clear provenance inside this phase. The characters are therefore original procedural figures with realistic adult proportions and business clothing, built from primitives. They are stylised rather than photorealistic. The pipeline is ready to swap in licensed GLB characters without code changes beyond setting a slot URL (see section 3).

## 2. Character and Environment Improvements

### Auctioneer
- About 1.8 m tall, with an adult head-to-body ratio (head about 1/7.5 of height).
- Wears a navy suit, white shirt and amber tie, with dress shoes.
- Stands naturally with arms at the sides on the upper stage, directly behind the rostrum.
- The rostrum was lowered to 1.0 m after screenshot review so the torso, shirt and tie are visible over it.
- Lit by a warm key spotlight and casts shadows.

### Franchise representatives
- Two seated adults per franchise, giving 20 in total, with hands resting forward toward the table.
- Six skin tones and five hair shades are varied deterministically, so each seat keeps the same person.
- Business suits come in navy, charcoal, grey, slate blue, stone and dark blue, each with a tie in the franchise colour.
- Each sits on an office chair. Chairs at the human player's franchise are gold.
- The figures are generic people, not based on any real player, official or celebrity.

### Franchise seating areas (10)
- Each has:
  - a raised platform in the franchise colour
  - a draped table with a dark top, water bottles and documents
  - a front name plate facing the stage
  - a placard on a pole facing the hall, so each area reads from the camera side
- Your franchise has a gold ring and its plates read "YOUR FRANCHISE".
- The leading franchise gets a green ring and a green point light. This is driven only by the read-only `leadingFranchise` value.

### Venue
- **Stage:**
  - a two-step semicircular stage with gold nosings
  - a rear stage block
  - a rostrum with an inlaid front panel, a gold top and a microphone
- **Walls and lighting rig:** a curved panelled back wall with blue LED strips. Above the stage is a lighting truss with six lamp housings.
- **Screens and banners:** a large presentation screen (10.8 m × 6.1 m) with a gold bezel. Two angled side banners carry original "PLAYER AUCTION 2026" artwork.
- **Floor:** a carpet texture with a central red aisle runner.
- **Audience:** six tiers of stepped seating with red seats and about 82% of seats filled by seated spectators in varied colours.
- **Lighting:**
  - hemisphere and ambient fill
  - a shadow-casting key light (1024 px soft shadow map)
  - a warm stage spot
  - blue and violet rim lights
  - a warm front fill

**Camera:** presets and controls are unchanged from Phase 7A.

### Presentation screen
The screen is drawn from the existing read-only `hallView` and shows:
- player name
- role
- country with Overseas or Indian
- base price
- current bid
- leading franchise (in its colour)
- auction status
- a "Simulated auction" note

Amounts use the shared `formatInrShort`. Text that is not an amount, such as "No bids yet", uses a smaller font so it fits. `hallView` was extended with role, country, overseas and base price. No new frontend auction state was added.

## 3. Asset Inventory and Licensing

| Item | Source | Licence | Shipped size |
| --- | --- | --- | --- |
| Auctioneer | Original procedural code (`features/hall/characters.tsx`) | Project original | 0 bytes of assets |
| Representatives (20) | Original procedural code (`features/hall/characters.tsx`) | Project original | 0 bytes of assets |
| Stage, walls, truss, tables, chairs and audience | Original procedural code (`features/hall/HallScene.tsx`) | Project original | 0 bytes of assets |
| Screen, banners, name plates and carpet textures | Drawn at runtime on canvases | Project original | 0 bytes of assets |

- **No binary assets were added:** no GLB, image or font files. The only new files under `public/models/` are `ASSETS.md` and empty `.gitkeep` placeholders.
- No IPL logos, team crests, broadcast graphics, footage or real likenesses are used.
- Franchise codes and colours appear only as plain text and flat colours, as in earlier phases.

**Pipeline:**
- **Folders:** `frontend/public/models/{characters,environment,props}/`, with the provenance register and rules in `frontend/public/models/ASSETS.md`.
- **Registry:** `frontend/src/lib/hallAssets.ts` lists the slots (`auctioneer` and `representative`), each with a URL (currently null) and a target height that keeps any replacement at correct scale.
- **Loading:** `ModelSlot` loads `.glb` or `.gltf` with Three's own `GLTFLoader` (no new dependency). It scales the model to the slot height and enables shadows. It disposes of geometry, materials and textures on unmount.
- **Fallback:** the procedural figure shows while a model loads and stays if loading fails.
- **Safety:** only same-origin `/models/...glb|gltf` paths are accepted. A test-only override (`window.__AG_HALL_ASSETS`) is ignored in production builds.

## 4. Asset Optimisation

- No asset downloads. Every texture is generated at runtime, between 256 × 256 px (tiled carpet) and 1536 × 864 px (screen), and disposed of when replaced or unmounted.
- **Instancing:** the audience is four instanced meshes (seats, bodies and heads), so about 400 spectators cost only a few draw calls.
- **Polygon budget:** character segment counts are kept low (6 to 24). Each figure is about 25 small meshes.
- **Rendering:** the scene renders on demand, so it costs nothing when idle. The pixel ratio cap of 1.75 from Phase 7A is kept.
- **Future models:** `ASSETS.md` asks for Draco or meshopt compression, textures of 1024 px or smaller, under 15k triangles per character and under 1 MB per file.

## 5. Visual Verification and Screenshots

**Actual visual inspection (by me, from browser screenshots):** the browser test saves screenshots of the hall to `frontend/e2e/artifacts/` (gitignored, not committed). I opened and reviewed them after two runs.

| View | Size | What I observed |
| --- | --- | --- |
| Hall overview | Desktop 1102×540 canvas | All ten coloured seating areas in an arc. Representatives are seated at their tables. The stage, rostrum and auctioneer are central. The screen shows "CAMERON GREEN", "Batter", "Australia · Overseas", "₹2 Cr", "No bids yet", "Leading: None" and "PLAYER PRESENTED". Side banners and tiered audience are on both sides |
| Stage | Desktop | Close view of the screen and the auctioneer behind the rostrum. After the fix the jacket, shirt and tie are visible above the rostrum |
| Franchise floor | Desktop | Representatives in varied suits with ties in team colours on chairs. Plates and placards are readable (PBKS, RCB, MI, CSK, KKR, DC). Shadows fall under tables and chairs. The audience tiers give depth |
| Hall overview | Mobile 390×844 viewport (356×439 canvas) | The whole hall stays in frame, from the screen to the tables and the audience in front. Text on the screen is small but legible |

**Problems found by inspection and fixed:**
1. The rostrum hid most of the auctioneer, so it was lowered from 1.16 m to 1.0 m.
2. "No bids yet" was cut off on the screen, so non-numeric values now use a smaller font.
3. All representatives wore near-black suits that merged with the tables, so a six-shade suit palette was added.

**Not inspected:**
- a close-up of faces: a mouse-wheel zoom screenshot showed no zoom change in headless Edge and was dropped rather than misreported
- a real phone or GPU (headless Edge renders through its software path)
- the leading-franchise highlight in a screenshot, because the captured lot had no bids yet (it is covered by the data and unit tests only)

## 6. Automated Rendering Tests

This is separate from the visual inspection above. `npm run test:e2e` (headless Microsoft Edge on the isolated test database) passed 21 of 21 steps:
- all 15 Solo steps from Phase 6C
- the Phase 7A 3D steps
- one new fallback step

The 3D checks are:
- **3D-1:** no 3D code loads before the hall is opened.
- **3D-2:**
  - the hall renders 759 colour buckets at desktop size
  - the scene receives the player, status, role, country and base price
  - the scene inventory reports 1 auctioneer, 10 seating areas and 20 representatives, each within 0.58 m of its own franchise table
  - both asset slots report `procedural`
- **3D-3:** all three camera presets work, and at a 390×844 viewport the canvas renders 468 colour buckets.
- **3D-4:** closing the hall unmounts the canvas and 2D host controls still work.
- **3D-4b (new):** pointing the auctioneer slot at a missing GLB reports `fallback`, the procedural auctioneer is still present and the canvas still renders.
- **3D-5:** with WebGL disabled the fallback notice appears and the 2D room stays usable.

The screenshot steps wait 2.5 s for the eased camera to settle before capturing. These waits only affect the saved images, not any pass condition.

## 7. Performance Observations

- The scene chunk grew to about 81 KB uncompressed. The Three.js chunks (about 940 KB) are unchanged, and all of them still load only when the hall is opened.
- `/solo/[id]` first-load JS went from 12 kB to 12.2 kB. Other pages and the shared 103 kB bundle are unchanged.
- In headless Edge with software rendering, the hall became ready within about 3 s of opening, including chunk download in dev mode. This was not measured on real hardware.
- Shadows use a single 1024 px map from one light, and the other lights do not cast shadows.

## 8. Test Results

| Check | Result |
| --- | --- |
| Backend `pytest` | 347 passed |
| Ruff check and format | Clean |
| Alembic | No changes, head `0009` |
| Frontend unit tests | 31 passed, 0 failed (3 new asset registry tests and extended hall view tests) |
| ESLint | Exit 0 |
| Typecheck | Exit 0 |
| Production build | Succeeded |
| Browser tests | 21 of 21 passed |
| `npm audit` | 0 vulnerabilities |

## 9. Known Limitations

- **Character quality:** the characters are stylised procedural figures, not photorealistic humans. No licensed GLB characters were sourced, but the slot pipeline is ready for them.
- **No animation:** no faces or hands in detail and no idle motion, as Phase 7B scoped. Animation belongs to Phase 7C.
- **Mobile text:** text on the screen is small at phone size.
- **Leading highlight:** it was not captured in a screenshot.
- **Representative slot:** one shared model URL serves every representative. Per-franchise models would need more slots.
- **Docker:** Docker Desktop had stopped during this phase and was restarted before the browser tests.

## 10. Backend Verification

No backend code changed in this phase.

- `pytest`: 347 passed with no failures or errors (one existing Starlette deprecation warning)
- `ruff check`: all checks passed
- `ruff format --check`: 120 files already formatted
- `alembic check`: no new upgrade operations detected
- Alembic head is still `0009_simulation_benchmarks`, with no migration added or changed

## 11. Git

- Feature commit: `89d84a1b9228059428c6678aebaa1ef03af097d7` (fast-forward `c26b16a..89d84a1`, no force)
- After the push, local `main`, `origin/main` and GitHub `refs/heads/main` all pointed to `89d84a1`.
- The diff contains no binary files, no backend or migration changes and no Supabase files. Screenshots stay local in the gitignored `frontend/e2e/artifacts/`.
- This section was recorded in a follow-up docs commit.
