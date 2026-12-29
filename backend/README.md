# Backend Setup Guide

## Target

Python FastAPI, PostgreSQL, SQLAlchemy 2, Alembic, Pydantic and WebSockets. FastAPI is the authority for identity, permissions, auction state, bid validation, timers and settlement.

## Setup (implemented in Phase 1)

Requirements: Python 3.13, uv 0.14 or newer and the PostgreSQL 16 container from the root `docker-compose.yml`.

```powershell
# From the project root: start PostgreSQL on 127.0.0.1:5434
Copy-Item .env.example .env          # set POSTGRES_PASSWORD
docker compose up -d --wait

cd backend
Copy-Item .env.example .env          # set DATABASE_URL, TEST_DATABASE_URL and JWT_SECRET
uv sync                              # creates .venv from the locked uv.lock
uv run alembic upgrade head          # applies forward migrations
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

The compose init script creates `auction_gamer_test` the first time the data volume is created. Tests refuse to run if `TEST_DATABASE_URL` is missing or equals `DATABASE_URL`.

### Commands

| Task | Command |
|---|---|
| Lint | `uv run ruff check .` |
| Format check | `uv run ruff format --check .` |
| Tests (needs PostgreSQL) | `uv run pytest` |
| Model and migration drift | `uv run alembic check` |
| New migration | `uv run alembic revision --autogenerate -m "describe change"` then review it by hand |

### Endpoints

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /api/v1/health` | none | Liveness |
| `GET /api/v1/health/ready` | none | Readiness including a database round trip |
| `POST /api/v1/auth/register` | origin + CSRF header | Create account and start a session |
| `POST /api/v1/auth/login` | origin + CSRF header | Start a session |
| `POST /api/v1/auth/refresh` | refresh cookie + origin + CSRF header | Rotate the refresh token and issue an access token |
| `POST /api/v1/auth/logout` | refresh cookie + origin + CSRF header | End the current session |
| `POST /api/v1/auth/logout-all` | bearer | End every session for the user |
| `GET /api/v1/auth/sessions` | bearer | List active sessions |
| `DELETE /api/v1/auth/sessions/{id}` | bearer + ownership | End one of your sessions |
| `GET /api/v1/users/me` | bearer | Current user profile |
| `GET /api/v1/franchises` | bearer | Franchise directory (`?active=`) |
| `GET /api/v1/franchises/{code}` | bearer | Franchise identity, season records, squad and releases (`?season=`) |
| `GET /api/v1/seasons` | bearer | Season registry 2022 to 2027 with format, verification, data status, mode eligibility and availability |
| `GET /api/v1/seasons/{year}` | bearer | One season with full historical and simulation eligibility (blockers, assumptions required, presets) |
| `GET /api/v1/seasons/{year}/rules` | bearer | Every ruleset version for the season with SHA-256 and verification; season-bound presets |
| `GET /api/v1/seasons/{year}/eligibility` | bearer | Historical and simulation eligibility with blocker codes |
| `GET /api/v1/seasons/{year}/franchises` | bearer | Per-franchise purse and squad position |
| `GET /api/v1/players` | bearer | Paginated player search and filters (see below) |
| `GET /api/v1/seasons/{year}/players` | bearer | Same as `/players` scoped to a season |
| `GET /api/v1/players/{id}` | bearer | Player profile, auction history, rosters, conflicts and duplicate flags |
| `GET /api/v1/players/{id}/statistics` | bearer | Season statistics (none imported yet; reported as missing) |
| `GET /api/v1/seasons/{year}/auction/overview` | bearer | Computed and published auction figures, purses, top buys, conflicts and sources |
| `GET /api/v1/seasons/{year}/auction/results` | bearer | Paginated auction results (`?outcome=&franchise=&overseas=&role=&q=`) |
| `GET /api/v1/admin/data-quality` | bearer + admin role | Source conflicts, identity flags and import runs |

Player filters: `q`, `role` (`BATTER`, `BOWLER`, `ALL_ROUNDER`, `WICKETKEEPER`), `overseas` (`true` or `false`), `capped` (`CAPPED`, `UNCAPPED`, `ASSOCIATE`), `franchise` (code), `outcome` (`SOLD`, `UNSOLD`), `acquisition` (`RETAINED`, `TRADE`, `AUCTION`), `pool` (`all`, `auction`, `squad`, `released`), `sort` (`name`, `price_desc`, `reserve_desc`), `page` and `page_size` (1 to 100). All money is integer paise.

Catalogue endpoints require sign-in because the data derives from BCCI material whose terms restrict redistribution. There is no HTTP import endpoint.

### Auction engine endpoints (Phase 3)

