"use client";

// Optional 3D view of the Solo auction. It reads the same snapshot as the 2D room and never
// sends anything to the server; the 2D controls below it stay authoritative.

import dynamic from "next/dynamic";
import { Component, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import { Alert, Button } from "@/components/ui";
import { CAMERA_PRESETS, webglAvailable } from "@/lib/hall";
import type { CameraPreset, HallView } from "@/lib/hall";
import type { AssetStatus } from "@/lib/hallAssets";
import { NEW_TRACKER, auctioneerPose, defaultEffects, nextCues } from "@/lib/hallCues";
import type { Cue, CueTracker } from "@/lib/hallCues";
import type { FeedItem } from "@/lib/solo";

import { AnimationBus } from "./animationBus";

import type { HallInventory } from "./HallScene";

function SceneLoading() {
  return (
    <div role="status" className="grid h-full place-items-center text-sm text-white/60" data-hall-state="loading">
      Loading the 3D auction hall
    </div>
  );
}

// Three.js and React Three Fiber load only when the hall is opened, and never on the server.
const HallScene = dynamic(() => import("./HallScene"), { ssr: false, loading: SceneLoading });

class SceneBoundary extends Component<{ onError: (e: Error) => void; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: Error) {
    this.props.onError(error);
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}

function usePrefersReducedMotion() {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReduced(mq.matches);
    const on = () => setReduced(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return reduced;
}

export function Hall3D({
  view,
  feed,
  lotId,
  serverTime,
  onClose,
}: {
  view: HallView;
  feed: FeedItem[];
  lotId: string | null;
  serverTime: string;
  onClose: (reason?: string) => void;
}) {
  const [supported] = useState(() => webglAvailable(() => document.createElement("canvas")));
  const [ready, setReady] = useState(false);
  const [inventory, setInventory] = useState<HallInventory | null>(null);
  const [assets, setAssets] = useState<Record<string, AssetStatus>>({});
  const onAssetStatus = useCallback((id: string, s: AssetStatus) => setAssets((a) => (a[id] === s ? a : { ...a, [id]: s })), []);
  const [preset, setPreset] = useState<CameraPreset>("overview");
  const reducedMotion = usePrefersReducedMotion();

  // Animation cues: derived from the de-duplicated feed and the snapshot, never stored as auction state.
  const bus = useMemo(() => new AnimationBus(), []);
  const tracker = useRef<CueTracker>(NEW_TRACKER);
  const [played, setPlayed] = useState<Cue[]>([]);
  const offset = useMemo(() => Date.parse(serverTime) - Date.now(), [serverTime]);
  useEffect(() => {
    const r = nextCues(tracker.current, { feed, status: view.status, lotId, serverNow: Date.now() + offset });
    tracker.current = r.tracker;
    if (!r.cues.length) return;
    const now = performance.now();
    for (const c of r.cues) bus.push(c, now);
    setPlayed((p) => [...p, ...r.cues].slice(-40));
  }, [feed, view.status, lotId, offset, bus]);
  useEffect(() => () => bus.clear(), [bus]);

  // Effects default off on small screens and always off for reduced motion; the user can toggle.
  const [effectsChoice, setEffectsChoice] = useState<boolean | null>(null);
  const [wide, setWide] = useState(true);
  useEffect(() => setWide(window.innerWidth >= 640), []);
  const effects = !reducedMotion && (effectsChoice ?? defaultEffects(reducedMotion, wide ? 1024 : 390));

  useEffect(() => {
    if (!supported) onClose("Your browser could not start WebGL, so the 2D auction room is shown instead.");
  }, [supported, onClose]);
  if (!supported) return null;

  return (
    <section
      aria-label="3D auction hall"
      className="overflow-hidden rounded-3xl border border-white/10 bg-arena-950"
      data-hall-status={view.status}
      data-hall-player={view.playerName ?? ""}
      data-hall-leader={view.leadingFranchise ?? ""}
      data-hall-role={view.role ?? ""}
      data-hall-country={view.country ?? ""}
      data-hall-base={view.basePricePaise ?? ""}
      data-hall-bid={view.currentBidPaise ?? ""}
      data-hall-inventory={inventory ? JSON.stringify(inventory) : ""}
      data-hall-assets={JSON.stringify(assets)}
      data-hall-cues={JSON.stringify(played)}
      data-hall-pose={auctioneerPose(view.status)}
      data-hall-motion={reducedMotion ? "reduced" : "full"}
      data-hall-effects={effects ? "on" : "off"}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-4 py-2">
        <div role="group" aria-label="Camera view" className="flex flex-wrap gap-2">
          {(Object.keys(CAMERA_PRESETS) as CameraPreset[]).map((p) => (
            <Button key={p} variant={p === preset ? "gold" : "ghost"} aria-pressed={p === preset} onClick={() => setPreset(p)}>
              {CAMERA_PRESETS[p].label}
            </Button>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="ghost"
            aria-pressed={effects}
            disabled={reducedMotion}
            title={reducedMotion ? "Off because your device asks for reduced motion" : "Idle motion and crowd and lighting effects"}
            onClick={() => setEffectsChoice(!effects)}
          >
            {effects ? "Effects on" : "Effects off"}
          </Button>
          <Button variant="ghost" onClick={() => onClose()}>
            Back to 2D only
          </Button>
        </div>
      </div>
      <div className="relative h-[52vh] min-h-[260px] w-full sm:h-[60vh]" data-hall-state={ready ? "ready" : "loading"}>
        {!ready && (
          <div className="pointer-events-none absolute inset-0 z-10">
            <SceneLoading />
          </div>
        )}
        <SceneBoundary onError={() => onClose("The 3D hall hit a rendering problem, so the 2D auction room is shown instead.")}>
          <HallScene
            view={view}
            preset={preset}
            reducedMotion={reducedMotion}
            onReady={(inv) => {
              setInventory(inv);
              setReady(true);
            }}
            onAssetStatus={onAssetStatus}
            bus={bus}
            effects={effects}
            onContextLost={() => onClose("The 3D hall lost its graphics context, so the 2D auction room is shown instead.")}
          />
        </SceneBoundary>
      </div>
      <p className="px-4 py-2 text-xs text-white/45">
        View only. Drag to look around and scroll or pinch to zoom. Bid and run the auction with the controls below.
      </p>
    </section>
  );
}

export function HallNotice({ message }: { message: string }) {
  return <Alert tone="info">{message}</Alert>;
}
