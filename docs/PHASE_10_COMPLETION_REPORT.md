# Phase 10 Completion Report: Production Readiness, Security and Optimization

## 1. Summary

This was a focused audit of the existing game, not a rewrite. The security architecture from Phase 1 was already sound, so most findings needed targeted fixes:
- a limit on room-code guessing
- searchable logs for rejected requests and WebSocket connections
- production deployment configuration that did not exist before
- the root cause of the Phase 9C intermittent T3 failure, which turned out to be test infrastructure

No gameplay, auction rule, CFAI decision logic or authentication contract changed. No migration was added.

I performed an engineering audit backed by automated tests. This is not a security certification. No independent penetration test was done.

## 2. Repository Verification

Before starting:
- local `main` and `origin/main` were both at `ca7f427` (the Phase 9C docs follow-up)
- the working tree was clean
- the single Alembic head was `0010_tournaments`

I read the Phase 9A, 9B and 9C reports and the saved project lessons.

## 3. Security Audit

### Already in place (verified, unchanged)

| Area | Finding |
| --- | --- |
| Passwords | Argon2id with configurable cost. Production defaults are tested separately |
| JWT | HS256 with issuer, audience and expiry checks. Startup rejects a secret shorter than 32 characters or a placeholder |
| Refresh tokens | HttpOnly cookie scoped to `/api/v1/auth`, `Secure` and `SameSite=Strict`. Tokens rotate on every use, and a reused token revokes the whole session family and logs `refresh_token_reuse_detected` |
| Sessions | Absolute family lifetime, logout and logout-all, revocation per session |
| CSRF | Cookie-authenticated auth routes require a trusted `Origin` and the `X-AG-CSRF` header |
| CORS and hosts | Credentialed CORS refuses `*`. Production startup refuses `http://` origins, a missing `TRUSTED_ORIGINS`, an insecure cookie or `*` hosts |
| Input validation | Pydantic models with `extra="forbid"` on game endpoints, bounded field sizes and UUID path types |
| SQL | SQLAlchemy expressions only. The few `text()` statements use bound parameters |
| Access control | Every auction, results and tournament read checks membership and every control checks the host. Non-members get 404 |
| WebSockets | Single-use tickets bound to the user, the session and the auction. Origin check. Membership is re-checked while connected and message size is capped |
| Errors | One stable error format. Unhandled errors return a generic message and log the stack trace server-side only |
| Production defaults | API docs and OpenAPI are disabled in production. Security headers are set on the API and the web app. API responses for auth, auctions, simulation and tournaments are `no-store` |
| Secrets | No secrets in the repository. `.env` files are ignored and the examples contain placeholders only |

### Fixed

1. **Room code guessing (low severity):**
   - *Problem:* `POST /auctions/rooms/lookup` and `/auctions/{id}/join` accepted unlimited code attempts. Codes are 32 random bits, so a signed-in user could probe codes without restriction.
   - *Fix:* both endpoints now share a per-user limit, `ROOM_CODE_RATE_LIMIT_ATTEMPTS` (default 20 per login window), returning `429 RATE_LIMITED` with `Retry-After`.
   - *Impact:* the existing browser suites make at most a few lookups per user and still pass.
2. **`.env.production.example` was git-ignored** by the existing `.env.*` rule, so the template could not be committed. An explicit exception was added. Real `.env.production` files remain ignored (verified with `git check-ignore`).

### Not changed (documented)
- **Rate limits are per process.** This is unchanged from Phase 1 and documented as a blocker for running several API replicas.
- **The web CSP allows `'unsafe-inline'` scripts.** Next.js needs this until nonces are adopted.

## 4. Backend Reliability

- **Connections:**
  - The pool uses `pool_pre_ping`, so connections dropped by a database restart are replaced.
  - In practice the Docker daemon stopped twice during this phase. After a restart, the browser suites and the API recovered without code changes.
- **Transactions:**
  - Every auction and tournament mutation locks its row (`SELECT … FOR UPDATE`) and commits once.
  - Concurrency tests from earlier phases (bids, joins, tournament creation) pass in the full suite.
- **Worker:**
  - The clock worker stops cleanly on SIGINT and SIGTERM.
  - Several workers are safe, because an advisory lease lets one act at a time.
  - A failing tick is logged and retried.
