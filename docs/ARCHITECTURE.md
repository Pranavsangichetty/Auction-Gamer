# System Architecture

## Logical topology

```text
Next.js 15 client
  ├─ Auction floor UI / 2D fallback
  ├─ React Three Fiber scene (presentation only)
  ├─ REST client (commands and queries)
  └─ WebSocket client (committed state events)
             │ HTTPS / WSS
             ▼
FastAPI application (authoritative)
  ├─ Authentication and session service
  ├─ Room and participant service
  ├─ Auction orchestration / rules engine
  ├─ Bid command handler
  ├─ CFAI strategy service (deterministic)
  ├─ Event publisher / WebSocket gateway
  └─ Reporting and replay service
             │
             ▼
PostgreSQL + SQLAlchemy 2 + Alembic
  ├─ transactional auction state
  ├─ immutable bid/result history
  ├─ AI decisions and simulation runs
  └─ outbox/event records
```

## Deployment recommendation

Start with a modular monolith: one FastAPI deployment with explicit domain boundaries, one PostgreSQL database and a separately scalable worker process for AI evaluation and simulation jobs. Split services only when measured load or operational isolation requires it. Do not make Snowflake Cortex Code a runtime dependency.

Suggested local services: frontend dev server, API server, PostgreSQL and optional Redis for ephemeral fan-out/rate limiting. PostgreSQL remains the source of truth. Redis must never become the only copy of bids, purse or auction state.

## Backend domain modules

- `app/core/`: settings, logging, security primitives, clock abstraction
- `app/api/v1/`: versioned routers and request/response schemas
- `app/auth/`: registration, login, token rotation, session revocation
- `app/users/`: user profile and account lifecycle
- `app/franchises/`: canonical franchise registry and branding metadata
- `app/players/`: canonical players, season statistics and data provenance
- `app/data_import/`: staged source imports, validation, discrepancy reports and dataset version promotion
- `app/rooms/`: room lifecycle, seat allocation and readiness
- `app/auctions/`: aggregate, lot lifecycle, rules profile and orchestration
- `app/bidding/`: bid command validation and atomic commit
- `app/ai/`: profiles, feature extraction, valuation, strategy and reason codes
- `app/simulation/`: seeded simulation runner, metrics and experiment registry
- `app/realtime/`: authenticated WebSocket connections and event delivery
- `app/squads/`: roster legality and playing XI evaluation
- `app/audit/`: append-only decision and administrative audit events
- `app/db/`: SQLAlchemy models, repositories and unit-of-work
- `alembic/`: forward-only schema migrations

## Frontend module boundaries

- `src/app/`: route segments and layouts
- `src/features/lobby/`: room creation, joining and seat selection
- `src/features/auction/`: auction state, bid controls, lot presentation
- `src/features/squad/`: roster, purse and role balance
- `src/features/results/`: results and replay views
- `src/features/auth/`: login, registration and session state
- `src/scene/`: R3F scene, cameras, lighting and animation controllers
- `src/components/ui/`: accessible reusable controls
- `src/lib/api/`: typed API client
- `src/lib/realtime/`: WebSocket lifecycle, reconnect and event reducer
- `src/lib/state/`: client presentation state only
- `src/types/`: generated or shared API types

## Command/query and real-time model

REST commands mutate state. WebSockets distribute committed events. A client never submits a new authoritative auction state snapshot.

Example commands:
- `POST /api/v1/rooms`
- `POST /api/v1/rooms/{room_id}/join`
- `POST /api/v1/auctions/{auction_id}/lots/{lot_id}/bids`
- `POST /api/v1/rooms/{room_id}/ready`
- `GET /api/v1/auctions/{auction_id}/state`
- `GET /api/v1/auctions/{auction_id}/results`

Example events:
- `auction.started`
- `lot.presented`
- `bid.accepted`
- `bid.rejected` (private command response, not necessarily broadcast)
- `lot.timer_extended`
- `lot.sold`
- `lot.unsold`
- `purse.updated`
- `squad.updated`
- `auction.completed`

Every event includes `event_id`, `auction_id`, monotonic `sequence`, `ruleset_version`, `occurred_at` and a minimal payload. Clients detect sequence gaps and fetch a fresh snapshot.

## Atomic bidding

