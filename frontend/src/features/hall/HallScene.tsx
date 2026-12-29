"use client";

// The 3D auction hall. Loaded only through next/dynamic with ssr disabled, so Three.js never
// runs on the server and never ships with unrelated pages. All geometry, textures and
// characters are original and generated in code; nothing here is animated yet.

import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import { ROLE_LABEL, formatInrShort } from "@/lib/format";
import { CAMERA_PRESETS, framedPosition, pixelRatioRange, seatLayout } from "@/lib/hall";
import type { CameraPreset, HallView } from "@/lib/hall";
import type { AssetStatus } from "@/lib/hallAssets";

import { Chair, ModelSlot, lookFor } from "./characters";
import { AnimatedAuctioneer, AnimatedRepresentative, EventLights, Motion, Ticker, useAreaEmphasis, useCrowdCheer, useMotion } from "./animated";
import type { AnimationBus } from "./animationBus";

// Franchise identity colours only; no logos or broadcast assets.
const FRANCHISE_COLOUR: Record<string, string> = {
  CSK: "#facc15", DC: "#2563eb", GT: "#1e3a5f", KKR: "#6b21a8", LSG: "#0ea5e9",
  MI: "#1d4ed8", PBKS: "#dc2626", RCB: "#b91c1c", RR: "#db2777", SRH: "#f97316",
}; // prettier-ignore
const GOLD = "#e9b949";
// Business suit shades for representatives: navy, charcoal, grey, slate blue and stone.
const SUITS = ["#1e3a8a", "#374151", "#6b7280", "#334e68", "#8b7d6b", "#283548"];

const STATUS_TEXT: Record<string, string> = {
  RUNNING: "Waiting for the next player",
  PLAYER_PRESENTED: "Player presented",
  BIDDING_OPEN: "Bidding open",
  SOLD: "Sold",
  UNSOLD: "Unsold",
  PAUSED: "Paused",
};

export interface HallInventory {
  auctioneer: number;
  seatingAreas: number;
  representatives: number;
  /** Largest distance between a representative and its own franchise table, in metres. */
  maxSeatOffset: number;
}

export interface HallSceneProps {
  view: HallView;
  preset: CameraPreset;
  reducedMotion: boolean;
  onReady: (inventory: HallInventory) => void;
  onContextLost: () => void;
  onAssetStatus: (id: string, status: AssetStatus) => void;
  bus: AnimationBus;
  effects: boolean;
}