- **Server authority:** bidding stays server-authoritative. Human seats bid through the validated REST path and AI seats only through the coordinator. This was checked by the existing CFAI and live-room tests.
- **Graceful shutdown:** the API lifespan stops the clock and the event listener. Compose gives each service a 20-second stop grace period.

## 5. Monitoring and Logging

- **Every handled API error** now logs `request rejected` with `code`, `status`, `method` and `path`.
  - Levels: WARNING for 401, 403 and 429, otherwise INFO.
  - It covers auth failures and auction or tournament conflicts.
  - The user-facing message, request bodies and tokens are not logged.
- **WebSockets** now log:
  - `ws opened` (auction and user)
  - `ws rejected` (close code 4403 or 4401 and the exception type)
  - `ws closed` (reason and connection length)

  The ticket is never logged.
- **Existing logs** are unchanged: the JSON access log with `request_id`, redaction of password, token, authorization and cookie fields, worker and CFAI failure logs, and refresh-token reuse warnings.
- **Tests:** these logs are covered by tests that also assert no token or ticket appears.
- **Excluded:** no external monitoring platform was added.

## 6. Performance

### Endpoint measurements
Measured in-process on the test database with a completed Hybrid auction and a 90-fixture tournament: 20 requests each, on a Windows laptop with PostgreSQL in Docker.

| Endpoint | Median | p95 | Response size |
| --- | --- | --- | --- |
| `GET /auctions/{id}/state` | 21.6 ms | 22.7 ms | 10.2 KiB |
| `GET /auctions/{id}/results` | 20.8 ms | 23.0 ms | 23.1 KiB |
| `GET /auctions/{id}/final-results` | 52.9 ms | 79.6 ms | 131.1 KiB |
| `GET /tournaments/{id}` | 29.0 ms | 38.1 ms | 59.0 KiB |
| `GET /players?page_size=50` | 23.6 ms | 32.8 ms | 17.1 KiB |

### Other findings
- **Indexes:** I reviewed the hot paths:
  - auction lots, bids, results, squad entries, events and participants all lead with `auction_id`
  - tournament fixtures and entrants lead with `tournament_id`
  - auth sessions are indexed by token hash, user and family

  The only gap is `cfai_decisions.auction_id`, used by the host's CFAI view. `EXPLAIN ANALYZE` showed a sequential scan taking 0.014 ms on the test data. That is not a measurable bottleneck, so no migration was added; it is a recommendation for when real decision volume exists.
- **Frontend bundles:** unchanged and within bounds. The 103 kB shared bundle and the room pages at 128 kB first load are the same as in Phase 9B; section 9 has the final build sizes.
- **Not done:** no load test with many concurrent users and no profiling of 3D rendering on real devices.

## 7. Database and Migration Safety

- **Fresh databases:** every pytest session downgrades the test schema to base and upgrades through all ten revisions to `0010_tournaments`. A fresh database and a full downgrade and re-upgrade are therefore exercised on every run.
- **Existing databases:** the development database upgraded `0009 → 0010`, then went down and up again in Phase 9C. It is at head.
- **Drift:** `alembic check` reports no new operations and there is a single head.
- **Constraints:** foreign keys and uniqueness constraints were reviewed in Phases 9A and 9C and are tested. No migration drops data on upgrade. Downgrades drop only the tables their revision created, as documented in `docs/DEPLOYMENT.md`.
- **Existing migrations:** none were changed and none were added.

## 8. Deployment Configuration

New files:

| File | Purpose |
| --- | --- |
| `backend/Dockerfile` | Python 3.13 slim with locked dependencies (`uv sync --frozen --no-dev`). Runs as a non-root user and includes the committed datasets. Uvicorn runs with proxy headers and no server header |
| `frontend/Dockerfile` | Multi-stage Node 20 build. `API_ORIGIN` is a build argument because Next.js resolves rewrites at build time. Runs as a non-root user |
| `docker-compose.prod.yml` | PostgreSQL with no published port, a one-shot `migrate` job (migrations and both dataset imports), `api` with the clock off and a readiness healthcheck, a dedicated `worker` and `web` bound to loopback for a TLS reverse proxy |
| `.env.production.example` | Every required production variable, as placeholders only |
| `.dockerignore` | Keeps `.env` files, virtual environments, build output, test artifacts and the source cache out of images |
| `docs/DEPLOYMENT.md` | Services, environment variables, startup, migrations and rollback impact, health checks, log events, backup and restore, shutdown and what must be done before a public launch |

