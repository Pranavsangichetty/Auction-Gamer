# Frontend Setup Guide

## Target

Next.js 15, TypeScript, Tailwind CSS, Three.js, React Three Fiber and Framer Motion where useful. Frontend is a presentation client, not an authority for auction rules.

## Setup (implemented in Phase 1)

Requirements: Node.js 20.9 or newer (verified with Node 24.18 and npm 11.16) and a running backend on `127.0.0.1:8000`.

```powershell
cd frontend
Copy-Item .env.example .env.local   # API_ORIGIN is server-side only
npm ci                              # installs exactly what package-lock.json pins
npm run dev                         # http://localhost:3000
```

| Task | Command |
|---|---|
| Lint | `npm run lint` |
| Type check | `npm run typecheck` |
| Production build | `npm run build` then `npm start` |
| Dependency audit | `npm audit` |

### How it talks to the API

- `next.config.ts` rewrites `/api/v1/*` to `API_ORIGIN`, so the browser sees one origin (same-site deployment). No `NEXT_PUBLIC_*` variables are needed.
- `src/lib/api/client.ts` keeps the access token in memory only and refreshes it through the HttpOnly cookie. Refresh is single-flight because the server treats a second use of a rotated refresh token as theft.
- `src/features/auth/AuthProvider.tsx` restores the session on load. `RequireAuth` guards protected pages for UX; the API enforces authorization regardless.
- Dependency versions are pinned exactly. `overrides.postcss` lifts the PostCSS copy bundled with Next.js 15.5 to a patched release (see the Phase 1 report).

Three.js, React Three Fiber and Framer Motion are not installed yet. They arrive with the 3D phase.

### Pages (Phase 2)

| Route | Purpose |
|---|---|
| `/franchises` and `/franchises/[code]` | Franchise directory and detail (purse, squad, releases) |
| `/players` and `/players/[id]` | Player directory with search, filters and pagination; player profile |
| `/auction/2026` | IPL 2026 auction overview, results and source disagreements |

All data pages require sign-in. Money arrives from the API as integer paise and is formatted by `src/lib/format.ts` with integer arithmetic only.

## Original bootstrap guidance

1. Use the Node.js version supported by the chosen Next.js 15 release.
2. Create the app with TypeScript and Tailwind enabled.
3. Pin dependencies and commit the lockfile.
4. Configure a typed API base URL and WebSocket URL through public environment variables.
5. Build the 2D auction floor first. Add the 3D scene only after server event contracts stabilize.

Example:
```bash
npx create-next-app@15 frontend --typescript --tailwind --eslint --app
cd frontend
npm install three @react-three/fiber @react-three/drei framer-motion
npm run dev
```

Review and pin compatible versions before committing. Do not store secrets in `NEXT_PUBLIC_*` variables.

## Target structure

```text
frontend/
  src/
    app/
    features/
      lobby/
      auction/
      squad/
      results/
      auth/
    scene/
      components/
      cameras/
      animation/
      audio/
    components/ui/
    lib/api/
    lib/realtime/
    lib/state/
    types/
  public/
    models/
    textures/
    audio/
  tests/
```

## Client rules

- REST commands request mutations; WebSockets deliver committed events.
- Keep a sequence cursor and recover from gaps using a fresh state snapshot.
- Treat server bid acceptance/rejection as authoritative.
- Countdown is display-only and derived from server deadline.
- Provide keyboard-accessible bid controls and reduced-motion support.
- Always provide a fully playable 2D fallback if WebGL is unavailable or performance is low.
- Never calculate final winner, purse settlement or lot status in the browser.