/** A canvas texture that is redrawn when its inputs change and disposed when replaced or unmounted. */
function useCanvasTexture(width: number, height: number, draw: (ctx: CanvasRenderingContext2D) => void, deps: unknown[], repeat?: number) {
  const texture = useMemo(() => {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (ctx) draw(ctx);
    const t = new THREE.CanvasTexture(canvas);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 4;
    if (repeat) {
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.repeat.set(repeat, repeat);
    }
    return t;
    // Redrawn only when the caller's listed inputs change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => () => texture.dispose(), [texture]);
  return texture;
}

function fit(ctx: CanvasRenderingContext2D, text: string, max: number) {
  let t = text;
  while (t.length > 3 && ctx.measureText(t).width > max) t = t.slice(0, -2);
  return t === text ? t : `${t.trimEnd()}…`;
}

// Presentation screen ---------------------------------------------------------------------

function PresentationScreen({ view }: { view: HallView }) {
  const status = STATUS_TEXT[view.status] ?? view.status.replace(/_/g, " ").toLowerCase();
  const role = view.role ? (ROLE_LABEL[view.role] ?? view.role) : view.playerName ? "Role not published" : "";
  const origin = view.playerName ? [view.country, view.isOverseas ? "Overseas" : "Indian"].filter(Boolean).join(" · ") : "";
  const base = view.basePricePaise === null ? "" : formatInrShort(view.basePricePaise);
  const bid = view.currentBidPaise === null ? (view.playerName ? "No bids yet" : "") : formatInrShort(view.currentBidPaise);
  const leader = view.leadingFranchise;
  const texture = useCanvasTexture(
    1536,
    864,
    (ctx) => {
      const g = ctx.createLinearGradient(0, 0, 1536, 864);
      g.addColorStop(0, "#0b1d3a");
      g.addColorStop(0.6, "#071226");
      g.addColorStop(1, "#1a0f2e");
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, 1536, 864);
      // Subtle diagonal stripes for a broadcast-style backdrop (original artwork)
      ctx.globalAlpha = 0.06;
      ctx.fillStyle = "#ffffff";
      for (let x = -864; x < 1536; x += 64) {
        ctx.beginPath();
        ctx.moveTo(x, 864);
        ctx.lineTo(x + 32, 864);
        ctx.lineTo(x + 896, 0);
        ctx.lineTo(x + 864, 0);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
      ctx.fillStyle = GOLD;
      ctx.fillRect(0, 0, 1536, 10);
      ctx.fillRect(0, 854, 1536, 10);
      // Header band
      ctx.font = "700 34px system-ui, sans-serif";
      ctx.textAlign = "left";
      ctx.fillStyle = "rgba(255,255,255,0.7)";
      ctx.fillText("PLAYER AUCTION 2026", 64, 78);
      ctx.textAlign = "right";
      ctx.fillStyle = view.status === "BIDDING_OPEN" ? "#4ade80" : GOLD;
      ctx.fillText(status.toUpperCase(), 1472, 78);
      // Player
      ctx.textAlign = "left";
      ctx.fillStyle = "#ffffff";
      ctx.font = "800 120px system-ui, sans-serif";
      ctx.fillText(fit(ctx, (view.playerName ?? "Next player soon").toUpperCase(), 1400), 64, 240);
      ctx.font = "600 46px system-ui, sans-serif";
      ctx.fillStyle = "#fde68a";
      ctx.fillText(role, 64, 312);
      ctx.fillStyle = "rgba(255,255,255,0.75)";
      ctx.fillText(origin, 64, 374);
      // Price panels
      const panel = (x: number, w: number, label: string, value: string, accent: string) => {
        ctx.fillStyle = "rgba(255,255,255,0.06)";
        ctx.fillRect(x, 450, w, 300);
        ctx.fillStyle = accent;
        ctx.fillRect(x, 450, 8, 300);
        ctx.fillStyle = "rgba(255,255,255,0.6)";
        ctx.font = "700 34px system-ui, sans-serif";
        ctx.fillText(label, x + 40, 510);
        ctx.fillStyle = "#ffffff";
        const amount = /\d/.test(value);
        ctx.font = amount ? "800 96px system-ui, sans-serif" : "700 60px system-ui, sans-serif";
        ctx.fillText(fit(ctx, value || "—", w - 70), x + 40, amount ? 640 : 625);
      };
      panel(64, 420, "BASE PRICE", base, "rgba(255,255,255,0.5)");
      panel(520, 560, "CURRENT BID", bid, GOLD);
      ctx.fillStyle = "rgba(255,255,255,0.06)";
      ctx.fillRect(1116, 450, 356, 300);
      ctx.fillStyle = "rgba(255,255,255,0.6)";
      ctx.font = "700 34px system-ui, sans-serif";
      ctx.fillText("LEADING", 1156, 510);
      if (leader) {
        ctx.fillStyle = FRANCHISE_COLOUR[leader] ?? "#64748b";
        ctx.fillRect(1156, 550, 276, 150);
        ctx.fillStyle = "#ffffff";
        ctx.textAlign = "center";
        ctx.font = "800 84px system-ui, sans-serif";
        ctx.fillText(leader, 1294, 655);
      } else {
        ctx.fillStyle = "rgba(255,255,255,0.45)";
        ctx.font = "700 56px system-ui, sans-serif";
        ctx.fillText("None", 1156, 640);
      }
      ctx.textAlign = "left";
      ctx.fillStyle = "rgba(255,255,255,0.4)";
      ctx.font = "500 26px system-ui, sans-serif";
      ctx.fillText("Simulated auction · Auction Gamer", 64, 815);
    },
    [status, view.playerName, role, origin, base, bid, leader, view.status],
  );
  return (
    <group position={[0, 4.6, -4.6]}>
      <mesh position={[0, 0, -0.12]}>
        <boxGeometry args={[11.2, 6.5, 0.2]} />
        <meshStandardMaterial color="#0f172a" metalness={0.5} roughness={0.4} />
      </mesh>
      <mesh position={[0, 0, -0.01]}>
        <planeGeometry args={[11.4, 6.7]} />
        <meshBasicMaterial color={GOLD} toneMapped={false} />
      </mesh>
      <mesh>
        <planeGeometry args={[10.8, 6.08]} />
        <meshBasicMaterial map={texture} toneMapped={false} />
      </mesh>
      <PresentWipe />
      <ResultBanner view={view} />
    </group>
  );
}

/** A dark curtain that sweeps off the screen when a new player is presented. */
function PresentWipe() {
  const m = useMotion();
  const mesh = useRef<THREE.Mesh>(null);
  const mat = useRef<THREE.MeshBasicMaterial>(null);
  useFrame(() => {
    const p = m.bus.latest(performance.now(), (c) => c.type === "present");
    if (!mesh.current || !mat.current) return;
    mesh.current.visible = !!p && !m.reducedMotion;
    if (!p) return;
    // The curtain slides right and fades, revealing the new player from left to right.
    const t = p.t;
    mesh.current.position.x = 10.8 * t;
    mat.current.opacity = 1 - t;
  });
  return (
    <mesh ref={mesh} position={[0, 0, 0.02]} visible={false}>
      <planeGeometry args={[10.8, 6.08]} />
      <meshBasicMaterial ref={mat} color="#050b18" transparent toneMapped={false} />
    </mesh>
  );
}

/** SOLD or UNSOLD banner across the screen. Shown only from confirmed status, popping in on the server event. */
function ResultBanner({ view }: { view: HallView }) {
  const m = useMotion();
  const group = useRef<THREE.Group>(null);
  const sold = view.status === "SOLD";
  const unsold = view.status === "UNSOLD";
  const winner = sold ? view.leadingFranchise : null;
  const price = sold && view.currentBidPaise !== null ? formatInrShort(view.currentBidPaise) : "";
  const texture = useCanvasTexture(
    1536,
    256,
    (ctx) => {
      ctx.fillStyle = sold ? (winner ? (FRANCHISE_COLOUR[winner] ?? "#15803d") : "#15803d") : "#475569";
      ctx.fillRect(0, 0, 1536, 256);
      ctx.fillStyle = GOLD;
      ctx.fillRect(0, 0, 1536, 12);
      ctx.fillRect(0, 244, 1536, 12);
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "center";
      ctx.font = "900 132px system-ui, sans-serif";
      ctx.fillText(sold ? `SOLD${winner ? ` TO ${winner}` : ""}${price ? ` · ${price}` : ""}` : "UNSOLD", 768, 172);
    },
    [sold, winner, price],
  );
  useFrame(() => {
    const g = group.current;
    if (!g) return;
    g.visible = sold || unsold;
    const cue = m.bus.latest(performance.now(), (c) => c.type === (sold ? "sold" : "unsold"));
    // Pop in after the gavel strike lands; otherwise hold steady at full size.
    const s = cue && !m.reducedMotion ? Math.min(1, Math.max(0, (cue.elapsed - (sold ? 550 : 150)) / 250)) : 1;
    g.scale.set(1, Math.max(0.001, s), 1);
  });
  return (
    <group ref={group} position={[0, -1.6, 0.05]} visible={false}>
      <mesh>
        <planeGeometry args={[10.8, 1.8]} />
        <meshBasicMaterial map={texture} toneMapped={false} />
      </mesh>
    </group>
  );
}

// Stage and venue ---------------------------------------------------------------------------

function Stage({ onAssetStatus }: { onAssetStatus: HallSceneProps["onAssetStatus"] }) {
  const auctioneer = useMemo(() => lookFor(1, "#1c2541", "#b45309"), []);
  return (
    <group>
      {/* Two-step stage with a lit gold nosing */}
      <mesh position={[0, 0.2, -1.8]} receiveShadow>
        <cylinderGeometry args={[5.4, 5.6, 0.4, 64, 1, false, -Math.PI / 2, Math.PI]} />
        <meshStandardMaterial color="#141b2e" roughness={0.5} />
      </mesh>
      <mesh position={[0, 0.55, -1.8]} receiveShadow castShadow>
        <cylinderGeometry args={[4.6, 4.7, 0.3, 64, 1, false, -Math.PI / 2, Math.PI]} />
        <meshStandardMaterial color="#1f2a44" roughness={0.35} metalness={0.2} />
      </mesh>
      {/* Rear stage block under the presentation screen */}
      <mesh position={[0, 0.35, -3.6]} receiveShadow>
        <boxGeometry args={[11, 0.7, 3.6]} />
        <meshStandardMaterial color="#1f2a44" roughness={0.35} metalness={0.2} />
      </mesh>
      {[
        [5.45, 0.41],
        [4.68, 0.71],
      ].map(([r, y]) => (
        <mesh key={r} position={[0, y, -1.8]} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[r - 0.06, r, 64, 1, Math.PI, Math.PI]} />
          <meshBasicMaterial color={GOLD} side={THREE.DoubleSide} toneMapped={false} />
        </mesh>
      ))}
      {/* Rostrum with a front panel and a microphone */}
      <group position={[0, 0.7, -0.6]} name="rostrum">
        <mesh position={[0, 0.5, 0]} castShadow receiveShadow>
          <boxGeometry args={[1.5, 1.0, 0.7]} />
          <meshStandardMaterial color="#3b2412" roughness={0.4} />
        </mesh>
        <mesh position={[0, 0.52, 0.352]}>
          <planeGeometry args={[1.2, 0.7]} />
          <meshStandardMaterial color="#1f1409" roughness={0.3} />
        </mesh>
        <mesh position={[0, 0.52, 0.356]}>
          <ringGeometry args={[0.16, 0.2, 32]} />
          <meshBasicMaterial color={GOLD} toneMapped={false} />
        </mesh>
        <mesh position={[0, 1.02, -0.02]} rotation={[-0.12, 0, 0]} castShadow>
          <boxGeometry args={[1.62, 0.05, 0.8]} />
          <meshStandardMaterial color={GOLD} metalness={0.8} roughness={0.25} />
        </mesh>
        <mesh position={[0.45, 1.2, 0.1]} rotation={[0.5, 0, 0]}>
          <cylinderGeometry args={[0.008, 0.008, 0.32, 6]} />
          <meshStandardMaterial color="#111" metalness={0.6} />
        </mesh>
      </group>
      {/* Auctioneer stands behind the rostrum on the upper stage */}
      <group position={[0, 0.7, -1.25]} name="auctioneer">
        <ModelSlot id="auctioneer" onStatus={onAssetStatus} fallback={<AnimatedAuctioneer look={auctioneer} />} />
      </group>
    </group>
  );
}

function BackWall() {
  const banner = useCanvasTexture(
    512,
    1024,
    (ctx) => {
      const g = ctx.createLinearGradient(0, 0, 0, 1024);
      g.addColorStop(0, "#1e1b4b");
      g.addColorStop(1, "#0b1026");
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, 512, 1024);
      ctx.strokeStyle = GOLD;
      ctx.lineWidth = 8;
      ctx.strokeRect(24, 24, 464, 976);
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "center";
      ctx.font = "800 72px system-ui, sans-serif";
      ctx.fillText("PLAYER", 256, 420);
      ctx.fillText("AUCTION", 256, 510);
      ctx.fillStyle = GOLD;
      ctx.font = "800 96px system-ui, sans-serif";
      ctx.fillText("2026", 256, 640);
    },
    [],
  );
  return (
    <group>
      {/* Curved back wall with panelled finish */}
      <mesh position={[0, 5, -1.8]}>
        <cylinderGeometry args={[7.6, 7.6, 10, 64, 1, true, Math.PI / 2 + 0.25, Math.PI - 0.5]} />
        <meshStandardMaterial color="#0e1424" roughness={0.85} side={THREE.BackSide} />
      </mesh>
      {/* Vertical LED strips on the wall */}
      {[-6.2, -4.7, 4.7, 6.2].map((x) => (
        <mesh key={x} position={[x, 4.6, -6.4 + Math.abs(x) * 0.35]}>
          <boxGeometry args={[0.12, 8.5, 0.05]} />
          <meshBasicMaterial color="#60a5fa" toneMapped={false} />
        </mesh>
      ))}
      {/* Side banners with original event artwork */}
      {[-1, 1].map((s) => (
        <mesh key={s} position={[s * 7.6, 4.2, -2.2]} rotation={[0, -s * 0.9, 0]}>
          <planeGeometry args={[2.4, 4.8]} />
          <meshBasicMaterial map={banner} toneMapped={false} />
        </mesh>
      ))}
      {/* Lighting truss over the stage with lamp housings */}
      <group position={[0, 9, 0]}>
        {[-0.3, 0.3].map((z) => (
          <mesh key={z} position={[0, 0, z]}>
            <boxGeometry args={[16, 0.12, 0.12]} />
            <meshStandardMaterial color="#4b5563" metalness={0.9} roughness={0.3} />
          </mesh>
        ))}
        {[-6, -3.6, -1.2, 1.2, 3.6, 6].map((x) => (
          <group key={x} position={[x, -0.25, 0]}>
            <mesh>
              <cylinderGeometry args={[0.18, 0.24, 0.4, 12]} />
              <meshStandardMaterial color="#111827" metalness={0.7} roughness={0.4} />
            </mesh>
            <mesh position={[0, -0.21, 0]} rotation={[Math.PI / 2, 0, 0]}>
              <circleGeometry args={[0.2, 16]} />
              <meshBasicMaterial color="#fff7d6" toneMapped={false} />
            </mesh>
          </group>
        ))}
      </group>
    </group>
  );
}

