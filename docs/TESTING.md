# Testing Strategy

## Test layers

### Backend unit tests
- auction state machine transitions
- bid increments and boundary values
- purse arithmetic and slot checks
- role and overseas constraints
- walk-away ceiling and CFAI reason codes
- player-data validation and provenance
- token rotation and session revocation
- seeded deterministic decisions

### Backend integration tests
- PostgreSQL transaction behavior and row locking
- simultaneous bids on one lot
- duplicate idempotency keys
- sale settlement and purse deduction
- room creation with 1–10 human seats and automatic AI fill
- WebSocket authorization, event ordering and reconnect snapshot
- worker restart and idempotent lot resolution
- Alembic upgrade from supported prior schema

### Frontend tests
- lobby and seat allocation display
- typed REST error handling
- WebSocket reconnect and sequence-gap recovery
- bid controls reflect server acceptance/rejection
- 2D fallback can complete a full auction
- 3D presentation follows server event sequence
- keyboard and reduced-motion behavior

### Security tests
- unauthenticated access
- cross-user and cross-room resource access
- refresh-token replay and revocation
- CSRF/origin policy
- rate limiting
- WebSocket subscription authorization
- concurrent bid races and deadline boundaries
- malformed payload and oversized message handling

### Simulation tests
Follow `AI_SIMULATION_LAB.md`. Use fixed seeds, versioned datasets and holdout seeds. Preserve failing traces.

## Deterministic test requirements

Inject a clock abstraction into auction domain services. Never sleep in unit tests to simulate countdowns. Use a seeded PRNG and explicit strategy version. Fix all data fixtures and hashes. A replay must reconstruct the same accepted bid sequence and final results.

## Test reporting standard

Every report includes:
- exact command
- working directory
- runtime/dependency versions
- start/end timestamp
- exit code
- passed/failed/skipped counts where available
- relevant failure excerpts
- tests not run and why

Do not state tests passed unless executed and observed. Static inspection is not a test. A test written but not executed is not a passing test.