| Method and path | Who | Purpose |
|---|---|---|
| `GET /api/v1/auction-rulesets` | signed in | Rules with value, source, status and season; simulation presets |
| `POST /api/v1/auctions` | signed in | Create (caller becomes host). Optional `season_year` (default 2026 for Phase 3 clients), `auction_mode` or `rule_mode`, `ruleset_code`, `ruleset_version`, host seat and assumption preset |
| `GET /api/v1/auctions` | signed in | Auctions you host or sit in |
| `PUT /api/v1/auctions/{id}/configuration` | host | Rule mode, preset and overrides (before lock) |
| `POST /api/v1/auctions/{id}/join` | signed in + join code | Take a franchise seat |
| `POST /api/v1/auctions/{id}/participants/host-seat` | host | Host takes a seat |
| `POST /api/v1/auctions/{id}/participants/fill-ai` | host | Fill every free seat with an AI participant |
| `DELETE /api/v1/auctions/{id}/participants/{seat}` | host or seat owner | Leave or remove before lock |
| `GET /api/v1/auctions/{id}/readiness` | member | Readiness checks |
| `POST /api/v1/auctions/{id}/lock` | host | Freeze seats and rules; build purses, squads and 369 lots |
| `POST /api/v1/auctions/{id}/start` | host | Start |
| `POST /api/v1/auctions/{id}/lots/present` | host | Present the next queued player |
| `POST /api/v1/auctions/{id}/lots/{lot}/open` | host | Open bidding (starts the server clock) |
| `POST /api/v1/auctions/{id}/lots/{lot}/bids` | seated human | Bid with `amount_paise`, `expected_lot_version` and `idempotency_key` |
| `POST /api/v1/auctions/{id}/lots/{lot}/sell` and `/unsold` | host | Close the lot early (sale only to the highest bidder) |
| `POST /api/v1/auctions/{id}/lots/{lot}/withdraw` | host | Withdraw a player without bids |
| `POST /api/v1/auctions/{id}/pause` and `/resume` | host | Pause freezes the clock |
| `POST /api/v1/auctions/{id}/rounds/next` | host | Re-present unsold players when the rules allow |
| `POST /api/v1/auctions/{id}/complete` and `/cancel` | host | End the auction |
| `GET /api/v1/auctions/{id}/state` | member | Authoritative snapshot |
| `GET /api/v1/auctions/{id}/bids`, `/results` and `/events?after=` | member | Bid history, results and event log |
| `GET /api/v1/auctions/{id}/bid-rejections` | host | Rejected-bid audit log |
| `POST /api/v1/auctions/{id}/ws-ticket` | member | 60-second, single-use WebSocket ticket |
| `WS /api/v1/auctions/{id}/ws?ticket=` | member | Snapshot then live events; send `{"type":"resync","after":n}` to recover. A ticket opens one connection only |

The server clock closes expired lots even with no client connected. Any number of processes may enable it (`AUCTION_CLOCK_ENABLED`, default true): a PostgreSQL advisory lock lets exactly one act at a time, judging expiry by database time. For production, set `AUCTION_CLOCK_ENABLED=false` on API processes and run the dedicated worker:

```powershell
uv run python -m app.auctions.worker
```

Every committed auction event triggers `pg_notify`, and each API process listens (`AUCTION_REALTIME_LISTEN`, default true), so sockets on any process update immediately. `AUCTION_WS_POLL_SECONDS` (default 1) is the fallback poll.

### Data import (Phase 2)

```powershell
uv run python -m app.data_import.cli fetch            # cache official sources (git-ignored)
uv run python -m app.data_import.cli extract          # cached sources -> data/ipl_2026/*.csv
uv run python -m app.data_import.cli validate         # checks only
uv run python -m app.data_import.cli import --dry-run # full import, then roll back
uv run python -m app.data_import.cli import           # transactional and idempotent
uv run python -m app.data_import.cli import --season 2025  # IPL 2025 (Phase 3.2); every command takes --season
uv run python -m app.data_import.cli grant-admin --email you@example.com
```

The committed CSVs for 2026 and 2025 are enough to import; `fetch` and `extract` are only needed to rebuild them from the official documents.

Errors always use `{"error": {"code", "message", "request_id"}}`. Interactive docs are at `/docs` outside production.

## Target structure

```text
backend/
  app/
    main.py
    core/
    api/v1/
    auth/
    users/
    franchises/
    players/
    data_import/
    rooms/
    auctions/
    bidding/
    squads/
    ai/
    simulation/
    realtime/
    audit/
    db/
  alembic/
    versions/
  tests/
    unit/
    integration/
    security/
    simulation/
  pyproject.toml
  alembic.ini
  .env.example
```

Modules implemented so far: `core`, `api/v1`, `auth`, `users` and `db`. The rest arrive in later phases.

## Engineering rules

- Use Pydantic schemas at API boundaries.
- Use SQLAlchemy 2 typed models and repositories.
- Use Alembic forward migrations only. Never edit an applied migration.
- Use 64-bit integer paise for money (Python `int`, PostgreSQL `BIGINT`). Never use `float`.
- Inject a clock for deterministic tests.
- Commit bid + state update + outbox event atomically.
- Use the same bid validator for humans and AI.
- Do not add Supabase.