function Floor() {
  const carpet = useCanvasTexture(
    256,
    256,
    (ctx) => {
      ctx.fillStyle = "#13203b";
      ctx.fillRect(0, 0, 256, 256);
      for (let i = 0; i < 1400; i++) {
        const v = 20 + ((i * 53) % 18);
        ctx.fillStyle = `rgb(${v - 4},${v + 8},${v + 34})`;
        ctx.fillRect((i * 97) % 256, (i * 61) % 256, 2, 2);
      }
      ctx.strokeStyle = "rgba(233,185,73,0.18)";
      ctx.lineWidth = 2;
      ctx.strokeRect(8, 8, 240, 240);
    },
    [],
    10,
  );
  return (
    <group>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, 5]} receiveShadow>
        <circleGeometry args={[24, 72]} />
        <meshStandardMaterial map={carpet} roughness={0.95} />
      </mesh>
      {/* Central aisle runner toward the stage */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.005, 6.5]} receiveShadow>
        <planeGeometry args={[2.2, 10]} />
        <meshStandardMaterial color="#5b1a1a" roughness={0.9} />
      </mesh>
    </group>
  );
}

// Franchise seating ---------------------------------------------------------------------------

function FranchiseArea({
  code,
  isYou,
  leading,
  index,
  position,
  rotationY,
  onAssetStatus,
}: {
  code: string;
  isYou: boolean;
  leading: boolean;
  index: number;
  position: [number, number, number];
  rotationY: number;
  onAssetStatus: HallSceneProps["onAssetStatus"];
}) {
  const colour = FRANCHISE_COLOUR[code] ?? "#94a3b8";
  const plate = useCanvasTexture(
    512,
    160,
    (ctx) => {
      ctx.fillStyle = colour;
      ctx.fillRect(0, 0, 512, 160);
      ctx.fillStyle = "rgba(0,0,0,0.25)";
      ctx.fillRect(0, 120, 512, 40);
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "center";
      ctx.font = "800 96px system-ui, sans-serif";
      ctx.fillText(code, 256, 104);
      ctx.font = "700 28px system-ui, sans-serif";
      ctx.fillText(isYou ? "YOUR FRANCHISE" : "FRANCHISE", 256, 150);
    },
    [code, colour, isYou],
  );
  const looks = useMemo(
    () => [0, 1].map((k) => lookFor(index * 2 + k, SUITS[(index * 2 + k) % SUITS.length], colour)),
    [index, colour],
  );
  const ring = useAreaEmphasis(code);
  return (
    <group position={position} rotation={[0, rotationY, 0]} name={`area-${code}`}>
      {/* Raised carpet platform in franchise colour */}
      <mesh position={[0, 0.04, -0.3]} receiveShadow>
        <boxGeometry args={[2.8, 0.08, 2.2]} />
        <meshStandardMaterial color={colour} roughness={0.9} />
      </mesh>
      {/* Draped table with a coloured skirt and a dark top */}
      <group name={`table-${code}`}>
        <mesh position={[0, 0.37, 0.3]} castShadow receiveShadow>
          <boxGeometry args={[2.2, 0.66, 0.75]} />
          <meshStandardMaterial color="#0f172a" roughness={0.8} />
        </mesh>
        <mesh position={[0, 0.72, 0.3]} castShadow receiveShadow>
          <boxGeometry args={[2.3, 0.05, 0.85]} />
          <meshStandardMaterial color="#1e293b" roughness={0.35} metalness={0.1} />
        </mesh>
        {/* Name plate faces the stage; a placard behind faces the hall */}
        <mesh position={[0, 0.4, 0.68]}>
          <planeGeometry args={[1.8, 0.56]} />
          <meshBasicMaterial map={plate} toneMapped={false} />
        </mesh>
        {/* Water bottles and documents on the table */}
        {[-0.7, 0.7].map((x) => (
          <group key={x}>
            <mesh position={[x, 0.85, 0.25]}>
              <cylinderGeometry args={[0.035, 0.035, 0.22, 10]} />
              <meshStandardMaterial color="#bae6fd" transparent opacity={0.75} roughness={0.1} />
            </mesh>
            <mesh position={[x * 0.45, 0.755, 0.35]} rotation={[-Math.PI / 2, 0, 0]}>
              <planeGeometry args={[0.3, 0.4]} />
              <meshStandardMaterial color="#f8fafc" roughness={0.9} />
            </mesh>
          </group>
        ))}
      </group>
      {[-0.45, 0.45].map((x, k) => (
        <group key={x} position={[x, 0.08, -0.35]}>
          <Chair colour={isYou ? GOLD : "#111827"} />
          <group name={`representative-${code}`}>
            <ModelSlot
              id="representative"
              onStatus={onAssetStatus}
              fallback={<AnimatedRepresentative look={looks[k]} code={code} colour={colour} holdsPaddle={k === 0} phase={index * 1.7 + k} />}
            />
          </group>
        </group>
      ))}
      {/* Back placard on a pole so the area reads from behind */}
      <group position={[0, 0, -1.3]}>
        <mesh position={[0, 0.9, 0]}>
          <cylinderGeometry args={[0.025, 0.025, 1.8, 8]} />
          <meshStandardMaterial color="#9ca3af" metalness={0.8} roughness={0.3} />
        </mesh>
        <mesh position={[0, 1.95, 0]} rotation={[0, Math.PI, 0]}>
          <planeGeometry args={[1.3, 0.42]} />
          <meshBasicMaterial map={plate} toneMapped={false} side={THREE.DoubleSide} />
        </mesh>
      </group>
      {(isYou || leading) && (
        <mesh ref={ring} position={[0, 0.09, -0.2]} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[1.62, 1.78, 48]} />
          <meshBasicMaterial color={leading ? "#4ade80" : GOLD} toneMapped={false} />
        </mesh>
      )}
      {leading && <pointLight position={[0, 2.4, 0.2]} intensity={6} distance={5} color="#4ade80" />}
    </group>
  );
}

