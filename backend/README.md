# Backend Setup Guide

## Target

Python FastAPI, PostgreSQL, SQLAlchemy 2, Alembic, Pydantic and WebSockets. FastAPI is the authority for identity, permissions, auction state, bid validation, timers and settlement.

## Suggested bootstrap

1. Install a supported Python version selected during Phase 0 and create a virtual environment.
2. Create a pinned dependency file and lock strategy. Do not install unreviewed packages.
3. Add local PostgreSQL configuration through environment variables. Never commit credentials.
4. Create a FastAPI app factory with `/health` and `/ready` endpoints.
5. Add SQLAlchemy 2 session management and Alembic configuration.
6. Add structured logging, request IDs and settings validation.
7. Add tests and CI before implementing auction features.

Example local commands (adapt to the approved Python/package manager):
```bash
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install fastapi uvicorn sqlalchemy alembic psycopg[binary] pydantic-settings
uvicorn app.main:app --reload
```

Do not treat this example as a locked production dependency set. Pin and audit exact versions before use.

## Suggested structure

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

## Engineering rules

- Use Pydantic schemas at API boundaries.
- Use SQLAlchemy 2 typed models and repositories.
- Use Alembic forward migrations only. Never edit an applied migration.
- Use 64-bit integer paise for money (Python `int`, PostgreSQL `BIGINT`). Never use `float`.
- Inject a clock for deterministic tests.
- Commit bid + state update + outbox event atomically.
- Use the same bid validator for humans and AI.
- Do not add Supabase.
