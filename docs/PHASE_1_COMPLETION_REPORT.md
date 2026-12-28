# Auction Gamer — Phase 1 Completion Report

- **Date:** 2026-12-28
- **Scope:** foundation, project setup and authentication only
- **Status:** **COMPLETE WITH NOTED LIMITATIONS** (section 8)
- **Commits:** `fc650bf` baseline, `8f47b66` implementation, plus the report commit (hash given in the chat summary because a commit cannot contain its own hash)

Nothing from later phases was built: no player or franchise imports, bidding, timers, CFAI, personalities, rooms or 3D. Supabase is not used anywhere.

---

## 1. Implemented features

**Backend (FastAPI)**
- App factory and ASGI entry point (`app/main.py`).
- Validated settings with production guards (`app/core/config.py`). Startup fails for a short or placeholder JWT secret, wildcard CORS, insecure production cookies or non-https production origins.
- Structured JSON logging with request IDs and redaction of sensitive keys.
- Stable error contract for app errors, validation errors, HTTP errors and unhandled exceptions (500 without internals).
- Middleware: request correlation, security headers, CORS allowlist with credentials and trusted hosts.
- SQLAlchemy 2 engine and request-scoped sessions; Alembic with a deterministic constraint naming convention.
- Versioned API under `/api/v1`; liveness `/health` and readiness `/health/ready` (database round trip).

**Authentication**
- Registration with case-insensitive duplicate prevention (pre-check plus a unique index on `lower(email)` for races).
- Login, logout, logout-all, session listing and per-session revocation with ownership checks.
- Argon2id hashing with rehash on login; password policy.
- Short-lived access JWTs; rotating opaque refresh tokens stored only as SHA-256 hashes.
- Refresh-token reuse detection that revokes the whole session family.
- Immediate invalidation: every authenticated request re-checks that its session family is live.
- Login rate limiting per account and per IP.
- CSRF defence on cookie endpoints (Origin allowlist plus a custom header).
- Reusable dependencies: `CurrentPrincipal`, `ensure_owner`, `require_trusted_origin`.

**Infrastructure**
- `docker-compose.yml`: PostgreSQL 16 (alpine), named volume, `pg_isready` health check, credentials from `.env`, port bound to `127.0.0.1` only, SCRAM password auth and an init script creating `auction_gamer_test`.

**Frontend (Next.js 15.5.31, React 19.1, Tailwind 4)**
- Arena-themed layout (floodlight backdrop, pitch-grid floor, gold display type), header and skip link.
- Landing page, login, registration and a protected owner "war room" with session management.
- `AuthProvider` state, `RequireAuth` guard and open-redirect-safe `?next=` handling.
- Typed API client with in-memory access token, single-flight refresh and one retry on expiry.
- Loading, error and empty states; accessible labelled fields with `aria-invalid` and `aria-describedby`; reduced-motion support; responsive layout.
- Same-site proxy (`/api/v1/*` to FastAPI) and security headers including CSP.

---

## 2. Architecture and file structure

```text
.gitattributes .gitignore .env.example docker-compose.yml
infra/postgres/init/01-create-test-database.sql
backend/
  pyproject.toml uv.lock alembic.ini .env.example
  alembic/env.py script.py.mako versions/20261228_0001_initial_auth.py
  app/main.py
  app/core/      config clock errors logging middleware rate_limit
  app/db/        base session models
  app/api/v1/    router health
  app/auth/      models schemas passwords tokens service dependencies router
  app/users/     models router
  tests/         conftest test_auth test_passwords test_health test_config
frontend/
  package.json package-lock.json next.config.ts .env.example
  src/app/                 layout page login register war-room globals.css
  src/components/          SiteHeader ui/
  src/features/auth/       AuthProvider LoginForm RegisterForm RequireAuth WarRoom safeNextPath
  src/lib/api/             client types
```

Request path: browser to Next.js (`localhost:3000`) to the rewrite `/api/v1/*` to FastAPI (`127.0.0.1:8000`) to PostgreSQL (`127.0.0.1:5434`). Uvicorn trusts `X-Forwarded-For` only from `127.0.0.1` (its default), so per-IP limits see the real client behind the local proxy.

Deviations from the docs: none in structure. Two design choices worth noting:
- **Sync SQLAlchemy** (FastAPI runs sync dependencies in a thread pool). It is simpler for transactional row-locking code. Async can be adopted later without schema changes.
- **HS256 JWTs** rather than EdDSA. In a modular monolith one process both signs and verifies. Section 8 covers the upgrade path.

