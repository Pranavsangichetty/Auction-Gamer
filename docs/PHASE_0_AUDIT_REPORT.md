# Auction Gamer — Phase 0 Audit Report

- **Audit date:** 2026-12-28
- **Immediate action:** AUDITFIX (audit first, fix only verified in-scope defects)
- **Authentication preference:** RECOMMEND
- **Workspace root opened in IDE:** `c:\Users\sangi\Downloads\Auction-Gamer-Cortex-Starter`
- **Actual project root:** `c:\Users\sangi\Downloads\Auction-Gamer-Cortex-Starter\Auction-Gamer-Cortex-Starter` (nested one level)
- **Final status:** **PASS WITH BLOCKERS** (see section 18)

Finding classes follow `CORTEX_CODE_PROMPT.md`: `verified defect`, `security risk`, `design recommendation`, `unverified concern` and `not applicable`.

---

## 1. Executive summary

The workspace is an **unmodified documentation-only starter pack**. It contains 21 files: 17 Markdown documents and 3 header-only CSV templates plus `FILE_MANIFEST.md`. All 20 SHA-256 checksums in `FILE_MANIFEST.md` match the files on disk. There is **no application code**, no dependency manifest, no lockfile, no migration, no test, no environment file, no CI configuration and no git repository.

The specification is strong and largely internally consistent. It already mandates server-authoritative bidding, atomic bid transactions with row locks, an outbox pattern, idempotency keys, a 10-seat invariant, deterministic CFAI, provenance-aware data and a 2D fallback. The approved stack is sound for this product and I recommend keeping it.

I found **no verified defects that justify editing existing files** in Phase 0. I found 9 specification conflicts or gaps that need owner decisions before Phase 1 (section 13). The most important are the Hybrid mode definition, the global money representation, missing data-model tables referenced by the data spec and the authentication token transport decision (section 8).

Database connectivity checks are **BLOCKED**: Docker is installed but its daemon is not running and no local PostgreSQL client or server was found.

Only one file was created: this report. No existing file was modified.

---

## 2. Current workspace condition

| Item | Observed state | Evidence |
|---|---|---|
| Workspace type | Empty starter pack (specification and templates only) | Recursive listing; README line 3 states it is "not a claim that a playable application ... exists" |
| Pack integrity | Unmodified: 20 of 20 manifest checksums match | `Get-FileHash` comparison against `FILE_MANIFEST.md` |
| Nested root | Project sits inside a same-named subfolder | Directory listing |
| Version control | Not a git repository (no `.git` in either folder) | `Test-Path` checks |
| `.gitignore` | Absent | Listing |
| `.env` / `.env.example` | Absent (no secrets present) | Listing |
| CI / Docker / deployment config | Absent | Listing |
| Backend code | Absent (`backend/README.md` only) | Listing |
| Frontend code | Absent (`frontend/README.md` only) | Listing |
| Assets | Absent (`assets/README.md` only) | Listing |
| Data | 3 header-only CSV templates with 0 data rows | CSV header check |

### Local toolchain (observed, not installed by this audit)

| Tool | Version | Notes |
|---|---|---|
| Python (`python`) | 3.13.14 | Global interpreter |
| Python launcher (`py`) | 3.13.2 | Different patch version from `python`; two interpreters are present |
| Node.js | v24.18.0 | |
| npm | 11.16.0 | |
| pnpm | Not found | |
| uv | Not found | |
| git | 2.56.0.windows.2 | |
| Docker CLI | 29.7.2 | Daemon not running |
| psql | Not found | |

### Python packages already present in the global interpreter

fastapi 0.140.0, uvicorn 0.51.0, SQLAlchemy 2.0.51, alembic 1.18.5, psycopg 3.3.4 (+ psycopg-binary 3.3.4), pydantic 2.13.4, pydantic-settings 2.14.2, argon2-cffi 25.1.0, PyJWT 2.13.0.

These are **not project dependencies**. They live in the global interpreter, are not pinned by any project file and were not installed by this audit. Phase 1 should use an isolated virtual environment with a pinned lock file.

---

## 3. Existing implementation inventory

