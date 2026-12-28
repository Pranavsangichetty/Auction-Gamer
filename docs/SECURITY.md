# Security and Trust Boundaries

## Authentication

Implement in FastAPI. Do not use Supabase Auth or any Supabase service.

Recommended baseline:
- Argon2id password hashing with calibrated parameters.
- Short-lived access JWTs with strict issuer, audience, subject, issued-at and expiry validation.
- Opaque high-entropy refresh tokens; store only a cryptographic hash server-side.
- Refresh-token rotation on every use, token-family reuse detection and family revocation.
- Session inventory and user-triggered revocation.
- Rate limiting and progressive abuse controls for login, registration and refresh.
- Generic authentication errors to reduce account enumeration.
- Email verification and password reset tokens stored hashed and time-limited.
- Secret management through environment injection or managed secret store; never commit secrets.

Prefer secure HttpOnly, Secure, SameSite cookies for refresh tokens in browser deployments. If cookies are used for state-changing refresh endpoints, implement CSRF protections and origin checks. Access token transport should be selected after a documented XSS/CSRF threat review. Do not store long-lived refresh tokens in localStorage.

## Implemented authentication architecture (Phase 1)

| Concern | Implementation | Code |
|---|---|---|
| Password hashing | Argon2id via `argon2-cffi`; defaults time cost 3, 64 MiB memory, parallelism 1; transparent rehash on login when parameters change | `backend/app/auth/passwords.py` |
| Password policy | 12 to 128 characters; blocks common or repetitive passwords and passwords containing the email name or display name; no composition rules | `backend/app/auth/passwords.py` |
| Access token | HS256 JWT, 15 minutes, claims `iss`, `aud`, `sub`, `sid`, `jti`, `iat`, `nbf`, `exp` and `typ`; algorithm allowlist on decode | `backend/app/auth/tokens.py` |
| Access token transport | `Authorization: Bearer` header; held only in browser memory | `frontend/src/lib/api/client.ts` |
| Refresh token | 256-bit opaque random value; only its SHA-256 hash is stored | `backend/app/auth/service.py` |
| Refresh cookie | `ag_refresh`, `HttpOnly`, `Secure`, `SameSite=Strict`, `Path=/api/v1/auth`, host-only | `backend/app/auth/router.py` |
| Rotation | Every refresh closes the current row (`ROTATED`) and inserts a successor in the same family under a row lock | `rotate_refresh_token` |
| Reuse detection | Presenting a rotated token revokes the whole family (`REUSE_DETECTED`); the cookie is cleared | `rotate_refresh_token` |
| Session lifetime | 14-day idle refresh window bounded by a 30-day absolute family lifetime | `start_session` |
| Revocation | Logout ends the current family; logout-all ends every family; owners can end any of their own sessions | `router.py` |
| Immediate invalidation | Every authenticated request checks that the token's session family is still live | `get_current_principal` |
| CSRF | Cookie-bearing endpoints require an allowlisted `Origin` (or `Referer`) and the `X-AG-CSRF: 1` header | `require_trusted_origin` |
| Rate limiting | 5 login attempts per account and 30 auth requests per IP per 5 minutes; `429` with `Retry-After` | `backend/app/core/rate_limit.py` |
| Enumeration | Identical response for wrong password and unknown email; dummy hash verification equalises timing. Registration returns `409` for an existing email (accepted trade-off until email verification exists) | `authenticate` |
| Object authorization | `ensure_owner` returns `404` for resources owned by someone else | `backend/app/auth/dependencies.py` |
| Same-site deployment | Next.js proxies `/api/v1/*` to FastAPI so the browser talks to one origin | `frontend/next.config.ts` |

Known limits: the rate limiter is in-process (single API instance only); HS256 shares one secret between signer and verifier (move to EdDSA if a separate verifier service is introduced); the frontend CSP uses `'unsafe-inline'` for scripts until nonce-based CSP is adopted; email verification and password reset are not implemented yet.

## Authorization

- Every room/auction resource query must enforce membership or owner/admin policy server-side.
- Never trust a client-supplied `user_id`, `franchise_id`, role or seat ownership.
- Resolve participant identity from authenticated principal and database membership.
- Re-check authorization on WebSocket connect and sensitive subscriptions.
- Prevent cross-room event leakage.
- Administrative overrides require explicit role, audit event and reason.

## Auction integrity

- All bid commands pass one shared domain validator.
- Use database transactions and row locks/serializable isolation for concurrent bids.
- Use server-side time only.
- Idempotency keys prevent duplicate submissions.
- Persist event sequence and outbox row in the same transaction as state changes.
- AI and human actions use the same bid command path.
- Do not trust frontend countdown, purse display or 3D animation state.

## WebSocket security

Authenticate connection, authorize auction subscription and validate origin. Limit message size, rate and connection count. Prefer client-to-server messages for non-authoritative commands only; bid commands should use the documented authenticated command endpoint unless a WebSocket command protocol is separately threat-modeled. Revalidate session revocation and membership. Send only the data the participant is entitled to see.

## Application security

- Strict Pydantic validation and bounded inputs.
- Parameterized ORM queries.
- CORS allowlist; no wildcard credentials.
- TLS in deployment.
- CSP and secure response headers.
- File upload size/type/content validation if uploads are introduced.
- Avoid rendering untrusted commentary as HTML.
- Redact passwords, tokens and sensitive session data from logs.
- Dependency pinning, lockfiles, vulnerability review and license review.
- Backup encryption, access controls and restore tests.

## Threat scenarios to test

Account takeover, refresh-token replay, session fixation, broken object-level authorization, seat impersonation, bid replay, concurrent bid race, stale timer acceptance, WebSocket room leakage, event replay, purse underflow, duplicate player acquisition, malicious player data and dependency compromise.