---

## 3. Database schema and migration

Migration `0001_initial_auth` (`backend/alembic/versions/20261228_0001_initial_auth.py`), applied to `auction_gamer` and recreated in `auction_gamer_test` on every test run (downgrade to base, then upgrade to head).

**`users`:** `id` UUID PK, `email` varchar(320), `display_name` varchar(50), `password_hash`, `is_active` default true, `created_at`, `updated_at`, `password_changed_at`, `deleted_at` (soft delete). Unique index `uq_users_email_lower` on `lower(email)`.

**`auth_sessions`** (one row per issued refresh token; rows sharing `family_id` form one login session):
- Columns: `id` UUID PK, `user_id` FK users `ON DELETE RESTRICT`, `family_id`, `refresh_token_hash` char(64) **unique**, `created_at`, `expires_at`, `family_expires_at`, `revoked_at`, `revoked_reason`, `replaced_by_id` self-FK `RESTRICT`, `user_agent`, `ip_address` INET, `last_used_at`.
- Checks: revoke reason in (`ROTATED`, `LOGOUT`, `LOGOUT_ALL`, `USER_REVOKED`, `REUSE_DETECTED`); `revoked_at` and `revoked_reason` set together; `expires_at > created_at`; `family_expires_at >= expires_at`.
- Indexes: `(user_id, expires_at)` and `(family_id)`, matching `docs/DATABASE.md`.
- All timestamps are `timestamptz`.

`alembic check` reports no drift between models and migration. No earlier migration existed, so none was modified. **`0001_initial_auth` is now applied and must never be edited**; future changes need new revisions.

---

## 4. Authentication security details

The full table is in `docs/SECURITY.md` under "Implemented authentication architecture (Phase 1)". Key parameters:

| Item | Value |
|---|---|
| Argon2id | time cost 3, memory 64 MiB, parallelism 1 (tests use cheaper parameters; a test asserts production defaults meet the OWASP minimum) |
| Password policy | 12 to 128 characters; blocklist and repetition check; must not contain the email name or display name |
| Access token | HS256, 900 s, `iss`/`aud`/`sub`/`sid`/`jti`/`iat`/`nbf`/`exp`/`typ` required; 5 s leeway; algorithm allowlist (rejects `alg: none`) |
| Refresh token | `secrets.token_urlsafe(32)`; SHA-256 hash at rest |
| Cookie | `ag_refresh`; `HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`; host-only |
| Lifetimes | 14 days idle per token, 30 days absolute per session family |
| Rotation concurrency | `SELECT ... FOR UPDATE` on the presented token row; a concurrent second use is treated as reuse |
| Rate limits | 5 login attempts per account per 5 minutes (reset on success); 30 auth requests per IP per 5 minutes |
| CSRF | Origin or Referer must be in `TRUSTED_ORIGINS`; `X-AG-CSRF: 1` required on register, login, refresh and logout |
| Headers | API: `nosniff`, `DENY`, `no-referrer`, restrictive CSP, `Cache-Control: no-store` on auth and user routes. Web: CSP, `nosniff`, `DENY`, referrer and permissions policy, no `X-Powered-By` |

Secrets: the root `.env` and `backend/.env` hold locally generated random values (Postgres password and a 64-character JWT secret). Both are git-ignored, which `git check-ignore` confirmed. Only `.env.example` files with placeholders are committed.

---

## 5. Commands executed

Working directory is the project root unless noted. PowerShell on Windows.

