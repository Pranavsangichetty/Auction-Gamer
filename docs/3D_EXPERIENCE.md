# Immersive 3D Auction Experience

## Art direction

Create a premium televised auction hall: a central auctioneer podium, ten franchise tables, large player presentation wall, restrained arena lighting, broadcast-style graphics and crowd ambience. WCC2 is a broad reference for energy and clarity only. Do not copy its models, UI, branding, sound, animations or protected visual identity.

## Scene specification

- **Auction hall:** original architectural design, modular seating, stage, LED wall, lighting rigs and crowd silhouettes.
- **Auctioneer:** original stylized or realistic character rig with idle, speaking, pointing and gavel animations.
- **Franchise representatives:** distinct original rigs at ten tables; table colors/logos must use licensed or user-provided marks. Avoid official team logos unless rights are cleared.
- **Player presentation:** large portrait/card surface, name, verified role, nationality, base price and sourced statistics with provenance-aware labels.
- **Paddles:** per-franchise paddle prop with raise/lower animation and current bid highlight.
- **Bid visualization:** animated price counter, leading franchise indicator and countdown ring.
- **Lot resolution:** sold/unsold state, gavel animation, subtle lighting/crowd response and result banner.
- **Camera system:** wide establishing shot, auctioneer close-up, player card, bidding table focus and result shot.
- **Audio:** original/licensed crowd beds, gavel, paddle movement, room tone and accessible mute controls.
- **Accessibility:** captions for commentary, reduced-motion mode, audio controls and color-independent status cues.

## Presentation-only rule

The 3D client receives server events and renders them. It does not decide:
- whether a bid is legal
- which bid is highest
- whether a timer has expired
- whether a lot is sold
- whether a purse is sufficient
- which player belongs to a franchise

The backend commits state first. Animation follows committed event sequence numbers. If rendering lags, the client catches up from the latest snapshot.

## Performance tiers

1. **High:** full R3F scene, detailed models, shadows, post-processing and crowd animation.
2. **Medium:** simplified geometry, baked lighting, instancing, limited animated crowd and reduced post-processing.
3. **Low / fallback:** fully functional 2D auction floor with franchise tiles, player card, bid ladder, countdown and live event feed. User must be able to complete the auction without WebGL.

## Asset pipeline

- Model in Blender; export GLB/GLTF.
- Use PBR materials and consistent real-world scale.
- Prefer optimized meshes, texture atlases, compressed textures and LODs.
- Track source `.blend`, export settings, asset version and license in an asset manifest.
- Original assets must be created for this project. Third-party assets require documented license, attribution and redistribution permission.
- Never include unlicensed IPL logos, player likenesses, broadcast graphics or copied game assets.

## Frontend implementation notes

Use React Three Fiber for scene composition, Drei only where appropriate and Framer Motion for DOM overlays/transitions. Keep auction state in typed application state fed by REST snapshots and WebSocket events. Scene components receive read-only props. Respect `prefers-reduced-motion`, device capability and context-loss recovery.
