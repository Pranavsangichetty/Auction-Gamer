"use client";

// Procedural animation for the 3D hall. Steady poses follow confirmed auction status; one-off
// gestures play from cues in the AnimationBus. Nothing here reads or writes auction state
// beyond the read-only view, and no animation can delay bidding: the 2D controls are separate.

import { useFrame, useThree } from "@react-three/fiber";
import { createContext, useContext, useEffect, useMemo, useRef } from "react";
import type { RefObject } from "react";
import * as THREE from "three";

import { auctioneerPose } from "@/lib/hallCues";
import { seatLayout } from "@/lib/hall";

import { envelope } from "./animationBus";
import type { AnimationBus } from "./animationBus";
import { Gavel, Paddle, SeatedPerson, StandingPerson } from "./characters";
import type { Look, Rig } from "./characters";

export interface MotionContext {
  bus: AnimationBus;
  /** Idle loops, crowd and light effects. Off for reduced motion and by choice on mobile. */
  effects: boolean;
  reducedMotion: boolean;
  status: string;
  leader: string | null;
  codes: string[];
}

export const Motion = createContext<MotionContext | null>(null);

export function useMotion() {
  const m = useContext(Motion);
  if (!m) throw new Error("Motion context missing");
  return m;
}

const SEATS = seatLayout(10);
const AUCTIONEER_Z = -1.25;

/** Eases a value toward its target, or snaps when motion is reduced. */
function approach(current: number, target: number, delta: number, reduced: boolean, rate = 8) {
  return reduced ? target : current + (target - current) * (1 - Math.exp(-delta * rate));
}

function useRig(): Required<Rig> {
  return {
    body: useRef<THREE.Group>(null),
    head: useRef<THREE.Group>(null),
    leftArm: useRef<THREE.Group>(null),
    rightArm: useRef<THREE.Group>(null),
    rightFore: useRef<THREE.Group>(null),
  };
}

/** Keeps the demand frame loop running only while something is moving. */
export function Ticker() {
  const { bus, effects } = useMotion();
  const { invalidate } = useThree();
  useFrame(() => {
    if (effects || bus.active(performance.now())) invalidate();
  });
  // One kick per render so a newly pushed cue starts even when the loop is idle.
  useEffect(() => invalidate());
  return null;
}

export function AnimatedAuctioneer({ look }: { look: Look }) {
  const m = useMotion();
  const rig = useRig();
  const gavel = useRef<THREE.Group>(null);
  const turn = useRef<THREE.Group>(null);
  useFrame((state, delta) => {
    const now = performance.now();
    const pose = auctioneerPose(m.status);
    const reduced = m.reducedMotion;
    let rightX = pose === "calling" ? -0.7 : pose === "sold" ? -0.9 : 0.05;
    let leftX = 0.05;
    let leftZ = 0.06;
    let yaw = 0;
    let headX = 0;
    let headY = 0;

    const bid = m.bus.latest(now, (c) => c.type === "bid");
    if (bid && bid.cue.type === "bid") {
      // Acknowledge the bidder: turn and point toward that franchise table.
      const i = m.codes.indexOf(bid.cue.franchise);
      const seat = SEATS[i];
      if (seat) {
        const e = envelope(bid.t, 0.15, 0.3);
        const target = Math.atan2(seat.position[0], seat.position[2] - AUCTIONEER_Z);
        yaw = target * 0.6 * e;
        leftX = -1.3 * e + 0.05 * (1 - e);
        leftZ = 0.06 + 0.25 * e;
        headY = target * 0.3 * e;
      }
    }
    const sold = m.bus.latest(now, (c) => c.type === "sold");
    if (sold) {
      // Raise the gavel, then strike: up over 0.45 s, down by 0.6 s, hold for the call.
      const s = sold.elapsed / 1000;
      rightX = s < 0.45 ? -0.9 - 1.6 * (s / 0.45) : s < 0.6 ? -2.5 + 1.6 * ((s - 0.45) / 0.15) : -0.9;
      headX = s > 0.6 && s < 1.2 ? 0.12 : 0;
    }
    const unsold = m.bus.latest(now, (c) => c.type === "unsold");
    if (unsold || pose === "unsold") {
      // Open hand to the hall and a slow head shake while the call is made.
      const e = unsold ? envelope(unsold.t, 0.15, 0.3) : 1;
      leftX = -0.9 * e + 0.05 * (1 - e);
      leftZ = 0.06 + 0.5 * e;
      headY = unsold && !reduced ? Math.sin(unsold.elapsed / 160) * 0.18 * e : 0;
    }
    if (m.effects && !reduced) {
      const t = state.clock.elapsedTime;
      headY += Math.sin(t * 0.6) * 0.05;
      if (rig.body.current) rig.body.current.rotation.z = Math.sin(t * 0.5) * 0.012;
    }
    const sharp = !!sold; // the strike must be crisp, not eased
    if (rig.rightArm.current) rig.rightArm.current.rotation.x = sharp ? rightX : approach(rig.rightArm.current.rotation.x, rightX, delta, reduced);
    if (rig.leftArm.current) {
      rig.leftArm.current.rotation.x = approach(rig.leftArm.current.rotation.x, leftX, delta, reduced);
      rig.leftArm.current.rotation.z = approach(rig.leftArm.current.rotation.z, -leftZ, delta, reduced);
    }
    if (rig.head.current) {
      rig.head.current.rotation.y = approach(rig.head.current.rotation.y, headY, delta, reduced);
      rig.head.current.rotation.x = approach(rig.head.current.rotation.x, headX, delta, reduced);
    }
    if (turn.current) turn.current.rotation.y = approach(turn.current.rotation.y, yaw, delta, reduced, 5);
    if (gavel.current) gavel.current.visible = pose === "calling" || pose === "sold" || !!sold;
  });
  return (
    <group ref={turn}>
      <StandingPerson
        look={look}
        rig={rig}
        rightHand={
          <group ref={gavel}>
            <Gavel />
          </group>
        }
      />
    </group>
  );
}

