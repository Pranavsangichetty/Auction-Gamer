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
| `GET /api/v1/seasons` | bearer | Seasons with imported data |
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

### Data import (Phase 2)

```powershell
uv run python -m app.data_import.cli fetch            # cache official sources (git-ignored)
uv run python -m app.data_import.cli extract          # cached sources -> data/ipl_2026/*.csv
uv run python -m app.data_import.cli validate         # checks only
uv run python -m app.data_import.cli import --dry-run # full import, then roll back
uv run python -m app.data_import.cli import           # transactional and idempotent
uv run python -m app.data_import.cli grant-admin --email you@example.com
```

The committed CSVs are enough to import; `fetch` and `extract` are only needed to rebuild them from the official documents.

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