`docker compose -f docker-compose.prod.yml --env-file .env.production.example config` validates the file and lists all five services.

**Not verified:** the images were not built and the stack was not started in this phase. Validation stopped at the compose configuration and the application suites, and nothing was deployed. The README now points to the deployment guide and reflects the current product.

## 9. Phase 9C T3 Intermittent Failure

### Reproduction
On the unchanged Phase 9C code, T3 failed in **2 of 5** runs, now with full output:

| Run | Symptom |
| --- | --- |
| Run 2 | After `reload()` the page stayed on "Checking your credentials" |
| Run 3 | The page was redirected to `/login`, meaning the session had been ended |

### Cause 1: the test used the page's refresh cookie
- The suite's `api()` helper called `/auth/refresh` from inside the page on every API call.
- Refresh tokens rotate on use, and reuse ends the session family by design.
- The helper therefore ran a second refresh chain that raced the app's own refresh after a reload. Losing the race ended the session (run 3) or left the app waiting (run 2).
- **Fix:** the helper now signs each test user in once from Node with a separate session and never touches the page's cookie.

### Cause 2: the dev server rebuilt mid-test
After the first fix, one more stall happened. The dev-server log showed that unrelated rebuilds ("Compiled in … (304 modules)") followed every screenshot step, because `next dev` watched `frontend/e2e/artifacts/`. The rebuild hot-reloaded the open page in the middle of T3.

**Fix:** `next.config.ts` now excludes `e2e/` from the development file watcher. This is dev only and has no effect on production builds.

### Result
- After both fixes, the suite passed **13 of 13 in 8 consecutive runs**.
- Two other runs failed before any step, for environment reasons: Postgres was down after the Docker daemon stopped, and a killed run left an API process holding the port.
- **No assertion was weakened.**

### Application defect?
I found no application defect:
- The reuse-detection behaviour is the intended security response.
- The rebuild problem exists only under `next dev`.

One related user-facing note: two tabs refreshing in the same instant can also trip reuse detection. That is the accepted Phase 1 design and was not changed.

## 10. Final Verification

Everything below ran in one sequential pass on the final code (12/30/2026, finishing 21:03).

### Backend

| Check | Result |
| --- | --- |
| `ruff check` (app, tests, alembic, scripts) | All checks passed |
| `ruff format --check` | Exit 0 |
| `compileall` | Exit 0 |
| `alembic check` | No new upgrade operations. Single head `0010_tournaments` |
| `pytest` (full suite) | **408 passed, 0 failed**: 405 from Phase 9C and 3 new in `tests/test_production_readiness.py` |

The new tests:
- `test_room_code_guesses_are_rate_limited_per_user`: 20 lookups then 429 with `Retry-After`. Join shares the limit and another user is unaffected.
- `test_rejected_requests_log_their_code_without_secrets`: `NOT_FOUND` and 401 are logged with their codes, 401 at WARNING, and no token appears.
- `test_websocket_lifecycle_is_logged_without_the_ticket`: open, close and a 4401 rejection are logged with the auction id and never the ticket.

The suite now runs with pytest's logging plugin enabled. The three "Background on this error" lines in its output come from existing tests that deliberately trigger integrity errors.

### Frontend

| Check | Result |
| --- | --- |
| Unit tests (`npm test`) | 79 passed, 0 failed |
| Lint and typecheck | Exit 0 |
| Production build | Exit 0. Shared bundle 103 kB. `/solo/[id]` and `/rooms/[id]` 128 kB, `/auctions/[id]/results` 117 kB, `/tournaments/[id]` 115 kB |

### Browser regression (headless Edge, real API on the test database)

| Suite | Result | Covers |
| --- | --- | --- |
| `test:e2e:results` | 13 of 13 | Results dashboard, squad viewer, outcomes, not-final and cancelled states, non-member access, mobile, then tournament creation, fixtures, a recorded result, standings, reload, unchanged auction results and non-member access |
| `test:e2e` (Solo and 3D) | 30 of 30 | Signup and login, Solo bidding, 3D hall, the 2D fallback without WebGL, refresh and API restart during an active auction and non-playable seasons |
| `test:e2e:rooms` | 13 of 13 | Hybrid and Multiplayer lobby, joining by code (within the new limit), live lobby updates, reconnect after an API restart, lock, start and mobile layout |
| `test:e2e:live` | 12 of 12 | Three humans bidding live in Hybrid, Multiplayer with ten humans, stale bid refusal, refresh recovery, an API outage with reconnection, pause and resume and cancellation |