/** A seated representative. The first seat of each franchise holds the bidding paddle. */
export function AnimatedRepresentative({ look, code, colour, holdsPaddle, phase }: { look: Look; code: string; colour: string; holdsPaddle: boolean; phase: number }) {
  const m = useMotion();
  const rig = useRig();
  const paddle = useRef<THREE.Group>(null);
  const seat = SEATS[Math.max(0, m.codes.indexOf(code))];
  useFrame((state, delta) => {
    const now = performance.now();
    const reduced = m.reducedMotion;
    let armX = -1.05;
    let foreX = -0.45;
    let bodyX = -0.06;
    let headX = 0;
    let headY = 0;
    let lift = 0;

    const bid = holdsPaddle ? m.bus.latest(now, (c) => c.type === "bid" && c.franchise === code) : null;
    const raise = bid ? envelope(bid.t, 0.18, 0.3) : 0;
    if (raise > 0) {
      armX = -1.05 + (-1.75 - -1.05) * raise; // shoulder up and forward
      foreX = -0.45 * (1 - raise);
    }
    const sold = m.bus.latest(now, (c) => c.type === "sold");
    if (sold && sold.cue.type === "sold") {
      const e = envelope(sold.t, 0.12, 0.3);
      if (sold.cue.franchise === code) {
        // Winners lift both hands briefly and sit up.
        armX = -1.05 + (-2.2 - -1.05) * e;
        foreX = -0.45 * (1 - e);
        bodyX = -0.06 - 0.1 * e;
        lift = reduced ? 0 : Math.abs(Math.sin(sold.elapsed / 140)) * 0.03 * e;
      } else {
        headX = 0.12 * e; // others look down
      }
    }
    // Subtle reaction: look toward the leading franchise while bidding is live.
    if (m.leader && m.leader !== code && m.status === "BIDDING_OPEN" && seat) {
      const lead = SEATS[m.codes.indexOf(m.leader)];
      if (lead) {
        const dx = lead.position[0] - seat.position[0];
        const dz = lead.position[2] - seat.position[2];
        headY = THREE.MathUtils.clamp(Math.atan2(dx, dz) - seat.rotationY, -0.5, 0.5) * 0.5;
      }
    }
    if (m.effects && !reduced) {
      const t = state.clock.elapsedTime + phase;
      bodyX += Math.sin(t * 1.1) * 0.012;
      headY += Math.sin(t * 0.37) * 0.06;
    }
    const r = rig;
    if (r.rightArm.current) r.rightArm.current.rotation.x = approach(r.rightArm.current.rotation.x, armX, delta, reduced, 10);
    if (r.rightFore.current) r.rightFore.current.rotation.x = approach(r.rightFore.current.rotation.x, foreX, delta, reduced, 10);
    if (r.leftArm.current && sold && sold.cue.type === "sold" && sold.cue.franchise === code) {
      r.leftArm.current.rotation.x = approach(r.leftArm.current.rotation.x, armX, delta, reduced, 10);
    } else if (r.leftArm.current) {
      r.leftArm.current.rotation.x = approach(r.leftArm.current.rotation.x, -1.05, delta, reduced, 10);
    }
    if (r.body.current) {
      r.body.current.rotation.x = approach(r.body.current.rotation.x, bodyX, delta, reduced);
      r.body.current.position.y = 0.5 + lift;
    }
    if (r.head.current) {
      r.head.current.rotation.y = approach(r.head.current.rotation.y, headY, delta, reduced, 4);
      r.head.current.rotation.x = approach(r.head.current.rotation.x, headX, delta, reduced, 4);
    }
    if (paddle.current) paddle.current.visible = raise > 0.05;
  });
  return (
    <SeatedPerson
      look={look}
      rig={rig}
      rightHand={
        holdsPaddle ? (
          <group ref={paddle} visible={false}>
            <Paddle colour={colour} />
          </group>
        ) : undefined
      }
    />
  );
}

