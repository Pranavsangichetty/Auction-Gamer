# Auction Gamer

**Purpose:** An immersive IPL auction game. Ten franchises bid in a live, server-authoritative auction against each other and against six AI personalities. The completed squads can then compete in a tournament.

## Product constraints

- Exactly **10 franchise seats** in every auction. Human seats may be 1–10; all vacant seats are filled by AI.
- Modes are derived from seat allocation: Solo (1 human), Hybrid (2–9 humans), Multiplayer (10 humans).
- The authoritative game backend is FastAPI + PostgreSQL. Snowflake Cortex Code (CoCo) is a development assistant only.
- The initial rules profile is the **IPL 2026 mini-auction**. Mega-auction retention/RTM mechanics must not be silently imported.
- All authoritative bids, clocks, lot transitions, purse deductions and results are server-side.
- Permanent copy rule: **no Oxford comma** in user-facing copy, documentation or comments.

## Current status

Phases 0 to 10 are implemented. Each phase has a report in `docs/` (for example `docs/PHASE_10_COMPLETION_REPORT.md`):
- Authentication and the IPL 2026 and 2025 data foundations.
- The live auction engine with a server clock and WebSockets.
- CFAI bidding and the simulation laboratory.
- Solo, Hybrid and Multiplayer rooms.
- The 3D auction hall with a 2D fallback.
- Final results and the squad viewer.
- Tournaments.
- Production readiness.

The 2022 to 2025 and 2027 seasons are registered, but only IPL 2026 is playable. Seasons without verified rules and data are never shown as playable.

## Quick start (local development)

Requirements: Docker Desktop, Python 3.13, uv and Node.js 20.9 or newer.

```powershell
# 1. Database (PostgreSQL 16 on 127.0.0.1:5434)
Copy-Item .env.example .env            # then set POSTGRES_PASSWORD
docker compose up -d --wait

# 2. Backend API (http://127.0.0.1:8000)
cd backend
Copy-Item .env.example .env            # set DATABASE_URL, TEST_DATABASE_URL and JWT_SECRET
uv sync
uv run alembic upgrade head
uv run python -m app.data_import.cli import --season 2026   # load the datasets (idempotent)
uv run python -m app.data_import.cli import --season 2025
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# 3. Frontend (http://localhost:3000), in a second terminal
cd frontend
Copy-Item .env.example .env.local
npm ci
npm run dev
```

Open http://localhost:3000. The frontend proxies `/api/v1/*` to the API so the browser sees a single site.

Checks:

```powershell
cd backend;  uv run ruff check . ; uv run pytest ; uv run alembic check
cd frontend; npm test ; npm run lint ; npm run typecheck ; npm run build
# Browser suites (start their own API on the test database and a dev server):
npm run test:e2e ; npm run test:e2e:rooms ; npm run test:e2e:live ; npm run test:e2e:results
```

## Production

`docker-compose.prod.yml` runs PostgreSQL, a migration job, the API, the auction worker and the web server. See `docs/DEPLOYMENT.md` for:
- environment variables
- the startup and migration procedure
- health checks and logging
- backup and recovery
- what must be done before a public launch

Nothing has been deployed publicly.

See `backend/README.md`, `frontend/README.md` and `docs/SECURITY.md` for details.

## Pack contents

- `CORTEX_CODE_PROMPT.md`: Phase 0 audit prompt to paste into Cortex Code.
- `docs/`: product, architecture, auction rules, CFAI, simulation, 3D, data, security, testing and roadmap specifications.
- `data/ipl_2026/`: IPL 2026 facts extracted from official sources, each row with its source and verification status, plus header-only templates. Raw source documents are not committed. See `data/ipl_2026/README.md`.
- `backend/`: FastAPI API with authentication, SQLAlchemy 2 models and Alembic migrations.
- `frontend/`: Next.js 15 web client.
- `assets/`: 3D asset guidance (no assets yet).
- `docker-compose.yml` and `infra/`: local PostgreSQL 16.

## First steps

1. Extract this ZIP into a dedicated project workspace. Keep the ZIP as an untouched baseline.
2. Open the extracted folder in Snowflake Cortex Code.
3. Paste the full contents of `CORTEX_CODE_PROMPT.md` as the first task.
4. Allow **Phase 0 only**. Review its audit report, proposed architecture and any narrowly scoped fixes.
5. Approve Phase 1 explicitly in a new instruction. Do not ask CoCo to execute the entire roadmap in one run.
6. Keep source data out of production until provenance, schema validation and human review are complete.

## Important data/rules caveat

The IPL's public 2026 auction page and media advisory provide useful historical facts about the event, team purse snapshots and aggregate results. The game must store rule parameters as a versioned `auction_ruleset`, and distinguish an official rule from a game-simulation assumption. See `docs/AUCTION_RULES.md` and `docs/IPL_2026_DATA.md`. Never treat a press summary or a franchise article as a substitute for the governing regulation where an exact legal interpretation matters.

## Suggested first deliverable

A Phase 0 audit report containing:
- workspace inventory and detected stack
- current functionality and test baseline
- architecture and threat-model findings
- proposed authentication and session design
- dependency and migration audit
- verified issues versus recommendations
- exact files changed, why they changed and test commands/results
- explicit statement that work stopped at Phase 0
