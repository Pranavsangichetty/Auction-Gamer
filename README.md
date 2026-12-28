# Auction Gamer — Cortex Code Starter Pack

**Purpose:** A phase-gated engineering blueprint for an immersive IPL 2026 mini-auction simulation. This pack is a specification and scaffold, not a claim that a playable application or verified player database already exists.

## Product constraints

- Exactly **10 franchise seats** in every auction. Human seats may be 1–10; all vacant seats are filled by AI.
- Modes are derived from seat allocation: Solo (1 human), Hybrid (2–9 humans), Multiplayer (10 humans).
- The authoritative game backend is FastAPI + PostgreSQL. Snowflake Cortex Code (CoCo) is a development assistant only.
- The initial rules profile is the **IPL 2026 mini-auction**. Mega-auction retention/RTM mechanics must not be silently imported.
- All authoritative bids, clocks, lot transitions, purse deductions and results are server-side.
- Permanent copy rule: **no Oxford comma** in user-facing copy, documentation or comments.

## Current status

Phases 1 (foundation and authentication) and 2 (IPL 2026 data foundation) are implemented. See `docs/PHASE_1_COMPLETION_REPORT.md` and `docs/PHASE_2_COMPLETION_REPORT.md`. There is no auction bidding, AI or 3D yet.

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
uv run python -m app.data_import.cli import   # load the IPL 2026 dataset (idempotent)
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
cd backend;  uv run ruff check . ; uv run pytest
cd frontend; npm run lint ; npm run typecheck ; npm run build
```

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
