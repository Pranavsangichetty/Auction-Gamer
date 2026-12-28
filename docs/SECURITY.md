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