| Area | Implementation present | Specification present |
|---|---|---|
| FastAPI app, routers, settings | No | `docs/ARCHITECTURE.md`, `backend/README.md` |
| SQLAlchemy models | No | `docs/DATABASE.md` |
| Alembic config and migrations | No (so no applied migration can be at risk) | `docs/DATABASE.md` migration policy |
| Authentication | No | `docs/SECURITY.md` |
| WebSocket gateway | No | `docs/ARCHITECTURE.md`, `docs/SECURITY.md` |
| Auction rules engine | No | `docs/AUCTION_RULES.md` |
| CFAI engine | No | `docs/AI_STRATEGY.md` |
| Simulation lab | No | `docs/AI_SIMULATION_LAB.md` |
| Next.js frontend | No | `frontend/README.md` |
| 3D scene and assets | No | `docs/3D_EXPERIENCE.md`, `assets/README.md` |
| Data importer | No | `docs/IPL_2026_DATA.md` |
| Tests | No | `docs/TESTING.md` |

**Conclusion:** there is no verified functionality to preserve beyond the documents themselves. The documents and their checksums are the baseline.

---

## 4. Architecture assessment

### Verdict: approved stack is appropriate. No stack change recommended.

| Layer | Proposed | Assessment |
|---|---|---|
| Frontend | Next.js 15, TypeScript, Tailwind, Three.js, R3F | Suitable. R3F is the standard React binding for Three.js. Keep the frontend presentation-only as specified. |
| Backend | FastAPI, PostgreSQL, SQLAlchemy 2, Alembic, WebSockets | Suitable. PostgreSQL row locks (`SELECT ... FOR UPDATE`) and transactional outbox fit atomic bidding well. |
| Topology | Modular monolith plus worker | Correct for the initial release. Recommended as specified. |
| Real-time | REST commands, WebSocket committed events | Correct. Avoids a second write path. |
| AI | Deterministic Python CFAI in-process or worker | Correct. Shares the bid validator with humans. |
| CoCo role | Development assistant only | Correct and consistently stated (README, ARCHITECTURE, CORTEX_CODE_PROMPT). |
| Supabase | Excluded | Confirmed: no Supabase reference, dependency or config anywhere in the pack. |

### Architecture recommendations (require approval, not implemented)

| ID | Class | Recommendation | Trade-off |
|---|---|---|---|
| A-1 | design recommendation | **Same-site deployment.** Serve the Next.js app and the API under one registrable domain (for example `app.example.com` and `api.example.com`, or a reverse proxy path `/api`). | Enables `SameSite=Strict` refresh cookies and simpler CSRF posture. Cross-site hosting would force `SameSite=None` and heavier CSRF controls. |
| A-2 | design recommendation | **Single-writer lease per live auction via PostgreSQL advisory locks** (`pg_try_advisory_lock(auction_id_hash)`) held by the lot-resolution worker, with a persisted lease row for observability. | Avoids adding Redis as a correctness dependency. Redis stays optional for fan-out only, as the spec already requires. |
| A-3 | design recommendation | **Outbox relay inside the worker** using `SELECT ... FOR UPDATE SKIP LOCKED` on unpublished `outbox_events`, then fan-out to WebSocket connections. With multiple API instances, add PostgreSQL `LISTEN/NOTIFY` or Redis pub/sub for cross-instance delivery. | Single instance needs nothing extra. Horizontal scaling needs one fan-out channel. Decide at Phase 8 or Phase 10. |
| A-4 | design recommendation | **WebSocket authentication by short-lived single-use ticket**: client calls an authenticated REST endpoint to receive a ticket (about 30 seconds, hashed server-side) and presents it on connect. Do not put the access JWT in the WebSocket URL query string. | Query-string tokens leak into proxy and server logs. Tickets add one REST round trip per connection. |
| A-5 | design recommendation | **Next.js version pinning.** The spec pins Next.js 15. Confirm in Phase 1 that the chosen 15.x release is still receiving security patches on the audit date. I did not verify the current Next.js support window (no network lookups were made). | Moving to a newer major later is a stack change and needs approval. |
| A-6 | design recommendation | **Python version.** Python 3.13 is available locally. Pin one interpreter (`requires-python`) and use a project virtual environment. Two different 3.13 patch versions are installed (`python` 3.13.14 and `py` 3.13.2). | Avoids "works on my interpreter" drift. |