// Audience --------------------------------------------------------------------------------

/** Tiered audience seating with static seated spectators, drawn as four instanced meshes. */
function Audience() {
  const seatRef = useRef<THREE.InstancedMesh>(null);
  const bodyRef = useRef<THREE.InstancedMesh>(null);
  const headRef = useRef<THREE.InstancedMesh>(null);
  const spots = useMemo(() => {
    const out: { seat: THREE.Matrix4; body: THREE.Matrix4; head: THREE.Matrix4; filled: boolean; tint: number }[] = [];
    const o = new THREE.Object3D();
    for (let tier = 0; tier < 6; tier++) {
      const radius = 14 + tier * 1.3;
      const y = 0.45 + tier * 0.6;
      const count = 44 + tier * 6;
      for (let i = 0; i < count; i++) {
        const a = (i / (count - 1) - 0.5) * ((150 * Math.PI) / 180);
        if (Math.abs(a) < 0.06) continue; // aisle
        const put = (dy: number, dr: number, sx: number, sy: number, sz: number) => {
          o.position.set(Math.sin(a) * (radius + dr), y + dy, Math.cos(a) * (radius + dr));
          o.rotation.set(0, a + Math.PI, 0);
          o.scale.set(sx, sy, sz);
          o.updateMatrix();
          return o.matrix.clone();
        };
        const hash = (i * 73 + tier * 31) % 100;
        out.push({
          seat: put(0.2, 0.15, 0.5, 0.4, 0.5),
          body: put(0.62, 0, 1, 1, 0.7),
          head: put(1.0, 0, 1, 1, 1),
          filled: hash < 82, // most seats are taken
          tint: hash,
        });
      }
    }
    return out;
  }, []);
  useEffect(() => {
    const colour = new THREE.Color();
    const filled = spots.filter((s) => s.filled);
    spots.forEach((s, i) => {
      seatRef.current?.setMatrixAt(i, s.seat);
    });
    filled.forEach((s, i) => {
      bodyRef.current?.setMatrixAt(i, s.body);
      bodyRef.current?.setColorAt(i, colour.setHSL((s.tint * 0.37) % 1, 0.45, 0.32 + (s.tint % 7) * 0.02));
      headRef.current?.setMatrixAt(i, s.head);
      headRef.current?.setColorAt(i, colour.set(["#8d5524", "#c68642", "#a86b3c", "#e0ac69", "#6b3e1f"][s.tint % 5]));
    });
    for (const m of [seatRef.current, bodyRef.current, headRef.current]) {
      if (!m) continue;
      m.instanceMatrix.needsUpdate = true;
      if (m.instanceColor) m.instanceColor.needsUpdate = true;
    }
  }, [spots]);
  const filledCount = spots.filter((s) => s.filled).length;
  const filledBase = useMemo(() => spots.filter((s) => s.filled), [spots]);
  useCrowdCheer(filledBase, bodyRef, headRef);
  return (
    <group>
      {/* Stepped risers */}
      {[0, 1, 2, 3, 4, 5].map((tier) => (
        <mesh key={tier} position={[0, tier * 0.6 + 0.15, 0]} receiveShadow>
          <cylinderGeometry args={[14.7 + tier * 1.3, 14.7 + tier * 1.3, 0.3 + tier * 0.0, 72, 1, true, -Math.PI / 2 + 0.35, Math.PI - 0.7]} />
          <meshStandardMaterial color="#1a2338" side={THREE.DoubleSide} roughness={0.9} />
        </mesh>
      ))}
      {[0, 1, 2, 3, 4, 5].map((tier) => (
        <mesh key={`tread${tier}`} position={[0, tier * 0.6 + 0.3, 0]} rotation={[-Math.PI / 2, 0, 0]} receiveShadow>
          <ringGeometry args={[13.4 + tier * 1.3, 14.7 + tier * 1.3, 72, 1, Math.PI / 2 - (75 * Math.PI) / 180 + Math.PI, (150 * Math.PI) / 180]} />
          <meshStandardMaterial color="#222c45" roughness={0.9} side={THREE.DoubleSide} />
        </mesh>
      ))}
      <instancedMesh ref={seatRef} args={[undefined, undefined, spots.length]} receiveShadow>
        <boxGeometry args={[1, 1, 1]} />
        <meshStandardMaterial color="#7f1d1d" roughness={0.8} />
      </instancedMesh>
      <instancedMesh ref={bodyRef} args={[undefined, undefined, filledCount]}>
        <capsuleGeometry args={[0.2, 0.42, 3, 8]} />
        <meshStandardMaterial roughness={0.9} />
      </instancedMesh>
      <instancedMesh ref={headRef} args={[undefined, undefined, filledCount]}>
        <sphereGeometry args={[0.12, 10, 8]} />
        <meshStandardMaterial roughness={0.7} />
      </instancedMesh>
    </group>
  );
}

