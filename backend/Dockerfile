# Auction Gamer API image. Build from the repository root so the committed IPL datasets in
# data/ are available to the importer:  docker build -f backend/Dockerfile -t auction-gamer-api .
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

RUN pip install --no-cache-dir "uv>=0.9,<1" \
    && useradd --create-home --uid 10001 app

WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/ ./
COPY data/ /srv/data/

USER app
EXPOSE 8000

# Proxy headers are trusted because the API port is only reachable inside the private
# network (see docker-compose.prod.yml); the frontend proxy sets X-Forwarded-For.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]