---

## 5. Backend assessment

- **Status:** not started. Only `backend/README.md` exists.
- **Structure:** the proposed `app/` domain layout in `backend/README.md` and `docs/ARCHITECTURE.md` is consistent with one gap: `backend/README.md` lists `data_import/` while `docs/ARCHITECTURE.md` does not. Both should list it. (design recommendation, low)
- **Bootstrap example:** `backend/README.md` line 22 installs unpinned packages. The README itself warns to pin before use, so this is acceptable as guidance. Phase 1 must create `pyproject.toml` with pinned versions and a lock file. (design recommendation)
- **Missing from bootstrap list:** `argon2-cffi` and `PyJWT` (or an equivalent JOSE library) are required by the security spec but are not in the README install example. They happen to exist in the global interpreter. (design recommendation)
- **Clock abstraction, Decimal money, shared validator and atomic outbox** are all specified. Good.

---

## 6. Frontend assessment

- **Status:** not started. Only `frontend/README.md` exists.
- **Toolchain:** Node.js v24.18.0 and npm 11.16.0 are available. I did not verify Next.js 15 compatibility with Node 24 against official release notes, so this is an **unverified concern** to confirm in Phase 1.
- **Bootstrap command:** `npx create-next-app@15 frontend ...` in `frontend/README.md` line 13 would create a nested `frontend/frontend/` directory if run from inside `frontend/`, or collide with the existing `frontend/README.md` if run from the project root. (verified documentation issue, low severity; recommendation: run with `.` from inside `frontend/` after moving the README, or scaffold into a temp folder and merge.)
- **Client rules** (sequence cursor, gap recovery, display-only countdown, 2D fallback, reduced motion) are well specified.
- **No TypeScript or lint checks can run** because no `package.json` or `tsconfig.json` exists. Reported as not applicable rather than passed.

---

## 7. Database assessment

`docs/DATABASE.md` is a good foundation. Constraints for seats, uniqueness, purses, lots, bids and sessions are already specified. The following gaps should be resolved before the relevant phase's first migration.

| ID | Class | Gap | Recommendation |
|---|---|---|---|
| D-1 | design recommendation (high) | **Money unit undecided.** `DATABASE.md` allows `NUMERIC(12,2)` or integer paise. CSV uses `auction_purse_inr_crore`. CFAI contract uses `*_minor`. | Adopt **integer paise in `BIGINT`** globally. ₹1 crore = 1,000,000,000 paise, so values exceed 32-bit range. Convert only at API and import boundaries. |
| D-2 | design recommendation (high) | **Tables referenced in `IPL_2026_DATA.md` are missing from `DATABASE.md`:** `player_auction_records` and `franchise_season_rosters`. | Add both to the schema design before Phase 2. Carry-over retained squads (`franchise_season_rosters`) are required for a mini-auction start state. |
| D-3 | design recommendation | **Naming collision risk.** `auction_events` is the auction aggregate while `auction_history` and `outbox_events` hold events. | Rename the aggregate to `auctions`. Cheap now, expensive after the first migration. |
| D-4 | design recommendation | **Room versus auction participants overlap.** `room_participants` and `auction_participants` both hold seat and franchise. Relationship is not defined. | Define `room` (lobby, mutable before lock) producing one `auction` at lock time; copy seats into immutable `auction_participants`. Add `auctions.room_id` FK. |
| D-5 | design recommendation | `auction_participants` needs an XOR check: exactly one of `user_id` or `ai_profile_id` is set. | `CHECK ((user_id IS NULL) <> (ai_profile_id IS NULL))`. |
| D-6 | design recommendation | Purse integrity. | `CHECK (remaining = starting - spent)` or make `remaining` a generated column. Keep `spent >= 0` and `remaining >= 0`. |
| D-7 | design recommendation | Lot leader and price consistency. | `auction_lots.leading_participant_id` FK, `current_price_minor >= 0`, `CHECK (status <> 'SOLD' OR leading_participant_id IS NOT NULL)`, plus a `version` column for optimistic concurrency checks in addition to row locks. |
| D-8 | design recommendation | Accepted bid ordering. | `bids(lot_id, bid_sequence)` unique and `amount_minor > 0`. Accepted bids on a lot must be strictly increasing; enforce in the locked transaction. |
| D-9 | design recommendation | Auth session family. | `auth_sessions.family_id`, `parent_session_id`, `revoked_at`, `revoked_reason`, `replaced_by_id`. Index `(family_id)`. Needed for reuse detection described in `SECURITY.md`. |
| D-10 | design recommendation | AI profile bounds. | `ai_profiles.personality` as an enum of the six personalities; parameter vector stored as validated JSONB plus `strategy_version`. |
| D-11 | design recommendation | Ruleset parameter provenance. | `auction_ruleset_parameters` child table with `value`, `unit`, `provenance_class`, `source_id`, `verification_status` as required by `AUCTION_RULES.md`. A single JSON blob would make provenance hard to enforce. |
| D-12 | design recommendation | Timestamps. | All timestamps `timestamptz` in UTC. |
| D-13 | not applicable | Alembic history audit | No Alembic directory or migration exists. Nothing is applied. No migration was created in this phase. |

