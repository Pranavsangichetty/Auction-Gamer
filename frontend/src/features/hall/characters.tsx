"use client";

// Original procedural characters for the 3D hall, built from simple primitives at real-world
// scale (metres). They are generic people: no real players, officials or celebrities.
// Joints are exposed through refs so the hall can animate them procedurally.

import { useEffect, useState } from "react";
import type { ReactNode, RefObject } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

import { HALL_ASSETS, resolveAssetUrl, scaleToHeight } from "@/lib/hallAssets";
import type { AssetStatus } from "@/lib/hallAssets";

const SKIN = ["#8d5524", "#c68642", "#a86b3c", "#7a4a26", "#e0ac69", "#6b3e1f"];
const HAIR = ["#1b1b1b", "#2b1d14", "#3a2a1c", "#141414", "#4a3524"];

export interface Look {
  skin: string;
  hair: string;
  suit: string;
  shirt: string;
  tie: string;
  trousers: string;
}

/** Deterministic variety so each seat keeps the same person across renders. */
export function lookFor(seed: number, suit: string, tie: string): Look {
  return { skin: SKIN[seed % SKIN.length], hair: HAIR[(seed * 3) % HAIR.length], suit, shirt: "#f4f4f2", tie, trousers: "#1c1f26" };
}

function Head({ look }: { look: Look }) {
  return (
    <group>
      <mesh position={[0, -0.09, 0]} castShadow>
        <cylinderGeometry args={[0.05, 0.055, 0.1, 12]} />
        <meshStandardMaterial color={look.skin} roughness={0.7} />
      </mesh>
      <mesh scale={[0.9, 1.12, 0.98]} castShadow>
        <sphereGeometry args={[0.105, 24, 18]} />
        <meshStandardMaterial color={look.skin} roughness={0.65} />
      </mesh>
      {/* Hair cap */}
      <mesh position={[0, 0.03, -0.01]} scale={[0.95, 0.9, 1.02]}>
        <sphereGeometry args={[0.108, 20, 12, 0, Math.PI * 2, 0, Math.PI / 2]} />
        <meshStandardMaterial color={look.hair} roughness={0.9} />
      </mesh>
      {/* Ears, eyes and nose give the head a readable face direction */}
      {[-1, 1].map((s) => (
        <mesh key={`ear${s}`} position={[s * 0.095, 0, 0]} scale={[0.4, 1, 0.7]}>
          <sphereGeometry args={[0.03, 10, 8]} />
          <meshStandardMaterial color={look.skin} roughness={0.7} />
        </mesh>
      ))}
      {[-1, 1].map((s) => (
        <mesh key={`eye${s}`} position={[s * 0.035, 0.015, 0.093]}>
          <sphereGeometry args={[0.012, 8, 6]} />
          <meshStandardMaterial color="#141414" roughness={0.3} />
        </mesh>
      ))}
      <mesh position={[0, -0.015, 0.105]} rotation={[Math.PI / 2, 0, 0]}>
        <coneGeometry args={[0.016, 0.04, 8]} />
        <meshStandardMaterial color={look.skin} roughness={0.7} />
      </mesh>
    </group>
  );
}

/** Joints an animation can drive. All are optional so static figures need none. */
export interface Rig {
  body?: RefObject<THREE.Group | null>;
  head?: RefObject<THREE.Group | null>;
  leftArm?: RefObject<THREE.Group | null>;
  rightArm?: RefObject<THREE.Group | null>;
  rightFore?: RefObject<THREE.Group | null>;
}

