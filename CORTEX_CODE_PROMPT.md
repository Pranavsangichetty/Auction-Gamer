# Cortex Code — Phase 0: Workspace Audit and Architecture

**Project:** Auction Gamer — IPL 2026 Mini-Auction Simulation  
**Execution boundary:** Phase 0 only. Do not start Phase 1 or implement product features.

## Immediate action: auditfix

Immediate action: **auditfix**. First inspect the existing workspace and establish what is present. The word `auditfix` means audit first and fix only verified defects that are clearly within the Phase 0 approval boundary. It is not authorization for a rewrite, broad refactor or feature implementation.

## Product context and non-negotiable constraints

Auction Gamer is an immersive IPL auction simulation with exactly 10 franchise seats in every auction:
- Solo: 1 human and 9 AI franchises
- Hybrid: 2–9 humans with AI filling the remaining seats
- Multiplayer: 10 humans
- AI automatically fills every unoccupied seat.

Target stack:
- Frontend: Next.js 15, TypeScript, Tailwind CSS, Three.js, React Three Fiber and Framer Motion where appropriate
- Backend: Python FastAPI, PostgreSQL, SQLAlchemy 2, Alembic, WebSockets and a deterministic Python AI strategy engine
- Authentication: FastAPI-owned authentication, secure password hashing, short-lived access JWTs, rotating refresh tokens, revocable sessions and server-side ownership checks
- 3D assets: original Blender assets or assets with documented compatible licenses in GLB/GLTF
- Snowflake Cortex Code is a coding assistant. It is not the live transactional game backend.

Initial rules profile: IPL 2026 **mini-auction**, not mega-auction. Treat all rules as versioned configuration. Do not assume mega-auction retention limits or RTM rights apply.

Permanent writing standard: do not use the Oxford comma in user-facing copy, docs or comments.

## Required audit sequence

1. **Inventory before edits**
   - Identify repository root, package managers, app entry points, runtime versions and all source/config/test/migration directories.
   - Inspect README files, environment examples, lockfiles, CI workflows, Docker files and deployment configuration.
   - Identify generated, vendored, user-owned and untracked files. Do not overwrite user work.
   - Report whether the workspace is empty, partially scaffolded or an existing application.

2. **Architecture audit**
   - Map frontend, API, domain/service, persistence, background work and real-time boundaries.
   - Verify that the backend is the sole authority for auction state, bids, countdowns, purse updates and lot results.
   - Check whether WebSocket messages are notifications of committed state rather than an alternate write path.
   - Recommend a modular monolith for the initial release unless evidence justifies otherwise.
   - Identify idempotency, concurrency, transaction and reconnect gaps.

3. **Authentication recommendation**
   - Recommend a FastAPI-native design. Do not introduce Supabase or a Supabase dependency.
   - Evaluate Argon2id password hashing, access JWT claims and expiry, refresh-token rotation, hashed refresh-token storage, session revocation, CSRF implications for cookie transport, secure cookie flags, rate limits and account enumeration.
   - Recommend access-token transport and refresh-token transport explicitly. State trade-offs and threat assumptions.
   - Require authorization checks on every room, auction, participant and user-owned resource.
   - Do not create credentials, weaken security or store secrets in source control.

4. **Database and migration audit**
   - Inspect SQLAlchemy models and Alembic history if present.
   - **Never modify, rewrite, squash, delete or edit an already-applied Alembic migration.**
   - Any future schema change must be a new forward migration with a reviewable upgrade and downgrade strategy.
   - Check foreign keys, uniqueness, check constraints, indexes, numeric money types and transaction boundaries.
   - Do not run destructive migration commands or reset a database.

5. **Security and dependency audit**
   - Inspect authentication, authorization, input validation, CORS, secrets, logging, upload paths, WebSocket authentication and dependency vulnerabilities.
   - Check pinned versions, lockfile consistency, unsupported packages and license concerns.
   - Do not run network installation or upgrade commands without approval.
   - Never expose secrets in reports. Redact values and identify only variable names/locations.

6. **IPL rules/data boundary**
   - Confirm the project distinguishes official 2026 mini-auction rules from configurable simulation assumptions.
   - Do not add fabricated players, statistics, auction prices, purse values or outcomes.
   - Record provenance requirements: source URL, retrieval timestamp, verification status and dataset version.

7. **Verified issue triage**
   - Classify each finding as `verified defect`, `security risk`, `design recommendation`, `unverified concern` or `not applicable`.
   - Fix only a reproducible, clearly scoped defect that is safe to correct without changing public behavior or data.
   - If a fix requires architectural choice, schema change, migration, broad refactor or behavior change, report it and wait for approval.
   - Preserve all verified functionality. Avoid unauthorized rewrites.

8. **Testing**
   - Discover the actual test commands from project files.
   - Run appropriate existing tests and safe static checks where available.
   - Do not claim a test passed unless the command actually ran and its exit status was observed.
   - Separate not-run, blocked, failed and passed checks. Do not create fake test output.

## Required deliverables

Create or update only Phase 0 audit artifacts, preferably under `docs/audit/` if that directory convention is appropriate:
- `PHASE_0_WORKSPACE_AUDIT.md`
- `PHASE_0_ARCHITECTURE_RECOMMENDATION.md`
- `PHASE_0_SECURITY_AND_AUTH_REVIEW.md`
- `PHASE_0_TEST_BASELINE.md`
- `PHASE_0_CHANGELOG.md`

Each finding must include evidence (file path and symbol/line where possible), impact, recommendation and status. The changelog must list every modified file and the reason. If no edits were justified, say so.

## Stop condition

At the end:
- Summarize the workspace state and highest-priority findings.
- List exact commands executed and actual results.
- List every file created or modified.
- Identify decisions requiring owner approval.
- Explicitly state: **“Phase 0 is complete. No Phase 1 work has started. Waiting for owner approval.”**
- STOP. Do not scaffold authentication, implement features, create migrations or proceed to Phase 1 until the owner gives explicit approval.