---

## 8. Authentication and security assessment

### 8.1 Recommended authentication design (RECOMMEND)

This matches and tightens `docs/SECURITY.md`. It is a recommendation only. No auth code was written.

| Concern | Recommendation | Rationale and trade-off |
|---|---|---|
| Password hashing | **Argon2id** via `argon2-cffi`, parameters calibrated on target hardware (start near OWASP guidance, for example memory 19–64 MiB, time cost 2–3, parallelism 1) with automatic rehash on login when parameters change | Memory-hard and the current recommended default. Higher memory cost raises login CPU and RAM. |
| Access token | **JWT, 10–15 minute lifetime**, claims `iss`, `aud`, `sub` (user UUID), `iat`, `exp`, `jti`, `sid` (session id). Sign with **EdDSA (Ed25519) or ES256** and a `kid` header for rotation. Validate with an explicit algorithm allowlist. | Asymmetric keys let the worker or future services verify without holding the signing key. HS256 is acceptable for a pure monolith but makes key exposure more damaging. |
| Access token transport | **`Authorization: Bearer` header, held in memory only** in the browser (not `localStorage`, not `sessionStorage`) | Not sent automatically, so no CSRF on API calls. Trade-off: XSS can still use it while the page is open, so pair with a strict CSP. Short lifetime limits damage. |
| Refresh token | **Opaque 256-bit random value.** Store only SHA-256 hash server-side. | Revocable and not parseable. |
| Refresh token transport | **`HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth` cookie** (`__Host-` prefix if API and app share a host) | Unreadable by JavaScript. Requires same-site deployment (A-1). |
| Rotation | Rotate on every refresh. **Reuse of a rotated token revokes the whole family** and forces re-login. | Detects stolen refresh tokens. Users on flaky networks may occasionally be logged out; allow a small grace window only if measured necessary. |
| CSRF on refresh and logout | `SameSite=Strict` plus **`Origin` header allowlist check** plus a required custom header (for example `X-Requested-With`) | Defence in depth for the only cookie-authenticated endpoints. |
| Sessions | Session inventory per user, user-triggered revocation, revoke-all on password change. Access tokens carry `sid`; sensitive endpoints and WebSocket connect re-check session revocation. | Revocation takes effect within the access-token lifetime everywhere and immediately on checked paths. |
| Rate limiting | Per-IP and per-account limits on register, login, refresh and password reset with progressive delay | Needs a shared store if horizontally scaled; PostgreSQL is enough initially. |
| Enumeration | Generic login and reset responses; constant-time comparison | |
| Email verification and reset tokens | Random, hashed at rest, single use, short expiry | Requires an email provider decision (Phase 1 risk already listed). |
| Authorization | Resolve participant from the authenticated principal plus membership rows. Never accept `user_id`, `franchise_id` or seat from the client. Centralise in FastAPI dependencies. | Prevents BOLA and seat impersonation. |

### 8.2 Secrets and configuration