// Camera, lifecycle and lights ------------------------------------------------------------------

/** Moves the camera between presets and runs limited orbit controls. Renders only on demand. */
function CameraRig({ preset, reducedMotion }: { preset: CameraPreset; reducedMotion: boolean }) {
  const { camera, gl, size, invalidate } = useThree();
  const controls = useRef<OrbitControls | null>(null);
  const goal = useRef<{ position: THREE.Vector3; target: THREE.Vector3 } | null>(null);

  useEffect(() => {
    const c = new OrbitControls(camera, gl.domElement);
    c.enablePan = false;
    c.minDistance = 5;
    c.maxDistance = 38;
    c.minPolarAngle = 0.2;
    c.maxPolarAngle = Math.PI / 2.15;
    c.minAzimuthAngle = -Math.PI / 2.5;
    c.maxAzimuthAngle = Math.PI / 2.5;
    c.rotateSpeed = 0.5;
    c.zoomSpeed = 0.6;
    const onChange = () => invalidate();
    c.addEventListener("change", onChange);
    controls.current = c;
    return () => {
      c.removeEventListener("change", onChange);
      c.dispose();
      controls.current = null;
    };
  }, [camera, gl, invalidate]);

  useEffect(() => {
    const position = new THREE.Vector3(...framedPosition(preset, size.width / Math.max(size.height, 1)));
    const target = new THREE.Vector3(...CAMERA_PRESETS[preset].target);
    if (reducedMotion || !controls.current) {
      camera.position.copy(position);
      controls.current?.target.copy(target);
      camera.lookAt(target);
      controls.current?.update();
      goal.current = null;
    } else {
      goal.current = { position, target };
    }
    invalidate();
  }, [preset, reducedMotion, size.width, size.height, camera, invalidate]);

  useFrame((_, delta) => {
    const g = goal.current;
    const c = controls.current;
    if (!g || !c) return;
    const k = 1 - Math.exp(-delta * 3); // eased approach, gentle enough for comfort
    camera.position.lerp(g.position, k);
    c.target.lerp(g.target, k);
    c.update();
    if (camera.position.distanceTo(g.position) < 0.02 && c.target.distanceTo(g.target) < 0.02) goal.current = null;
    invalidate();
  });
  return null;
}

