"use client";

// The 3D auction hall. Loaded only through next/dynamic with ssr disabled, so Three.js never
// runs on the server and never ships with unrelated pages. All geometry is original and simple.

import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

import { formatInrShort } from "@/lib/format";
import { CAMERA_PRESETS, framedPosition, pixelRatioRange, seatLayout } from "@/lib/hall";
import type { CameraPreset, HallView } from "@/lib/hall";

// Franchise identity colours only; no logos or broadcast assets.
const FRANCHISE_COLOUR: Record<string, string> = {
  CSK: "#facc15", DC: "#2563eb", GT: "#1e3a5f", KKR: "#6b21a8", LSG: "#0ea5e9",
  MI: "#1d4ed8", PBKS: "#dc2626", RCB: "#b91c1c", RR: "#db2777", SRH: "#f97316",
}; // prettier-ignore

const STATUS_TEXT: Record<string, string> = {
  RUNNING: "Waiting for the next player",
  PLAYER_PRESENTED: "Player presented",
  BIDDING_OPEN: "Bidding open",
  SOLD: "Sold",
  UNSOLD: "Unsold",
  PAUSED: "Paused",
};

export interface HallSceneProps {
  view: HallView;
  preset: CameraPreset;
  reducedMotion: boolean;
  onReady: () => void;
  onContextLost: () => void;
}

/** A canvas texture that is redrawn when its inputs change and disposed when replaced or unmounted. */
function useLabelTexture(width: number, height: number, draw: (ctx: CanvasRenderingContext2D) => void, deps: unknown[]) {
  const texture = useMemo(() => {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    if (ctx) draw(ctx);
    const t = new THREE.CanvasTexture(canvas);
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 4;
    return t;
    // Redrawn only when the caller's listed inputs change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => () => texture.dispose(), [texture]);
  return texture;
}

function PresentationScreen({ view }: { view: HallView }) {
  const status = STATUS_TEXT[view.status] ?? view.status.replace(/_/g, " ").toLowerCase();
  const bid = view.currentBidPaise === null ? (view.playerName ? "No bids yet" : "") : formatInrShort(view.currentBidPaise);
  const texture = useLabelTexture(
    1024,
    512,
    (ctx) => {
      const g = ctx.createLinearGradient(0, 0, 0, 512);
      g.addColorStop(0, "#0b1d3a");
      g.addColorStop(1, "#050b18");
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, 1024, 512);
      ctx.strokeStyle = "#e9b949";
      ctx.lineWidth = 10;
      ctx.strokeRect(14, 14, 996, 484);
      ctx.textAlign = "center";
      ctx.fillStyle = "#e9b949";
      ctx.font = "600 34px system-ui, sans-serif";
      ctx.fillText(status.toUpperCase(), 512, 80);
      ctx.fillStyle = "#ffffff";
      ctx.font = "800 84px system-ui, sans-serif";
      ctx.fillText(fit(ctx, view.playerName ?? "Auction Gamer", 940), 512, 220);
      ctx.font = "700 72px system-ui, sans-serif";
      ctx.fillStyle = "#fde68a";
      ctx.fillText(bid, 512, 330);
      if (view.leadingFranchise) {
        ctx.fillStyle = FRANCHISE_COLOUR[view.leadingFranchise] ?? "#ffffff";
        ctx.fillRect(362, 380, 300, 80);
        ctx.fillStyle = "#ffffff";
        ctx.font = "800 48px system-ui, sans-serif";
        ctx.fillText(view.leadingFranchise, 512, 437);
      }
    },
    [status, view.playerName, bid, view.leadingFranchise],
  );
  return (
    <group position={[0, 4.2, -3.2]}>
      <mesh position={[0, 0, -0.08]}>
        <boxGeometry args={[8.6, 4.5, 0.12]} />
        <meshStandardMaterial color="#111827" metalness={0.4} roughness={0.5} />
      </mesh>
      <mesh>
        <planeGeometry args={[8.2, 4.1]} />
        <meshBasicMaterial map={texture} toneMapped={false} />
      </mesh>
    </group>
  );
}

function fit(ctx: CanvasRenderingContext2D, text: string, max: number) {
  let t = text;
  while (t.length > 3 && ctx.measureText(t).width > max) t = t.slice(0, -2);
  return t === text ? t : `${t.trimEnd()}…`;
}

function Stage() {
  return (
    <group>
      <mesh position={[0, 0.35, -1.5]} receiveShadow>
        <cylinderGeometry args={[4.6, 4.9, 0.7, 48, 1, false, Math.PI / 2, Math.PI]} />
        <meshStandardMaterial color="#1f2a44" roughness={0.6} />
      </mesh>
      <mesh position={[0, 0.71, -1.5]} rotation={[-Math.PI / 2, 0, 0]}>
        <ringGeometry args={[4.3, 4.55, 48, 1, 0, Math.PI]} />
        <meshBasicMaterial color="#e9b949" side={THREE.DoubleSide} />
      </mesh>
      {/* Auctioneer rostrum: the auctioneer figure arrives in a later phase */}
      <group position={[0, 0.7, -0.4]}>
        <mesh position={[0, 0.6, 0]} castShadow>
          <boxGeometry args={[1.6, 1.2, 0.8]} />
          <meshStandardMaterial color="#3b2412" roughness={0.45} />
        </mesh>
        <mesh position={[0, 1.22, 0]}>
          <boxGeometry args={[1.75, 0.06, 0.9]} />
          <meshStandardMaterial color="#e9b949" metalness={0.7} roughness={0.3} />
        </mesh>
      </group>
    </group>
  );
}

function FranchiseTable({ code, isYou, leading, position, rotationY }: { code: string; isYou: boolean; leading: boolean; position: [number, number, number]; rotationY: number }) {
  const colour = FRANCHISE_COLOUR[code] ?? "#94a3b8";
  const label = useLabelTexture(
    256,
    96,
    (ctx) => {
      ctx.fillStyle = colour;
      ctx.fillRect(0, 0, 256, 96);
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "center";
      ctx.font = "800 54px system-ui, sans-serif";
      ctx.fillText(code, 128, 66);
    },
    [code, colour],
  );
  return (
    <group position={position} rotation={[0, rotationY, 0]}>
      <mesh position={[0, 0.45, 0]} castShadow>
        <boxGeometry args={[2, 0.9, 0.9]} />
        <meshStandardMaterial color="#1e293b" emissive={leading ? colour : "#000000"} emissiveIntensity={leading ? 0.35 : 0} />
      </mesh>
      <mesh position={[0, 0.65, 0.46]}>
        <planeGeometry args={[1.5, 0.56]} />
        <meshBasicMaterial map={label} toneMapped={false} />
      </mesh>
      {/* Placeholder seats for the franchise table */}
      {[-0.55, 0, 0.55].map((x) => (
        <mesh key={x} position={[x, 0.35, -0.85]}>
          <boxGeometry args={[0.45, 0.7, 0.45]} />
          <meshStandardMaterial color={isYou ? "#e9b949" : colour} roughness={0.7} />
        </mesh>
      ))}
      {(isYou || leading) && (
        <mesh position={[0, 0.02, 0]} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[1.35, 1.5, 40]} />
          <meshBasicMaterial color={leading ? colour : "#e9b949"} />
        </mesh>
      )}
    </group>
  );
}