| ID | Class | Finding | Recommendation |
|---|---|---|---|
| S-1 | security risk (medium) | No `.gitignore` exists and the folder is not a git repo. When git is initialised, `.env`, `.venv`, `node_modules` and key files could be committed by accident. | Create `.gitignore` before the first commit in Phase 1 covering `.env*` (except `.env.example`), `*.pem`, `*.key`, `.venv/`, `node_modules/`, `.next/`, `__pycache__/`. Not created now because it belongs to repository setup. |
| S-2 | design recommendation | No `.env.example`. | Phase 1: commit `.env.example` with variable names only: `DATABASE_URL`, `JWT_PRIVATE_KEY_PATH` or `JWT_PRIVATE_KEY`, `JWT_PUBLIC_KEYS`, `JWT_ISSUER`, `JWT_AUDIENCE`, `ACCESS_TOKEN_TTL_SECONDS`, `REFRESH_TOKEN_TTL_SECONDS`, `CORS_ALLOWED_ORIGINS`, `ENVIRONMENT`. |
| S-3 | design recommendation | Settings validation. | `pydantic-settings` with `SecretStr`; refuse to start in production if keys are missing, weak, defaulted or if `DEBUG` is on or CORS contains `*`. |
| S-4 | design recommendation | Database credentials. | Separate roles: migration role (DDL) and application role (DML only, no `DROP`/`ALTER`). TLS to the database in deployment. |
| S-5 | design recommendation | Production secrets. | Inject from a managed secret store or orchestrator secrets. Keep JWT signing keys out of images. Support at least two active public keys during rotation. |
| S-6 | design recommendation | Never put secrets in `NEXT_PUBLIC_*`. | Already stated in `frontend/README.md`. Keep. |

No secrets, credentials or keys were found in the workspace.

---

## 9. Auction architecture assessment

| Requirement | Specified | Where | Gap |
|---|---|---|---|
| Exactly 10 franchises per auction | Yes | `AUCTION_RULES.md` invariants 1–2, `DATABASE.md` seat 1–10 check | None |
| Solo: 1 human + 9 AI | Yes | `PROJECT_VISION.md`, `README.md` | None |
| Hybrid: any mix up to 10 | Yes, but **conflicting definition** | See C-1 below | Needs decision |
| Multiplayer: up to 10 humans | Specified as **exactly 10** humans | `PROJECT_VISION.md` table | Your brief says "up to 10". Rooms with 2–9 humans are Hybrid by spec. See C-1 |
| Automatic AI fill of vacant seats | Yes, at room lock | `PROJECT_VISION.md`, `AUCTION_RULES.md` invariant 3 | None |
| Atomic bid transactions | Yes, 8-step locked transaction | `ARCHITECTURE.md` "Atomic bidding" | None |
| Server-authoritative validation | Yes | `ARCHITECTURE.md`, `SECURITY.md`, `3D_EXPERIENCE.md` | None |
| Race-condition protection | Yes: row locks or serializable with retry, idempotency keys | `ARCHITECTURE.md`, `DATABASE.md` | Add D-7 version column as a second guard |
| Real-time WebSocket updates | Yes, post-commit via outbox with sequence numbers | `ARCHITECTURE.md` | Cross-instance fan-out undecided (A-3) |
| Budget and squad constraints | Yes | `AUCTION_RULES.md` "Bid rules" | Squad minimum and overseas cap pending source (C-5) |
| IPL 2026 mini-auction ruleset | Yes, `IPL_2026_MINI_SIM_V1`, no RTM, no mega-auction retention limits | `AUCTION_RULES.md` | None |
| Single-writer lot resolution | Yes, "lease mechanism" | `ARCHITECTURE.md` "Timers and workers" | Mechanism unspecified (A-2) |

No auction engine code was written.

---

## 10. CFAI readiness assessment

| Capability | Specified | Evidence in `docs/AI_STRATEGY.md` |
|---|---|---|
| Role-specific valuation | Yes | "Do not collapse all roles into one raw score" |
| Squad gap analysis | Yes | Pipeline step 4 |
| Playing XI construction | Yes, constrained optimisation | "Squad and XI construction" |
| Indian and overseas constraints | Yes | XI overseas limit 4; squad cap pending |
| Remaining purse management | Yes | `P_f`, `C_f` |
| Slot reserves | Yes | `S_f`, `R_f,r` |
| Opponent modelling | Yes, public information only | "Opponent model" |
| Maximum justified bid | Yes | `walk_away = min(affordable, marginal_value, reserve_safe)` |
| Walk-away decisions | Yes | "No bid is permitted if the next legal bid exceeds the ceiling" |
| Six personalities | Yes, bounded parameter vectors with guardrails | Personality table |
| Explainable logs | Yes, reason-code catalogue and snapshot hash | Output contract |
| Seeded simulation | Yes, 14 scenario families and release gates | `docs/AI_SIMULATION_LAB.md` |
| No random or fixed-threshold bidding | Yes, explicitly prohibited | Mission statement |