function takeInventory(scene: THREE.Scene): HallInventory {
  let auctioneer = 0;
  let seatingAreas = 0;
  let representatives = 0;
  let maxSeatOffset = 0;
  const tables = new Map<string, THREE.Vector3>();
  const reps: [string, THREE.Vector3][] = [];
  scene.updateMatrixWorld(true);
  scene.traverse((o) => {
    if (o.name === "auctioneer" && o.children.length) auctioneer++;
    else if (o.name.startsWith("area-")) seatingAreas++;
    else if (o.name.startsWith("table-")) tables.set(o.name.slice(6), o.getWorldPosition(new THREE.Vector3()));
    else if (o.name.startsWith("representative-") && o.children.length) {
      representatives++;
      reps.push([o.name.slice(15), o.getWorldPosition(new THREE.Vector3())]);
    }
  });
  for (const [code, p] of reps) {
    const t = tables.get(code);
    maxSeatOffset = Math.max(maxSeatOffset, t ? p.distanceTo(t) : Infinity);
  }
  return { auctioneer, seatingAreas, representatives, maxSeatOffset: Math.round(maxSeatOffset * 100) / 100 };
}

/** Reports the first rendered frame with a scene inventory and listens for a lost WebGL context. */
function Lifecycle({ onReady, onContextLost }: { onReady: HallSceneProps["onReady"]; onContextLost: () => void }) {
  const { gl, scene } = useThree();
  const reported = useRef(false);
  useFrame(() => {
    if (reported.current) return;
    reported.current = true;
    requestAnimationFrame(() => onReady(takeInventory(scene))); // after this frame is drawn
  });
  useEffect(() => {
    const el = gl.domElement;
    const lost = (e: Event) => {
      e.preventDefault();
      onContextLost();
    };
    el.addEventListener("webglcontextlost", lost);
    return () => el.removeEventListener("webglcontextlost", lost);
  }, [gl, onContextLost]);
  return null;
}