/** Placeholder audience: static instanced blocks on tiers behind the tables. */
function Crowd() {
  const ref = useRef<THREE.InstancedMesh>(null);
  const spots = useMemo(() => {
    const out: THREE.Matrix4[] = [];
    const m = new THREE.Object3D();
    for (let tier = 0; tier < 4; tier++) {
      const radius = 13 + tier * 1.6;
      const count = 34 + tier * 5;
      for (let i = 0; i < count; i++) {
        const a = (i / (count - 1) - 0.5) * ((160 * Math.PI) / 180);
        m.position.set(Math.sin(a) * radius, 0.9 + tier * 0.9, Math.cos(a) * radius);
        m.rotation.set(0, a + Math.PI, 0);
        m.scale.setScalar(0.85 + ((i * 7 + tier * 3) % 5) * 0.05);
        m.updateMatrix();
        out.push(m.matrix.clone());
      }
    }
    return out;
  }, []);
  useEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const tint = new THREE.Color();
    spots.forEach((mat, i) => {
      mesh.setMatrixAt(i, mat);
      mesh.setColorAt(i, tint.setHSL(((i * 37) % 100) / 100, 0.35, 0.35));
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  }, [spots]);
  return (
    <group>
      {[0, 1, 2, 3].map((tier) => (
        <mesh key={tier} position={[0, tier * 0.9 + 0.2, 0]}>
          <cylinderGeometry args={[13.8 + tier * 1.6, 13.8 + tier * 1.6, 0.4, 64, 1, true, -Math.PI / 2 + 0.3, Math.PI - 0.6]} />
          <meshStandardMaterial color="#1a2338" side={THREE.DoubleSide} />
        </mesh>
      ))}
      <instancedMesh ref={ref} args={[undefined, undefined, spots.length]}>
        <capsuleGeometry args={[0.22, 0.45, 2, 8]} />
        <meshStandardMaterial roughness={0.9} />
      </instancedMesh>
    </group>
  );
}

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

/** Reports the first rendered frame and listens for a lost WebGL context. */
function Lifecycle({ onReady, onContextLost }: { onReady: () => void; onContextLost: () => void }) {
  const { gl } = useThree();
  const reported = useRef(false);
  useFrame(() => {
    if (reported.current) return;
    reported.current = true;
    requestAnimationFrame(onReady); // after this frame is drawn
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

export default function HallScene({ view, preset, reducedMotion, onReady, onContextLost }: HallSceneProps) {
  const seats = useMemo(() => seatLayout(10), []);
  const dpr = useMemo(() => pixelRatioRange(typeof window === "undefined" ? 1 : window.devicePixelRatio), []);
  return (
    <Canvas
      frameloop="demand"
      dpr={dpr}
      shadows={false}
      gl={{ antialias: true, powerPreference: "high-performance" }}
      camera={{ fov: 45, near: 0.1, far: 120, position: CAMERA_PRESETS.overview.position }}
      onCreated={({ gl }) => gl.setClearColor("#050b18")}
    >
      <fog attach="fog" args={["#050b18", 24, 60]} />
      <hemisphereLight args={["#c7d2fe", "#0b1020", 0.6]} />
      <directionalLight position={[6, 12, 10]} intensity={1.1} />
      <spotLight position={[0, 12, 6]} angle={0.45} penumbra={0.6} intensity={60} color="#fde68a" target-position={[0, 1, -1]} />
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0, 4]}>
        <circleGeometry args={[22, 64]} />
        <meshStandardMaterial color="#0d1526" roughness={0.9} />
      </mesh>
      <Stage />
      <PresentationScreen view={view} />
      {view.franchises.slice(0, 10).map((f, i) => (
        <FranchiseTable key={f.code} {...f} {...seats[i]} />
      ))}
      <Crowd />
      <CameraRig preset={preset} reducedMotion={reducedMotion} />
      <Lifecycle onReady={onReady} onContextLost={onContextLost} />
    </Canvas>
  );
}