| # | Command | Result |
|---|---|---|
| 1 | `git status` | Not a repository |
| 2 | `git init -b main`; `git add -A`; `git commit` | Baseline `fc650bf` (25 files, docs only, `.gitattributes` added to keep LF endings so manifest checksums stay valid) |
| 3 | Start Docker Desktop; poll `docker info` | Daemon ready after 10 s (29.7.2). It restarted once by itself during the session |
| 4 | Port probe | 5432 and 5433 already in use by other local projects, so PostgreSQL uses 5434 |
| 5 | `python -m pip install --user uv==0.14.0` | Installed (uv was approved; it was not present) |
| 6 | `docker compose up -d --wait` | Container healthy |
| 7 | `psql` via `docker exec` | `PostgreSQL 16.15`; databases `auction_gamer` and `auction_gamer_test` |
| 8 | `uv add` (runtime and dev) in `backend/` | Resolved and locked in `uv.lock` |
| 9 | `uv run alembic upgrade head` | `Running upgrade -> 0001_initial_auth`, exit 0 |
| 10 | `uv run alembic check` | `No new upgrade operations detected`, exit 0 |
| 11 | `uv run pytest` (first run) | 21 failed, 26 passed: the TestClient's host `testclient` is not an IP, so the INET column rejected it. Fixed by validating the peer IP (`client_ip`) and isolating config tests from the local `.env` |
| 12 | `uv run pytest` (final) | **47 passed**, 0 failed, 1 third-party deprecation warning, exit 0 |
| 13 | `uv run ruff check .` / `ruff format --check .` | All checks passed / 37 files already formatted |
| 14 | `npx create-next-app@15.5.31` into a temp folder; moved files into `frontend/` | Existing `frontend/README.md` preserved |
| 15 | `npm install` then `npm audit --omit=dev` | 2 findings (PostCSS 8.4.31 bundled in Next.js: GHSA-qx2v-qp2m-jg93, GHSA-6g55-p6wh-862q, GHSA-fxqj-rqcc-2cmp, GHSA-r28c-9q8g-f849). npm's only suggested fix was Next.js 16 (a stack change) |
| 16 | Added `overrides.postcss = 8.5.35`; `npm install`; `npm audit` | **0 vulnerabilities** (production and full tree) |
| 17 | `npm run lint` | exit 0 |
| 18 | `npm run typecheck` (`next typegen && tsc --noEmit`) | exit 0 |
| 19 | `npm run build` | exit 0 (section 7) |
| 20 | `uvicorn` on 8000 plus `next start` on 3000; throwaway `httpx` smoke script through the proxy | All checks behaved as expected (section 6) |
| 21 | Browser screenshot of `/register` | Arena styling renders. See section 6 for the form-entry limitation |
| 22 | `git add -A`; staged-file secret scan; `git commit` | `8f47b66` (74 files); no `.env`, keys, `.venv`, `node_modules` or `.next` staged |

Runtime versions: Python 3.13.14, uv 0.14.0, FastAPI 0.140.13, SQLAlchemy 2.0.59, Alembic 1.18.5, psycopg 3.3.11, Pydantic 2.14.4, argon2-cffi 25.1.0, PyJWT 2.13.0, pytest 9.2.0, ruff 0.17.8, Node 24.18.0, npm 11.16.0, Next.js 15.5.31, React 19.1.0, TypeScript 5.9.3, Tailwind CSS 4.3.5, ESLint 9.39.5.

---

## 6. Actual test results

**Backend pytest:** 47 passed in 3.18 s (final run 2026-12-28 21:08 IST), exit 0, against PostgreSQL 16.15.

| Required area | Tests |
|---|---|
| Registration | `test_register_creates_account_and_session` (cookie flags, hash-only storage), `test_registration_rejects_weak_password`, `test_registration_rejects_unknown_fields` |
| Duplicate registration | `test_duplicate_registration_is_rejected_case_insensitively` |
| Password hashing | `test_passwords.py`: 11 tests (Argon2id format, salting, verify, rehash, production defaults, policy cases) |
| Login success and failure | `test_login_success`, `test_login_failures_are_generic` |
| Login rate limiting | `test_login_rate_limited_per_account` |
| Access-token validation | `test_access_token_claims`, `test_valid_access_token_grants_access`, `test_tampered_token_rejected`, `test_expired_token_rejected`, `test_token_signed_with_other_key_or_alg_none_rejected`, `test_wrong_audience_rejected` |
| Refresh rotation | `test_refresh_rotates_token`, `test_refresh_without_cookie_rejected`, `test_refresh_with_unknown_token_rejected` |
| Reuse detection | `test_refresh_token_reuse_revokes_whole_family` |
| Logout | `test_logout_revokes_session_and_clears_cookie`, `test_logout_is_idempotent_without_cookie`, `test_logout_only_ends_current_session` |
| Session invalidation | `test_logout_all_revokes_every_session`, `test_list_sessions_marks_current`, `test_user_can_revoke_own_session` |
| Protected endpoints and unauthorized access | `test_protected_endpoint_requires_token`, `test_user_cannot_revoke_another_users_session` |
| CSRF and CORS | `test_cookie_endpoints_require_trusted_origin_and_csrf_header`, `test_cors_preflight_only_allows_listed_origin` |
| Database connectivity | `test_readiness_reports_database_ok`, `test_database_is_postgresql_16_with_schema` |
| Platform | `test_liveness`, `test_unknown_route_uses_error_contract`, `test_untrusted_host_rejected`, `test_config.py` (4) |

