# Phase-Gated Implementation Roadmap

**Control rule:** Complete one phase, produce its evidence and stop. The owner must explicitly approve the next phase. No autonomous phase chaining.

## Phase 0 — Workspace Audit and Architecture
- **Scope/objectives:** inventory workspace; map existing behavior; assess architecture, dependencies, security and migration state; recommend auth architecture.
- **Files/modules:** audit reports under `docs/` (owner-approved location: `docs/PHASE_0_AUDIT_REPORT.md` and `docs/PHASE_0_1_DECISION_REPORT.md`); no feature modules unless already present.
- **Backend:** inspect FastAPI/domain/persistence boundaries; identify transaction and WebSocket design.
- **Frontend:** inspect Next.js routes, state management, visual implementation and accessibility baseline.
- **Database:** inspect models and Alembic history; never edit applied migrations.
- **Testing:** discover and run safe existing baseline tests and static checks.
- **Acceptance:** complete evidence-based audit, exact change log, auth recommendation, actual test results and explicit stop.
- **Risks/dependencies:** unknown workspace state; do not overwrite existing work. Owner approval required for architecture decisions.
- **Gate:** stop and wait for approval.

## Phase 1 — Foundation and Authentication
- **Scope/objectives:** establish modular monolith foundation, configuration, health checks, logging, typed API, authentication and session lifecycle.
- **Files/modules:** backend `core`, `api`, `auth`, `users`, `db`; frontend `app`, `features/auth`, `lib/api`.
- **Backend:** FastAPI app factory, settings validation, Argon2id, access JWT, rotating refresh tokens, session revocation, rate limits and authorization dependencies.
- **Frontend:** login/register/session UX, protected routes and typed API client.
- **Database:** users, auth_sessions and required indexes via new Alembic migration.
- **Testing:** password/hash tests, token expiry/rotation/reuse, session revocation, authorization and frontend auth flows.
- **Acceptance:** no Supabase; secure login/logout/refresh; revoked sessions rejected; ownership checks tested; migration reviewed.
- **Risks/dependencies:** cookie/CSRF deployment decision, email provider and secret management.
- **Gate:** stop for owner approval.

## Phase 2 — IPL 2026 Data and Franchises
- **Scope/objectives:** create canonical franchise/player catalog and provenance-aware import pipeline.
- **Files/modules:** `franchises`, `players`, `data_import`, `data/ipl_2026` templates and manifests.
- **Backend:** staging import, validation, discrepancy report and immutable dataset promotion.
- **Frontend:** franchise identity presentation and player catalog preview with data status.
- **Database:** franchises, players, season stats, data_sources, dataset_versions and auction record tables as required.
- **Testing:** CSV schema, duplicates, missing fields, source provenance, checksum and import rollback.
- **Acceptance:** 10 franchise records verified; no fabricated player rows; approved dataset manifest and provenance for each imported fact.
- **Risks/dependencies:** source terms, official player-level records and unresolved identity conflicts.
- **Gate:** stop for owner approval.

## Phase 3 — Auction Rules Engine
- **Scope/objectives:** implement versioned 2026 mini-auction rules, lot state machine, bid validation and settlement.
- **Files/modules:** `auctions`, `bidding`, `squads`, ruleset fixtures and API schemas.
- **Backend:** atomic bid transaction, idempotency, server clock, purse/slot validation, lot resolution and event outbox.
- **Frontend:** functional 2D auction floor, player card, bid ladder, countdown and purse/squad indicators.
- **Database:** rulesets, auction events/configurations, participants, purses, lots, bids, results, squads and history.
- **Testing:** state transitions, concurrent bids, deadline boundary, purse conservation, illegal roster rejection and replay.
- **Acceptance:** full deterministic auction with 10 seats; all transactions authoritative; no illegal bid or double charge.
- **Risks/dependencies:** exact rule parameters requiring official source confirmation.
- **Gate:** stop for owner approval.

## Phase 4 — Competitive AI Engine
- **Scope/objectives:** implement CFAI valuation, role need, reserves, alternatives, opponent model and six bounded personalities.
- **Files/modules:** `ai/features`, `valuation`, `strategy`, `profiles`, `decision_log`.
- **Backend:** deterministic decision service; AI actions use the same bid command handler as humans.
- **Frontend:** AI profile selection and post-decision rationale view.
- **Database:** AI profiles and decision logs with snapshot hashes.
- **Testing:** walk-away, role gaps, budget reserve, personality bounds, missing-data behavior and determinism.
- **Acceptance:** six distinguishable strategies; zero rule bypass; inspectable reason codes; pass when next bid exceeds ceiling.
- **Risks/dependencies:** quality and coverage of verified historical player data.
- **Gate:** stop for owner approval.