Within one database transaction:
1. Lock the auction/lot and affected franchise purse row (`SELECT ... FOR UPDATE`) or use a serializable strategy with bounded retry.
2. Verify auction status, active lot, current server deadline and bid increment.
3. Verify participant owns the franchise seat and is authorized.
4. Verify purse, remaining squad slots and overseas constraints.
5. Verify bid is strictly valid against current price and configured increment.
6. Insert immutable bid row with idempotency key.
7. Update current lot leader/current price and authoritative deadline if extension policy applies.
8. Insert outbox event and commit.

Only after commit may the event publisher broadcast `bid.accepted`. Duplicate idempotency keys return the original result. A rejected bid changes no state. Competing bids serialize on the same lot. The server clock, not browser time, decides deadline eligibility.

## Timers and workers

Persist `started_at`, `deadline_at`, `resolved_at` and state transitions. Use a worker/scheduler to resolve expired lots. A timer tick displayed by clients is derived from server deadline. On restart, workers resume from persisted state. Define a single-writer/lease mechanism for each active auction to prevent duplicate resolution.

## Production architecture review (updated in Phase 3.2)

Phase 3.1 recorded three limitations. Phase 3.2 fixed the first two; the third remains.

**1. Auction clock: fixed in Phase 3.2 (one residual risk remains).**
- *Exactly one clock:* every clock, whether in-process or the dedicated worker (`python -m app.auctions.worker`), must hold the PostgreSQL session advisory lock `CLOCK_LOCK_KEY` before it closes a lot. Any number of processes can run a clock; one acts and the rest wait as standbys. If the holder's process or connection dies, PostgreSQL releases the lock and a standby takes over on its next attempt.
- *Database time:* the holder judges expiry against `clock_timestamp()` from the database, not the host clock.
- *Still safe as before:* `hammer` locks the auction row and re-checks the lot, so even a stray second writer cannot sell a lot twice.
- *Residual:* lot deadlines are still *set* by the API process that opens bidding or accepts a bid, using its host clock. Skew between an API host and the database therefore still shifts a deadline by that skew. Keep hosts on NTP; moving deadline arithmetic into SQL is the next step.
- *Recommended production layout:* API processes run with `AUCTION_CLOCK_ENABLED=false`, and one or more workers run the clock. Local development may keep the in-process clock; with the lease this is safe for any number of processes.
- *Verified by:* `test_clock_lease_is_exclusive_and_fails_over` and `test_two_processes_share_events_and_one_clock` (two real Uvicorn processes with both clocks enabled; a lot closes exactly once).

**2. WebSocket tickets: fixed in Phase 3.2.** The first connection records the ticket's `jti` in `ws_ticket_uses` (primary key, migration `0005`), and any reuse is rejected with close code 4401, in every process. Real Uvicorn reports the refusal as an HTTP 403 handshake response because the socket closes before it is accepted. A ticket rejected for another reason (wrong auction, revoked session) is not consumed. Expired rows are purged on each new connection.

**Cross-process fan-out: added in Phase 3.2.** An `AFTER INSERT` trigger on `auction_events` calls `pg_notify('auction_events', auction_id)`. PostgreSQL delivers the notification only when the writing transaction commits, so a rolled-back write never notifies anyone. Every API process runs one `LISTEN` thread that wakes its local sockets. The fallback poll (`AUCTION_WS_POLL_SECONDS`, default 1 s) still guarantees delivery while the listener reconnects. The two-process test sets that poll to 30 s and still sees cross-process delivery in under 5 s.

**3. Accelerated-round nomination: still not modelled.** `start_next_round` re-presents every unsold player of the current round in list order. No official source reviewed in Phase 3.2 describes accelerated rounds, so rule R-23 stays `UNCONFIRMED`. *Requirement:* once official rules are sourced, add a nomination window with per-franchise limits and a nomination event before the round's lots are created.

## API conventions

- Pydantic request schemas with strict bounds and enums.
- Money is a 64-bit integer in whole paise end to end, including JSON (`*_paise` fields). Never binary float. Display formatting (₹25 lakh, ₹2 crore) is a presentation concern; see `DATABASE.md`.
- Explicit API versioning and stable error codes.
- Pagination for history and logs.
- Correlation IDs across HTTP, worker and WebSocket events.
- OpenAPI-generated TypeScript types where practical.

## Operational boundaries

- CoCo is used to author, inspect and test source code.
- No CoCo runtime calls are required to play the game.
- LLMs may generate optional auctioneer commentary from already-committed public state. Commentary is non-authoritative, rate-limited and safely fallbacks to templates.
