# 3D Hall Asset Register

Model files for the 3D auction hall live here, grouped by category:

| Folder | Contents |
| --- | --- |
| `characters/` | People such as the auctioneer and franchise representatives |
| `environment/` | Venue architecture and furniture |
| `props/` | Small objects such as paddles or gavels (none yet) |

## Rules for adding a model

1. Use only original work or assets under a licence that allows use in this project (for example CC0 or CC BY with attribution). No IPL logos, team crests, broadcast graphics, real players, officials or celebrities.
2. Prefer binary `.glb`. Compress meshes with Draco or meshopt and keep textures at 1024 px or smaller (512 px for small props).
3. Aim for under 15k triangles for a character and under 1 MB per file.
4. Register the file in `frontend/src/lib/hallAssets.ts` by setting the slot `url` (for example `/models/characters/auctioneer.glb`). The slot `targetHeight` keeps the scale correct.
5. Add a row to the inventory below before committing.

If a registered file is missing or fails to load, the hall draws its original procedural geometry instead.

## Inventory

| Slot | File | Source | Licence | Size |
| --- | --- | --- | --- | --- |
| `auctioneer` | None (procedural) | Original code in `features/hall/characters.tsx` | Project original | 0 bytes |
| `representative` | None (procedural) | Original code in `features/hall/characters.tsx` | Project original | 0 bytes |
| Hall architecture, screen, audience | None (procedural) | Original code in `features/hall/HallScene.tsx` | Project original | 0 bytes |

All textures, including the screen, banners, name plates and carpet, are drawn at runtime on canvases. No image files are shipped.