**Specification gaps**

| ID | Class | Gap | Recommendation |
|---|---|---|---|
| C-2 | verified documentation inconsistency (low) | Pipeline step 9 lists actions `PASS`, `OPEN_BID`, `RAISE` and `WITHDRAW`. The output contract enum lists only `PASS`, `OPEN_BID` and `RAISE`. | Decide whether `WITHDRAW` exists. In an ascending auction without bid retraction, `WITHDRAW` is effectively "PASS for the rest of this lot" and could be dropped or kept as a distinct audit state. |
| C-3 | verified documentation issue (low) | Reason code `PURSERESERVE_PROTECTED` is the only code missing its word separator. | Rename to `PURSE_RESERVE_PROTECTED` before any code depends on it. |
| C-4 | design recommendation | Valuation model and fallback when verified data is sparse are described qualitatively only. | Phase 4 must define the scoring formula and uncertainty model per role and version it. Depends on Phase 2 data coverage. |
| C-7 | design recommendation | AI decision cadence (when AI agents act relative to the lot clock) is unspecified. | Define a deterministic scheduler: AI evaluates on each committed `bid.accepted` and `lot.presented` event with a seeded response delay inside the server deadline. |

No AI engine code was written.

---

## 11. 3D readiness assessment

- **Status:** no scene code, no Blender sources and no GLB exports exist. `assets/` contains only a README.
- **Spec quality:** strong. Presentation-only rule, three performance tiers, a mandatory fully playable 2D tier, reduced motion, captions and a licensed-asset policy are specified.
- **Gaps:**
  - No `assets/manifests/asset_manifest.csv` template exists although `assets/README.md` lists its required fields. (design recommendation; create alongside first asset in Phase 7)
  - Compression pipeline unspecified (for example Draco or Meshopt geometry and KTX2 textures). (design recommendation)
  - The spec correctly bars IPL logos, player likenesses and WCC2 assets. Franchise identity will need original or user-provided marks. (risk noted)
- **Ordering:** `frontend/README.md` and `IMPLEMENTATION_PLAN.md` both put the 2D floor first and 3D at Phase 7. Correct.

---

## 12. IPL 2026 data readiness

| Check | Result |
|---|---|
| Mini-auction versus mega-auction separation | **Yes.** `AUCTION_RULES.md` forbids applying mega-auction retention limits and states no RTM for 2026. |
| Official rule versus simulation assumption | **Yes.** Five provenance classes defined. Squad minimum 18 and overseas cap 8 are explicitly held as pending. |
| Source URL preserved | Yes: `source_url` / `identity_source_url` in all 3 templates |
| Retrieval date preserved | Yes: `retrieved_at_utc` in all 3 templates |
| Verification status | Yes: `verification_status` in all 3 templates |
| Historical auction context | **Partial.** No `player_auction_records` template (base price, winning bid, franchise, sold/unsold). |
| Canonical player identity | Yes: `canonical_player_id` separate from `source_record_id` |
| Season-specific statistics | Yes: separate statistics template keyed by player, season and competition |
| Fabricated data | **None.** All 3 CSVs have 0 data rows. |

**Data template gaps**