## Phase 5 — AI Simulation Laboratory
- **Scope/objectives:** seeded scenario runner, experiment registry, benchmark suite and statistical reports.
- **Files/modules:** `simulation`, scenario definitions, metric calculators and report outputs.
- **Backend:** worker execution, reproducible seeds, trace capture and holdout evaluation.
- **Frontend:** optional experiment results viewer; not required for core play.
- **Database:** simulation_runs and simulation_metrics.
- **Testing:** all required stress scenarios, repeatability and failure minimization.
- **Acceptance:** 1,000-seed benchmark suite or documented runtime-scaled equivalent; zero hard-invariant violations; confidence intervals and reproducible traces.
- **Risks/dependencies:** compute time, dataset licensing and metric validity.
- **Gate:** stop for owner approval.

## Phase 6 — Solo Auction Mode
- **Scope/objectives:** complete one-human/nine-AI end-to-end playable auction.
- **Files/modules:** solo room orchestration, AI scheduling and auction UX polish.
- **Backend:** room readiness, AI seat fill, worker coordination and reconnect recovery.
- **Frontend:** lobby, franchise selection and 2D live auction.
- **Database:** room/participant tables if not already present.
- **Testing:** full end-to-end auction, disconnect/reconnect, AI timeout and restart recovery.
- **Acceptance:** one human plus nine AI seats; auction completes and results persist.
- **Risks/dependencies:** stable Phase 3/4 behavior and simulation quality.
- **Gate:** stop for owner approval.

## Phase 7 — 3D Auction Environment
- **Scope/objectives:** original Blender assets and immersive R3F auction hall.
- **Files/modules:** `assets`, `scene`, camera/animation/audio controllers and asset manifest.
- **Backend:** publish stable presentation events; no authoritative logic moved to client.
- **Frontend:** 3D scene, paddle/gavel/lot animations, responsive camera and 2D fallback.
- **Database:** no required schema change; optional asset metadata only if justified.
- **Testing:** event-to-animation correctness, WebGL fallback, performance tiers, accessibility and context loss.
- **Acceptance:** complete auction remains playable in 2D; 3D scene follows committed events; assets have documented rights.
- **Risks/dependencies:** asset production, device performance and licensing.
- **Gate:** stop for owner approval.

## Phase 8 — Hybrid Multiplayer + AI Rooms
- **Scope/objectives:** support 1–10 humans with AI filling vacant seats and all-human 10-seat rooms.
- **Files/modules:** room invitations, presence, seat assignment, reconnect and moderation.
- **Backend:** concurrency-safe join/leave/lock, AI fill at lock, authorization and WebSocket fan-out.
- **Frontend:** room lobby, invite/join UX, connection state and seat roster.
- **Database:** multiplayer_rooms and room_participants if not already present; presence lease metadata as needed.
- **Testing:** every human count 1–10, seat races, late joins, disconnect, reconnect and room isolation.
- **Acceptance:** exactly 10 franchise seats in all modes; no duplicate franchise/seat; only authorized users can act.
- **Risks/dependencies:** network instability, matchmaking abuse and session lifecycle.
- **Gate:** stop for owner approval.

## Phase 9 — Squads, Results and Tournament
- **Scope/objectives:** robust squad views, legal XI selection, auction report, replay and optional tournament progression.
- **Files/modules:** `squads`, `results`, `replay`, tournament domain and UI.
- **Backend:** constrained XI evaluator, results API and immutable replay.
- **Frontend:** squad builder, roster analytics, results presentation and tournament bracket/standings if approved.
- **Database:** tournament entities only after scope approval; results and history already exist.
- **Testing:** XI legality, replay consistency, tie-breaks and tournament progression.
- **Acceptance:** accurate final squad/purse, explainable squad metrics and reproducible auction replay.
- **Risks/dependencies:** rules interpretation and metric calibration.
- **Gate:** stop for owner approval.

## Phase 10 — Production and Optimization
- **Scope/objectives:** load/performance testing, deployment hardening, observability, backup/restore and release readiness.
- **Files/modules:** deployment manifests, CI/CD, monitoring, runbooks and capacity tests.
- **Backend:** connection pooling, worker scaling, rate limits, graceful shutdown and database resilience.
- **Frontend:** bundle/asset optimization, CDN strategy and device profiling.
- **Database:** indexes, query plans, backup retention and restore validation; migrations reviewed.
- **Testing:** load, soak, chaos/recovery, security regression and browser/device matrix.
- **Acceptance:** approved SLOs met; restore drill passed; secrets managed; threat model reviewed; release checklist signed off.
- **Risks/dependencies:** hosting, budget, operational ownership and production data rights.
- **Gate:** stop for owner approval.