**Live smoke test through the Next.js proxy** (real servers, `http://localhost:3000`):

```text
GET / -> 200 CSP
GET /war-room -> 200
ready -> {'status': 'ok', 'database': 'ok'}
register -> 201 | set-cookie: HttpOnly; Max-Age=1209600; Path=/api/v1/auth; SameSite=strict; Secure
me -> 200 True
refresh -> 200 rotated: True
replay old -> 401 REFRESH_TOKEN_REUSED
me after reuse -> 401 SESSION_REVOKED
evil origin login -> 403 UNTRUSTED_ORIGIN
```

**Browser check:** a screenshot of `/register` confirmed the arena styling renders. Filling the forms through the IDE browser tool did **not** work: its form filler set DOM values without React input events, and its typing tool could not reach elements inside the embedded page. Browser-driven form submission is therefore **NOT VERIFIED**. The same API flows passed over HTTP above. Recommended: add Playwright end-to-end tests (requires approval for a new dev dependency).

**Not run:** frontend unit or component tests (none written; no test runner is installed yet).

---

## 7. Frontend build results

`npm run build` with Next.js 15.5.31: compiled successfully in 7.5 s; lint and type validity passed; 8 static pages generated; exit 0.

| Route | Size | First load JS |
|---|---|---|
| `/` | 162 B | 106 kB |
| `/_not-found` | 995 B | 104 kB |
| `/login` | 3.09 kB | 109 kB |
| `/register` | 3.22 kB | 109 kB |
| `/war-room` | 3.89 kB | 107 kB |
| Shared | | 103 kB |

`npm run typecheck`: exit 0. `npm run lint`: exit 0. `npm audit`: 0 vulnerabilities after the PostCSS override.

---

## 8. Security issues and blockers

| ID | Severity | Item | Status and recommendation |
|---|---|---|---|
| P1-1 | Medium | Rate limiter is in-process memory. It resets on restart and does not share state across instances | Acceptable for one instance. Move to PostgreSQL or Redis before horizontal scaling (Phase 10) |
| P1-2 | Low | HS256 shared secret | Fine for the monolith. Switch to EdDSA with `kid` rotation if a separate verifier is introduced |
| P1-3 | Low | Frontend CSP allows `'unsafe-inline'` scripts (Next.js bootstrap) | Adopt nonce-based CSP via middleware in a hardening pass |
| P1-4 | Low | Registration reveals that an email exists (`409`) | Accepted trade-off. Revisit when email verification is added |
| P1-5 | Info | No email verification or password reset | Needs an email provider decision (open since Phase 0) |
| P1-6 | Info | Strict reuse detection: two tabs refreshing at the same instant can end a session | The client is single-flight within a tab. Cross-tab coordination (BroadcastChannel) or a short grace window are options if this shows up in practice |
| P1-7 | Info | PostCSS override | Remove `overrides.postcss` once a Next.js 15.x release bundles a patched PostCSS. Re-run `npm audit` on each upgrade |
| P1-8 | Info | Browser form submission not verified | See section 6 |
| P1-9 | Info | No CI pipeline | Recommend a CI job running ruff, pytest with a PostgreSQL service, lint, typecheck and build |
| P1-10 | Info | Docker Desktop restarted by itself once during the session | Not caused by this project. Run `docker compose up -d --wait` again if the API reports the database unreachable |

No blockers prevent Phase 2.

---

## 9. Git commits

| Hash | Message |
|---|---|
| `fc650bf` | Baseline: starter pack with Phase 0 and Phase 0.1 documentation |
| `8f47b66` | Phase 1: FastAPI foundation, PostgreSQL 16 and secure session authentication |
| (next) | Phase 1 completion report and manifest refresh |

Branch `main`. No remote configured and nothing pushed.

---

## 10. Phase 2 readiness

**Ready.** The foundation, migration pipeline, authorization dependencies and test harness that Phase 2 builds on are in place and tested.

Before Phase 2 starts, the owner should:
1. Approve this report.
2. Confirm the Phase 2 source documents may be downloaded and stored (official IPL retention and auction list PDFs, with checksums) and review their terms of use.
3. Optionally approve Playwright for browser end-to-end tests and a CI workflow.

Phase 1 is complete. No Phase 2 work has started. Waiting for owner approval.