Not tested: real mobile devices, separate networks and concurrent load.

## 11. Final Product Audit

| Requirement | Status |
| --- | --- |
| Exactly ten franchises per auction | Enforced by the seat range and ten-seat readiness checks. Tournaments require exactly ten |
| Solo, Hybrid and Multiplayer | All three create, lock, start and bid. Covered by the backend tests and the rooms and live browser suites |
| AI fills the correct seats | Solo gets nine AI seats, Hybrid fills vacant seats at lock and Multiplayer gets none. Tested |
| Six CFAI personalities | `PERSONALITY_ORDER` has six: Strategic Buyer, Aggressive Bidder, Bowling Specialist, Young Talent Hunter, Balanced Franchise and Data Driven Bidder |
| Seasons 2022 to 2027 represented | Rulesets exist for every season, and 2025 and 2026 have imported data. Rules not reviewed are `UNCONFIRMED` with no value |
| Unsupported seasons not playable | Only 2026 is selectable. The rooms suite checks that 2022, 2023, 2024, 2025 and 2027 are not playable |
| Auction results authoritative | Built only from stored settlement records |
| Tournament squads isolated | Frozen JSON snapshots with SHA-256. Tests confirm `final-results` is unchanged before and after all 90 tournament results |
| 2D fallback without WebGL | `Hall3D` checks WebGL and falls back to the 2D room with a notice. Covered by the Solo browser suite |
| Authentication and ownership | Unchanged and covered by the auth, membership and isolation tests |

## 12. Known Limitations

- **Single API replica:** rate limits are in memory per process, so production must stay on one API replica until they move to a shared store.
- **CSP:** it still allows `'unsafe-inline'` scripts.
- **Deployment untested:** the Docker images and the compose stack were not built or started, and nothing was deployed.
- **Untested at scale:** no load test with many concurrent users and no testing on real mobile devices or networks.
- **Two tabs:** two tabs refreshing at the same moment can end a session through reuse detection.
- **Browser suite setup:** the other browser suites (`rooms`, `live`) still use the in-page refresh helper. They pass, but they could hit the same race; the 8C "Checking your credentials" stall may share this cause.
- **Carried over:**
  - Phase 9C tournament limits: manual results only, no dates, no playoffs and no live push.
  - No presence indicators.
  - Only 2026 playable.

## 13. Recommended Next Steps for a Real Deployment

1. Build the images and run the compose stack on a staging host behind TLS, then repeat the browser suites against it.
2. Move rate limiting to a shared store before scaling the API horizontally.
3. Schedule automated `pg_dump` backups and test a restore.
4. Add uptime and error alerting on the health endpoints and the `request rejected` and `Unhandled error` logs.
5. Commission an independent security review.
6. Switch the other browser suites to the separate-session helper used by the results suite.
7. Add an index on `cfai_decisions(auction_id)` in a new migration once decision volume grows.
8. Adopt a nonce-based CSP.

## 14. Git

- **Feature commit:** `2d39ea10f6dd8290fd36a1a8b180c0d769461a23` (fast-forward `ca7f427..2d39ea1`, no force).
- **Contents:** 17 files:
  - deployment files (`.dockerignore`, `.env.production.example`, two Dockerfiles, `docker-compose.prod.yml`)
  - `docs/DEPLOYMENT.md`, this report and the README update
  - the `.gitignore` exception
  - backend changes in `realtime.py`, `router.py`, `config.py` and `errors.py`, with their new tests
  - the browser suite fix and `next.config.ts`
  - the regenerated `FILE_MANIFEST.md`
- **Excluded:** no migration, Supabase file, binary or new dependency. The temporary performance probe was deleted before staging.
- **Secret scan:** the only matches are the placeholder values in `.env.production.example`.
- **Rechecked after the manifest:** ruff (130 files formatted), lint, typecheck and unit tests (79 of 79).
- **Follow-up:** this section was recorded in a docs commit, and synchronisation was verified after that push.