/** Jacket, shirt front, tie and arms. The origin is the base of the torso. */
function Torso({ look, armsForward, rig, rightHand }: { look: Look; armsForward: boolean; rig?: Rig; rightHand?: ReactNode }) {
  return (
    <group>
      <mesh position={[0, 0.27, 0]} scale={[1, 1, 0.62]} castShadow>
        <capsuleGeometry args={[0.18, 0.28, 6, 16]} />
        <meshStandardMaterial color={look.suit} roughness={0.75} />
      </mesh>
      {/* Shirt V and tie */}
      <mesh position={[0, 0.43, 0.106]} rotation={[0, 0, Math.PI]}>
        <circleGeometry args={[0.07, 3]} />
        <meshStandardMaterial color={look.shirt} roughness={0.6} />
      </mesh>
      <mesh position={[0, 0.33, 0.112]}>
        <boxGeometry args={[0.035, 0.2, 0.008]} />
        <meshStandardMaterial color={look.tie} roughness={0.5} />
      </mesh>
      {[-1, 1].map((s) => (
        <group
          key={s}
          ref={s === 1 ? rig?.rightArm : rig?.leftArm}
          position={[s * 0.215, 0.5, 0]}
          rotation={armsForward ? [-1.05, 0, s * 0.08] : [0.05, 0, s * 0.06]}
        >
          <mesh position={[0, -0.16, 0]} castShadow>
            <capsuleGeometry args={[0.05, 0.24, 4, 10]} />
            <meshStandardMaterial color={look.suit} roughness={0.75} />
          </mesh>
          <group ref={s === 1 ? rig?.rightFore : undefined} position={[0, -0.32, 0]} rotation={armsForward ? [-0.45, 0, 0] : [0, 0, 0]}>
            <mesh position={[0, -0.13, 0]} castShadow>
              <capsuleGeometry args={[0.045, 0.2, 4, 10]} />
              <meshStandardMaterial color={look.suit} roughness={0.75} />
            </mesh>
            <mesh position={[0, -0.28, 0]} scale={[0.8, 1, 0.55]}>
              <sphereGeometry args={[0.05, 10, 8]} />
              <meshStandardMaterial color={look.skin} roughness={0.7} />
            </mesh>
            {s === 1 && rightHand && <group position={[0, -0.3, 0]}>{rightHand}</group>}
          </group>
        </group>
      ))}
    </group>
  );
}

function Shoe({ x, z = 0.04 }: { x: number; z?: number }) {
  return (
    <mesh position={[x, 0.035, z]} castShadow>
      <boxGeometry args={[0.1, 0.07, 0.27]} />
      <meshStandardMaterial color="#0b0b0b" roughness={0.35} metalness={0.2} />
    </mesh>
  );
}

/** A standing adult about 1.8 m tall. The origin is at floor level. */
export function StandingPerson({ look, rig, rightHand }: { look: Look; rig?: Rig; rightHand?: ReactNode }) {
  return (
    <group>
      {[-0.1, 0.1].map((x) => (
        <group key={x}>
          <mesh position={[x, 0.5, 0]} castShadow>
            <capsuleGeometry args={[0.075, 0.78, 4, 10]} />
            <meshStandardMaterial color={look.trousers} roughness={0.8} />
          </mesh>
          <Shoe x={x} />
        </group>
      ))}
      <group ref={rig?.body} position={[0, 0.92, 0]}>
        <Torso look={look} armsForward={false} rig={rig} rightHand={rightHand} />
        <group ref={rig?.head} position={[0, 0.71, 0]}>
          <Head look={look} />
        </group>
      </group>
    </group>
  );
}

/** A seated adult with hands resting forward on the table. The origin is on the floor under the seat. */
export function SeatedPerson({ look, rig, rightHand }: { look: Look; rig?: Rig; rightHand?: ReactNode }) {
  return (
    <group>
      {[-0.1, 0.1].map((x) => (
        <group key={x}>
          <mesh position={[x, 0.5, 0.2]} rotation={[Math.PI / 2, 0, 0]} castShadow>
            <capsuleGeometry args={[0.075, 0.34, 4, 10]} />
            <meshStandardMaterial color={look.trousers} roughness={0.8} />
          </mesh>
          <mesh position={[x, 0.26, 0.42]} castShadow>
            <capsuleGeometry args={[0.065, 0.36, 4, 10]} />
            <meshStandardMaterial color={look.trousers} roughness={0.8} />
          </mesh>
          <Shoe x={x} z={0.48} />
        </group>
      ))}
      <group ref={rig?.body} position={[0, 0.5, 0]} rotation={[-0.06, 0, 0]}>
        <Torso look={look} armsForward rig={rig} rightHand={rightHand} />
        <group ref={rig?.head} position={[0, 0.7, 0.02]}>
          <Head look={look} />
        </group>
      </group>
    </group>
  );
}

