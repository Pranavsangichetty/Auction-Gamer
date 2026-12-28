# Frontend Setup Guide

## Target

Next.js 15, TypeScript, Tailwind CSS, Three.js, React Three Fiber and Framer Motion where useful. Frontend is a presentation client, not an authority for auction rules.

## Suggested bootstrap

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

## Suggested structure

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