| ID | Class | Gap | Recommendation |
|---|---|---|---|
| T-1 | design recommendation | No `publisher` or `source_checksum` column although `IPL_2026_DATA.md` requires publisher and SHA-256 for every source. | Either add columns or, better, reference a `source_id` into a separate `data_sources` manifest CSV. |
| T-2 | design recommendation | Statistics template has no per-metric unit columns although the data rules say "Store units and source per metric". | Define units once per `metric_schema_version` in a schema manifest rather than per row. |
| T-3 | design recommendation | Missing templates: `player_auction_records`, `franchise_season_rosters`, `data_sources` and `auction_ruleset_parameters`. | Add in Phase 2. |
| T-4 | design recommendation | `franchises_template.csv` stores purse as `auction_purse_inr_crore` (decimal crore). | Keep as an import format if useful, but convert to integer paise on import (D-1) and record the unit. |
| T-5 | design recommendation | Missing-value reason field. Rules say "Missing values remain NULL with a reason code" but there is no reason column. | Add `missing_reason` or per-field status columns. |

No data was downloaded, populated or invented.

---

## 13. Risks and recommended fixes

### Specification conflicts needing owner decisions

| ID | Severity | Conflict | Evidence | Recommendation |
|---|---|---|---|---|
| C-1 | High | **Mode definitions disagree.** README: Solo 1, Hybrid 2–9, Multiplayer 10. `PROJECT_VISION.md` table: Hybrid 1–9. `CORTEX_CODE_PROMPT.md`: Hybrid 1–9. Your brief: Multiplayer "up to 10 humans". | `README.md` line 8, `PROJECT_VISION.md` table, `CORTEX_CODE_PROMPT.md` line 14 | **Derive mode from human count:** 0 = Simulation (lab only, not player-facing), 1 = Solo, 2–9 = Hybrid, 10 = Multiplayer. Make mode a computed label rather than a stored rule switch. |
| C-5 | High | Squad minimum and overseas squad cap unverified. | `AUCTION_RULES.md` rules table | Keep blocked. Development simulations may use labelled `game_assumption` values. Requires sourcing the 2025–27 player regulations before Phase 3. |
| C-6 | Medium | **Phase 0 deliverable location conflicts.** `CORTEX_CODE_PROMPT.md` asks for 5 files under `docs/audit/`. `IMPLEMENTATION_PLAN.md` says `docs/audit/`. Your brief asks for one file at `docs/PHASE_0_AUDIT_REPORT.md`. | | Followed your brief (most recent explicit instruction). This single report covers all 5 requested topics. |
| C-8 | Low | Nested project folder. The IDE workspace root is the parent directory. | Directory listing | Open the inner folder as the workspace root, or move contents up one level, before `git init`. Not done because moving files is outside AUDITFIX scope. |
| C-9 | Low | `backend/README.md` lists `data_import/`; `ARCHITECTURE.md` does not. | | Add `app/data_import/` to `ARCHITECTURE.md` when docs are next revised. |

Also see D-1 to D-13, A-1 to A-6, S-1 to S-6, C-2 to C-4, C-7 and T-1 to T-5 above.

### Highest-priority risks

1. **Money representation (D-1)**: choosing late causes migration churn across every financial table.
2. **Unverified roster rules (C-5)**: blocks a faithful Phase 3 ruleset.
3. **Player-level data availability**: no verified player pool exists yet and Phase 4 CFAI quality depends on it.
4. **Secret leakage at first commit (S-1)**: no `.gitignore` yet.
5. **Cross-instance real-time fan-out (A-3)**: not a problem on one instance; must be decided before horizontal scaling.

### Why no starter-pack documents were edited

C-2, C-3 and C-9 are low-severity documentation inconsistencies. Editing them is safe in principle, but (a) each changes a spec contract the owner should confirm and (b) any edit invalidates the `FILE_MANIFEST.md` checksum baseline that proves the pack is untouched. I recommend applying them together in Phase 1 with a regenerated manifest.

---

## 14. Files changed and reasons

| File | Action | Reason |
|---|---|---|
| `docs/PHASE_0_AUDIT_REPORT.md` | Created | Required Phase 0 deliverable |

No other file was created, modified, moved or deleted. Note: `FILE_MANIFEST.md` excludes this new report, so the manifest still verifies.

---

## 15. Commands executed and actual results

All commands ran in PowerShell on Windows. Working directory: `c:\Users\sangi\Downloads\Auction-Gamer-Cortex-Starter`. No network installs or upgrades were run.