/** A bidding paddle: a franchise-coloured disc on a short handle, held in the right hand. */
export function Paddle({ colour }: { colour: string }) {
  return (
    <group rotation={[0, 0, Math.PI]}>
      <mesh position={[0, 0.08, 0]}>
        <cylinderGeometry args={[0.012, 0.012, 0.18, 6]} />
        <meshStandardMaterial color="#d6d3d1" roughness={0.5} />
      </mesh>
      <mesh position={[0, 0.25, 0]} rotation={[Math.PI / 2, 0, 0]}>
        <cylinderGeometry args={[0.11, 0.11, 0.015, 20]} />
        <meshStandardMaterial color={colour} roughness={0.5} />
      </mesh>
    </group>
  );
}

/** An original wooden gavel held by its handle. */
export function Gavel() {
  return (
    <group rotation={[Math.PI / 2, 0, 0]}>
      <mesh position={[0, 0.1, 0]}>
        <cylinderGeometry args={[0.012, 0.014, 0.24, 8]} />
        <meshStandardMaterial color="#5b3a1e" roughness={0.45} />
      </mesh>
      <mesh position={[0, 0.22, 0]} rotation={[0, 0, Math.PI / 2]}>
        <cylinderGeometry args={[0.035, 0.035, 0.14, 12]} />
        <meshStandardMaterial color="#6b4423" roughness={0.4} />
      </mesh>
    </group>
  );
}

/** A simple office chair sized for the seated figure. */
export function Chair({ colour }: { colour: string }) {
  return (
    <group>
      <mesh position={[0, 0.44, 0.05]} castShadow receiveShadow>
        <boxGeometry args={[0.5, 0.08, 0.5]} />
        <meshStandardMaterial color={colour} roughness={0.6} />
      </mesh>
      <mesh position={[0, 0.82, -0.2]} rotation={[-0.08, 0, 0]} castShadow>
        <boxGeometry args={[0.48, 0.64, 0.07]} />
        <meshStandardMaterial color={colour} roughness={0.6} />
      </mesh>
      <mesh position={[0, 0.2, 0.05]}>
        <cylinderGeometry args={[0.03, 0.03, 0.4, 8]} />
        <meshStandardMaterial color="#9ca3af" metalness={0.8} roughness={0.3} />
      </mesh>
      <mesh position={[0, 0.02, 0.05]}>
        <cylinderGeometry args={[0.25, 0.25, 0.03, 16]} />
        <meshStandardMaterial color="#374151" metalness={0.6} roughness={0.4} />
      </mesh>
    </group>
  );
}

declare global {
  interface Window {
    /** Development and test only: point a model slot at another file. Ignored in production. */
    __AG_HALL_ASSETS?: Record<string, string>;
  }
}

function disposeTree(root: THREE.Object3D) {
  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (!mesh.isMesh) return;
    mesh.geometry?.dispose();
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    for (const m of mats) {
      if (!m) continue;
      for (const v of Object.values(m)) if (v instanceof THREE.Texture) v.dispose();
      m.dispose();
    }
  });
}

/**
 * Shows a GLB or GLTF model for a registered slot, scaled to the slot height. Until a file is
 * registered, while it loads or if it fails, the procedural fallback is shown instead.
 */
export function ModelSlot({ id, fallback, onStatus }: { id: string; fallback: ReactNode; onStatus: (id: string, s: AssetStatus) => void }) {
  const [model, setModel] = useState<THREE.Object3D | null>(null);
  useEffect(() => {
    const url = resolveAssetUrl(id, window.__AG_HALL_ASSETS, process.env.NODE_ENV === "production");
    if (!url) {
      onStatus(id, "procedural");
      return;
    }
    let alive = true;
    let loaded: THREE.Object3D | null = null;
    onStatus(id, "loading");
    new GLTFLoader().load(
      url,
      (gltf) => {
        loaded = gltf.scene;
        if (!alive) return disposeTree(loaded);
        const box = new THREE.Box3().setFromObject(loaded);
        loaded.scale.setScalar(scaleToHeight(box.max.y - box.min.y, HALL_ASSETS[id].targetHeight));
        loaded.traverse((o) => ((o as THREE.Mesh).castShadow = true));
        setModel(loaded);
        onStatus(id, "loaded");
      },
      undefined,
      () => alive && onStatus(id, "fallback"),
    );
    return () => {
      alive = false;
      if (loaded) disposeTree(loaded);
    };
  }, [id, onStatus]);
  return model ? <primitive object={model} /> : <>{fallback}</>;
}
