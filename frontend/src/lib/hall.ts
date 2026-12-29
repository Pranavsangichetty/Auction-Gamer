// Pure logic for the 3D auction hall: read-only view data, layout and camera framing.
// Nothing here touches Three.js so it stays testable in Node.

import type { Snapshot } from "./api/auction-types";

export interface HallView {
  status: string;
  playerName: string | null;
  role: string | null;
  country: string | null;
  isOverseas: boolean | null;
  basePricePaise: number | null;
  currentBidPaise: number | null;
  leadingFranchise: string | null;
  franchises: { code: string; isYou: boolean; leading: boolean }[];
}

/** The only auction data the scene receives. The 2D room stays authoritative. */
export function hallView(snap: Snapshot): HallView {
  const lot = snap.current_lot;
  const shown = !!lot && ["PLAYER_PRESENTED", "BIDDING_OPEN", "SOLD", "UNSOLD", "PAUSED"].includes(snap.auction.status);
  const leader = shown ? (lot?.leading_franchise_code ?? null) : null;
  return {
    status: snap.auction.status,
    playerName: shown ? lot!.player_name : null,
    role: shown ? (lot!.role ?? null) : null,
    country: shown ? (lot!.country ?? null) : null,
    isOverseas: shown ? lot!.is_overseas : null,
    basePricePaise: shown ? lot!.reserve_price_paise : null,
    currentBidPaise: shown ? lot!.current_bid_paise : null,
    leadingFranchise: leader,
    franchises: snap.participants.map((p) => ({ code: p.franchise_code, isYou: p.is_you, leading: p.franchise_code === leader })),
  };
}

export type Vec3 = [number, number, number];

/** Ten franchise tables in an arc facing the stage, which sits at the origin looking toward +z. */
export function seatLayout(count = 10, radius = 9, arcDegrees = 150): { position: Vec3; rotationY: number }[] {
  const arc = (arcDegrees * Math.PI) / 180;
  return Array.from({ length: count }, (_, i) => {
    const t = count === 1 ? 0 : i / (count - 1) - 0.5;
    const a = t * arc;
    const x = Math.sin(a) * radius;
    const z = Math.cos(a) * radius;
    return { position: [round(x), 0, round(z)], rotationY: round(a + Math.PI) };
  });
}

function round(n: number) {
  return Math.round(n * 1000) / 1000;
}

export type CameraPreset = "overview" | "stage" | "floor";

export const CAMERA_PRESETS: Record<CameraPreset, { label: string; position: Vec3; target: Vec3 }> = {
  overview: { label: "Hall overview", position: [0, 9, 20], target: [0, 1.5, 2] },
  stage: { label: "Stage", position: [0, 3.2, 8], target: [0, 2.6, -1] },
  floor: { label: "Franchise floor", position: [10, 5, 12], target: [0, 0.5, 5] },
};

/** Narrow screens move the camera back so the whole arc of tables stays in frame. */
export function framedPosition(preset: CameraPreset, aspect: number): Vec3 {
  const [x, y, z] = CAMERA_PRESETS[preset].position;
  const scale = aspect >= 1.2 ? 1 : Math.min(1.9, 1.2 / Math.max(aspect, 0.4));
  return [round(x * scale), round(y * scale), round(z * scale)];
}

/** Caps device pixel ratio to keep fill cost reasonable on high-density phones. */
export function pixelRatioRange(devicePixelRatio: number): [number, number] {
  return [1, Math.min(Math.max(devicePixelRatio, 1), 1.75)];
}

/** True when a WebGL context can be created. The factory is injectable for tests. */
export function webglAvailable(createCanvas: () => { getContext(id: string): unknown } | null): boolean {
  try {
    const canvas = createCanvas();
    if (!canvas) return false;
    return !!(canvas.getContext("webgl2") || canvas.getContext("webgl"));
  } catch {
    return false;
  }
}
