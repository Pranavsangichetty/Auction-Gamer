# Deployment Guide

This guide covers running Auction Gamer outside local development. Nothing here has been deployed to a public environment. The configuration was validated locally: `docker compose config` and the application test suites. Read section 8 before going live.

## 1. Services

| Service | Role | Image or command |
| --- | --- | --- |
| `postgres` | PostgreSQL 16, the only data store | `postgres:16-alpine`, no published port |
| `migrate` | One-shot job: `alembic upgrade head`, then imports the committed 2026 and 2025 datasets (both idempotent) | `backend/Dockerfile` |
| `api` | FastAPI on Uvicorn, port 8000, private network only | `backend/Dockerfile`, `AUCTION_CLOCK_ENABLED=false` |
| `worker` | The auction clock and AI bidding (`python -m app.auctions.worker`). Several may run; an advisory lock lets one act at a time | `backend/Dockerfile` |
| `web` | Next.js production server on port 3000. It proxies `/api/v1/*` to `api`, so the browser sees one site | `frontend/Dockerfile` |

All five are defined in `docker-compose.prod.yml`.

## 2. Environment Variables

Copy `.env.production.example` to `.env.production` and replace every value. Never commit the copy; `.gitignore` excludes `.env*` files.

| Variable | Required | Notes |
| --- | --- | --- |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Yes | Database credentials. Use a long random password |
| `JWT_SECRET` | Yes | At least 32 random characters; startup fails on a short or placeholder value. Changing it signs everyone out |
| `PUBLIC_ORIGIN` | Yes | The https origin users open, for example `https://auction.example.com`. It becomes `CORS_ALLOWED_ORIGINS` and `TRUSTED_ORIGINS` |
| `PUBLIC_HOST` | Yes | Host name of `PUBLIC_ORIGIN`. It is added to `ALLOWED_HOSTS` |
| `LOG_LEVEL` | No | Default `INFO` |
| `WEB_PORT` | No | Loopback port for the reverse proxy. Default `3000` |

The API refuses to start in production if `COOKIE_SECURE` is false, if `TRUSTED_ORIGINS` is empty, if any origin is `http://` or if `ALLOWED_HOSTS` contains `*`. Every other backend setting and its default is in `backend/.env.example` and `backend/app/core/config.py`.

## 3. Startup Procedure

```bash
cp .env.production.example .env.production      # then edit every value
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
docker compose -f docker-compose.prod.yml --env-file .env.production ps
```

Start-up order:
1. `postgres` starts first.
2. `migrate` waits for `postgres` to be healthy, then runs once.
3. `api` and `worker` start only after `migrate` succeeds.
4. `web` starts once `api` is healthy.

### TLS
Put a TLS-terminating reverse proxy (for example Caddy or nginx) on the host in front of `127.0.0.1:${WEB_PORT}`. It must:
- forward WebSocket upgrades for `/api/v1/auctions/*/ws`
- set `X-Forwarded-For` and `X-Forwarded-Proto`

The refresh cookie is `Secure` and `SameSite=Strict`, so the site must be served over https.

## 4. Migrations

- Migrations live in `backend/alembic/versions` and are applied by the `migrate` service on every deploy.
- `alembic upgrade head` is a no-op when the database is current.
- Applied migrations are never edited. A schema change always adds a new revision.
- Before upgrading, take a backup (section 6).
- To roll back one revision: `docker compose -f docker-compose.prod.yml --env-file .env.production run --rm migrate alembic downgrade -1`. A downgrade drops the tables that revision added, together with their rows. For example, downgrading `0010_tournaments` deletes every tournament. Back up first.

## 5. Health Checks and Logs

| Endpoint | Meaning |
| --- | --- |
| `GET /api/v1/health` | Liveness: the process is serving |
| `GET /api/v1/health/ready` | Readiness: `200` when the database answers, `503` otherwise. Used by the `api` healthcheck |

All services log one JSON object per line to stdout. Read the logs with `docker compose logs -f api worker`.

| Log `msg` | Meaning |
| --- | --- |
| `request` | One access log line per request (method, path, status, duration, `request_id`) |
| `request rejected` | Every handled API error with its `code` and status. Logged as WARNING for 401, 403 and 429, otherwise INFO |
| `ws opened`, `ws rejected`, `ws closed` | WebSocket lifecycle with `auction_id`, the close code or reason and the connection length |
| `refresh_token_reuse_detected` | A rotated refresh token was replayed and its session family was revoked |
| `Unhandled error` | An unexpected server error, with its stack trace |
| `auction clock tick failed`, `CFAI coordinator failed …` | Worker failures. The worker keeps running and retries on the next tick |

Log fields named like `password`, `token`, `authorization` or `cookie` are redacted. Request bodies are never logged.

## 6. Backup and Recovery

All game state is in PostgreSQL. Back up the whole database:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec -T postgres \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > auction_gamer_$(date +%F).dump
```

To restore into an empty database:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.production exec -T postgres \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < backup.dump
```

- Test restores regularly on a separate machine.
- The `postgres_data` volume holds the live data; deleting it deletes everything.
- After a database restart the API reconnects by itself, because connections are pre-pinged. Connected browsers reconnect and rebuild their state from a fresh snapshot.

## 7. Shutdown

`docker compose … down` stops the services and keeps the database volume.

On shutdown:
- **API:** it stops the clock and the event listener.
- **Worker:** it stops after its current tick on SIGTERM. A grace period of 20 seconds is configured.
- **Browsers:** open WebSocket clients reconnect once the API is back.

## 8. Before a Real Public Launch

These are not solved by this configuration:

- **Rate limiting:** the limits are per process and in memory. With more than one `api` replica, move them to a shared store first. Keep one `api` replica until then.
- **Proxy headers:** Uvicorn trusts `X-Forwarded-For` from any peer (`--forwarded-allow-ips "*"`). That is safe only because the `api` port is not published. If you change the network layout, set it to the proxy's address.
- **CSP:** the frontend Content Security Policy still allows `'unsafe-inline'` scripts, which Next.js needs until nonce-based CSP is adopted.
- **Process:** no external monitoring, alerting or uptime checks are configured. Add them.
- **Process:** no automated backup schedule is configured. Add one.
- **Review:** no independent security review or penetration test has been done.
