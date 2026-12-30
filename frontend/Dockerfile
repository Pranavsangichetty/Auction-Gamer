# Auction Gamer web image. API_ORIGIN is read when Next.js builds its rewrites, so it is a
# build argument:  docker build -f frontend/Dockerfile --build-arg API_ORIGIN=http://api:8000 .
FROM node:20-alpine AS build
WORKDIR /srv/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ARG API_ORIGIN=http://api:8000
ENV API_ORIGIN=$API_ORIGIN NEXT_TELEMETRY_DISABLED=1
RUN npm run build && npm prune --omit=dev

FROM node:20-alpine
WORKDIR /srv/frontend
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
COPY --from=build --chown=node:node /srv/frontend ./
USER node
EXPOSE 3000
CMD ["npx", "next", "start", "-p", "3000"]