| # | Command (summary) | Result |
|---|---|---|
| 1 | `Get-ChildItem -Recurse -Force` on workspace | Succeeded. 21 files in nested project folder; no code, config, lockfile or `.git` |
| 2 | `Get-Content -Raw` on every project file | Succeeded. All 21 files read |
| 3 | SHA-256 of every file listed in `FILE_MANIFEST.md` via `Get-FileHash` | 20 entries, **20 match, 0 mismatch** |
| 4 | `python --version`, `py --version`, `node --version`, `npm --version`, `pnpm`, `git --version`, `psql`, `docker --version`, `uv` | Python 3.13.14; py 3.13.2; Node v24.18.0; npm 11.16.0; pnpm not found; git 2.56.0.windows.2; psql not found; Docker 29.7.2; uv not found |
| 5 | `docker info --format "{{.ServerVersion}}"` | **Failed:** `failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine` (daemon not running) |
| 6 | `python -m pip list` filtered for backend packages | Exit 0. Versions listed in section 2 |
| 7 | `Test-Path .git` in both folders | False, False |
| 8 | Python `csv` header check on the 3 templates | Exit 0. franchises 13 cols, players 14 cols, statistics 27 cols; 0 duplicate headers; 0 data rows; no publisher, checksum or unit columns |
| 9 | Grep for Oxford-comma pattern across the pack | 1 match in `docs/AUCTION_RULES.md` line 4, which on inspection is a numeric list ("77 players sold, including 29 overseas, and ...") and not an Oxford comma. No violation found by this heuristic. A regex cannot prove absence. |

---

## 16. Blocked checks and their causes

| Check | Status | Cause |
|---|---|---|
| PostgreSQL connectivity | BLOCKED | No PostgreSQL server or `psql` client found. Docker daemon not running. No `DATABASE_URL` defined |
| Alembic configuration and history | NOT APPLICABLE | No `alembic.ini` or migrations exist |
| Backend import and syntax checks | NOT APPLICABLE | No backend Python source exists |
| Backend tests | NOT APPLICABLE | No tests exist |
| Frontend `npm install`, `tsc`, lint and build | NOT APPLICABLE | No `package.json` or `tsconfig.json` exists |
| Dependency vulnerability audit (`pip-audit`, `npm audit`) | NOT APPLICABLE / BLOCKED | No project dependency manifest exists; network installs were not authorised |
| Next.js 15 on Node 24 compatibility | NOT VERIFIED | No network lookup performed |
| WebSocket checks | NOT APPLICABLE | No gateway exists |

No check was reported as passed unless it ran and its exit status was observed.

---

## 17. Phase 1 prerequisites

Owner decisions required before Phase 1 starts:

1. **Approve or amend the authentication design** in section 8.1, especially access token in memory plus refresh token in `HttpOnly` cookie and the JWT signing algorithm (EdDSA/ES256 versus HS256).
2. **Approve same-site deployment** (A-1), which the cookie design depends on.
3. **Approve money representation** as integer paise in `BIGINT` (D-1).
4. **Confirm mode definitions** (C-1).
5. **Approve resolving the nested project root** (C-8) and initialising git with a `.gitignore` (S-1).
6. **Choose the Python package manager** (pip with `pip-tools`, `uv` or Poetry) and confirm one Python 3.13 interpreter.
7. **Approve the low-risk doc fixes** C-2, C-3 and C-9 with a regenerated `FILE_MANIFEST.md`.
8. **Decide the email provider** for verification and password reset, or defer email verification explicitly.

Environment prerequisites:

9. Start the Docker daemon or install PostgreSQL locally so Phase 1 integration tests can run.
10. Create an isolated Python virtual environment for the backend; do not rely on the global packages.

Deferred to later phases but tracked: D-2 to D-12, A-2 to A-4, C-4, C-5, C-7 and T-1 to T-5.

---

## 18. Final Phase 0 status

**PASS WITH BLOCKERS**

- **PASS:** full inventory, integrity verification, architecture, database, security, auction, CFAI, 3D and data audits are complete with evidence. No fabricated data. No Supabase. No unauthorised changes.
- **BLOCKERS:** PostgreSQL connectivity could not be checked (Docker daemon not running and no local PostgreSQL). Owner decisions in section 17 are required before Phase 1.

Phase 0 is complete. No Phase 1 work has started. Waiting for owner approval.