function Lights() {
  const key = useRef<THREE.DirectionalLight>(null);
  const { scene } = useThree();
  useEffect(() => {
    // Aim the key light at a fixed point; its target must be in the scene graph.
    const light = key.current;
    if (!light) return;
    light.target.position.set(0, 0, 2);
    scene.add(light.target);
    return () => void scene.remove(light.target);
  }, [scene]);
  return (
    <>
      <hemisphereLight args={["#c7d2fe", "#0b1020", 0.55]} />
      <ambientLight intensity={0.15} />
      <directionalLight
        ref={key}
        position={[8, 14, 12]}
        intensity={1.3}
        castShadow
        shadow-mapSize={[1024, 1024]}
        shadow-camera-left={-14}
        shadow-camera-right={14}
        shadow-camera-top={14}
        shadow-camera-bottom={-14}
        shadow-camera-near={1}
        shadow-camera-far={45}
        shadow-bias={-0.0005}
      />
      {/* Cool rim lights from the sides; the warm stage spot lives in EventLights */}
      <pointLight position={[-9, 6, -2]} intensity={25} distance={22} color="#60a5fa" />
      <pointLight position={[9, 6, -2]} intensity={25} distance={22} color="#a78bfa" />
      <pointLight position={[0, 5, 9]} intensity={18} distance={18} color="#fde68a" />
    </>
  );
}

