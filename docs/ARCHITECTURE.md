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