/** Pulses a franchise area's emphasis while it leads or has just won. */
export function useAreaEmphasis(code: string) {
  const m = useMotion();
  const ring = useRef<THREE.Mesh>(null);
  useFrame((state) => {
    const mesh = ring.current;
    if (!mesh) return;
    const won = m.bus.latest(performance.now(), (c) => c.type === "sold" && c.franchise === code);
    const pulse = m.effects && !m.reducedMotion ? 1 + Math.sin(state.clock.elapsedTime * 3) * 0.04 : 1;
    mesh.scale.setScalar(won ? 1.12 : pulse);
  });
  return ring;
}

/** Stage light colour and intensity follow the moment: calm, live, sold or unsold. */
export function EventLights() {
  const m = useMotion();
  const spot = useRef<THREE.SpotLight>(null);
  const wash = useRef<THREE.PointLight>(null);
  const colour = useMemo(() => new THREE.Color(), []);
  const { scene } = useThree();
  useFrame((state, delta) => {
    const now = performance.now();
    const sold = m.bus.latest(now, (c) => c.type === "sold");
    const unsold = m.bus.latest(now, (c) => c.type === "unsold");
    const live = m.status === "BIDDING_OPEN" || m.status === "PLAYER_PRESENTED";
    let target = live ? 110 : 70;
    colour.set(m.status === "SOLD" ? "#fde68a" : m.status === "UNSOLD" ? "#cbd5e1" : "#fff1c1");
    if (sold) {
      target = 170 + (m.effects && !m.reducedMotion ? Math.sin(sold.elapsed / 90) * 40 : 0);
      colour.set("#facc15");
    } else if (unsold) {
      target = 55;
      colour.set("#94a3b8");
    }
    if (spot.current) {
      spot.current.intensity = approach(spot.current.intensity, target, delta, m.reducedMotion, 6);
      spot.current.color.lerp(colour, m.reducedMotion ? 1 : 0.1);
      if (spot.current.target.parent !== scene) {
        spot.current.target.position.set(0, 1.6, AUCTIONEER_Z);
        scene.add(spot.current.target);
      }
    }
    if (wash.current) wash.current.intensity = approach(wash.current.intensity, sold ? 30 : 0, delta, m.reducedMotion, 4);
    void state;
  });
  return (
    <>
      <spotLight ref={spot} position={[0, 8.6, 4]} angle={0.32} penumbra={0.7} intensity={70} distance={20} color="#fff1c1" />
      <pointLight ref={wash} position={[0, 7, -3]} intensity={0} distance={18} color="#facc15" />
    </>
  );
}

/** Animates the audience instances: a short cheer on a sale when effects are on. */
export function useCrowdCheer(base: { body: THREE.Matrix4; head: THREE.Matrix4 }[], bodyRef: RefObject<THREE.InstancedMesh | null>, headRef: RefObject<THREE.InstancedMesh | null>) {
  const m = useMotion();
  const was = useRef(false);
  const tmp = useMemo(() => ({ m: new THREE.Matrix4(), v: new THREE.Matrix4() }), []);
  useFrame(() => {
    const sold = m.effects && !m.reducedMotion ? m.bus.latest(performance.now(), (c) => c.type === "sold") : null;
    const bodies = bodyRef.current;
    const heads = headRef.current;
    if (!bodies || !heads) return;
    if (!sold && !was.current) return; // nothing to do: no per-frame cost while idle
    base.forEach((b, i) => {
      const hop = sold ? Math.max(0, Math.sin(sold.elapsed / 120 + i * 0.7)) * 0.12 * envelope(sold.t, 0.1, 0.3) : 0;
      tmp.v.makeTranslation(0, hop, 0);
      bodies.setMatrixAt(i, tmp.m.multiplyMatrices(tmp.v, b.body));
      heads.setMatrixAt(i, tmp.m.multiplyMatrices(tmp.v, b.head));
    });
    bodies.instanceMatrix.needsUpdate = true;
    heads.instanceMatrix.needsUpdate = true;
    was.current = !!sold;
  });
}