export default function HallScene({ view, preset, reducedMotion, onReady, onContextLost, onAssetStatus, bus, effects }: HallSceneProps) {
  const seats = useMemo(() => seatLayout(10), []);
  const dpr = useMemo(() => pixelRatioRange(typeof window === "undefined" ? 1 : window.devicePixelRatio), []);
  const codes = useMemo(() => view.franchises.slice(0, 10).map((f) => f.code), [view.franchises]);
  const motion = useMemo(
    () => ({ bus, effects: effects && !reducedMotion, reducedMotion, status: view.status, leader: view.leadingFranchise, codes }),
    [bus, effects, reducedMotion, view.status, view.leadingFranchise, codes],
  );
  return (
    <Canvas
      frameloop="demand"
      dpr={dpr}
      shadows="soft"
      gl={{ antialias: true, powerPreference: "high-performance" }}
      camera={{ fov: 45, near: 0.1, far: 120, position: CAMERA_PRESETS.overview.position }}
      onCreated={({ gl }) => gl.setClearColor("#050b18")}
    >
      <fog attach="fog" args={["#050b18", 26, 62]} />
      <Motion.Provider value={motion}>
        <Lights />
        <EventLights />
        <Floor />
        <BackWall />
        <Stage onAssetStatus={onAssetStatus} />
        <PresentationScreen view={view} />
        {view.franchises.slice(0, 10).map((f, i) => (
          <FranchiseArea key={f.code} {...f} index={i} {...seats[i]} onAssetStatus={onAssetStatus} />
        ))}
        <Audience />
        <Ticker />
      </Motion.Provider>
      <CameraRig preset={preset} reducedMotion={reducedMotion} />
      <Lifecycle onReady={onReady} onContextLost={onContextLost} />
    </Canvas>
  );
}
